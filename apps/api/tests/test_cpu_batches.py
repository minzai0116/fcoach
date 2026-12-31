import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException, Request
from app.services import season_recap_store as recap
from app.services import analytics_store as analytics
from app.db import init_db, get_analytics_summary
from test_analytics import MemoryRedis
from scripts.collect_season_recaps import _refresh_production


class PublishedRecommendationTest(unittest.TestCase):
    def test_all_303_teams_and_lineups_match_the_previous_source_for_crossing_and_weak_foot_conditions(self):
        from app.services import attack_scout as scout, full_card_market as market
        teams = [{'id': i, 'name': f'팀{i}'} for i in range(1, 304)]
        colors = [team['id'] for team in teams]
        prices = {'8': '100000000', '9': '200000000', '10': '300000000', '11': '400000000'}
        rows = [[881000001 + i, f'선수{i}', 'DR', 27, {'left_foot': 5, 'right_foot': 4},
                 {role: 140}, prices, colors, [55 if i % 2 else 63], 100]
                for i, role in enumerate(('ST', 'CAM', 'LM', 'RM'))]
        def legacy(color, grade, positions, trait):
            return {'cards': [{'sp_id': row[0], 'name': row[1], 'season_code': row[2], 'salary': row[3],
                              'feet': row[4], 'positions': {key: value for key, value in row[5].items() if key in positions},
                              'grade_prices': prices, 'bp': prices[str(grade)]}
                             for row in rows if set(row[5]) & set(positions) and (trait is None or trait in row[8])],
                    'limit_reached': False, 'price_checked_at': 100}
        settings = dict(budget=24_000_000_000, squad_budget=60_000_000_000, grade=8, max_grade=11,
                        focus='both', all_colors=True, formation='4-2-2-1-1', wing_min_weak_foot=4,
                        wing_dual_traits=True, crossing=True, trait_codes=[55, 63])
        with patch.object(scout, 'comparison_colors', return_value={'colors': teams, 'defaults': colors[:6]}), \
             patch.object(scout, 'popular_team_colors', return_value=[]), \
             patch.object(scout, 'attack_ranker_pick_rates', return_value=(None, {})), \
             patch.object(scout, 'attack_ranker_counts', return_value={}), \
             patch.object(scout, 'card_ability', return_value={'attributes': {'크로스': 140, '헤더': 140}}):
            with patch.object(scout, 'attack_cards', side_effect=legacy):
                previous = scout.recommend_attack(**settings, allow_market_snapshot=False)
            with patch.object(market, 'manifest', return_value={'generation': 100, 'colors': colors, 'cards': 4, 'expires_at': 7300}), \
                 patch.object(market, '_rows', return_value=rows), \
                 patch('app.services.player_datacenter._fetch_attack_cards', side_effect=AssertionError('Live lookup')):
                result = scout.recommend_attack(**settings)
        self.assertEqual(result['market_profile'], 'full-card-market')
        self.assertEqual(len(result['checked']), 303)
        self.assertEqual(result['lineups'], previous['lineups'])
        self.assertEqual(result['value_lineups'], previous['value_lineups'])
        self.assertTrue(result['lineups'])


class AnalyticsBatchTest(unittest.TestCase):
    def test_batch_keeps_exact_counts_and_uses_one_pipeline_without_duplicate_sqlite(self):
        first = analytics.RedisAnalyticsStore.__new__(analytics.RedisAnalyticsStore)
        second = analytics.RedisAnalyticsStore.__new__(analytics.RedisAnalyticsStore)
        first._redis, second._redis = MemoryRedis(), MemoryRedis()
        events = [{'event_name': name, 'distinct_id': user, 'path': '/search',
                   'properties': {'hostname': 'fcoach.fun'}} for name, user in
                  [('page_view', 'a'), ('run_analysis', 'a'), ('run_analysis', 'a'), ('before_after_failed', 'b')]]
        for event in events:
            first.record(**event)
        with patch.object(analytics, '_STORE', second), patch.object(analytics, 'insert_sqlite_analytics_events') as sqlite:
            analytics.record_analytics_events(events)
        self.assertEqual(second._redis.executions, 1)
        sqlite.assert_not_called()
        for key in ('event_counts', 'unique_users', 'feature_usage', 'page_view_hosts'):
            self.assertEqual(first.summary()[key], second.summary()[key])

    def test_failed_redis_batch_is_written_once_to_sqlite(self):
        with TemporaryDirectory() as folder, patch.dict('os.environ', {'HABIT_LAB_DB_PATH': str(Path(folder) / 'db')}):
            init_db()
            with patch.object(analytics, '_STORE', Mock(record_many=Mock(return_value=False))):
                analytics.record_analytics_events([{'event_name': 'page_view'}, {'event_name': 'run_analysis'}])
            self.assertEqual(get_analytics_summary()['total_events'], 2)

    def test_connection_reuses_the_pool_without_an_import_time_ping(self):
        with patch.dict('os.environ', {'REDIS_URL': 'redis://unused'}), patch.object(analytics, '_connection') as pool:
            first, second = analytics.RedisAnalyticsStore(), analytics.RedisAnalyticsStore()
            self.assertIs(first._redis, second._redis)
            first._redis.ping.assert_not_called()

    def post(self, body, origin='https://fcoach.fun'):
        from app.main import events_batch
        async def receive(): return {'type': 'http.request', 'body': body}
        request = Request({'type': 'http', 'headers': [(b'origin', origin.encode())]}, receive)
        return asyncio.run(events_batch(request))

    def test_invalid_or_untrusted_batches_do_not_store_any_partial_data(self):
        with patch('app.main._enforce_rate_limit'), patch('app.main.record_analytics_events') as record:
            for payload in ({'events': []}, {'events': [{'event_name': 'page_view'}] * 13},
                            {'events': [{'event_name': 'page_view'}, {'event_name': '  '}]}):
                with self.assertRaises(HTTPException): self.post(json.dumps(payload).encode())
            with self.assertRaises(HTTPException) as error: self.post(b'x' * 64001)
            self.assertEqual(error.exception.status_code, 413)
            self.assertEqual(self.post(b'{"events":[{"event_name":"page_view"}]}', 'https://preview.vercel.app')['recorded'], 0)
            record.assert_not_called()

    def test_batch_applies_the_same_privacy_and_origin_rules_as_single_events(self):
        events = [{'event_name': ' run_analysis ', 'properties': {'hostname': 'wrong', 'ouid': 'private', 'window_size': 30}}] * 3
        with patch('app.main._enforce_rate_limit'), patch('app.main.record_analytics_events') as record, \
             patch('app.main._forward_event_to_posthog') as forward:
            self.assertEqual(self.post(json.dumps({'events': events}).encode())['recorded'], 3)
        self.assertEqual(len(record.call_args.args[0]), 3)
        self.assertEqual(record.call_args.args[0][0]['properties'],
                         {'hostname': 'fcoach.fun', 'environment': 'production', 'window_size': 30})
        self.assertEqual(record.call_args.args[0][0]['event_name'], 'run_analysis')
        self.assertEqual(forward.call_count, 3)


