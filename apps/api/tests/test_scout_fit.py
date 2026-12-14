import unittest
from unittest.mock import patch

from app.services import scout_coach, scout_fit


def card(player, name, positions, colors, ovr=130):
    return [877_000_000 + player, name, 'UC', 28, {}, {position: ovr for position in positions},
            {'8': '10000000'}, colors, [], 123]


class ScoutFitTest(unittest.TestCase):
    def setUp(self):
        self.teams = [{'id': 1, 'name': '아르헨티나'}, {'id': 2, 'name': '브라질'}, {'id': 3, 'name': '레알 마드리드'}]
        self.rows = [card(1, '카카', ['CAM'], [2, 3]), card(2, '연계 후보', ['CAM'], [2]),
                     card(3, '다른 포지션', ['CB'], [3]), card(4, '센터백 후보', ['CB'], [2, 3]),
                     card(5, '다른 센터백', ['CB'], [2, 3]), card(6, '공격수 후보', ['ST'], [2, 3])]
        self.rows.extend(card(i, f'아르헨티나 {pos} {i}', [pos], [1], 160)
                         for i, pos in enumerate(('CB', 'CB', 'ST', 'CAM'), 7))
        self.attributes = dict.fromkeys(scout_fit._FIT_STATS['CAM'], 135)
        self.anchor = {'name': '카카', 'season_code': 'UC', 'positions': {'CAM': 139},
                       'attributes': self.attributes, 'gold_traits': []}

    def test_card_preference_and_team_followup(self):
        with (patch.object(scout_fit, 'affiliation_colors', return_value=self.teams),
              patch.object(scout_fit, 'lineup_catalog', return_value=({}, self.rows)),
              patch.object(scout_fit, 'single_card_ref', return_value=(877_000_001, 8)),
              patch.object(scout_fit, 'card_ability', return_value=self.anchor),
              patch.object(scout_fit, 'published_attributes', return_value={877_000_002: self.attributes})):
            first = scout_coach.answer(None, None, '나는 uc카카가 잘 맞았어')
            self.assertIn('연계 후보', first['answer'])
            self.assertNotIn('다른 포지션', first['answer'])
            second = scout_coach.answer(None, None, '그럼 팀 추천해줘', first['conversation'])
        self.assertIn('기준 카드 소속', second['answer'])
        self.assertIn('CB', second['answer'])
        self.assertIn('ST', second['answer'])

    def test_sold_team_is_excluded_even_when_its_cards_are_higher_rated(self):
        with (patch.object(scout_fit, 'affiliation_colors', return_value=self.teams),
              patch.object(scout_fit, 'lineup_catalog', return_value=({}, self.rows))):
            response = scout_coach.answer(None, None, '아르헨티나 쓰다가 다팔았어 나한테 안맞아서 센백좋고 공격진좋은곳어디있을가')
        self.assertIn('레알 마드리드', response['answer'])
        self.assertIn('센터백 후보', response['answer'])
        self.assertNotIn('아르헨티나', response['answer'])

    def test_team_fit_uses_bounded_live_team_queries_during_market_refresh(self):
        self.rows = [row for row in self.rows if row[1] not in ('센터백 후보', '다른 센터백')]
        def page(color, grade, positions, trait):
            return {'cards': [{'sp_id': row[0], 'name': row[1], 'season_code': row[2], 'salary': row[3],
                               'positions': row[5], 'grade_prices': row[6]} for row in self.rows
                              if color in row[7] and set(positions).intersection(row[5])]}

        with (patch.object(scout_fit, 'affiliation_colors', return_value=self.teams),
              patch.object(scout_fit, 'lineup_catalog', return_value=None),
              patch.object(scout_fit, 'popular_team_colors', return_value=[1, 2, 3]),
              patch.object(scout_fit, 'attack_cards', side_effect=page) as lookup):
            response = scout_coach.answer(None, None, '아르헨티나 다 팔았어. 센터백과 공격진이 좋은 팀 추천해줘')
        self.assertIn('전체 시세 갱신 중', response['answer'])
        self.assertIn('레알 마드리드', response['answer'])
        self.assertIn('확인한 핵심 자리 3/4', response['answer'])
        self.assertEqual({call.args[0] for call in lookup.call_args_list}, {2, 3})
