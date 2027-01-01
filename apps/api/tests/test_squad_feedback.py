from collections import OrderedDict
from contextlib import ExitStack
from dataclasses import replace
import unittest
from unittest.mock import patch

from app.models import ScoutSquadEditRequest
from app.services import scout_coach, scout_squad, scout_squad_chat
from app.services.card_catalog import GRADE_OVR
from app.services.ranker_squad_profiles import POSITION_GROUP, summarize_lineups
from test_scout_squad import market_card


class SquadFeedbackTest(unittest.TestCase):
    def setUp(self):
        roles = ('ST', 'ST', 'LM', 'RM', 'CDM', 'CDM', 'LB', 'CB', 'CB', 'RB', 'GK')
        self.cards = [market_card(index, f'선수 {index}', role) for index, role in enumerate(roles, 1)]
        self.active = {'generation': 1798752032, 'feature_memberships': True}
        self.colors = [{'id': 1018, 'name': '레알 마드리드'}, {'id': 7777, 'name': '새로운 팀'}]
        stack = self.enterContext(ExitStack())
        for module in (scout_squad, scout_squad_chat):
            stack.enter_context(patch.object(module, 'lineup_catalog', return_value=(self.active, self.cards)))
            stack.enter_context(patch.object(module, 'lineup_evidence', return_value={}))
        stack.enter_context(patch.object(scout_squad_chat, 'affiliation_colors', return_value=self.colors))
        stack.enter_context(patch.object(scout_squad_chat, 'feature_colors', return_value=[{'id': 40785, 'name': '26-27 레알 마드리드'}]))
        stack.enter_context(patch.object(scout_squad, 'published_attributes', return_value={}))
        stack.enter_context(patch.object(scout_coach, '_contexts', OrderedDict()))

    def first(self):
        return scout_coach.answer(None, None, '20억 레알 4222 스쿼드 짜줘')

    def test_new_absolute_squad_clears_pins_exclusions_traits_and_old_style(self):
        first = self.first()
        state = scout_coach._load(first['conversation'])['squad_builder']
        card = state['board']['rows'][0][0]
        state['settings'].update(pins=[{'name': card['name'], 'player': card['sp_id'] % 1_000_000}],
                                 excluded_players=[{'name': '제외 선수', 'player': 999}], trait_codes=[55, 63], style='cross')
        fresh = scout_coach.answer(None, None, '550억 레알 짜줘', first['conversation'])
        settings = scout_coach._load(fresh['conversation'])['squad_builder']['settings']
        self.assertEqual((settings['pins'], settings.get('excluded_players', []), settings.get('trait_codes', [])), ([], [], []))
        self.assertEqual(settings['style'], 'balanced')
        self.assertFalse(any(card['locked'] for row in fresh['squad']['rows'] for card in row))

    def test_followup_budget_preserves_exact_pin_and_explicit_keep_is_not_new(self):
        first = self.first()
        locked = scout_coach.answer(None, None, 'LS 고정', first['conversation'])
        reply = scout_coach.answer(None, None, '100억 이하로 다시', locked['conversation'])
        self.assertTrue(reply['squad']['rows'][0][0]['locked'])
        self.assertEqual(reply['squad']['budget'], '10000000000')
        self.assertFalse(scout_squad_chat.new_squad_request('550억 레알 기존 고정 유지해서 스쿼드 짜줘'))

    def test_new_request_recognizes_catalog_teams_beyond_common_aliases(self):
        self.assertTrue(scout_squad_chat.new_squad_request('550억 새로운 팀 스쿼드 짜줘'))
        self.assertFalse(scout_squad_chat.new_squad_request('100억 이하로 다시'))
        self.assertTrue(scout_squad_chat.new_squad_request('새 스쿼드 짜줘'))
        self.assertFalse(scout_squad_chat.new_squad_request('같은 조건으로 새 스쿼드 짜줘'))

    def test_cam_is_an_option_in_4222_for_every_team_but_not_flat_442(self):
        for slot in ('LM', 'RM'):
            self.assertIn('CAM', scout_squad.registered_roles(slot, '4-2-2-2'))
            self.assertNotIn('CAM', scout_squad.registered_roles(slot, '4-4-2'))

    def test_attack_has_mobility_without_replacing_requested_trait(self):
        intrinsic, added, matched = scout_squad._trait_setup({55}, 'LM', 'balanced', {'codes': [55, 63]})
        self.assertTrue(matched)
        self.assertEqual((intrinsic, added), ((55,), 63))
        intrinsic, added, _ = scout_squad._trait_setup({66}, 'RM', 'balanced', {})
        self.assertIn(added, {52, 63, 65})
        self.assertEqual(intrinsic, (66,))

    def test_high_budget_allocation_keeps_attack_and_cb_above_support_roles(self):
        for formation in ('4-2-2-2', '4-1-2-3'):
            actual = tuple(slot for row in (*scout_squad.FORMATIONS[formation], ('GK',)) for slot in row)
            profile = summarize_lineups({}, formation, actual, '어떤 팀', 55_000_000_000)
            guides = scout_squad._slot_price_guides(actual, profile)
            self.assertGreater(min(guides[slot] for slot in actual if slot in scout_squad._ATTACK_SLOTS),
                               max(guides[slot] for slot in actual if POSITION_GROUP[slot] >= 2))
            self.assertGreater(min(guides[slot] for slot in actual if POSITION_GROUP[slot] == 1),
                               max(guides[slot] for slot in actual if POSITION_GROUP[slot] >= 3))

    def test_selected_attributes_read_once_and_use_existing_grade_bonus(self):
        option = scout_squad.Option(870000001, '선수', 'TEST', 11, 30, 100, 140, 'LS', 140, (), 1, 0, False, None)
        cached = replace(option, sp_id=870000002, attributes=(('속력', 150),))
        with patch.object(scout_squad, 'published_attributes', return_value={option.sp_id: {'속력': 110, '태클': 100}}) as read:
            enriched = scout_squad.selected_attributes((option, cached))
        read.assert_called_once_with({option.sp_id})
        self.assertEqual(dict(enriched[0].attributes)['속력'], 110 + GRADE_OVR[11])
        self.assertEqual(enriched[1].attributes, cached.attributes)

    def test_keeper_is_not_sacrificed_below_affordable_basic_quality(self):
        settings = {'formation': '4-2-2-2', 'color_id': 1018, 'team': '레알 마드리드', 'budget': 55_000_000_000,
                    'salary': 315, 'style': 'balanced', 'pins': [], 'min_grade': 8, 'max_grade': 8}
        cards = [market_card(300, '적정 키퍼', 'GK', pay=22, price=200_000_000, ovr=140),
                 market_card(301, '너무 낮은 키퍼', 'GK', pay=18, price=10_000_000, ovr=120)]
        profile = summarize_lineups({}, '4-2-2-2', ('GK',), '레알 마드리드', settings['budget'])
        pool = scout_squad._option_pools(cards, ('GK',), settings, {}, profile, {'GK': 300_000_000})['GK']
        self.assertEqual([card.player for card in pool], [300])
        settings['pins'] = [{'player': 301, 'sp_id': cards[1][0], 'name': '너무 낮은 키퍼'}]
        pinned = scout_squad._option_pools(cards, ('GK',), settings, {}, profile, {'GK': 300_000_000})['GK']
        self.assertIn(301, [card.player for card in pinned])

    def test_feature_membership_intersects_team_position_and_grade_with_pagination(self):
        first = self.first()
        state = scout_coach._load(first['conversation'])['squad_builder']
        for index in range(100, 145):
            row = market_card(index, f'후보 {index}', 'LM')
            if index < 140:
                row[7].append(40785)
            self.cards.append(row)
        first_page, _ = scout_squad_chat.edit_squad(state, ScoutSquadEditRequest(
            action='search', conversation=first['conversation'], slot='LM', grade=8,
            feature_color_id=40785, include_filters=True))
        second_page, _ = scout_squad_chat.edit_squad(state, ScoutSquadEditRequest(
            action='search', conversation=first['conversation'], slot='LM', grade=8, feature_color_id=40785, offset=18))
        self.assertEqual(first_page['total'], 40)
        self.assertEqual(len(first_page['candidates']), 18)
        self.assertTrue(first_page['has_more'])
        self.assertTrue(first_page['filters']['feature_available'])
        self.assertFalse({card['sp_id'] for card in first_page['candidates']} & {card['sp_id'] for card in second_page['candidates']})

    def test_missing_feature_index_reports_unavailable_instead_of_false_zero(self):
        first = self.first()
        self.active.pop('feature_memberships')
        state = scout_coach._load(first['conversation'])['squad_builder']
        with self.assertRaisesRegex(ValueError, '자격 자료'):
            scout_squad_chat.edit_squad(state, ScoutSquadEditRequest(
                action='search', conversation=first['conversation'], slot='LM', grade=8, feature_color_id=40785))
