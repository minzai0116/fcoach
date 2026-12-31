import unittest
from unittest.mock import patch

from app.services import scout_coach, scout_squad, scout_squad_chat
from app.services.ranker_squad_profiles import summarize_lineups
from app.services.scout_squad_selections import player_selections
from test_scout_squad import market_card


RONALDO, KAKA, BELLINGHAM = 20801, 138449, 252371
CATALOG = {870_000_000 + RONALDO: '크리스티아누 호날두', 880_000_000 + RONALDO: '크리스티아누 호날두',
           870_000_000 + KAKA: '카카', 880_000_000 + KAKA: '카카', 870_000_000 + BELLINGHAM: '주드 벨링엄'}
SEASONS = {'UC': (870,), 'WS': (880,)}


class SquadPlayerSelectionTest(unittest.TestCase):
    def parse(self, text, pins=(), excluded=(), board=None):
        return player_selections(text, list(pins), list(excluded), board, CATALOG, SEASONS)

    def test_natural_request_includes_two_named_players_and_excludes_all_ronaldo_seasons(self):
        for text in ('호날두안쓰고 카카랑 벨링엄 쓰는 레알마드리드 40억 밑으로 짜줘',
                     '호날두안쓰고카카랑벨링엄쓰는레알40억짜줘',
                     '호날두 빼고 카카와 벨링엄 포함해서 짜줘',
                     '카카랑 벨링엄 쓰고 호날두는 넣지 말고 짜줘',
                     '호날두 빼고 카카랑 벨링엄 써줘',
                     '호날두 안써. 카카랑 벨링엄 넣어',
                     '호날두 없이 카카랑 벨링엄으로 짜줘'):
            with self.subTest(text=text):
                pins, excluded, error = self.parse(text)
                self.assertIsNone(error)
                self.assertEqual({p['player'] for p in pins}, {KAKA, BELLINGHAM})
                self.assertEqual({p['player'] for p in excluded}, {RONALDO})
                self.assertTrue(all(p.get('flexible_card') and p['sp_id'] is None and p['grade'] is None for p in pins))

    def test_replacement_and_reinclusion_apply_in_message_order(self):
        first, omitted, _ = self.parse('카카 말고 벨링엄 넣어줘')
        self.assertEqual(([p['player'] for p in first], [p['player'] for p in omitted]), ([BELLINGHAM], [KAKA]))
        second, omitted, _ = self.parse('카카도 넣어줘', first, omitted)
        self.assertEqual({p['player'] for p in second}, {KAKA, BELLINGHAM})
        self.assertEqual(omitted, [])

    def test_joining_particles_do_not_break_letters_inside_player_names(self):
        catalog = {870_001_001: '가와시마 에이지', 870_001_002: '펩 과르디올라'}
        pins, _, error = player_selections('가와시마 에이지랑 펩 과르디올라 넣어줘', [], [], None, catalog, {})
        self.assertIsNone(error)
        self.assertEqual({pin['player'] for pin in pins}, {1001, 1002})

    def test_natural_inclusion_keeps_class_and_grade_only_when_requested(self):
        pins, _, error = self.parse('CAM에 UC 카카 8카 쓰고 CDM에 벨링엄 넣어줘')
        self.assertIsNone(error)
        self.assertEqual((pins[0]['player'], pins[0]['sp_id'], pins[0]['grade'], pins[0]['slot']),
                         (KAKA, 870_000_000 + KAKA, 8, 'CAM'))
        self.assertEqual((pins[1]['player'], pins[1]['slot'], pins[1]['grade']), (BELLINGHAM, 'CDM', None))

    def test_explicit_lock_is_exact_but_natural_inclusion_does_not_freeze_the_previous_card(self):
        board = {'rows': [[{'position': 'CAM', 'sp_id': 880_000_000 + KAKA, 'name': '카카', 'grade': 11}]]}
        exact, _, _ = self.parse('카카 고정', board=board)
        flexible, _, _ = self.parse('카카 쓰는 팀', board=board)
        self.assertEqual((exact[0]['sp_id'], exact[0]['grade']), (880_000_000 + KAKA, 11))
        self.assertEqual((flexible[0]['sp_id'], flexible[0]['grade']), (None, None))
        released, omitted, _ = self.parse('카카 고정 해제', exact)
        self.assertEqual((released, omitted), ([], []))

    def test_exclusion_removes_a_previous_lock_and_style_words_are_not_players(self):
        locked, _, _ = self.parse('카카 고정')
        pins, excluded, _ = self.parse('카카 안쓰고 크로스 위주로 쓰는 팀', locked)
        self.assertEqual(pins, [])
        self.assertEqual([p['player'] for p in excluded], [KAKA])


