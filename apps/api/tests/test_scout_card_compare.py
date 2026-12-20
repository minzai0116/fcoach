from unittest import TestCase
from unittest.mock import patch

from app.services import scout_card_compare as compare
from app.services.scout_price import format_bp
from app.services.scout_review import build_review


class ScoutCardCompareTest(TestCase):
    def setUp(self):
        self.ranker_usage = self.enterContext(patch.object(compare, 'card_ranker_appearances', return_value=None))

    def test_striker_and_cam_comparison_uses_attack_metrics_without_an_explicit_role(self):
        stats = compare.FOCUS_STATS['striker_overview'][1]
        cards = [{'sp_id': key, 'name': name, 'salary': 33, 'overall': 141, 'grade': 9, 'season_code': 'UC',
                  'bp': '1000000000', 'summary': [], 'profile': {}, 'positions': {position: 141},
                  'gold_traits': [], 'color_ids': [], 'attributes': dict.fromkeys(stats, 140)}
                 for key, name, position in ((1, '호나우두', 'ST'), (2, '카카', 'CAM'))]
        with (patch.object(compare, '_card_refs', return_value=([(1, 9), (2, 9)], None)),
              patch.object(compare, '_card', side_effect=lambda key, grade: cards[key-1])):
            result = compare.compare_cards('wg호돈 8카 uc카카 9카 중 추천', {}, None)
        self.assertEqual(result['card_comparison']['focus'], '공격수 종합')
        self.assertIn('골 결정력', [row['label'] for row in result['card_comparison']['metrics']])

    def test_general_attackers_show_both_roles_and_explicit_finishing_has_a_reason(self):
        stats = compare.FOCUS_STATS['striker_overview'][1]
        cards = [
            {'sp_id': index, 'name': name, 'salary': 33, 'overall': 141, 'grade': 10, 'season_code': season,
             'bp': bp, 'summary': [], 'profile': {}, 'positions': {'ST': 141}, 'gold_traits': [], 'color_ids': [],
             'attributes': dict(zip(stats, values))}
            for index, name, season, bp, values in (
                (1, '호나우두', '26FSL', '9450000000', (147, 145, 148, 147, 147, 131, 124, 142)),
                (2, '카카', 'UC', '7460000000', (140, 143, 148, 151, 151, 143, 143, 141)))
        ]
        question = '26FSL 호돈 10강 vs UC 카카 10강, 공격수로 비교해줘'
        tiki = {'play_style': {'status': 'available', 'id': 'tiki', 'evidence': [{'label': '짧은 패스 비중', 'value': .753}]}}
        conversion = {'id': 'shooting:box_inside', 'label': '박스 안 득점 전환율', 'mine': {'value': .30}, 'reference': {'value': .42}}
        weakness = {'ranker': {'by_group': {'shooting': {'weaknesses': [conversion]}}}}
        with (patch.object(compare, '_card_refs', return_value=([(1, 10), (2, 10)], None)),
              patch.object(compare, '_card', side_effect=lambda spid, grade: cards[spid - 1])):
            overview = compare.compare_cards(question, {}, None, model_focus='finish')
            link_play = compare.compare_cards(question, tiki, None)
            need_goals = compare.compare_cards(question, {**tiki, **weakness}, None)
            finishing = compare.compare_cards(question + '. 골 결정력과 마무리를 우선해줘.', tiki, None)
        self.assertEqual(overview['card_comparison']['focus'], '공격수 종합')
        self.assertEqual(overview['card_comparison']['preferred'], 1)
        self.assertIn('UC 카카 10강을 추천', overview['card_comparison']['personal_pick'])
        self.assertNotIn('75.3%', link_play['card_comparison']['personal_pick'])
        self.assertTrue(link_play['card_comparison']['personal_pick'].startswith('UC 카카 10강을 추천'))
        self.assertIn('기준가가 19억 9천만 BP 낮아요.', link_play['card_comparison']['personal_pick'])
        self.assertIn('UC 카카 10강을 추천', link_play['card_comparison']['personal_pick'])
        self.assertIn('득점 전환율(30.0%)', need_goals['card_comparison']['personal_pick'])
        self.assertIn('골 결정력 147 대 140', need_goals['card_comparison']['personal_pick'])
        self.assertIn('호돈 · 박스 마무리(골 결정력 147 대 140)', overview['answer'])
        self.assertIn('카카 · 침투(속력 151 대 147), 연계(시야 143 대 124)', overview['answer'])
        self.assertEqual(finishing['card_comparison']['preferred'], 0)
        self.assertIn('질문에서 요청한 마무리', finishing['answer'])
        self.assertIn('26FSL 호나우두 10강을 추천', finishing['card_comparison']['personal_pick'])

    def test_joins_official_ids_and_preserves_mixed_grades(self):
        rows = {100192181: '마르코 반바스텐', 868192181: '마르코 반바스텐',
                850037576: '호나우두', 868037576: '호나우두', 877138449: '카카'}
        seasons = {'모먼트': (100,), 'ICONTM': (100,), 'FSL': (850, 868), '26FSL': (868,), 'UC': (877,)}
        with (patch.object(compare.player_name_catalog, 'get', return_value=rows), patch.object(compare, '_season_codes', return_value=seasons)):
            self.assertEqual(compare._card_refs('반바를 쓰고 싶은데 모먼트 금카 vs FSL 10카 중 뭐가 나을까요?')[0],
                             [(100192181, 8), (868192181, 10)])
            cards, note = compare._card_refs('모먼트 반바랑 FSL 반바 10카 중 뭐가 나아?')
            self.assertEqual(cards, [(100192181, 10), (868192181, 10)])
            self.assertIn('같은 기준', note)
            self.assertEqual(compare._card_refs('모먼트반바8강 vs FSL반바10카')[0], [(100192181, 8), (868192181, 10)])
            self.assertIn('25FSL', compare._card_refs('FSL 호돈 vs UC 카카')[1])
            refined = compare.refine_comparison('FSL 호돈 vs UC 카카', '26FSL 10강')
            self.assertEqual(compare._card_refs(refined)[0], [(868037576, 10), (877138449, 10)])

    def test_name_lookup_only_checks_boundaries_for_possible_matches(self):
        rows = {i: '선수 이름' + str(i) for i in range(500)}
        rows.update({501: '이케르 카시야스', 502: '박지성'})
        with patch.object(compare.re, 'search', wraps=compare.re.search) as search:
            self.assertEqual(compare._find_ids('카시야스로 비교', rows), [])
            search.assert_called_once()
            search.reset_mock()
            self.assertEqual(compare._find_ids('카시야스를 비교', rows), [501])
            search.assert_called_once()
            self.assertEqual(compare._find_ids('박지성을 비교', rows), [502])

    def test_up_resolves_to_26up_even_when_the_older_up_season_exists(self):
        meta = {246: {'image': '/UP.png'}, 878: {'image': '/26UP.png'}, 868: {'image': '/26FSL.png'}}
        rows = {868230025: '보비 찰턴', 878243014: '브라이언 음뵈모', 246001001: '레거시 선수'}
        message = '맨유 좌윙 크로스싸개 10카 fsl찰턴 vs up음뵈모'
        with (patch.object(compare, '_season_meta_map', return_value=meta),
              patch.object(compare.player_name_catalog, 'get', return_value=rows)):
            refs, note = compare._card_refs(message)
            self.assertEqual(refs, [(868230025, 10), (878243014, 10)])
            self.assertIn('두 카드에 같은 기준', note)
            self.assertEqual(compare._card_refs(message.replace('up음뵈모', '26UP 음뵈모'))[0], refs)
            self.assertEqual(compare.single_card_ref('구 UP 레거시 선수 10카'), (246001001, 10))

    def test_evo_season_aliases_apply_to_other_players_and_grade_followup(self):
        meta = {
            881: {'image': '/dr.png', 'name': 'DR (Derby Rivals)'},
            885: {'image': '/evo_ep.png', 'name': 'EVO-EP (EVO-Energetic Player)'},
            886: {'image': '/evo_cu.png', 'name': 'EVO-CU (EVO-Champions of Europe)'},
        }
        players = {881005479: '카시야스', 886005479: '카시야스', 885000001: '홍길동', 886000001: '홍길동'}
        with (patch.object(compare, '_season_meta_map', return_value=meta),
              patch.object(compare.player_name_catalog, 'get', return_value=players)):
            for left, right in [('dr', 'ecu'), ('derby rivals', 'evo-cu'), ('더비라이벌', '에보씨유')]:
                self.assertEqual(compare._card_refs(f'{left} 카시야스 11카 vs {right} 카시야스 11카')[0],
                                 [(881005479, 11), (886005479, 11)])
            self.assertEqual(compare._card_refs('에보이피 홍길동 8카 vs evo-cu 홍길동 11카')[0], [(885000001, 8), (886000001, 11)])
            original = '카시야스 dr 시즌과 ecu 시즌 비교'
            self.assertEqual(compare._card_refs(compare.refine_comparison(original, '11카야'))[0],
                             [(881005479, 11), (886005479, 11)])
            with_lineups = ('카시야스 DR 시즌이랑 ecu 시즌이랑 비교하면 뭐가 더 나을까 '
                            'DR시즌은 ptg쿠쿠레야+23챔 카르바할 11카, ecu 시즌은 dp쿠쿠레야+ecu멘디 11카')
            refs, note = compare._card_refs(with_lineups)
            self.assertEqual(refs, [(881005479, 8), (886005479, 8)])
            self.assertIn('같은 8강 기준', note)
            self.assertEqual(compare._card_refs(compare.refine_comparison(with_lineups, '11카야'))[0],
                             [(881005479, 11), (886005479, 11)])
            self.assertEqual(compare._card_refs('dr8카보다 ecu9카가 더 나을까?', 881005479)[0],
                             [(881005479, 8), (886005479, 9)])

    def test_wrong_team_never_gets_a_recommendation_badge(self):
        cards = [
            {'sp_id': i, 'name': str(i), 'salary': 29 + i, 'overall': 140, 'grade': 8, 'season_code': str(i),
             'bp': str(i * 100), 'url': 'https://fconline.nexon.com', 'summary': [], 'profile': {},
             'positions': {'ST': 140}, 'gold_traits': [], 'color_ids': [1],
             'attributes': {'골 결정력': 143 + i, '위치 선정': 142, '슛 파워': 141, '침착성': 140}}
            for i in (1, 2)
        ]
        profile = {'players': [{'sp_id': 9, 'grade': 8, 'position': 'LS', 'name': '선발 공격수', 'appearances': 12,
                               'metrics': {'finishing': {'label': '득점 전환율', 'success': 3, 'trials': 12, 'value': .25}}}]}
        feed = {'team_colors': [{'id': 2, 'name': '레알 마드리드', 'category': 'affiliation', 'players': 11}]}
        sample = {'date': '2026-11-24', 'appearances': 1875}
        self.ranker_usage.side_effect = {1: sample, 2: None}.get
        with (patch.object(compare, 'affiliation_colors', return_value=feed['team_colors']),
              patch.object(compare, '_card_refs', return_value=([(1, 8), (2, 8)], None)),
              patch.object(compare, '_card', side_effect=lambda i, g: cards[i-1])):
            plain = compare.compare_cards('모먼트 vs FSL', profile, feed)
            result = compare.compare_cards('모먼트 vs FSL 내 팀컬러 유지', profile, feed)['card_comparison']
        self.assertEqual(plain['card_comparison']['team_colors'], [])
        self.assertNotIn('선발 공격수', plain['answer'])
        self.assertIsNone(result['preferred'])
        self.assertEqual(result['team_colors'][0]['eligible'], [False, False])
        self.assertNotIn('record', result)
        self.assertEqual(result['ranker_usage'], [sample, None])

    def test_named_team_scopes_eligibility_and_price_uses_question_names(self):
        cards = [
            {'sp_id': spid, 'name': name, 'salary': salary, 'overall': 140, 'grade': 11, 'season_code': season,
             'bp': price, 'url': 'https://fconline.nexon.com', 'summary': [], 'profile': {},
             'positions': {'ST': 140}, 'gold_traits': [], 'color_ids': colors,
             'attributes': {'속력': pace, '가속력': pace, '위치 선정': pace, '골 결정력': 143}}
            for spid, name, salary, season, price, colors, pace in (
                (852233731, '알렉산데르 이사크', 29, 'FAC', '2590000000', [1001, 40779], 141),
                (845049369, '페르난도 토레스', 30, 'CH', '2310000000', [1001, 2], 145))
        ]
        features = [{'id': 40779, 'name': '26-27 리버풀'}, {'id': 40186, 'name': '리버풀 엠버서더'},
                    {'id': 2, 'name': '26-27 레알 마드리드'}]
        feed = {'team_colors': [{'id': 1002, 'name': '레알 마드리드', 'category': 'affiliation', 'players': 11}]}
        refs = [(card['sp_id'], card['grade']) for card in cards]
        with (patch.object(compare, '_card_refs', return_value=(refs, None)),
              patch.object(compare, '_card', side_effect=lambda spid, grade: next(c for c in cards if c['sp_id'] == spid)),
              patch.object(compare, 'affiliation_colors', return_value=[{'id': 1001, 'name': '리버풀'}]),
              patch.object(compare, 'feature_colors', return_value=features)):
            reply = compare.compare_cards('리버풀 투톱 FAC 이삭 11강 vs CH 토레스 11강 침투 비교', {}, feed)
        result = reply['card_comparison']
        self.assertEqual(result['team_color_scope'], '리버풀')
        self.assertEqual([(color['name'], color['eligible']) for color in result['team_colors']], [
            ('리버풀', [True, True]), ('26-27 리버풀', [True, False]), ('리버풀 엠버서더', [False, False]),
        ])
        self.assertIn('이삭 기준가는 토레스보다 2억 8천만 BP 높아요.', reply['answer'])
        self.assertEqual(result['preferred'], 1)

    def test_brazil_pair_and_short_player_name_use_verified_card_context(self):
        kaka, thiago, ronaldo, pele = 877138449, 866275771, 100037576, 100190043
        catalog = {kaka: '카카', thiago: '이고르 치아구', ronaldo: '호나우두', pele: '펠레',
                   37576: '호나우두', 190043: '펠레'}
        affiliations = [{'id': 30018, 'name': 'TOTS'}, {'id': 2003, 'name': '브라질'}, {'id': 2036, 'name': '가나'}]
        feed = {'team_colors': [{'id': 30018, 'name': 'TOTS', 'category': 'affiliation', 'players': 11}]}
        questions = ('호돈 펠레 투톱을 쓰다가, 펠레보다 지쿠가 좋았습니다. 크로스 마무리와 지공 침투도 함께 즐기는데 '
                     '호돈 짝으로 누가 나을까요? UC 카카 금카 vs. 26TOTS 치아구 금카 중 추천해줘.')

        def candidate(sp_id, grade):
            return {'sp_id': sp_id, 'grade': grade, 'name': catalog[sp_id], 'salary': 31, 'overall': 139,
                    'season_code': 'UC' if sp_id == kaka else '26TOTS', 'bp': '1180000000',
                    'summary': [], 'profile': {}, 'positions': {'ST': 139}, 'gold_traits': [],
                    'color_ids': [2003] if sp_id == kaka else [2003, 30018],
                    'attributes': {label: 140 for label in compare.FOCUS_STATS['cross_and_runs'][1]}}

        def reference(sp_id, grade):
            self.assertIn(sp_id, (ronaldo, pele))
            self.assertEqual(grade, 1)
            return {'nation': '브라질', 'color_ids': [2003]}

        with (patch.object(compare, '_season_codes', return_value={'UC': (877,), '26TOTS': (866,)}),
              patch.object(compare.player_name_catalog, 'get', return_value=catalog),
              patch.object(compare, '_card', side_effect=candidate),
              patch.object(compare, 'card_ability', side_effect=reference),
              patch.object(compare, 'affiliation_colors', return_value=affiliations),
              patch.object(compare, 'feature_colors', return_value=[{'id': 4, 'name': '브라질 듀오'}])):
            reply = compare.compare_cards(questions, {}, feed)
        result = reply['card_comparison']
        self.assertEqual([card['sp_id'] for card in result['cards']], [kaka, thiago])
        self.assertEqual(result['team_color_scope'], '브라질')
        self.assertEqual(result['team_colors'][0]['eligible'], [True, True])
        self.assertEqual(result['focus'], '크로스 마무리·침투')
        self.assertIn('공통 국적인 브라질', reply['answer'])
        self.assertIsNone(compare._match_affiliation('누가 나을까요? 26TOTS 치아구', affiliations))
        self.assertEqual(compare._match_affiliation('TOTS 팀컬러로 추천해줘', affiliations)['name'], 'TOTS')

    def test_ambiguous_short_name_stays_ambiguous_inside_a_season(self):
        catalog = {877138449: '카카', 866275771: '이고르 치아구', 866000002: '가상 치아구'}
        with (patch.object(compare, '_season_codes', return_value={'UC': (877,), '26TOTS': (866,)}),
              patch.object(compare.player_name_catalog, 'get', return_value=catalog)):
            cards, note = compare._card_refs('UC 카카 금카 vs 26TOTS 치아구 금카')
        self.assertEqual(cards, [])
        self.assertIn('가상 치아구', note)
        self.assertIn('이고르 치아구', note)

    def test_partner_name_cannot_be_mistaken_for_a_second_candidate(self):
        question = '26FSL 호돈 vs UC 카카 음바페 짝으로 쓰려고하는데 어느게 더 성능적으로 좋을까요? 둘다 금카'
        catalog = {868037576: '호나우두', 877138449: '카카', 877231747: '킬리안 음바페'}
        attrs = {'짧은 패스': 134, '시야': 139, '볼 컨트롤': 137, '골 결정력': 136, '위치 선정': 139}

        def resolve(sp_id, grade):
            name = catalog[sp_id]
            shot = name == '호나우두'
            return {'sp_id': sp_id, 'grade': grade, 'name': name, 'salary': 33, 'overall': 139,
                    'season_code': '26FSL' if shot else 'UC', 'bp': None, 'summary': [], 'profile': {},
                    'positions': {'ST' if shot else 'CAM': 139}, 'gold_traits': [], 'color_ids': [],
                    'attributes': {**attrs, **({'골 결정력': 143, '위치 선정': 141, '시야': 120} if shot else {})}}

        with (patch.object(compare, '_season_codes', return_value={'26FSL': (868,), 'UC': (877,)}),
              patch.object(compare.player_name_catalog, 'get', return_value=catalog),
              patch.object(compare, '_card', side_effect=resolve)):
            reply = compare.compare_cards(question, {}, None)
        self.assertEqual(reply['card_comparison']['focus'], '투톱 역할')
        self.assertIsNone(reply['card_comparison']['preferred'])
        self.assertIn('킬리안 음바페의 뒷공간 침투에', reply['answer'])
        self.assertIn('카카 쪽', reply['answer'])
        self.assertIn('호돈 쪽', reply['answer'])
        self.assertNotIn('한쪽만 적은', reply['answer'])

    def test_price_units_preserve_exact_value(self):
        for price, expected in [(24 * 10**8, '24억 BP'), (280_000_000, '2억 8천만 BP'),
                                (1_050_012_345_678, '1조 500억 1,234만 5,678 BP'), (0, '0 BP')]:
            self.assertEqual(format_bp(price), expected)

    def test_review_only_picks_ranker_plans_from_the_actual_sample(self):
        passing = {'id': 'pass', 'label': '패스 성공률', 'mine': {'value': .62, 'unit': 'rate'},
                   'reference': {'value': .78, 'unit': 'rate'}}
        plan = {'metric_id': 'pass', 'title': '패스 연결', 'comparison': passing, 'play': '지원 선수에게 연결'}
        profile = {'ranker': {'advice': [plan], 'strengths': [], 'weaknesses': [passing], 'ranker_count': 20}}
        answer, review = build_review(profile, 'unknown_or_invented')
        self.assertEqual(review['priority'], plan)
        self.assertIn('62.0%', answer)
        self.assertIn('78.0%', answer)
        self.assertIsNone(build_review({}, None)[1])
