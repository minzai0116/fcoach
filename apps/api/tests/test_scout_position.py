import unittest
from unittest.mock import patch

from app.services import scout_coach, scout_position


def card(sp_id, name, color, salary, position='CB'):
    return [sp_id, name, 'DCB', salary, {}, {position: 131}, {'10': '100000000'}, [color], [53], 1797049460]


class ScoutPositionTest(unittest.TestCase):
    def test_forum_center_back_pair_uses_distinct_players_within_combined_limits(self):
        records = [card(870_000_001, '브라질 A', 2003, 30),
                   card(871_000_001, '브라질 A', 2003, 28),
                   card(870_000_002, '브라질 B', 2003, 29),
                   card(870_000_003, '브라질 C', 2003, 27)]
        for row in records[:3]:
            row[6] = {'8': '40000000', '10': '100000000'}
        attrs = dict.fromkeys(('민첩성', '가로채기', '가속력'), 127)
        with (patch.object(scout_position, 'affiliation_colors', return_value=[{'id': 2003, 'name': '브라질'}]),
              patch.object(scout_position, 'lineup_catalog', return_value=({}, records)),
              patch.object(scout_position, 'published_attributes', return_value={row[0]: attrs for row in records}),
              patch.object(scout_position, '_base_attributes', side_effect=lambda sp_id: (sp_id, attrs))):
            reply = scout_coach.answer(None, None, '브라질 센백 조합 추천 좀 둔하지 않은 카드로, 1억 합산 급여 58 이하')
        result = reply['attacker_recommendation']
        self.assertTrue(result['pair'])
        self.assertEqual(len({card['sp_id'] % 1_000_000 for card in result['cards']}), 2)
        self.assertLessEqual(sum(int(card['bp']) for card in result['cards']), 100_000_000)
        self.assertLessEqual(sum(card['salary'] for card in result['cards']), 58)
        self.assertEqual(result['focus'], '방향 전환과 기동력')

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