class SquadSelectionIntegrationTest(unittest.TestCase):
    def setUp(self):
        players = [(RONALDO, '크리스티아누 호날두', 'ST'), (17, '톱', 'ST'), (KAKA, '카카', 'LM'),
                   (18, '윙', 'RM'), (BELLINGHAM, '주드 벨링엄', 'CDM'), (19, '수미', 'CDM'),
                   (20, '좌풀백', 'LB'), (21, '센터백1', 'CB'), (22, '센터백2', 'CB'),
                   (23, '우풀백', 'RB'), (24, '골키퍼', 'GK'), (25, '대체 톱', 'ST')]
        self.cards = [market_card(pid, name, role, pay=27, price=150_000_000) for pid, name, role in players]
        for card in self.cards:
            card[6]['11'] = '400000000'
        self.cards.append(market_card(RONALDO, '크리스티아누 호날두', 'ST', season=880, pay=27, price=150_000_000, ovr=150))
        for target, name, value in (
            (scout_squad, 'lineup_catalog', ({'cards': len(self.cards)}, self.cards)),
            (scout_squad, 'lineup_evidence', {}),
            (scout_squad_chat, 'affiliation_colors', [{'id': 1018, 'name': '레알 마드리드'}]),
            (scout_squad_chat.player_name_catalog, 'get', {card[0]: card[1] for card in self.cards}),
            (scout_squad_chat, '_season_codes', SEASONS),
            (scout_squad, 'published_attributes', {}),
        ):
            self.enterContext(patch.object(target, name, return_value=value))
        self.model = self.enterContext(patch.object(scout_coach, '_ask_model'))

    def ask(self):
        return scout_coach.answer(None, None, '호날두안쓰고 카카랑 벨링엄 쓰는 레알마드리드 40억 밑으로 짜줘')

    def assert_conditions(self, response, budget):
        board = response['squad']
        players = sum(board['rows'], [])
        identities = {card['sp_id'] % 1_000_000 for card in players}
        self.assertEqual(len(identities), 11)
        self.assertTrue({KAKA, BELLINGHAM}.issubset(identities))
        self.assertNotIn(RONALDO, identities)
        self.assertLessEqual(int(board['total_bp']), budget)
        self.assertLessEqual(board['total_salary'], 315)

    def test_exact_user_question_returns_a_complete_eleven_with_hard_player_constraints(self):
        result = self.ask()
        self.assert_conditions(result, 4_000_000_000)
        self.model.assert_not_called()

    def test_followup_budget_and_style_keep_players_but_allow_new_grades(self):
        first = self.ask()
        followup = scout_coach.answer(None, None, '20억 이하로 다시, 크로스 위주', first['conversation'])
        self.assert_conditions(followup, 2_000_000_000)
        self.assertEqual(followup['squad']['style_key'], 'cross')
        state = scout_coach._load(followup['conversation'])['squad_builder']['settings']
        self.assertTrue(all(pin.get('flexible_card') and pin['grade'] is None for pin in state['pins']))
        self.assertTrue(any(card['grade'] == 8 for row in followup['squad']['rows'] for card in row))

    def test_a_later_reinclusion_removes_the_exclusion(self):
        first = self.ask()
        followup = scout_coach.answer(None, None, '호날두도 넣어줘', first['conversation'])
        identities = {card['sp_id'] % 1_000_000 for row in followup['squad']['rows'] for card in row}
        self.assertTrue({RONALDO, KAKA, BELLINGHAM}.issubset(identities))
        self.assertEqual(scout_coach._load(followup['conversation'])['squad_builder']['settings']['excluded_players'], [])

    def test_unavailable_required_player_is_not_silently_replaced(self):
        for card in self.cards:
            if card[0] % 1_000_000 == KAKA:
                card[6] = {'11': '5000000000'}
        result = self.ask()
        self.assertNotIn('squad', result)
        self.assertIn('카카', result['answer'])

    def test_explicit_eleven_only_remains_a_hard_constraint(self):
        result = scout_coach.answer(None, None, '50억 레알 4222 전원 11카 스쿼드 짜줘')
        self.assertEqual({card['grade'] for row in result['squad']['rows'] for card in row}, {11})