class RecapBatchTest(unittest.TestCase):
    def setUp(self):
        self.at = datetime(2026, 12, 31, 3, tzinfo=timezone.utc)
        self.report = {'season': '2026-12', 'matches': 3, 'finished': False, 'current': True, 'checked': self.at.isoformat()}
        self.payloads = [{'ouid': f'test-ouid-{i}', 'active': '2026-12', 'reports': [self.report]} for i in range(12)]

    def test_twelve_accounts_use_one_script_and_invalid_batches_make_no_partial_write(self):
        with patch.object(recap, 'recap_month', return_value='2026-12'), \
             patch.object(recap.time, 'time', return_value=self.at.timestamp()), \
             patch.object(recap._CACHE, 'run_script', return_value=1) as redis:
            for payloads in ([], self.payloads + self.payloads[:1], self.payloads[:1] * 2,
                             [*self.payloads[:-1], {**self.payloads[-1], 'active': '2026-11'}]):
                with self.assertRaises(ValueError): recap.publish_many(payloads)
            redis.assert_not_called()
            recap.publish_many(self.payloads)
            redis.assert_called_once()
            self.assertEqual(len(redis.call_args.args[1]), 3 + 2 * 12)
            self.assertEqual(len(redis.call_args.args[2:]), 5 * 12)

    def test_collector_publishes_a_claim_batch_once_and_preserves_single_route_rollback(self):
        for status in (204, 404):
            with TemporaryDirectory() as folder:
                key = Path(folder) / 'key'; key.write_text('unused')
                session = Mock(headers={})
                claimed = Mock(); claimed.json.return_value = {'accounts': [row['ouid'] for row in self.payloads]}
                session.post.side_effect = [claimed, Mock(status_code=status), *([Mock(ok=True, status_code=204)] * 12 if status == 404 else [])]
                with patch('scripts.collect_season_recaps.recap_month', return_value='2026-12'), \
                     patch('scripts.collect_season_recaps.requests.Session') as factory, \
                     patch('scripts.collect_season_recaps.sync_account'), \
                     patch('scripts.collect_season_recaps.reports_for', return_value=[self.report]), \
                     patch('scripts.collect_season_recaps.prune_old_seasons'):
                    factory.return_value.__enter__.return_value = session
                    self.assertEqual(_refresh_production('https://example.test', key), 0)
                self.assertEqual(session.post.call_count, 2 if status == 204 else 14)
                self.assertEqual(session.post.call_args_list[1].kwargs['json'], self.payloads)

    def test_service_failure_does_not_retry_each_account_in_a_burst(self):
        import requests
        with TemporaryDirectory() as folder:
            key = Path(folder) / 'key'; key.write_text('unused')
            session = Mock(headers={})
            claimed = Mock(); claimed.json.return_value = {'accounts': ['test-ouid']}
            failed = Mock(status_code=503); failed.raise_for_status.side_effect = requests.HTTPError()
            session.post.side_effect = [claimed, failed]
            with patch('scripts.collect_season_recaps.recap_month', return_value='2026-12'), \
                 patch('scripts.collect_season_recaps.requests.Session') as factory, \
                 patch('scripts.collect_season_recaps.sync_account'), \
                 patch('scripts.collect_season_recaps.reports_for', return_value=[self.report]):
                factory.return_value.__enter__.return_value = session
                with self.assertRaises(requests.HTTPError): _refresh_production('https://example.test', key)
            self.assertEqual(session.post.call_count, 2)
