from collections import OrderedDict
from contextlib import ExitStack
from copy import deepcopy
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.models import ScoutSquadEditRequest
from app.squad_models import ScoutSquadRestoreRequest
from app.services import scout_coach, scout_squad, scout_squad_chat, scout_squad_saved


class SavedSquadTest(unittest.TestCase):
    def setUp(self):
        roles = ('ST', 'ST', 'LM', 'RM', 'CDM', 'CDM', 'LB', 'CB', 'CB', 'RB', 'GK')
        self.rows = [[870_000_000 + index, f'선수 {index}', 'TEST', 27,
                      {'left_foot': 5, 'right_foot': 4}, {role: 125},
                      {'8': '100000000', '10': '150000000'}, [1018], [63], 1798752032]
                     for index, role in enumerate(roles, 1)]
        stack = self.enterContext(ExitStack())
        for module in (scout_squad, scout_squad_chat, scout_squad_saved):
            stack.enter_context(patch.object(module, 'lineup_catalog', return_value=({'generation': 1798752032}, self.rows)))
        for module in (scout_squad, scout_squad_chat, scout_squad_saved):
            if hasattr(module, 'affiliation_colors'):
                stack.enter_context(patch.object(module, 'affiliation_colors', return_value=[{'id': 1018, 'name': '레알 마드리드'}]))
        for module in (scout_squad, scout_squad_saved):
            stack.enter_context(patch.object(module, 'lineup_evidence', return_value={}))
        stack.enter_context(patch.object(scout_squad, 'published_attributes', return_value={}))
        stack.enter_context(patch.object(scout_coach, '_contexts', OrderedDict()))
        self.reply = scout_coach.answer(None, None, '20억 레알 4222 전원 8강 두심스스')

    def restore(self, draft=None):
        return scout_coach.restore_lineup(ScoutSquadRestoreRequest.model_validate(draft or self.reply['squad_draft']))

    def test_chooses_same_cards_after_original_conversation_expires(self):
        scout_coach._contexts.clear()
        restored = self.restore()
        selected = lambda reply: [(card.get('sp_id'), card.get('grade'), card['position']) for row in reply['squad']['rows'] for card in row]
        self.assertEqual(selected(restored), selected(self.reply))
        self.assertNotEqual(restored['conversation'], self.reply['conversation'])
        self.assertEqual(restored['squad_draft']['settings']['trait_codes'], [55, 63])

    def test_reopened_squad_still_supports_remove_and_replace(self):
        restored = self.restore()
        card = restored['squad']['rows'][-1][0]
        removed = scout_coach.edit_lineup(ScoutSquadEditRequest(conversation=restored['conversation'], action='remove', slot='GK'))
        reopened = self.restore(removed['squad_draft'])
        self.assertEqual(reopened['squad']['rows'][-1], [{'position': 'GK'}])
        replaced = scout_coach.edit_lineup(ScoutSquadEditRequest(conversation=reopened['conversation'], action='replace', slot='GK', sp_id=card['sp_id'], grade=8))
        self.assertEqual(replaced['squad']['rows'][-1][0]['sp_id'], card['sp_id'])

    def test_current_prices_recalculated_without_changing_card_choices(self):
        for row in self.rows:
            row[6]['8'] = '200000000'
        restored = self.restore()
        self.assertEqual(restored['squad']['total_bp'], '2200000000')
        self.assertEqual(restored['squad']['remaining_bp'], '-200000000')
        self.assertEqual(restored['squad']['budget'], '2000000000')

    def test_budget_and_trait_conditions_remain_for_followup(self):
        restored = self.restore()
        reply = scout_coach.answer(None, None, '30억 이하로 다시, 크로스 위주', restored['conversation'])
        self.assertEqual(reply['squad']['budget'], '3000000000')
        self.assertEqual(reply['squad']['style_key'], 'cross')
        self.assertEqual(reply['squad_draft']['settings']['trait_codes'], [55, 63])

    def test_pinned_and_excluded_players_are_kept(self):
        draft = deepcopy(self.reply['squad_draft'])
        card = self.reply['squad']['rows'][0][0]
        draft['settings']['pins'] = [{'player': card['sp_id'] % 1_000_000, 'name': card['name'], 'sp_id': card['sp_id'], 'grade': 8, 'slot': card['position']}]
        draft['settings']['excluded_players'] = [{'player': 20801, 'name': '크리스티아누 호날두'}]
        draft['slots'][0]['locked'] = True
        reply = self.restore(draft)
        self.assertTrue(reply['squad']['rows'][0][0]['locked'])
        self.assertEqual(reply['squad_draft']['settings']['excluded_players'], draft['settings']['excluded_players'])

    def test_client_price_or_attributes_cannot_be_submitted(self):
        draft = deepcopy(self.reply['squad_draft'])
        draft['slots'][0]['bp'] = '1'
        with self.assertRaises(ValidationError):
            self.restore(draft)

    def test_duplicate_player_or_formation_slots_are_rejected(self):
        for field in ('position', 'sp_id'):
            draft = deepcopy(self.reply['squad_draft'])
            draft['slots'][1][field] = draft['slots'][0][field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.restore(draft)

    def test_missing_current_price_does_not_silently_replace_a_saved_card(self):
        for row in self.rows:
            row[6].pop('8')
        with self.assertRaisesRegex(ValueError, '저장된 구성은 유지'):
            self.restore()

    def test_invalid_trait_and_out_of_range_grade_fail_cleanly(self):
        draft = deepcopy(self.reply['squad_draft'])
        draft['settings']['trait_codes'] = [998]
        with self.assertRaisesRegex(ValueError, '저장된 특성'):
            self.restore(draft)
        draft = deepcopy(self.reply['squad_draft'])
        draft['slots'][0]['grade'] = 10
        with self.assertRaisesRegex(ValueError, '강화가 설정 범위'):
            self.restore(draft)

    def test_all_empty_slots_can_be_reopened_and_filled(self):
        draft = deepcopy(self.reply['squad_draft'])
        draft['slots'] = [{'position': slot['position']} for slot in draft['slots']]
        restored = self.restore(draft)
        self.assertEqual(restored['squad']['total_bp'], '0')
        self.assertIsInstance(restored['squad']['checked_at'], str)
        self.assertEqual(len(restored['squad']['rows']), 5)