class SquadUsageQualityTest(unittest.TestCase):
    def test_evidence_for_a_player_can_support_an_affordable_season_without_claiming_exact_card_usage(self):
        known = market_card(KAKA, '카카', 'LM', price=100_000_000, ovr=136)
        fringe = market_card(33, '다른 후보', 'LM', price=100_000_000, ovr=133)
        fringe[6] = {'11': '100000000'}
        settings = {'color_id': 1018, 'team': '레알 마드리드', 'budget': 4_000_000_000, 'salary': 315,
                    'style': 'balanced', 'pins': [], 'min_grade': 8, 'max_grade': 11}
        profile = summarize_lineups({}, '4-2-2-2', ('LM',), settings['team'], settings['budget'])
        evidence = {'ranker': {'positions': {'LM': {f'{880_000_000 + KAKA}:11': 16}}}}
        pools = scout_squad._option_pools([known, fringe], ('LM',), settings, evidence, profile, {})['LM']
        eighth = next(card for card in pools if card.player == KAKA and card.grade == 8)
        eleventh = next(card for card in pools if card.player == 33)
        self.assertGreater(eighth.fit, eleventh.fit)
        self.assertIsNone(eighth.rank_share)
        self.assertEqual(eighth.ranker_player_share, 16)

    def test_usage_in_an_unrelated_position_does_not_boost_the_player(self):
        card = market_card(KAKA, '카카', 'LM')
        settings = {'color_id': 1018, 'team': '레알 마드리드', 'budget': 4_000_000_000, 'salary': 315,
                    'style': 'balanced', 'pins': [], 'min_grade': 8, 'max_grade': 11}
        profile = summarize_lineups({}, '4-2-2-2', ('LM',), settings['team'], settings['budget'])
        evidence = {'ranker': {'positions': {'CDM': {f'{880_000_000 + KAKA}:11': 16}, 'LM': {f'{card[0]}:8': 0}}}}
        pool = scout_squad._option_pools([card], ('LM',), settings, evidence, profile, {})['LM']
        self.assertTrue(all(option.ranker_player_share is None and option.rank_share is None for option in pool))

    def test_excluded_identity_is_filtered_for_every_season_and_slot(self):
        cards = [market_card(RONALDO, '크리스티아누 호날두', 'ST', season=season) for season in (870, 880)]
        settings = {'color_id': 1018, 'team': '레알 마드리드', 'budget': 4_000_000_000, 'salary': 315,
                    'style': 'balanced', 'pins': [], 'min_grade': 8, 'max_grade': 11,
                    'excluded_players': [{'player': RONALDO, 'name': '크리스티아누 호날두'}]}
        profile = summarize_lineups({}, '4-2-2-2', ('LS', 'RS'), settings['team'], settings['budget'])
        self.assertEqual(scout_squad._option_pools(cards, ('LS', 'RS'), settings, {}, profile, {}), {'LS': [], 'RS': []})
