from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from starlette.requests import Request

from app.services import season_recap, season_recap_store
from app.services.recap_period import month_bounds, month_expiry, month_finished, recap_month
from app.services.season_recap_stats import KST
from app.services.season_recap_stats import add_match, blank_summary, fold_days


def match(key, at, season, result, *, mode=50):
    return {'matchId': key, 'matchDate': at, 'matchType': mode, 'matchInfo': [
        {'ouid': 'test-ouid', 'division': 1000, 'matchDetail': {'seasonId': int(season), 'matchResult': result, 'matchEndType': 0},
         'shoot': {'goalTotalDisplay': 2}, 'player': [
             {'spId': 300001001, 'spGrade': 8, 'spPosition': 25, 'status': {'spRating': 7.5, 'goal': 1}},
             {'spId': 300001002, 'spGrade': 8, 'spPosition': 14, 'status': {'spRating': 7.2, 'assist': 1}},
         ]},
        {'ouid': 'other', 'shoot': {'goalTotalDisplay': 1}},
    ]}


class SeasonRecapTest(unittest.TestCase):
    def test_calendar_month_includes_both_game_seasons_and_replays_latest_day(self):
        same_day = '2026-12-24'
        newer = match('newer', same_day + 'T16:00:00', '202701', '승')
        first = match('first', same_day + 'T05:00:00', '202606', '승')
        friendly = match('friendly', same_day + 'T04:00:00', '202701', '승', mode=60)
        previous = match('prev', '2026-11-30T14:59:00', '202606', '승')
        payloads = {item['matchId']: item for item in (newer, first, friendly, previous)}
        client = Mock()
        client.fetch_match_details.side_effect = lambda ids: [payloads[key] for key in ids]
        client.fetch_match_id_page.side_effect = [
            ['first', 'friendly', 'prev'],
            ['newer', 'first', 'first', 'friendly', 'prev'],
            ['newer', 'first', 'friendly', 'prev'],
        ]
        with (TemporaryDirectory() as temp, patch.object(season_recap, '_root', return_value=Path(temp)),
              patch.object(season_recap, '_roles_by_position', return_value={25: 'ATT', 14: 'MID'})):
            for _ in range(3):
                season_recap.collect_month('test-ouid', '2026-12', client)
            days = season_recap._days('test-ouid', '2026-12')
        self.assertEqual([day for day, _ in days], ['2026-12-24', '2026-12-25'])
        result = fold_days([row for _, row in days])
        self.assertEqual(result['matches'], 2)
        self.assertEqual(result['results'], [2, 0, 0])
        self.assertEqual(result['streak'], [2, 2, 2])
        self.assertEqual(result['goals'], [4, 2])
        self.assertEqual(result['roles']['ATT:300001001:8'], [2, 1500, 2, 0])
        self.assertEqual(client.fetch_match_details.call_count, 2)

    def test_sweep_pages_past_thirty_matches(self):
        records = {str(i): match(str(i), f'2026-12-13T12:{i:02d}:00', '202606', '무') for i in range(40)}
        client = Mock()
        client.fetch_match_id_page.side_effect = lambda ouid, mode, *, offset, limit: list(reversed(records))[offset:offset+limit]
        client.fetch_match_details.side_effect = lambda ids: [records[key] for key in ids]
        with (TemporaryDirectory() as temp, patch.object(season_recap, '_root', return_value=Path(temp)),
              patch.object(season_recap, '_roles_by_position', return_value={25: 'ATT'})):
            season_recap.collect_month('test-ouid', '2026-12', client)
            [(day, stats)] = season_recap._days('test-ouid', '2026-12')
        self.assertEqual(day, '2026-12-13')
        self.assertEqual(stats['matches'], 40)
        self.assertEqual([call.kwargs['offset'] for call in client.fetch_match_id_page.call_args_list], [0, 32])

    def test_highlights_count_assisted_goals_and_ignore_shootout_and_forfeit_scores(self):
        normal = match('game', '2026-12-13T12:00:00', '202606', '승')
        mine = normal['matchInfo'][0]
        mine['shootDetail'] = [
            {'result': 3, 'goalTime': 100, 'type': 2, 'spId': 300001001, 'assist': True, 'assistSpId': 300001002},
            {'result': 3, 'goalTime': 200, 'type': 14, 'spId': 300001002, 'assist': True, 'assistSpId': 300001001},
            {'result': 3, 'goalTime': 4 * 2**24, 'type': 9, 'spId': 300001001},
        ]
        forfeit = match('forfeit', '2026-12-13T13:00:00', '202606', '승')
        other = forfeit['matchInfo'][0]
        other['matchDetail']['matchEndType'] = 1
        other['division'] = 900
        other['shoot']['goalTotalDisplay'] = 10
        result = blank_summary()
        for payload, row in [(normal, mine), (forfeit, other)]:
            add_match(result, payload, row, {25: 'ATT', 14: 'MID'})
        self.assertEqual(result['goal_types'], {'2': 1})
        self.assertEqual(result['unknown_goal_types'], 1)
        self.assertEqual(result['goal_pairs'], {'300001001:300001002': [1, 1]})
        self.assertEqual(result['pair_grades'], {'300001001:300001002': {'8:8': 2}})
        self.assertEqual(result['biggest_win']['for'], 2)
        self.assertEqual(result['streak'][2], 2)
        self.assertEqual([tier for _, tier in result['tier_events']], [1000, 900])

    def test_successful_direct_search_registers_automatically(self):
        from app.main import users_search
        from app.models import UserSearchResponse
        request = Request({'type': 'http', 'headers': [], 'client': ('test', 1)})
        user = UserSearchResponse(ouid='test-ouid', nickname='테스트구단', source='cache')
        with (patch.dict('os.environ', {'HABIT_LAB_ENABLE_SEASON_RECAP': '1', 'HABIT_LAB_SEASON_RECAP_PREVIEW': '1'}),
              patch('app.main._resolve_user', return_value=user),
              patch.object(season_recap, 'remember_account') as register):
            self.assertEqual(users_search(request, user.nickname), user)
        register.assert_called_once_with(user.ouid, user.nickname)

    def test_month_window_handles_year_and_leap_month_boundaries(self):
        for stamp, expected in [
            ('2026-12-27T23:59:59+09:00', None),
            ('2026-12-28T00:00:00+09:00', '2026-12'),
            ('2027-01-02T23:59:59+09:00', '2026-12'),
            ('2027-01-03T00:00:00+09:00', None),
            ('2028-02-29T12:00:00+09:00', '2028-02'),
        ]:
            self.assertEqual(recap_month(datetime.fromisoformat(stamp)), expected)
        self.assertEqual(month_bounds('2028-02')[1].isoformat(), '2028-03-01')
        self.assertEqual(month_expiry('2026-12').isoformat(), '2027-01-03T00:00:00+09:00')
        self.assertFalse(month_finished('2026-12', datetime(2027, 1, 1, 1, 59, tzinfo=KST)))
        self.assertTrue(month_finished('2026-12', datetime(2027, 1, 1, 2, tzinfo=KST)))

    def test_month_collection_reuses_persisted_early_days_when_api_window_moves(self):
        early = blank_summary()
        early['matches'] = 2
        later = match('later', '2026-12-31T14:00:00', '202701', '승')
        next_month = match('next', '2026-12-31T15:00:00', '202701', '패')
        client = Mock()
        client.fetch_match_id_page.return_value = ['next', 'later']
        client.fetch_match_details.return_value = [next_month, later]
        with (TemporaryDirectory() as temp, patch.object(season_recap, '_root', return_value=Path(temp)),
              patch.object(season_recap, '_roles_by_position', return_value={25: 'ATT'})):
            season_recap._store_days('test-ouid', '2026-12', {'2026-12-01': early}, 'early')
            season_recap.collect_month('test-ouid', '2026-12', client)
            days = season_recap._days('test-ouid', '2026-12')
        self.assertEqual([day for day, _ in days], ['2026-12-01', '2026-12-31'])
        self.assertEqual(sum(stats['matches'] for _, stats in days), 3)

    def test_availability_and_collection_are_closed_outside_the_monthly_window(self):
        with (patch.object(season_recap_store, 'recap_month', return_value=None),
              patch.object(season_recap_store._CACHE, 'run_script') as redis):
            self.assertFalse(season_recap_store.available('test-ouid'))
            self.assertEqual(season_recap_store.reports('test-ouid'), [])
            self.assertEqual(season_recap_store.claim('2026-12')['accounts'], [])
        redis.assert_not_called()

    def test_month_totals_only_include_the_first_through_last_calendar_day(self):
        summary = blank_summary()
        summary['matches'] = 1
        with TemporaryDirectory() as temp, patch.object(season_recap, '_root', return_value=Path(temp)):
            season_recap._store_days('test-ouid', '2026-12', {
                day: summary for day in ('2026-11-30', '2026-12-01', '2026-12-31', '2027-01-01')
            }, 'head')
            days = season_recap._days('test-ouid', '2026-12')
        self.assertEqual([day for day, _ in days], ['2026-12-01', '2026-12-31'])
        self.assertEqual(fold_days([stats for _, stats in days])['matches'], 2)

    def test_publication_accepts_interim_month_and_rejects_season_and_wrong_month(self):
        at = datetime(2026, 12, 28, 12, tzinfo=KST)
        report = {'season': '2026-12', 'finished': False, 'current': True,
                  'matches': 3, 'checked': at.isoformat()}
        payload = {'ouid': 'test-ouid', 'active': '2026-12', 'reports': [report]}
        with (patch.object(season_recap_store, 'recap_month', return_value='2026-12'),
              patch.object(season_recap_store.time, 'time', return_value=at.timestamp()),
              patch.object(season_recap_store._CACHE, 'run_script', return_value=1) as redis):
            for invalid in ({'season': '202606'}, {'season': '2026-11'}, {'matches': 0},
                            {'finished': True, 'current': False}):
                with self.assertRaises(ValueError):
                    season_recap_store.publish({**payload, 'reports': [{**report, **invalid}]})
            redis.assert_not_called()
            season_recap_store.publish(payload)
            stored, = json.loads(redis.call_args.args[-1])
            self.assertEqual(datetime.fromisoformat(stored['checked']), at)
            self.assertEqual({**stored, 'checked': report['checked']}, report)
            self.assertEqual(redis.call_args.args[-2], int(month_expiry('2026-12').timestamp() - at.timestamp()))

    def test_polling_returns_ready_empty_and_closed_states_without_resolving_user_again(self):
        state = {'ouid': 'test-ouid', 'nickname': '테스트구단', 'month': '2026-12', 'created': 100}
        report = {'season': '2026-12', 'matches': 3,
                  'period': {'kind': 'recent_30_days', 'start': '2026-11-30', 'end': '2026-12-29'}}
        with (patch.object(season_recap_store, 'recap_month', return_value='2026-12'),
              patch.object(season_recap_store.time, 'time', return_value=101),
              patch.object(season_recap_store._CACHE, 'get_json') as cache,
              patch.object(season_recap_store._CACHE, 'get_many_json') as snapshot):
            cache.return_value = state
            snapshot.return_value = {season_recap_store._report_key('test-ouid'): [report]}
            self.assertEqual(season_recap_store.report_job('job')['status'], 'ready')
            snapshot.return_value = {season_recap_store._report_key('test-ouid'): []}
            cache.side_effect = [state, []]
            self.assertEqual(season_recap_store.report_job('job')['status'], 'failed')
            snapshot.return_value = {}
            cache.side_effect = [state]
            self.assertEqual(season_recap_store.report_job('job')['status'], 'collecting')
        with (patch.object(season_recap_store, 'recap_month', return_value=None),
              patch.object(season_recap_store._CACHE, 'get_json', return_value=state)):
            self.assertIsNone(season_recap_store.report_job('job'))
