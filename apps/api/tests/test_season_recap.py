from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from starlette.requests import Request

from app.services import season_recap, season_recap_store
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
    def test_season_boundary_uses_match_season_and_replays_latest_day_without_duplicates(self):
        same_day = '2026-12-24'
        newer = match('newer', same_day + 'T16:00:00', '202701', '승')
        first = match('first', same_day + 'T05:00:00', '202701', '승')
        friendly = match('friendly', same_day + 'T04:00:00', '202701', '승', mode=60)
        previous = match('prev', same_day + 'T01:00:00', '202606', '승')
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
                season_recap.collect_season('test-ouid', '202701', client)
            days = season_recap._days('test-ouid', '202701')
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
            season_recap.collect_season('test-ouid', '202606', client)
            [(day, stats)] = season_recap._days('test-ouid', '202606')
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

    def test_recap_entry_is_available_only_after_a_nonempty_season_is_finalized(self):
        with TemporaryDirectory() as temp, patch.object(season_recap, '_root', return_value=Path(temp)):
            recap = blank_summary()
            recap['matches'] = 1
            season_recap._store_days('test-ouid', '202606', {'2026-12-13': recap}, False, 'head')
            self.assertFalse(season_recap.recap_available('test-ouid'))
            season_recap._store_days('test-ouid', '202606', {}, True, 'head')
            self.assertTrue(season_recap.recap_available('test-ouid'))
            self.assertFalse(season_recap.recap_available('another-ouid'))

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

    def test_each_observed_rollover_finalizes_only_previous_seasons(self):
        with TemporaryDirectory() as temp, patch.object(season_recap, '_root', return_value=Path(temp)):
            def collect(ouid, season, client, *, finished=False, progress=None):
                recap = blank_summary()
                recap['matches'] = 1
                season_recap._store_days(ouid, season, {season: recap}, finished, 'head')

            with (patch.object(season_recap, 'collect_season', side_effect=collect),
                  patch.object(season_recap, 'NexonOpenApiClient')):
                ids = ('202606', '202701', '202702')
                for season in ids:
                    season_recap.sync_account('test-ouid', season)
                    with season_recap._db() as db:
                        finished = [row[0] for row in db.execute('SELECT season FROM sync WHERE finished=1 ORDER BY season')]
                    self.assertEqual(finished, [older for older in ids if older < season])

    def test_publication_rejects_current_and_accepts_finished_seasons(self):
        finished = {'season': '202606', 'finished': True, 'current': False, 'matches': 3,
                    'checked': datetime.now(timezone.utc).isoformat()}
        payload = {'ouid': 'test-ouid', 'active': '202701', 'reports': [finished]}
        with patch.object(season_recap_store._CACHE, 'run_script', return_value=1) as redis:
            for invalid in ({'season': '202701'}, {'finished': False}, {'current': True}, {'matches': 0}):
                with self.assertRaises(ValueError):
                    season_recap_store.publish({**payload, 'reports': [{**finished, **invalid}]})
            redis.assert_not_called()
            season_recap_store.publish(payload)
            redis.assert_called_once()

    def test_first_collection_after_rollover_also_checks_the_previous_season(self):
        with (TemporaryDirectory() as temp, patch.object(season_recap, '_root', return_value=Path(temp)),
              patch.object(season_recap, 'collect_season') as collect, patch.object(season_recap, 'NexonOpenApiClient')):
            season_recap.sync_account('test-ouid', '202701', previous='202606')
        self.assertEqual([(call.args[1], call.kwargs.get('finished', False)) for call in collect.call_args_list],
                         [('202606', True), ('202701', False)])
