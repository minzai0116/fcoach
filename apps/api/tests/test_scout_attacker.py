from unittest import TestCase
from unittest.mock import patch

from app.services import attack_scout, scout_attacker, scout_attack_chat, scout_coach


_BARCA = {'id': 1016, 'name': 'FC 바르셀로나'}
_MADRID = {'id': 1018, 'name': '레알 마드리드'}
_CATALOG = {'colors': [_BARCA, _MADRID], 'defaults': [1016, 1018]}


def _card(sp_id, price, **positions):
    return {'sp_id': sp_id, 'bp': str(price), 'season_code': 'PTG', 'salary': 28, 'name': str(sp_id),
            'positions': positions}


class ScoutAttackerTest(TestCase):
    def test_style_conjunction_and_budget_do_not_become_player_names(self):
        from app.services import scout_card_compare
        players = {1: 'M. 이하', 2: '카카', 3: '호나우두'}
        question = '30억 이하 컷백과 크로스를 잘 받아먹는 공격수 추천좀'
        with (patch.object(scout_card_compare.player_name_catalog, 'get', return_value=players),
              patch.object(scout_attacker, 'comparison_colors', return_value=_CATALOG),
              patch.object(scout_attacker, '_recommend', return_value=([{'sp_id': 5}], False)),
              patch.object(scout_coach, 'compare_cards') as compare,
              patch.object(scout_coach, '_ask_model') as model):
            self.assertFalse(scout_card_compare.comparison_question(question))
            self.assertNotIn(1, scout_card_compare._find_ids(question, players))
            result = scout_coach.answer(None, None, question)
        self.assertEqual(result['attacker_recommendation']['budget_bp'], '3000000000')
        self.assertEqual(result['attacker_recommendation']['position'], 'ST')
        compare.assert_not_called()
        model.assert_not_called()

    def test_counted_striker_traits_parse_in_one_message_and_invalid_input_keeps_budget(self):
        question = '140억 정도로 4222 lm rm 두심스스 윙+ 두심스스 격수 1명 라브트릭격수 한명 ㅊㅊ'
        with patch.object(scout_attack_chat, 'comparison_colors', return_value=_CATALOG):
            settings, error = scout_attack_chat.attack_settings(question, None)
            self.assertIsNone(error)
            self.assertEqual(settings['budget'], 14_000_000_000)
            self.assertTrue(settings['all_colors'])
            self.assertEqual(settings['slot_traits'], {
                'LM': {'codes': [55, 63], 'match': 'all'}, 'RM': {'codes': [55, 63], 'match': 'all'},
                'LS': {'codes': [55, 63], 'match': 'all'}, 'RS': {'codes': [52, 65], 'match': 'all'},
            })
            pending, error = scout_attack_chat.attack_settings('140억 4222 LM RM 두심스스 라브트릭', None)
            self.assertIsNotNone(error)
            fixed, error = scout_attack_chat.attack_settings('LM RM은 두심스스', pending)
        self.assertIsNone(error)
        self.assertEqual(fixed['budget'], 14_000_000_000)

    def test_budget_and_team_corrections_keep_the_requested_winger(self):
        monaco = {'id': 1040, 'name': 'AS 모나코'}
        catalog = {'colors': [monaco, _BARCA], 'defaults': [1016]}
        with (patch.object(scout_attacker, 'comparison_colors', return_value=catalog),
              patch.object(scout_attack_chat, 'comparison_colors', return_value=catalog),
              patch.object(scout_attacker, '_recommend', return_value=([{'sp_id': 1}], False)) as recommend,
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer(None, None, '내 팀에 우윙어 추천좀 해줘')
            budget = scout_coach.answer(None, None, '100억 이하', first['conversation'])
            fixed = scout_coach.answer(None, None, '내 팀은 모나코자나 장난쳐?', budget['conversation'])
            self.assertEqual(fixed['attacker_recommendation']['colors'], ['AS 모나코'])
            self.assertEqual(recommend.call_args.args[2], 'RW')
            self.assertEqual(recommend.call_args.args[-1]['budget'], 10_000_000_000)
            cheap = scout_coach.answer(None, None, '10억미만 연계지리는 애로', fixed['conversation'])
            conditions = scout_coach._load(cheap['conversation'])['attacker_settings']
            self.assertEqual((conditions['position'], conditions['priority'], conditions['color_ids']), ('RW', 'link', [1040]))
            self.assertEqual(conditions['budget'], 999_999_999)
            cheaper = scout_coach.answer(None, None, '10억내로', cheap['conversation'])
            self.assertEqual(scout_coach._load(cheaper['conversation'])['attacker_settings']['position'], 'RW')
        model.assert_not_called()

    def test_eleven_grade_united_attacking_midfielder_is_a_player_request(self):
        united = {'id': 1005, 'name': '맨체스터 유나이티드'}
        with (patch.object(scout_attacker, 'comparison_colors', return_value={'colors': [united], 'defaults': [1005]}),
              patch.object(scout_attacker, '_recommend', return_value=([{'sp_id': 1}], False)),
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer(None, None, '11카 기준 맨유 공미에 누가 적합해')
            second = scout_coach.answer(None, None, '50억 이하', first['conversation'])
        result = second['attacker_recommendation']
        self.assertEqual((result['position'], result['grade'], result['max_grade']), ('CAM', 11, 11))
        self.assertEqual(result['colors'], [united['name']])
        model.assert_not_called()

    def test_community_platinum_striker_request_uses_11_and_explicit_affiliation(self):
        inter = {'id': 1006, 'name': '롬바르디아 FC'}
        catalog = {'colors': [inter, _MADRID], 'defaults': [1018]}
        with (patch.object(scout_attacker, 'comparison_colors', return_value=catalog),
              patch.object(scout_attacker, '_recommend', return_value=([{'sp_id': 1}], False)) as recommend,
              patch.object(scout_coach, '_ask_model') as model):
            result = scout_coach.answer(None, None, '41억으로 살 수 있는 인테르 최고의 백금카 공격수는?')
        picks = result['attacker_recommendation']
        self.assertEqual((picks['grade'], picks['max_grade'], picks['budget_bp']), (11, 11, '4100000000'))
        self.assertEqual(picks['colors'], [inter['name']])
        self.assertEqual(recommend.call_args.args[0], [inter['id']])
        model.assert_not_called()

    def test_connected_feed_can_recommend_other_teams_and_respects_explicit_scope(self):
        owned = _card(100001241, 1_100_000_000, ST=140)
        outside = _card(100001242, 2_400_000_000, ST=144)
        cards = {1018: [owned], 1016: [outside]}
        feed = {'team_colors': [{**_MADRID, 'category': 'affiliation'}]}

        def ability(sp_id, grade):
            values = dict.fromkeys(('골 결정력', '위치 선정', '침착성', '슛 파워', '볼 컨트롤'),
                                   150 if sp_id == outside['sp_id'] else 140)
            return {'name': str(sp_id), 'attributes': values, 'gold_traits': [], 'salary': 28}

        with (patch.object(scout_attacker, 'comparison_colors', return_value=_CATALOG),
              patch.object(scout_attacker, 'popular_team_colors', return_value=[1016]),
              patch.object(scout_attacker, 'attack_cards', side_effect=lambda team, *args: {'cards': cards[team]}),
              patch.object(scout_attacker, 'card_ability', side_effect=ability),
              patch.object(scout_coach, 'get_public_feed', return_value=feed)):
            initial = scout_coach.answer('feed', None, '30억 이하 공격수 추천해줘')
            own = scout_coach.answer('feed', None, '그럼 내 팀컬러만', initial['conversation'])
            opened = scout_coach.answer('feed', None, '팀컬러 상관없어', own['conversation'])

        mixed = initial['attacker_recommendation']
        self.assertEqual((mixed['scope'], mixed['colors']), ('내 팀과 다른 팀컬러', [_MADRID['name'], _BARCA['name']]))
        self.assertEqual(mixed['cards'][0]['sp_id'], outside['sp_id'])
        self.assertEqual(own['attacker_recommendation']['colors'], [_MADRID['name']])
        self.assertEqual(opened['attacker_recommendation']['cards'][0]['sp_id'], outside['sp_id'])

    def test_finishing_request_uses_the_budget_and_prefers_finishing_over_overall(self):
        finisher = _card(100001238, 2_800_000_000, ST=143)
        high_overall = _card(100001239, 2_900_000_000, ST=148)
        over_budget = _card(100001240, 3_100_000_000, ST=153)

        def ability(sp_id, grade):
            values = dict.fromkeys(('골 결정력', '위치 선정', '침착성', '슛 파워', '볼 컨트롤'), 145)
            if sp_id == finisher['sp_id']:
                values.update({'골 결정력': 155, '위치 선정': 152})
            return {'name': str(sp_id), 'attributes': values, 'gold_traits': [], 'salary': 28}

        with (patch.object(scout_attacker, 'comparison_colors', return_value=_CATALOG),
              patch.object(scout_attacker, 'popular_team_colors', return_value=[1018]),
              patch.object(scout_attacker, 'attack_cards', return_value={'cards': [high_overall, over_budget, finisher]}),
              patch.object(scout_attacker, 'card_ability', side_effect=ability) as details,
              patch.object(scout_coach, '_ask_model') as model):
            reply = scout_coach.answer(None, None, '30억 이하 마무리 좋은 공격수 추천좀')

        result = reply['attacker_recommendation']
        self.assertEqual((result['budget_bp'], result['position'], result['focus']), ('3000000000', 'ST', '박스 안 마무리'))
        self.assertIn('위치 선정', result['basis'])
        self.assertEqual([card['sp_id'] for card in result['cards']], [finisher['sp_id'], high_overall['sp_id']])
        self.assertEqual(result['cards'][0]['metrics'][0], {'label': '골 결정력', 'value': 155})
        self.assertEqual(details.call_count, 2)
        model.assert_not_called()

    def test_short_chat_keeps_the_attacker_topic_and_recommends_from_actual_evidence(self):
        style = {'status': 'available', 'id': 'tiki', 'official': 12, 'friendly': 0,
                 'evidence': [{'label': '짧은 패스 비중', 'value': .753}]}
        profile = scout_coach.remember_analysis({'play_style': style})
        finisher = _card(100001238, 190_000_000, ST=143)
        linker = _card(100001239, 215_000_000, ST=137)
        over_budget = _card(100001240, 300_000_000, ST=153)
        restricted = _card(213001241, 100_000_000, ST=153)

        def ability(sp_id, grade):
            attributes = {'짧은 패스': 148, '볼 컨트롤': 148, '시야': 148, '골 결정력': 138, '침착성': 138}
            if sp_id == finisher['sp_id']:
                attributes.update({'짧은 패스': 120, '골 결정력': 150})
            return {'name': str(sp_id), 'attributes': attributes, 'gold_traits': [], 'salary': 28}

        with (patch.object(scout_attacker, 'comparison_colors', return_value=_CATALOG),
              patch.object(scout_attack_chat, 'comparison_colors', return_value=_CATALOG),
              patch.object(scout_attacker, 'attack_cards', return_value={'cards': [finisher, linker, over_budget, restricted]}) as fetch,
              patch.object(scout_attacker, 'card_ability', side_effect=ability) as details,
              patch.object(scout_coach, '_ask_model') as model):
            initial = scout_coach.answer(None, None, '공격수추천', analysis_key=profile)
            self.assertIn('공격수 한 명에 쓸 최대 예산', initial['answer'])
            capability = scout_coach.answer(None, None, '이런거해주나', initial['conversation'], analysis_key=profile)
            self.assertEqual(capability['conversation'], initial['conversation'])
            personal = scout_coach.answer(None, None, '내 플레이스타일 지표에 어울리는??',
                                          capability['conversation'], analysis_key=profile)
            self.assertIn('짧은 패스 비중 75.3%', personal['answer'])
            result = scout_coach.answer(None, None, '바르샤 ST 8강 2.5억 이하', personal['conversation'], analysis_key=profile)
            picks = result['attacker_recommendation']

        self.assertEqual(picks['colors'], [_BARCA['name']])
        self.assertEqual((picks['position'], picks['budget_bp'], picks['grade'], picks['max_grade']), ('ST', '250000000', 8, 8))
        self.assertIn('정상 종료 12경기', picks['basis'])
        self.assertEqual([card['sp_id'] for card in picks['cards']], [linker['sp_id'], finisher['sp_id']])
        self.assertEqual(picks['cards'][0]['metrics'][0], {'label': '짧은 패스', 'value': 148})
        self.assertEqual({c.args[:2] for c in fetch.call_args_list}, {(1016, 8)})
        self.assertEqual(details.call_count, 2)
        model.assert_not_called()

    def test_missing_records_preserve_the_budget_for_general_recommendations(self):
        with patch.object(scout_attacker, 'comparison_colors') as catalog:
            initial = scout_coach.answer(None, None, '내 플레이스타일에 어울리는 공격수 추천 20억')
            catalog.assert_not_called()
        self.assertIn('경기 검색', initial['answer'])
        self.assertNotIn('attacker_recommendation', initial)
        with (patch.object(scout_attacker, 'comparison_colors', return_value=_CATALOG),
              patch.object(scout_attacker, 'popular_team_colors', return_value=[1018]),
              patch.object(scout_attacker, '_recommend', return_value=([{'sp_id': 1}], False))):
            direct = scout_coach.answer(None, None, '일반 추천으로', initial['conversation'])
        self.assertEqual(direct['attacker_recommendation']['budget_bp'], '2000000000')
        self.assertEqual(direct['attacker_recommendation']['basis'], '')

    def test_team_recommendation_does_not_add_unrequested_traits_and_keeps_exclusions(self):
        with (patch.object(scout_attack_chat, 'comparison_colors', return_value=_CATALOG),
              patch.object(scout_coach, 'start_search', return_value={'id': 'wide'}) as search,
              patch.object(scout_coach, '_ask_model') as model):
            initial = scout_coach.answer(None, None, '레알은 빼고 4123 팀컬러 추천')
            self.assertIn('공격진 3명', initial['answer'])
            result = scout_coach.answer(None, None, '100억 이하', initial['conversation'])
        self.assertEqual(result['attack_search'], {'id': 'wide'})
        self.assertEqual(search.call_args.kwargs['excluded_color_ids'], [1018])
        self.assertEqual(search.call_args.kwargs['trait_codes'], [])
        self.assertIsNone(search.call_args.kwargs['color_ids'])
        self.assertEqual(search.call_args.kwargs['formation'], '4-1-2-3')
        model.assert_not_called()

    def test_wide_team_selection_prefers_balanced_registered_positions_and_excludes_named_team(self):
        teams = [_BARCA, _MADRID, {'id': 888, 'name': '다른 팀'}]
        cards = {
            1016: [_card(100001001, 20, LW=137), _card(100001002, 20, ST=137), _card(100001003, 20, RW=137)],
            888: [_card(100001004, 20, LW=156), _card(100001005, 20, ST=156), _card(100001006, 20, RW=124)],
        }
        with (patch.object(attack_scout, 'affiliation_colors', return_value=teams),
              patch.object(attack_scout, 'popular_team_colors', return_value=[1018, 888]),
              patch.object(attack_scout, 'attack_cards', side_effect=lambda team, *args: {'cards': cards[team]}) as fetch,
              patch.object(attack_scout, 'attack_ranker_pick_rates', return_value=(None, {})),
              patch.object(attack_scout, 'attack_ranker_counts', return_value={})):
            result = attack_scout.recommend_attack(100, 8, 'both', None, '4-1-2-3',
                                                   trait_codes=[], all_colors=True, excluded_color_ids=[1018],
                                                   allow_market_snapshot=False)
        lead = result['lineups'][0]
        self.assertEqual((lead['id'], lead['registered_slots'], lead['lowest_overall']), (1016, 3, 137))
        self.assertEqual(result['excluded_teams'], [_MADRID['name']])
        self.assertEqual({c.args[0] for c in fetch.call_args_list}, {1016, 888})
        self.assertEqual({c.args[3] for c in fetch.call_args_list}, {None})
