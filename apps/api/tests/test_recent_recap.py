from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from app.services import season_recap as recap, season_recap_store as store
from app.services.recap_period import recent_bounds, recent_period
from test_season_recap import match


class RecentRecapTest(TestCase):
    def report(self):
        names = {300001001: '공격수', 300001002: '미드필더'}
        with (patch('app.services.player_names.player_name_catalog.get', return_value=names),
              patch('app.services.metadata_catalog.season_meta_map', return_value={}),
              patch('app.services.user_divisions._names', return_value={1000: '챌린저1'}),
              patch.object(recap, 'NexonOpenApiClient')):
            return recap.reports_for('test-ouid', '2026-12')[0]

    def test_recent_days_include_today_and_cross_year_and_leap_months(self):
        for at, first, following in (
            ('2026-12-29T12:00:00+09:00', '2026-11-30', '2026-12-30'),
            ('2027-01-02T23:59:59+09:00', '2026-12-04', '2027-01-03'),
            ('2028-02-29T12:00:00+09:00', '2028-01-31', '2028-03-01'),
            ('2026-12-28T15:00:00+00:00', '2026-11-30', '2026-12-30'),
        ):
            start, end = recent_bounds(datetime.fromisoformat(at))
            self.assertEqual((start.isoformat(), end.isoformat()), (first, following))
            self.assertEqual((end - start).days, 30)

    def test_recent_collection_includes_previous_month_and_excludes_outside_days(self):
        checked = datetime.fromisoformat('2026-12-29T23:59:59+09:00')
        rows = [match('future', '2026-12-29T15:00:00', '202701', '승'),
                match('last', '2026-12-29T14:59:00', '202701', '승'),
                match('first', '2026-11-29T15:00:00', '202606', '패'),
                match('old', '2026-11-29T14:59:00', '202606', '승')]
        client = Mock()
        client.fetch_match_id_page.return_value = [row['matchId'] for row in rows]
        client.fetch_match_details.return_value = rows
        with (TemporaryDirectory() as folder, patch.object(recap, '_root', return_value=Path(folder)),
              patch.object(recap, '_roles_by_position', return_value={25: 'ATT', 14: 'MID'}),
              patch.object(recap, 'datetime', wraps=datetime) as clock):
            clock.now.return_value = checked
            recap.collect_recent('test-ouid', '2026-12', client)
            report = self.report()
        self.assertEqual(report['matches'], 2)
        self.assertEqual(report['results'], [1, 0, 1])
        self.assertEqual(report['period'], {'kind': 'recent_30_days', 'start': '2026-11-30', 'end': '2026-12-29'})

    def test_day_advances_without_new_matches_and_oldest_day_leaves_the_result(self):
        rows = [match('last', '2026-12-28T16:00:00', '202701', '승'),
                match('first', '2026-11-29T15:00:00', '202606', '패')]
        client = Mock()
        client.fetch_match_id_page.return_value = ['last', 'first']
        client.fetch_match_details.return_value = rows
        with (TemporaryDirectory() as folder, patch.object(recap, '_root', return_value=Path(folder)),
              patch.object(recap, '_roles_by_position', return_value={25: 'ATT', 14: 'MID'}),
              patch.object(recap, 'datetime', wraps=datetime) as clock):
            clock.now.return_value = datetime.fromisoformat('2026-12-29T12:00:00+09:00')
            recap.collect_recent('test-ouid', '2026-12', client)
            self.assertEqual(self.report()['matches'], 2)
            clock.now.return_value = datetime.fromisoformat('2026-12-30T12:00:00+09:00')
            recap.collect_recent('test-ouid', '2026-12', client)
            report = self.report()
        self.assertEqual(report['matches'], 1)
        self.assertEqual(report['period']['start'], '2026-12-01')
        self.assertEqual(report['period']['end'], '2026-12-30')
        client.fetch_match_details.assert_called_once()

    def test_legacy_monthly_summary_is_not_relabeled_as_recent_days(self):
        checked = datetime.fromisoformat('2026-12-29T12:00:00+09:00')
        summary = recap.blank_summary()
        summary['matches'] = 1
        with TemporaryDirectory() as folder, patch.object(recap, '_root', return_value=Path(folder)):
            recap._store_days('test-ouid', '2026-12', {'2026-12-02': summary}, 'head', checked_at=checked)
            self.assertNotIn('period', self.report())
        with (patch.object(store, 'recap_month', return_value='2026-12'),
              patch.object(store._CACHE, 'get_json', return_value=[{'season': '2026-12', 'matches': 50}])):
            self.assertEqual(store.reports('test-ouid'), [])

    def test_publication_rejects_a_period_that_does_not_match_the_collection_date(self):
        checked = datetime.fromisoformat('2026-12-29T12:00:00+09:00')
        report = {'season': '2026-12', 'checked': checked.isoformat(), 'finished': False, 'current': True,
                  'matches': 1, 'period': recent_period(checked)}
        payload = {'ouid': 'test-ouid', 'active': '2026-12', 'reports': [report]}
        with (patch.object(store, 'recap_month', return_value='2026-12'),
              patch.object(store.time, 'time', return_value=checked.timestamp()),
              patch.object(store._CACHE, 'run_script', return_value=1) as write):
            store.publish(payload)
            write.reset_mock()
            with self.assertRaises(ValueError):
                store.publish({**payload, 'reports': [{**report, 'period': {**report['period'], 'start': '2026-11-29'}}]})
            write.assert_not_called()

    def test_stale_empty_monthly_result_does_not_end_a_recent_days_request(self):
        state = {'ouid': 'test-ouid', 'nickname': '테스트', 'month': '2026-12', 'created': 100}
        with (patch.object(store, 'recap_month', return_value='2026-12'),
              patch.object(store.time, 'time', return_value=101),
              patch.object(store._CACHE, 'get_json', side_effect=[state, None]),
              patch.object(store._CACHE, 'get_many_json', return_value={store._report_key('test-ouid'): []})):
            self.assertEqual(store.report_job('job')['status'], 'collecting')
