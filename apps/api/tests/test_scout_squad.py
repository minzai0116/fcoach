import unittest
from dataclasses import replace
from datetime import date
from unittest.mock import patch

from app.models import ScoutSquadEditRequest
from app.services import scout_coach, scout_squad, scout_squad_chat
from app.services.ranker_squad_profiles import POSITION_GROUP, current_lineups, summarize_lineups


def market_card(player, name, position, *, season=870, color=1018, pay=28, price=100_000_000, ovr=125, traits=(63,)):
    return [season * 1_000_000 + player, name, 'TEST', pay, {'left_foot': 5, 'right_foot': 4}, {position: ovr},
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

    def test_missing_team_is_chosen_as_a_real_eleven_with_two_foot_strikers(self):
        self.cards[0][4]['right_foot'] = self.cards[1][4]['right_foot'] = 5
        teams = [{'id': 1018, 'name': '레알 마드리드'}]
        with (self._mock_market(), patch.object(scout_squad_chat, 'affiliation_colors', return_value=teams),
              patch.object(scout_coach, '_ask_model') as model):
            reply = scout_coach.answer(None, None, '침투 좋아하는데 양발 톱을 사용하고싶어 4222 220억 총급여 315이하로 짜줘')
        board = reply['squad']
        self.assertEqual(sum(map(len, board['rows'])), 11)
        self.assertEqual((board['team'], board['salary_cap'], board['style_key']), ('레알 마드리드', 315, 'runs'))
        self.assertTrue(scout_coach._load(reply['conversation'])['squad_builder']['settings']['two_foot_strikers'])
        model.assert_not_called()

    def test_short_team_and_budget_edits_keep_formation_and_style(self):
        teams = [{'id': 1018, 'name': '레알 마드리드'}, {'id': 1006, 'name': '롬바르디아 FC'},
                 {'id': 1007, 'name': 'SL 벤피카'}]
        for card in self.cards:
            card[7] = [1018, 1006, 1007]
        self.cards[1][5]['CAM'] = 125
        with self._mock_market(), patch.object(scout_squad_chat, 'affiliation_colors', return_value=teams):
            first = scout_coach.answer(None, None, '벤피카 4231 짜줘')
            second = scout_coach.answer(None, None, '총 40억!', first['conversation'])
            self.assertEqual(sum(map(len, second['squad']['rows'])), 11)
            fixed = scout_coach.answer(None, None, '룸바르디아라고', second['conversation'])
            self.assertEqual((fixed['squad']['team'], fixed['squad']['formation'], fixed['squad']['budget']),
                             ('롬바르디아 FC', '4-2-3-1', '4000000000'))
            changed = scout_coach.answer(None, None, '100억 이하로 다시, 크로스 위주', fixed['conversation'])
        self.assertEqual((changed['squad']['team'], changed['squad']['style_key']), ('롬바르디아 FC', 'cross'))

    def test_player_request_remembers_the_team_of_the_built_squad(self):
        from app.services import scout_attacker
        catalog = {'colors': [{'id': 1018, 'name': '레알 마드리드'}], 'defaults': [1018]}
        with (self._mock_market(), patch.object(scout_squad_chat, 'affiliation_colors', return_value=catalog['colors']),
              patch.object(scout_attacker, 'comparison_colors', return_value=catalog),
              patch.object(scout_attacker, '_recommend', return_value=([{'sp_id': 1}], False))):
            first = scout_coach.answer(None, None, '40억 레알 4222 스쿼드 짜줘')
            follow = scout_coach.answer(None, None, '내 팀에 우윙어 추천좀 해줘', first['conversation'])
        result = follow['attacker_recommendation']
        self.assertEqual((result['colors'], result['position'], result['budget_bp']), (['레알 마드리드'], 'RW', '4000000000'))

    def test_mixed_playstyles_are_all_applied_and_survive_budget_edits(self):
        with (self._mock_market(), patch.object(scout_squad_chat, 'affiliation_colors', return_value=[{'id': 1018, 'name': '레알 마드리드'}])):
            first = scout_coach.answer(None, None, '레알 20억 4222 침투 크로스 지공 다 가능한 스쿼드 짜줘')
            second = scout_coach.answer(None, None, '30억 이하로 다시', first['conversation'])
        state = scout_coach._load(second['conversation'])['squad_builder']['settings']
        self.assertEqual(state['styles'], ['runs', 'cross', 'possession'])
        for label in ('침투', '크로스', '짧은 패스'):
            self.assertIn(label, second['squad']['style'])

    def test_style_evidence_reads_each_requested_style_without_expanding_candidates(self):
        option = scout_squad.Option(870000001, '톱', 'TEST', 8, 30, 100, 125, 'LS', 125, (), 0, 0, False, None)
        attrs = dict.fromkeys(('가속력', '속력', '위치 선정', '헤더', '점프', '짧은 패스', '볼 컨트롤', '밸런스'), 120)
        with patch.object(scout_squad, 'published_attributes', return_value={option.sp_id: attrs}) as read:
            result = scout_squad._style_evidence({'LS': [option]}, 'balanced', {}, ('runs', 'cross', 'possession'))
        self.assertEqual(len(result['LS']), 1)
        self.assertEqual({key for key, _ in result['LS'][0].evidence}, set(attrs))
        read.assert_called_once_with({option.sp_id})


    def test_named_trait_pair_beats_higher_ovr_and_reports_partial_slots(self):
        self.cards[3][8] = [52]
        alternate = market_card(45, '조합 맞는 윙', 'RM', color=1018, ovr=123, traits=(55,))
        self.cards[3][5] = {'RM': 155}
        teams = [{'name': '레알 마드리드', 'id': 1018}]
        with self._mock_market(), patch.object(scout_squad_chat, 'affiliation_colors', return_value=teams):
            partial = scout_coach.answer(None, None, '160억 레알 4222 두심스스')['squad']
            self.cards.append(alternate)
            exact = scout_coach.answer(None, None, '160억 레알 4222 두개의심장 스피드스터')['squad']
        self.assertEqual((partial['trait_request']['matched'], partial['trait_request']['total']), (3, 4))
        alternative, = [slot for slot in partial['trait_request']['slots'] if not slot['matched']]
        self.assertEqual(alternative['position'], 'RM')
        self.assertIn('라인 브레이커', alternative['available'])
        self.assertEqual((exact['trait_request']['matched'], exact['trait_request']['total']), (4, 4))
        self.assertEqual(exact['rows'][1][1]['sp_id'], alternate[0])

    def test_partial_trait_alternatives_survive_an_unavailable_full_squad(self):
        self.cards[3][8] = [52]
        del self.cards[6]
        teams = [{'name': '레알 마드리드', 'id': 1018}]
        with self._mock_market(), patch.object(scout_squad_chat, 'affiliation_colors', return_value=teams):
            result = scout_coach.answer(None, None, '160억 레알 4222 두심스스')
        self.assertNotIn('squad', result)
        self.assertIn('LB 자리', result['answer'])
        self.assertIn('요청 특성 3/4자리', result['answer'])
        self.assertIn('대안 · 라인 브레이커', result['answer'])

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

    def test_explicit_and_flexible_enhancement_requests_can_update_existing_squad(self):
        for card in self.cards:
            card[6]['11'] = '250000000'
        colors = [{'id': 1018, 'name': '레알 마드리드'}]
        with self._mock_market(), patch.object(scout_squad_chat, 'affiliation_colors', return_value=colors):
            strict = scout_coach.answer(None, None, '550억 레알 4222 11카팀')
            self.assertEqual((strict['squad']['min_grade'], strict['squad']['max_grade']), (11, 11))
            self.assertEqual({card['grade'] for row in strict['squad']['rows'] for card in row}, {11})
            flex = scout_coach.answer(None, None, '8~11강 허용', strict['conversation'])
            self.assertEqual((flex['squad']['min_grade'], flex['squad']['max_grade']), (8, 11))

    def test_market_prices_do_not_make_moment_eleven_an_automatic_purchase(self):
        moment = market_card(21, '라울', 'ST', season=100)
        moment[2], moment[6]['11'] = 'ICONTM', '300000000'
        bound = market_card(21, '라울', 'ST', season=110)
        bound[2], bound[6]['11'] = 'ICONTM_B', '300000000'
        live = market_card(22, '마리오 에르모소', 'CB')
        live[2], live[6]['11'] = '26PLA', '125000000'
        settings = {'team': '레알 마드리드', 'color_id': 1018, 'budget': 1_000_000_000, 'salary': 315,
                    'style': 'balanced', 'min_grade': 8, 'max_grade': 11, 'pins': []}
        slots = ('ST', 'LCB')
        profile = summarize_lineups({}, '4-2-2-2', slots, settings['team'], settings['budget'])
        filtered = scout_squad._option_pools([moment, bound, live], slots, settings, {}, profile, {})
        self.assertEqual({option.grade for option in filtered['ST']}, {8, 10})
        self.assertFalse(filtered['LCB'])
        trade = {'trades': {'cards': [f'{moment[0]}:11', f'{bound[0]}:11']},
                 'ranker': {'positions': {'CB': {f'{live[0]}:11': 1.7}}}}
        verified = scout_squad._option_pools([moment, bound, live], slots, settings, trade, profile, {})
        self.assertEqual([(option.sp_id, option.trade_seen) for option in verified['ST'] if option.grade == 11],
                         [(moment[0], True)])
        self.assertEqual([(option.grade, option.rank_share) for option in verified['LCB']], [(11, 1.7)])

    def test_search_targets_ninety_percent_if_a_comparable_squad_can_spend_it(self):
        settings = {'team': '레알 마드리드', 'color_id': 1018, 'formation': '4-2-2-2', 'budget': 1_250_000_000,
                    'salary': 315, 'style': 'balanced', 'min_grade': 8, 'max_grade': 11, 'pins': []}
        with self._mock_market():
            board, error = scout_squad.build_squad(settings)
        self.assertEqual(error, '')
        self.assertGreaterEqual(board['budget_utilization'], 90)
        self.assertEqual(board['remaining_bp'], '50000000')

    def test_two_new_traits_required_for_attack_and_center_backs(self):
        wb = market_card(20801, '크리스티아누 호날두', 'ST', season=836, traits=(9, 14, 16, 17, 25, 42), ovr=175)
        wb[2] = 'WB'
        self.cards.append(wb)
        self.cards[7][8] = [67, 53]
        for index in (4, 5, 6, 9, 10):
            self.cards[index][8] = []
        settings = {'team': '레알 마드리드', 'color_id': 1018, 'formation': '4-2-2-2', 'budget': 2_000_000_000,
                    'salary': 315, 'style': 'cross', 'min_grade': 8, 'max_grade': 11, 'pins': []}
        with self._mock_market():
            board, error = scout_squad.build_squad(settings)
            pin = {'name': wb[1], 'player': 20801, 'sp_id': wb[0], 'grade': 10, 'slot': 'RS'}
            pinned, pin_error = scout_squad.build_squad({**settings, 'pins': [pin]})
        self.assertEqual(error, '')
        self.assertEqual(board['required_dual_traits'], 6)
        self.assertIsNone(pinned)
        self.assertIn('고유 신규 특성이 없어', pin_error)
        for card in (card for row in board['rows'] for card in row):
            traits = card['new_traits']['intrinsic']
            additional = card['new_traits']['additional']
            self.assertNotEqual(card['sp_id'], wb[0])
            self.assertNotIn(additional, traits)
            if POSITION_GROUP[card['position']] < 2:
                self.assertGreaterEqual(len(traits) + bool(additional), 2)
                if len(traits) >= 2:
                    self.assertIsNone(additional)

    def test_ranker_profile_requires_matching_shape_and_prices_for_allocation(self):
        slots = tuple(slot for row in scout_squad.FORMATIONS['4-2-2-2'] for slot in row) + ('GK',)
        cards = [[slot, record[0], 8, (180, 65, 45, 20, 5)[POSITION_GROUP[slot]] * 10**6]
                 for slot, record in zip(slots, self.cards)]
        team = {'color': '레알 마드리드', 'formation': '4-2-2-2', 'listed_bp': 10**9, 'cards': cards}
        day = date(2026, 12, 12)
        wrong_shape = {**team, 'cards': [['CM', *cards[0][1:]], *cards[1:]]}
        missing_price = {**team, 'cards': [['LS', *cards[0][1:3], 0], *cards[1:]]}
        snap = current_lineups({'date': day.isoformat(), 'rows': [team] * 4 + [wrong_shape, missing_price]}, day)
        profile = summarize_lineups(snap, '4-2-2-2', slots, team['color'], team['listed_bp'])
        self.assertEqual(profile.allocation_basis, 'team_formation')
        self.assertEqual((profile.matches, profile.comparable), (5, 4))
        self.assertEqual(profile.usage('LS', cards[0][1], 8), (5, 5))
        self.assertEqual(profile.usage('ST', cards[0][1], 10), (0, 5))
        self.assertGreater(profile.allocation_cost(POSITION_GROUP['GK'], 100_000_000), 0)
        self.assertGreater(profile.allocation_cost(POSITION_GROUP['LS'], 100_000_000), 0)

    def test_other_team_uses_formation_shares_then_adapts_to_new_position_counts(self):
        fours = tuple(slot for row in scout_squad.FORMATIONS['4-2-2-2'] for slot in row) + ('GK',)
        threes = tuple(slot for row in scout_squad.FORMATIONS['4-1-2-3'] for slot in row) + ('GK',)
        cards = [[slot, card[0], 8, (180, 65, 45, 20, 5)[POSITION_GROUP[slot]] * 10**6]
                 for slot, card in zip(fours, self.cards)]
        team = {'color': '레알 마드리드', 'formation': '4-2-2-2', 'listed_bp': 10**9, 'cards': cards}
        real = {'rows': [team] * 4}
        same = summarize_lineups(real, '4-2-2-2', fours, 'FC 바르셀로나', 10**9)
        adapted = summarize_lineups(real, '4-1-2-3', threes, 'FC 바르셀로나', 10**9)
        self.assertEqual((same.allocation_basis, same.comparable), ('formation', 4))
        self.assertEqual((adapted.allocation_basis, adapted.comparable, adapted.matches), ('positions', 4, 0))
        attack = POSITION_GROUP['ST']
        self.assertLess(adapted.bounds[attack][0], same.bounds[attack][0])

    def test_no_near_budget_sample_still_prioritizes_attack_over_keeper(self):
        slots = tuple(slot for row in scout_squad.FORMATIONS['4-1-2-3'] for slot in row) + ('GK',)
        profile = summarize_lineups({}, '4-1-2-3', slots, 'FC 바르셀로나', 50_000_000_000)
        self.assertEqual((profile.allocation_basis, profile.comparable), ('default', 0))
        excess = 5_000_000_000
        self.assertGreater(profile.allocation_cost(POSITION_GROUP['GK'], excess),
                           profile.allocation_cost(POSITION_GROUP['RB'], excess))
        self.assertGreater(profile.allocation_cost(POSITION_GROUP['ST'], 0),
                           profile.allocation_cost(POSITION_GROUP['RB'], 0))

    def test_low_budget_invests_across_positions_and_respects_an_exact_lock(self):
        star = market_card(101, '고가 카드', 'LM', ovr=158)
        star[6] = {'11': '950000000'}
        self.cards.append(star)
        budget = 2_000_000_000
        settings = {'team': '레알 마드리드', 'color_id': 1018, 'formation': '4-2-2-2', 'budget': budget,
                    'salary': 315, 'style': 'balanced', 'min_grade': 8, 'max_grade': 11, 'pins': []}
        with self._mock_market():
            board, error = scout_squad.build_squad(settings)
            pin = {'name': star[1], 'player': 101, 'sp_id': star[0], 'grade': 11, 'slot': 'LM'}
            locked, lock_error = scout_squad.build_squad({**settings, 'pins': [pin]})
        self.assertEqual((error, lock_error), ('', ''))
        cards = sum(board['rows'], [])
        self.assertLessEqual(max(int(card['bp']) for card in cards), budget // 4)
        self.assertGreaterEqual(int(board['total_bp']), budget * 9 // 10)
        self.assertEqual(board['required_dual_traits'], 6)
        self.assertEqual(locked['rows'][1][0]['sp_id'], star[0])

    def test_affordable_eights_survive_shortlisting(self):
        eighth = scout_squad.Option(
            870_000_001, '8강 후보', 'TEST', 8, 27, 38_000_000, 138, 'ST', 138, (), 0, 0, False, None,
        )
        high_grades = [replace(eighth, sp_id=870_000_100 + i, grade=11, bp=35_000_000, ovr=143, fit=143)
                       for i in range(44)]
        cards = [*high_grades, eighth]
        self.assertNotIn(eighth, scout_squad._shortlist(cards, 1_000_000_000))
        self.assertIn(eighth, scout_squad._shortlist(cards, 1_000_000_000, 100_000_000))

    def test_remove_search_and_replace_only_change_the_selected_slot(self):
        extra = market_card(50, '테스트 수비수', 'CB', traits=(67,))
        del extra[6]['8']
        self.cards.append(extra)
        self.cards.append(market_card(51, '신특 없는 수비수', 'CB', traits=(), ovr=155))
        with (self._mock_market(),
              patch.object(scout_squad_chat, 'lineup_catalog', return_value=({}, self.cards)),
              patch.object(scout_squad_chat, 'affiliation_colors', return_value=[{'id': 1018, 'name': '레알 마드리드'}])):
            original = scout_coach.answer(None, None, '20억 레알 4222 전원 8강')
            token = original['conversation']
            initial = {card['position']: card for row in original['squad']['rows'] for card in row}
            # A test candidate already in the other CB slot cannot appear again in the search.
            edited = scout_coach.edit_lineup(ScoutSquadEditRequest(conversation=token, action='remove', slot='RCB'))
            empty = {card['position']: card for row in edited['squad']['rows'] for card in row}
            self.assertEqual(empty['RCB'], {'position': 'RCB'})
            self.assertEqual(int(edited['squad']['total_bp']), int(original['squad']['total_bp']) - int(initial['RCB']['bp']))
            request = {'conversation': edited['conversation'], 'slot': 'RCB', 'grade': 10}
            search = scout_coach.edit_lineup(ScoutSquadEditRequest(action='search', query='수비수', dual_traits=True, **request))
            self.assertNotIn(51, [card['sp_id'] % 1_000_000 for card in search['candidates']])
            self.assertNotIn(initial['LCB']['sp_id'], [card['sp_id'] for card in search['candidates']])
            candidate = next(card for card in search['candidates'] if card['sp_id'] == extra[0])
            self.assertEqual(candidate['grade'], 10)
            self.assertTrue(candidate['new_traits']['additional'])
            duplicate = ScoutSquadEditRequest(action='replace', sp_id=initial['LCB']['sp_id'], **request)
            with self.assertRaises(ValueError):
                scout_coach.edit_lineup(duplicate)
            added = scout_coach.edit_lineup(ScoutSquadEditRequest(action='replace', sp_id=candidate['sp_id'], **request))
        final = {card['position']: card for row in added['squad']['rows'] for card in row}
        self.assertEqual({key: card for key, card in final.items() if key != 'RCB'},
                         {key: card for key, card in initial.items() if key != 'RCB'})
        self.assertEqual(final['RCB']['sp_id'], candidate['sp_id'])
        self.assertTrue(final['RCB']['locked'])
        self.assertEqual((added['squad']['min_grade'], added['squad']['max_grade']), (8, 10))
