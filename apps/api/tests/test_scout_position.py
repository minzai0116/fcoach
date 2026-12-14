import unittest
from unittest.mock import patch

from app.services import scout_coach, scout_position


def card(sp_id, name, color, salary, position='CB'):
    return [sp_id, name, 'DCB', salary, {}, {position: 131}, {'10': '100000000'}, [color], [53], 1797049460]


class ScoutPositionTest(unittest.TestCase):
    def test_salary_speed_request_filters_team_and_recovers_uncached_stats(self):
        cards = [
            card(870_000_001, '빠른 선수', 1018, 28),
            card(870_000_002, '느린 선수', 1018, 30),
            card(870_000_003, '급여 초과', 1018, 31),
            card(870_000_004, '다른 팀', 1016, 29),
            card(870_000_005, '다른 자리', 1018, 29, 'ST'),
        ]
        fast = {'속력': 125, '가속력': 123, '가로채기': 116}
        slow = {'속력': 118, '가속력': 118, '가로채기': 133}
        with (patch.object(scout_position, 'affiliation_colors', return_value=[{'id': 1018, 'name': '레알 마드리드'}]),
              patch.object(scout_position, 'lineup_catalog', return_value=({}, cards)),
              patch.object(scout_position, 'published_attributes', return_value={870_000_002: slow}),
              patch.object(scout_position, 'card_ability', return_value={'attributes': fast}) as fetch):
            reply = scout_coach.answer(None, None, '레알 급여 28-30 사이에서 속도감 빠른 센백 추천해줘')
        result = reply['attacker_recommendation']
        self.assertEqual(result['salary_range'], [28, 30])
        self.assertEqual(result['focus'], '스피드')
        self.assertEqual([c['sp_id'] for c in result['cards']], [870_000_001, 870_000_002])
        self.assertEqual(result['cards'][0]['metrics'][0], {'label': '속력', 'value': 144})
        fetch.assert_called_once_with(870_000_001, 1)
