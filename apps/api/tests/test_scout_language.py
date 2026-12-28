from unittest import TestCase
from unittest.mock import patch

from app.services import scout_attack_chat, scout_attacker, scout_card_compare, scout_coach, scout_shop, scout_tactics, scout_training, scout_upgrade
from app.services.scout_language import normalize_question


class ScoutLanguageTest(TestCase):
    def test_forum_compact_season_grades_and_typo_do_not_consume_bp_amounts(self):
        players = {861037576: '호나우두', 845037576: '호나우두', 863202811: '에미 마르티네스'}
        seasons = {'WG': (861,), 'CH': (845,), 'FSL': (868,), 'PTG': (863,)}
        with (patch.object(scout_card_compare.player_name_catalog, 'get', return_value=players),
              patch.object(scout_card_compare, '_season_codes', return_value=seasons)):
            self.assertEqual(scout_card_compare._card_refs('호나우두 wg8vs ch10카')[0], [(861037576, 8), (845037576, 10)])
            self.assertEqual(scout_card_compare.normalize_card_grades('WG8억'), 'WG8억')
            self.assertEqual(scout_card_compare.single_card_ref('ptg 에밀신 어때?', default_grade=8), (863202811, 8))
        self.assertEqual(normalize_question('fls 앙리 즉구'), 'FSL 앙리 즉시 구매')

    def test_team_aliases_scope_attacks_and_carry_conditions_between_questions(self):
        colors = [{'id': color_id, 'name': name} for color_id, name in (
            (1005, '맨체스터 유나이티드'), (1000, '맨체스터 시티'), (1016, 'FC 바르셀로나'),
            (1018, '레알 마드리드'), (40067, '레알 소시에다드'), (1017, '아틀레티코 마드리드'))]
        catalog = {'colors': colors, 'defaults': [1005, 1000, 1016, 1018]}
        with (patch.object(scout_attack_chat, 'comparison_colors', return_value=catalog),
              patch.object(scout_coach, 'recommend_attack', return_value={'lineups': []}) as recommend,
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer(None, None, '맨유 vs 맨시티 4123 공격진 비교')
            self.assertIn('구매 예산', first['answer'])
            second = scout_coach.answer(None, None, '100억', first['conversation'])
            self.assertEqual(recommend.call_args.kwargs['color_ids'], [1000, 1005])
            scout_coach.answer(None, None, '그럼바르샤로는?', second['conversation'])
            self.assertEqual(recommend.call_args.kwargs['color_ids'], [1016])
            self.assertEqual(recommend.call_args.kwargs['formation'], '4-1-2-3')
            self.assertEqual(recommend.call_args.kwargs['budget'], 10_000_000_000)
            for question, expected in (
                ('레알이랑맨유', [1005, 1018]), ('레알 소시에다드', [40067]),
                ('레알보다 꼬마', [1017]), ('맨유 말고', [1000, 1016, 1018]),
                ('알레띠', [1017]),
                ('비야레알은', None),
            ):
                with self.subTest(question=question):
                    settings, error = scout_attack_chat.attack_settings(f'{question} 공격진 100억', None)
                    self.assertIsNone(error)
                    self.assertEqual(settings['color_ids'], expected)
            model.assert_not_called()

    def test_team_aliases_scope_card_comparison_and_guard_squad_upgrades(self):
        united = {'id': 1005, 'name': '맨체스터 유나이티드'}
        barcelona = {'id': 1016, 'name': 'FC 바르셀로나'}
        real = {'id': 1018, 'name': '레알 마드리드'}
        with (patch.object(scout_card_compare, 'affiliation_colors', return_value=[united, barcelona, real]),
              patch.object(scout_card_compare, 'feature_colors', return_value=[])):
            for name in ('맨유', '맨체스터 유나이티드'):
                scope, colors, _ = scout_card_compare._colors(f'{name}에서 26FSL 호날두 10카 vs UC 칸토나 10카', None, set())
                self.assertEqual(scope, united['name'])
                self.assertEqual(colors[0]['id'], united['id'])
            feed = {'team_colors': [{**barcelona, 'category': 'affiliation'}], 'players': []}
            _, error = scout_upgrade.upgrade_settings(feed, '맨유 센터백 보강 100억', {}, None)
            self.assertIn('맨체스터 유나이티드 선발을 보강하려면', error)
            _, error = scout_upgrade.upgrade_settings(feed, '바르샤 센터백 보강 100억', {}, None)
            self.assertIn('어느 한 자리를', error)

    def test_same_player_and_abbreviated_card_names_with_compact_grades(self):
        catalog = {777000001: '안드리 셰우첸코', 778000001: '안드리 셰우첸코',
                   777000002: '크리스티아누 호날두', 778000002: '크리스티아누 호날두'}
        metadata = {777: {'image': '/26FSL.png'}, 778: {'image': '/WG.png'}}
        with (patch.object(scout_card_compare, '_season_meta_map', return_value=metadata),
              patch.object(scout_card_compare.player_name_catalog, 'get', return_value=catalog)):
            self.assertEqual(scout_card_compare._card_refs('셰우 fsl9카 vs wg11카')[0],
                             [(777000001, 9), (778000001, 11)])
            listed = '셰우 fsl9카 / wg11카 골라줘'
            self.assertTrue(scout_card_compare.comparison_question(listed))
            self.assertEqual(scout_card_compare._card_refs(listed)[0], [(777000001, 9), (778000001, 11)])
            self.assertIn('26FSL9카', scout_card_compare.refine_comparison(listed, '26FSL'))
            platinum = '셰우 fsl9카 vs wg 백금카'
            self.assertIn('11~13강', scout_card_compare._card_refs(platinum)[1])
            refined = scout_card_compare.refine_comparison(platinum, '12카')
            self.assertEqual(scout_card_compare._card_refs(refined)[0], [(777000001, 9), (778000001, 12)])
            self.assertEqual(scout_card_compare._card_refs('FSL 트릭두 8카 vs WG 9카')[0],
                             [(777000002, 8), (778000002, 9)])
            self.assertIsNone(scout_card_compare._season_at('WG110카', {'WG': (778,)})[0])

    def test_compact_icon_and_colloquial_season_comparisons_use_official_cards(self):
        players = {101168473: '베켄바워', 856212622: '요주아 키미히',
                   848020801: '크리스티아누 호날두', 877020801: '크리스티아누 호날두'}
        seasons = {'아이콘': (101,), '25챔': (856,), 'WS': (848,), 'UC': (877,)}
        with (patch.object(scout_card_compare.player_name_catalog, 'get', return_value=players),
              patch.object(scout_card_compare, '_season_codes', return_value=seasons)):
            for message, expected in (
                ('아이콘베켄vs25챔키미히', [(101168473, 8), (856212622, 8)]),
                ('너같으면 ws호날두 9카쓸래 아니면 uc8카쓸래', [(848020801, 9), (877020801, 8)]),
                ('ws호날두 9강 uc8강 뭐가 더 나아?', [(848020801, 9), (877020801, 8)]),
            ):
                self.assertTrue(scout_card_compare.comparison_question(message))
                self.assertEqual(scout_card_compare._card_refs(message)[0], expected)
            self.assertEqual(scout_card_compare.card_grade_followup('그럼 UC 9카',
                             [[848020801, 9, '호날두'], [877020801, 8, '호날두']]),
                             [(848020801, 9), (877020801, 9)])

    def test_community_trait_and_coach_questions_route_to_existing_sources(self):
        with (patch.object(scout_coach, 'patch_answer', return_value={'answer': '공식 공지'}) as patch_answer,
              patch.object(scout_coach, '_ask_model') as model):
            self.assertEqual(scout_coach.answer(None, None, '두심너프 해요?')['answer'], '공식 공지')
            self.assertEqual(patch_answer.call_args.args[1], {55})
            self.assertIn('능숙한 압박', scout_coach.answer(None, None, '볼란치 능압 어떤가여?')['answer'])
            self.assertIn('프레데터 + 파이터', scout_coach.answer(None, None, '센백 신특 뭐 달아?')['answer'])
            model.assert_not_called()

    def test_community_tactics_uses_playstyle_without_leaving_the_formation(self):
        with (patch.object(scout_tactics, '_archive', return_value=[]),
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer(None, None, '442 쓰루패스 위주 세팅좀')
            self.assertEqual(first['coach_tactics']['formation'], '4-4-2')
            self.assertIn('기회 만들기', first['answer'])
            second = scout_coach.answer(None, None, '그럼 뚝배기 몰빵은?', first['conversation'])
            self.assertEqual(second['tactics']['formation'], '4-4-2')
            model.assert_not_called()

    def test_community_shop_and_coupon_questions_preserve_the_units(self):
        with (patch.object(scout_coach, 'shop_answer', side_effect=lambda msg: {'answer': str(scout_shop._shop_budget(msg))}),
              patch.object(scout_coach, 'coupon_answer', return_value={'answer': '쿠폰'}) as coupon):
            self.assertEqual(scout_coach.answer(None, None, '피방 말고 50수쿠 수급처?')['answer'], '쿠폰')
            self.assertIn('PC방 말고 50% 수쿠', coupon.call_args.args[0])
            coupon.return_value = None
            for question, expected in (
                ('5만 현질하면 열쇠샵이랑 빠찡코 뭐가 나음?', ('KRW', 50_000)),
                ('5만 FC 현질로 생겼는데 뭘 삼?', ('FC', 50_000)),
                ('21000fc 정도 있는데 어디 쓰는 게 좋아요?', ('FC', 21_000)),
                ('70000fc 어디 쓰는게 베스트인가요?', ('FC', 70_000)),
                ('fc12000 개로는 뭐해야하나요', ('FC', 12_000)),
                ('5만 현질이랑 기존 5500fc는?', None),
                ('14900 패키지 현질 효율?', None),
            ):
                with self.subTest(question=question):
                    self.assertEqual(scout_coach.answer(None, None, question)['answer'], str(expected))

    def test_single_class_keeper_reuses_the_role_on_a_class_and_budget_followup(self):
        metadata = {841: {'image': '/25TOTS.png'}, 864: {'image': '/26TOTS.png'}}
        catalog = {'colors': [], 'defaults': []}
        with (patch.object(scout_card_compare, '_season_meta_map', return_value=metadata),
              patch.object(scout_attack_chat, 'comparison_colors', return_value=catalog),
              patch.object(scout_attacker, 'comparison_colors', return_value=catalog),
              patch.object(scout_attacker, '_recommend', return_value=([{'sp_id': 864000001}], False)) as recommend,
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer(None, None, '토츠 단일 키퍼 어케하나요?')
            self.assertIn('시즌을 한 가지', first['answer'])
            second = scout_coach.answer(None, None, '26토츠 30억 이하', first['conversation'])
            scope = second['attacker_recommendation']
        self.assertEqual((scope['position'], scope['season_label'], scope['budget_bp']), ('GK', '26토츠', '3000000000'))
        self.assertEqual(recommend.call_args.args[0], [0])
        self.assertEqual(recommend.call_args.args[-1]['season_id'], 864)
        model.assert_not_called()

    def test_linkup_winger_recommendation_and_bruno_replacement_alias(self):
        inter = {'id': 1006, 'name': '롬바르디아 FC'}
        catalog = {'colors': [inter], 'defaults': []}
        with (patch.object(scout_attacker, 'comparison_colors', return_value=catalog),
              patch.object(scout_attacker, '_recommend', return_value=([{'sp_id': 1}], False)) as recommend,
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer(None, None, '42211 인테르 우윙 연계좋은넘 누가 있을까요')
            second = scout_coach.answer(None, None, '50억', first['conversation'])
        self.assertEqual(second['attacker_recommendation']['position'], 'RW')
        self.assertEqual(second['attacker_recommendation']['focus'], '패스와 연계')
        self.assertEqual(recommend.call_args.args[0], [1006])
        model.assert_not_called()
        players = [{'name': '브루누 페르난데스', 'position': 'CAM'}, {'name': '주드 벨링엄', 'position': 'CM'}]
        self.assertTrue(scout_upgrade.upgrade_question('브페빼고싶은데 누구 쓸까요'))
        self.assertIs(scout_upgrade._target('브페빼고싶은데 누구 쓸까요', players, [], {}), players[0])

    def test_community_rule_questions_use_official_rules(self):
        with patch.object(scout_coach, '_ask_model') as model:
            for question, snippet in (
                ('22챔메냥 직강 8카에서 11카 도전할까?', '10→11강 3%'),
                ('현역 팀캐미가 선수 바꾸니까 왜 깨지나요?', '교체 후 적용 인원'),
                ('아이콘 백금인데 신특이 없으면 팀 맞추기 별로인가요?', '훈련코치 특성용'),
                ('두심 효과가 뭐야?', '민트색'),
                ('주앙페드루 묵히면 오를까요?', '체결가와 거래량'),
            ):
                with self.subTest(question=question):
                    reply = scout_coach.answer(None, None, question)
                    self.assertIn(snippet, reply['answer'])
                    self.assertTrue(reply['sources'])
            model.assert_not_called()

    def test_community_uncapitalized_season_comparison_and_kb_alias(self):
        catalog = {877224232: '니콜로 바렐라', 870224232: '니콜로 바렐라',
                   879196449: '주민규', 876196449: '주민규'}
        metadata = {877: {'image': '/UC.png'}, 870: {'image': '/SPT.png'},
                    879: {'image': '/26KB.png'}, 876: {'image': '/25KB.png'}}
        with (patch.object(scout_card_compare, '_season_meta_map', return_value=metadata),
              patch.object(scout_card_compare.player_name_catalog, 'get', return_value=catalog),
              patch.object(scout_coach, '_ask_model') as model):
            refs, note = scout_card_compare._card_refs('바렐라 uc랑 spt차이큰가요?')
            self.assertEqual(refs, [(877224232, 8), (870224232, 8)])
            self.assertIn('같은 8강 기준', note)
            self.assertEqual(scout_card_compare._card_refs('바렐라 uc 10카랑 spt 11카 차이')[0],
                             [(877224232, 10), (870224232, 11)])
            self.assertEqual(scout_card_compare.single_card_ref('kb주민규10카'), (879196449, 10))
            self.assertEqual(scout_card_compare.single_card_ref('25kb주민규10카'), (876196449, 10))
            model.assert_not_called()

    def test_market_order_shorthand_explains_the_side_without_inventing_a_cause(self):
        with patch.object(scout_coach, '_ask_model') as model:
            sale = scout_coach.answer(None, None, '26UP 페드루 네투 8카 왜 갑자기 하한쌓임?')
            buy = scout_coach.answer(None, None, '10카 상한가에 쌓이는 거 뭐야?')
            self.assertIn('하한가에 판매 주문', sale['answer'])
            self.assertIn('상한가에 구매 주문', buy['answer'])
            self.assertIn('거래와 주문 내역', sale['answer'])
            self.assertTrue(sale['sources'][0]['url'].endswith('5307'))
            model.assert_not_called()

    def test_compact_comparison_resolves_season_aliases_and_preserves_explicit_grades(self):
        catalog = {777000001: '마르코 반바스텐', 778000001: '마르코 반바스텐'}
        metadata = {777: {'image': '/24TS.png'}, 778: {'image': '/25UCL.png'}}

        def compare(message, *_args, confirmed_cards=None):
            cards, note = (confirmed_cards, None) if confirmed_cards else scout_card_compare._card_refs(message)
            self.assertIsNone(note)
            return {'answer': '비교', 'card_comparison': {'cards': [{'sp_id': sp_id, 'grade': grade} for sp_id, grade in cards]}}

        with (patch.object(scout_card_compare, '_season_meta_map', return_value=metadata),
              patch.object(scout_card_compare.player_name_catalog, 'get', return_value=catalog),
              patch.object(scout_coach, 'compare_cards', side_effect=compare),
              patch.object(scout_coach, '_ask_model') as model):
            for question in ('24토츠 반바금카vs25챔 반바 은카', '24토츠 반바 금카랑25챔스 반바 은카 뭐 씀?'):
                with self.subTest(question=question):
                    first = scout_coach.answer(None, None, question)
                    again = scout_coach.answer(None, None, '그럼 둘다 10카?', first['conversation'])
                    self.assertEqual([card['grade'] for card in first['card_comparison']['cards']], [8, 5])
                    self.assertEqual(again['card_comparison']['cards'],
                                     [{'sp_id': 777000001, 'grade': 10}, {'sp_id': 778000001, 'grade': 10}])
            model.assert_not_called()

    def test_new_shop_or_training_question_ignores_earlier_card_comparison(self):
        prior = scout_coach._store({'compare_question': '26FSL 호돈 8카 vs UC 카카 8카', 'compare_cards': [1, 2]})
        with (patch.object(scout_coach, 'shop_answer', side_effect=lambda msg: {'answer': str(scout_shop._shop_budget(msg))}),
              patch.object(scout_training, 'training_coach_usages', side_effect=lambda slots: dict.fromkeys(slots)),
              patch.object(scout_coach, '_ask_model') as model,
              patch.object(scout_coach, 'compare_cards') as compare):
            shop = scout_coach.answer(None, None, '5500fc로 뭐삼?', prior)
            training = scout_coach.answer(None, None, '요즘 수미훈코 뭐 씀?', prior)
            rules = scout_coach.answer(None, None, '키퍼 집훈 속가 어케 찍음?', prior)
            self.assertEqual(shop['answer'], "('FC', 5500)")
            self.assertEqual(scout_coach._load(training['conversation'])['training_coach']['position'], 'DM')
            self.assertIn('GK 반응속도', rules['answer'])
            self.assertIn('n4ArticleSN=5511', rules['sources'][0]['url'])
            compare.assert_not_called()
            model.assert_not_called()

    def test_community_season_list_resolves_a_shared_player_and_uses_reference_grade(self):
        catalog = {777000001: '디에고 포를란', 778000001: '디에고 포를란'}
        metadata = {777: {'image': '/WG.png'}, 778: {'image': '/DR.png'}}
        question = '포를란 대장시즌 wg,dr 뭐가 나음?'
        with (patch.object(scout_card_compare, '_season_meta_map', return_value=metadata),
              patch.object(scout_card_compare.player_name_catalog, 'get', return_value=catalog),
              patch.object(scout_coach, '_ask_model') as model):
            refs, note = scout_card_compare._card_refs(question)
            self.assertEqual(refs, [(777000001, 8), (778000001, 8)])
            self.assertIn('같은 8강 기준', note)
            refined = scout_card_compare.refine_comparison(question, '10카')
            self.assertEqual(scout_card_compare._card_refs(refined)[0], [(777000001, 10), (778000001, 10)])
            self.assertFalse(scout_card_compare.comparison_question('CAM, CM 중에 뭐 씀?'))
            model.assert_not_called()

    def test_formation_and_crossing_shorthand_keep_distinct_intents(self):
        with patch.object(scout_coach, '_ask_model') as model:
            result = scout_coach.answer(None, None, '4141이랑 4123 뭐가 나음?')
            self.assertIn('4-1-4-1', result['answer'])
            self.assertIn('4-1-2-3', result['answer'])
            crossing = scout_coach.answer(None, None, '4222 뚝배기 세팅 어케함?')
            self.assertEqual(crossing['tactics']['formation'], '4-2-2-2')
            model.assert_not_called()

    def test_whole_squad_is_not_silently_reinterpreted_as_attack_only(self):
        with (patch.object(scout_coach, 'start_search') as search, patch.object(scout_coach, '_ask_model') as model,
              patch('app.services.scout_squad_chat.affiliation_colors', return_value=[]),
              patch('app.services.scout_squad_chat.recommend_team_squad', return_value=(None, '선발 11명 후보를 확인해주세요.'))):
            team = scout_coach.answer(None, None, '4123 100억 팀갈 추천')
            self.assertNotIn('공격진', team['answer'])
            self.assertTrue(team['conversation'])
            search.assert_not_called()
            model.assert_not_called()

    def test_attack_shorthand_keeps_formation_budget_and_trait_priority(self):
        with (patch('app.services.scout_attack_chat.comparison_colors', return_value={'colors': [], 'defaults': []}),
              patch.object(scout_coach, 'start_search', return_value={'id': 'pending'}) as search,
              patch.object(scout_coach, '_ask_model') as model):
            scout_coach.answer(None, None, '4123 금카 공격진 100억 이하, 전체 팀컬러에서 스스트릭 우선으로 짜줘')
            self.assertEqual(search.call_args.kwargs['formation'], '4-1-2-3')
            self.assertEqual(search.call_args.kwargs['budget'], 10_000_000_000)
            self.assertEqual(search.call_args.kwargs['trait_codes'], [63, 65])
            model.assert_not_called()

    def test_named_budget_and_pair_alone_searches_all_team_colors(self):
        questions = ('400억 두심스스', '구단가치400억이면 두심스스를 쓴다면 어디가 효율이 제일좋아?')
        with (patch('app.services.scout_attack_chat.comparison_colors', return_value={'colors': [], 'defaults': []}),
              patch.object(scout_coach, 'start_search', return_value={'id': 'pending'}) as search,
              patch.object(scout_coach, '_ask_model') as model):
            for q in questions:
                reply = scout_coach.answer(None, None, q)
                self.assertIn('attack_search', reply)
                self.assertEqual(search.call_args.kwargs['squad_budget'], 40_000_000_000)
                self.assertEqual(search.call_args.kwargs['budget'], 16_000_000_000)
                self.assertEqual(search.call_args.kwargs['trait_codes'], [55, 63])
            model.assert_not_called()

    def test_my_defensive_midfield_shorthand_selects_only_the_defensive_slot(self):
        players = [{'position': position, 'lineup_role': 'starter', 'sp_id': sp_id, 'name': name, 'grade': 10}
                   for sp_id, position, name in ((1, 'CDM', '선수 가'), (2, 'CAM', '선수 나'))]
        with (patch.object(scout_coach, 'get_public_feed', return_value={'players': players}),
              patch.object(scout_upgrade, 'named_affiliation', return_value=None),
              patch.object(scout_coach, '_recommend', return_value={'grade_range': (8, 10), 'candidates': []}) as recommend):
            scout_coach.answer('my-feed', None, '내 볼란치 뭐 씀 30억')
        self.assertEqual(recommend.call_args.args[0]['position'], 'CDM')
        self.assertEqual(recommend.call_args.args[0]['budget'], 3_000_000_000)
