from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import requests

from app.services import recap_tiers as tiers, season_recap as recap
from app.services.recap_period import recent_bounds
from test_season_recap import match


class RecapTierTest(unittest.TestCase):
    def setUp(self):
        self.checked = datetime.fromisoformat('2026-12-29T09:00:00+00:00')
        self.names = {800: '슈퍼챔피언스', 900: '챔피언스', 1000: '슈퍼 챌린지', 1100: '챌린저1'}
        self.at = '2026-12-23T15:32:12+00:00'

    def timeline(self, games, peaks, *, last=None):
        return tiers.tier_timeline(games, last or (games[-1][0] if games else None), peaks,
                                   recent_bounds(self.checked), self.checked, self.names)

    def test_promotion_after_the_last_match_is_added_at_its_confirmed_time(self):
        best, points = self.timeline([[self.at, 1100]], [{'division': 1000, 'at': self.at}])
        self.assertEqual(best, 1000)
        self.assertEqual([point['name'] for point in points], ['챌린저1', '슈퍼 챌린지'])
        self.assertEqual(points[-1]['source'], 'achievement')
        self.assertEqual(points[0]['at'], points[1]['at'])

    def test_outside_period_future_and_unknown_achievements_do_not_change_the_recap(self):
        invalid = [{'division': 800, 'at': stamp} for stamp in (
            '2026-11-29T14:59:59+00:00', '2026-12-30T00:00:00+00:00', '2026-12-29T10:00:00+00:00', 'invalid')]
        invalid.append({'division': 9999, 'at': self.at})
        best, points = self.timeline([[self.at, 1100]], invalid)
        self.assertEqual(best, 1100)
        self.assertEqual(len(points), 1)
        first_day = '2026-11-29T15:00:00+00:00'
        self.assertEqual(self.timeline([], [{'division': 1000, 'at': first_day}])[0], 1000)

    def test_a_peak_is_not_reported_as_the_current_tier_after_a_later_match(self):
        best, points = self.timeline([['2026-12-24T01:00:00+00:00', 1100]], [{'division': 1000, 'at': self.at}])
        self.assertEqual(best, 1000)
        self.assertEqual(points[-1]['name'], '챌린저1')
        best, points = self.timeline([[self.at, 900]], [{'division': 1000, 'at': self.at}])
        self.assertEqual(best, 900)
        self.assertEqual(len(points), 1)

    def test_peak_cache_survives_process_clients_and_preserves_six_hour_refresh(self):
        client = Mock()
        client._get.return_value = [{'matchType': 52, 'division': 800, 'achievementDate': self.at},
                                    {'matchType': 50, 'division': 1100, 'achievementDate': self.at}]
        with (TemporaryDirectory() as folder, patch.object(recap, '_root', return_value=Path(folder)),
              patch.object(tiers, 'datetime', wraps=datetime) as clock):
            clock.now.return_value = self.checked
            saved = tiers.peak_history('test-ouid', client, recap._db)
            self.assertEqual(saved, [{'division': 1100, 'at': self.at}])
            other_client = Mock()
            clock.now.return_value += timedelta(hours=6, seconds=-1)
            self.assertEqual(tiers.peak_history('test-ouid', other_client, recap._db), saved)
            other_client._get.assert_not_called()
            other_client._get.return_value = [{'matchType': 50, 'division': 1000, 'achievementDate': self.at}]
            clock.now.return_value += timedelta(seconds=2)
            updated = tiers.peak_history('test-ouid', other_client, recap._db)
            self.assertEqual([event['division'] for event in updated], [1100, 1000])
            other_client._get.assert_called_once()

    def test_failed_or_invalid_peak_lookup_keeps_verified_history_and_short_retry(self):
        client = Mock()
        with (TemporaryDirectory() as folder, patch.object(recap, '_root', return_value=Path(folder)),
              patch.object(tiers, 'datetime', wraps=datetime) as clock):
            clock.now.return_value = self.checked
            client._get.return_value = [{'matchType': 50, 'division': 1000, 'achievementDate': self.at}]
            saved = tiers.peak_history('test-ouid', client, recap._db)
            clock.now.return_value += timedelta(hours=6, seconds=1)
            client._get.side_effect = requests.Timeout
            self.assertEqual(tiers.peak_history('test-ouid', client, recap._db), saved)
            self.assertEqual(tiers.peak_history('test-ouid', client, recap._db), saved)
            self.assertEqual(client._get.call_count, 2)
            clock.now.return_value += timedelta(seconds=31)
            client._get.side_effect = None
            client._get.return_value = [{'matchType': 50, 'division': 800, 'achievementDate': '2027-01-01T00:00:00'}]
            self.assertEqual(tiers.peak_history('test-ouid', client, recap._db), saved)

    def test_report_adds_the_verified_peak_without_rewriting_match_records(self):
        game = match('promotion', '2026-12-23T15:32:12', '202606', '승')
        game['matchInfo'][0]['division'] = 1100
        client = Mock()
        client.fetch_match_id_page.return_value = ['promotion']
        client.fetch_match_details.return_value = [game]
        client._get.return_value = [{'matchType': 50, 'division': 1000, 'achievementDate': '2026-12-23T15:32:12'}]
        with (TemporaryDirectory() as folder, patch.object(recap, '_root', return_value=Path(folder)),
              patch.object(recap, 'datetime', wraps=datetime) as clock,
              patch.object(tiers, 'datetime', wraps=datetime) as peak_clock,
              patch.object(recap, '_roles_by_position', return_value={25: 'ATT', 14: 'MID'}),
              patch('app.services.player_names.player_name_catalog.get', return_value={300001001: '공격수', 300001002: '미드필더'}),
              patch('app.services.metadata_catalog.season_meta_map', return_value={}),
              patch('app.services.user_divisions._names', return_value=self.names),
              patch.object(recap, 'NexonOpenApiClient', return_value=client)):
            clock.now.return_value = peak_clock.now.return_value = self.checked
            recap.collect_recent('test-ouid', '2026-12', client)
            report = recap.reports_for('test-ouid', '2026-12')[0]
            stored = recap._days('test-ouid', '2026-12')
        self.assertEqual(report['best_tier'], '슈퍼 챌린지')
        self.assertEqual(report['last_tier'], '챌린저1')
        self.assertEqual(report['tier_timeline'][-1]['name'], '슈퍼 챌린지')
        self.assertEqual(stored[0][1]['tier_events'][0][1], 1100)
