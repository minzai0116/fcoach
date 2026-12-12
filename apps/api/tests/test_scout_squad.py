import unittest
from unittest.mock import patch

from app.services import scout_coach, scout_squad, scout_squad_chat


def market_card(player, name, position, *, season=870, color=1018, pay=28, price=100_000_000, ovr=125, traits=()):
    return [season * 1_000_000 + player, name, 'TEST', pay, [5, 4], {position: ovr},
            {'8': str(price), '10': str(price * 2)}, [color], list(traits), 1797049460]


class ScoutSquadTest(unittest.TestCase):
    def setUp(self):
        roles = ('ST', 'ST', 'LM', 'RM', 'CDM', 'CDM', 'LB', 'CB', 'CB', 'RB', 'GK')
        self.cards = [market_card(i, '크리스티아누 호날두' if i == 1 else f'선수 {i}', role)
                      for i, role in enumerate(roles, 1)]
        self.cards.extend((market_card(2, '선수 2', 'ST', season=880, ovr=158),
                           market_card(99, '다른 팀 선수', 'GK', color=999, ovr=160)))

    def _mock_market(self):
        return patch.object(scout_squad, 'lineup_catalog', return_value=({'cards': len(self.cards)}, self.cards))

    def test_all_eleven_obey_team_budget_salary_uniqueness_and_exact_lock(self):
        settings = {'team': '레알 마드리드', 'color_id': 1018, 'formation': '4-2-2-2', 'budget': 2_000_000_000,
                    'salary': 308, 'style': 'runs', 'min_grade': 8, 'max_grade': 11,
                    'pins': [{'player': 1, 'name': '크리스티아누 호날두', 'sp_id': self.cards[0][0], 'grade': 10, 'slot': 'RS'}]}
        with self._mock_market():
            board, error = scout_squad.build_squad(settings)
        self.assertEqual(error, '')
        self.assertEqual([len(row) for row in board['rows']], [2, 2, 2, 4, 1])
        players = [player for row in board['rows'] for player in row]
        self.assertEqual({player['sp_id'] % 1_000_000 for player in players}, set(range(1, 12)))
        self.assertLessEqual(int(board['total_bp']), settings['budget'])
        self.assertEqual(sum(int(player['bp']) for player in players), int(board['total_bp']))
        self.assertEqual(board['total_salary'], settings['salary'])
        locked = [player for player in players if player['locked']]
        self.assertEqual([(card['position'], card['grade'], card['sp_id']) for card in locked], [('RS', 10, self.cards[0][0])])

    def test_in_place_pin_stays_exact_when_budget_and_style_change(self):
        with (self._mock_market(),
              patch.object(scout_squad_chat, 'affiliation_colors', return_value=[{'id': 1018, 'name': '레알 마드리드'}]),
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer(None, None, '550억 레알 4222')
            picked = first['squad']['rows'][0][0]
            pinned = scout_coach.answer(None, None, 'LS 고정', first['conversation'])
            self.assertEqual(pinned['squad']['rows'][0][0], {**picked, 'locked': True})
            again = scout_coach.answer(None, None, '15억 이하로 다시, 크로스 위주', pinned['conversation'])
            self.assertEqual(again['squad']['style'], '크로스')
            self.assertEqual(again['squad']['team'], first['squad']['team'])
            self.assertEqual(again['squad']['budget'], '1500000000')
            self.assertEqual([(card['sp_id'], card['grade'], card['position']) for row in again['squad']['rows']
                              for card in row if card['locked']], [(picked['sp_id'], picked['grade'], 'LS')])
            released = scout_coach.answer(None, None, 'LS 고정 해제', again['conversation'])
            self.assertFalse(released['squad']['rows'][0][0]['locked'])
        model.assert_not_called()

    def test_does_not_relax_salary_when_a_complete_eleven_is_impossible(self):
        with (self._mock_market(),
              patch.object(scout_squad_chat, 'affiliation_colors', return_value=[{'id': 1018, 'name': '레알 마드리드'}])):
            result = scout_coach.answer(None, None, '550억 레알 4222, 총급여 300 이하')
        self.assertNotIn('squad', result)
        self.assertIn('충족', result['answer'])
