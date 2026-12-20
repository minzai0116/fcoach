import unittest
from unittest.mock import patch

from app.services import scout_coach, scout_position


def card(sp_id, name, color, salary, position='CB'):
    return [sp_id, name, 'DCB', salary, {}, {position: 131}, {'10': '100000000'}, [color], [53], 1797049460]


class ScoutPositionTest(unittest.TestCase):
    def test_requested_ranker_use_prioritizes_center_back_pick_rate(self):
        records = [card(870_000_001, 'A', 1016, 30), card(870_000_002, 'B', 1016, 30), card(870_000_003, 'C', 1016, 30)]
        attrs = dict.fromkeys(('속력', '태클', '가로채기'), 115)
        evidence = {'ranker': {'positions': {'CB': {'870000002:10': 0.09, '870000003:10': 0.12}}}}
        with (patch.object(scout_position, 'affiliation_colors', return_value=[{'id': 1016, 'name': 'FC 바르셀로나'}]),
              patch.object(scout_position, 'lineup_catalog', return_value=({}, records)),
              patch.object(scout_position, 'lineup_evidence', return_value=evidence),
              patch.object(scout_position, 'published_attributes', return_value={row[0]: attrs for row in records}),
              patch.object(scout_position, '_base_attributes', side_effect=lambda card_id: (card_id, attrs))):
            reply = scout_coach.answer(None, None, '바르셀로나 수비수조합 추천해줘. 랭커들 픽률 기준으로')
            followup = scout_coach.answer(None, None, '바르셀로나 수비조합', reply['conversation'])
        result = reply['attacker_recommendation']
        self.assertEqual(result['focus'], '랭커 포지션별 사용률')
        self.assertEqual([item['name'] for item in result['cards']], ['C', 'B'])
        self.assertEqual(followup['attacker_recommendation']['focus'], result['focus'])
        self.assertEqual([c['ranker_usage']['percent'] for c in result['cards']], [.12, .09])

    def test_short_budget_and_style_followups_keep_the_position_team_and_salary(self):
        previous = {'position': 'CB', 'colors': ['레알 마드리드'], 'budget_bp': '4000000000',
                    'salary_range': [28, 30], 'grade': 8, 'max_grade': 11, 'focus': '랭커 포지션별 사용률'}
        with patch.object(scout_position, 'affiliation_colors', return_value=[{'id': 1018, 'name': '레알 마드리드'}]):
            message = scout_position.position_followup('그럼 30억 이하로 빠른 선수로 다시', previous)
        self.assertIn('CB 추천', message)
        self.assertIn('레알 마드리드', message)
        self.assertIn('급여 28~30', message)
        self.assertNotIn('랭커 픽률', message)
        self.assertNotIn('40억', message)

    def test_defensive_midfield_defaults_to_balanced_evidence_not_passing_only(self):
        records = [card(870_000_001, '수미', 2007, 28, 'CDM')]
        attrs = dict.fromkeys(('가로채기', '태클', '짧은 패스', '몸싸움', '스태미너'), 125)
        with (patch.object(scout_position, 'affiliation_colors', return_value=[{'id': 2007, 'name': '프랑스'}]),
              patch.object(scout_position, 'lineup_catalog', return_value=({}, records)),
              patch.object(scout_position, 'lineup_evidence', return_value={}),
              patch.object(scout_position, 'published_attributes', return_value={records[0][0]: attrs}),
              patch.object(scout_position, '_base_attributes', return_value=(records[0][0], attrs))):
            result = scout_coach.answer(None, None, '프랑스 급여 28 수미 추천')['attacker_recommendation']
        self.assertEqual(result['focus'], '수미 종합')
        self.assertEqual({m['label'] for m in result['cards'][0]['metrics']}, set(attrs))

    def test_juventus_duo_applies_the_individual_salary_limit(self):
        records = [card(870_000_001, '유벤 A', 141, 34, 'ST'), card(870_000_002, '유벤 B', 141, 33, 'CF'),
                   card(870_000_003, '유벤 C', 141, 35, 'ST'), card(870_000_004, '다른 팀', 142, 32, 'ST')]
        attrs = dict.fromkeys(('골 결정력', '위치 선정', '가속력'), 122)
        with (patch.object(scout_position, 'affiliation_colors', return_value=[{'id': 141, 'name': '유벤투스'}]),
              patch.object(scout_position, 'lineup_catalog', return_value=({}, records)),
              patch.object(scout_position, 'published_attributes', return_value={row[0]: attrs for row in records}),
              patch.object(scout_position, '_base_attributes', side_effect=lambda card_id: (card_id, attrs))):
            reply = scout_coach.answer(None, None, '유벤투스에서 급여34이하로 투톱 조합 추천해줘')
        info = reply['attacker_recommendation']
        self.assertTrue(info['pair'])
        self.assertCountEqual([row['salary'] for row in info['cards']], [34, 33])
        self.assertIn('가격대별 대안', reply['answer'])
        self.assertIn('합산 예산', reply['answer'])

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
