import unittest
from unittest.mock import patch

from app.services import scout_coach, scout_group_compare as group, scout_training, scout_personal, scout_squad
from app.services.scout_attack_chat import parse_budget, position_trait_rules
from app.services.scout_price import budget_clause
from app.services.scout_review import topic_review


class AnswerQualityTest(unittest.TestCase):
    def test_carried_budget_is_exact_even_for_exclusive_and_fractional_limits(self):
        for amount in (999_999_999, 500_050_000, 5_000_000_001):
            self.assertEqual(parse_budget(budget_clause(amount)), amount)

    def test_fixed_player_is_unchanged_when_only_partner_role_and_grade_change(self):
        fixed = group.Candidate('크레스포', (868000001,), 10, True, 'ST')
        partners = [[fixed, group.Candidate('카카', (877000002,), 9, True, 'CF')]]
        with patch.object(group.player_name_catalog, 'get', return_value={}):
            result = group.comparison_edit('그럼 11카 기준 공미에 누가 적합해', partners, fixed_partner=True)
        self.assertEqual(result[0][0], fixed)
        self.assertEqual((result[0][1].grade, result[0][1].position), (11, 'CAM'))

    def test_relisted_candidates_keep_season_grade_and_only_replace_explicit_limits(self):
        players = {861037576: '호나우두', 877138449: '카카', 881007514: '안드리 셰우첸코'}
        seasons = {'WG': (861,), 'UC': (877,), 'DR': (881,)}

        def ability(card, grade):
            return {'sp_id': card, 'grade': grade, 'name': players[card], 'season_code': next(
                code for code, ids in seasons.items() if card // 1_000_000 in ids), 'positions': {'ST': 140},
                'bp': '1000000000', 'salary': 30, 'color_ids': [7],
                'attributes': {'골 결정력': 140, '속력': 142, '위치 선정': 140, '침착성': 140}}

        with (patch.object(group.player_name_catalog, 'get', return_value=players),
              patch.object(group, '_season_codes', return_value=seasons),
              patch.object(group, '_card', side_effect=ability),
              patch.object(group, 'affiliation_colors', return_value=[{'id': 7, 'name': '밀라노 FC'}]),
              patch.object(group, 'indexed_cards', return_value=[])):
            first = scout_coach.answer(None, None, '밀란 예산 100억 이하, 급여 65 이하, wg호돈 8카 vs uc카카 9카')
            listed = scout_coach.answer(None, None, 'dr셰우 wg호돈 uc카카 중 밀란 투톱 추천', first['conversation'])
            changed = scout_coach.answer(None, None, '예산 50억 이하, dr셰우 wg호돈 uc카카 중 밀란 투톱 추천', listed['conversation'])
        for reply in (listed, changed):
            cards = [card for option in reply['group_comparison']['options'] for card in option['cards']]
            self.assertTrue(cards)
            self.assertEqual({card['grade'] for card in cards if card['name'] == '카카'}, {9})
            self.assertIn('급여 65 이하', ' '.join(reply['group_comparison']['scope']))
        self.assertIn('예산 50억 BP 이하', changed['group_comparison']['scope'])
        self.assertNotIn('예산 100억 BP 이하', changed['group_comparison']['scope'])

    def test_role_and_shared_grade_followup_compares_the_previous_players(self):
        first = {'answer': '비교', 'card_comparison': {'cards': [
            {'sp_id': 878244206, 'grade': 8, 'name': '마테우스 쿠냐'},
            {'sp_id': 877054050, 'grade': 8, 'name': '웨인 루니'}]}}
        with (patch.object(scout_coach, 'compare_cards', return_value=first),
              patch.object(group.player_name_catalog, 'get', return_value={878244206: '마테우스 쿠냐', 877054050: '웨인 루니'}),
              patch.object(group, '_season_codes', return_value={'26UP': (878,), 'UC': (877,)}),
              patch.object(group, 'affiliation_colors', return_value=[{'id': 1005, 'name': '맨체스터 유나이티드'}]),
              patch.object(scout_coach, 'compare_groups', return_value=({'answer': '기존 두 선수 11강 비교'}, [])) as compare,
              patch.object(scout_coach, 'attacker_answer', side_effect=AssertionError('새 선수 검색 아님'))):
            original = scout_coach.answer(None, None, '26up쿠냐 vs uc루니')
            followup = scout_coach.answer(None, None, '11카 기준 맨유 공미에 누가 적합해', original['conversation'])
        cards = [card for row in compare.call_args.args[1] for card in row]
        self.assertEqual([(c.ids[0], c.grade, c.position) for c in cards], [(878244206, 11, 'CAM'), (877054050, 11, 'CAM')])
        self.assertIn('11강 비교', followup['answer'])

    def test_personal_training_recommends_combinations_for_actual_starters(self):
        snapshot = {'formation': '4-2-2-2', 'source_url': 'https://fconline.nexon.com/example', 'team_tactics': [],
                    'players': [{'sp_id': 870000001, 'grade': 8, 'name': '선발 공격수', 'position': 'LS', 'lineup_role': 'starter'},
                                {'sp_id': 870000002, 'grade': 10, 'name': '선발 수미', 'position': 'LDM', 'lineup_role': 'starter'}]}
        key = scout_coach._store({'feed_id': 'f', 'formation': '4-2-2-2', 'play_style': {'status': 'available', 'id': 'tiki'}})
        with (patch.object(scout_coach, 'get_public_feed', return_value=snapshot),
              patch.object(scout_training, 'training_coach_usages', return_value={}),
              patch.object(scout_training, 'published_gold_traits', return_value={870000001: [{'code': 52}], 870000002: [{'code': 55}]}),
              patch.object(scout_coach, '_ask_model', side_effect=AssertionError('정해진 데이터로 추천'))):
            reply = scout_coach.answer('f', None, '플레이스타일에 맞는 특성 및 훈련코치 알려줘', analysis_key=key)
        self.assertIn('LS 선발 공격수', reply['answer'])
        self.assertIn('LDM 선발 수미', reply['answer'])
        self.assertIn('추천 ·', reply['answer'])
        self.assertIn('신규 특성 방향', reply['answer'])
        self.assertNotIn('구체적인 특성 이름을 알려주면', reply['answer'])

    def test_personal_tactics_and_formations_return_complete_plans_and_keep_shape_on_followup(self):
        key = scout_coach._store({'formation': '4-2-2-2', 'play_style': {'status': 'available', 'id': 'tiki'}})
        with patch.object(scout_coach, '_ask_model', side_effect=AssertionError('분석 기반 추천')):
            for question in ('팀 전술 및 개인 전술 알려줘', '내 스타일에 맞는 포메이션 추천'):
                with self.subTest(question=question):
                    reply = scout_coach.answer(None, None, question, analysis_key=key)
                    plan = reply['coach_tactics']
                    self.assertGreaterEqual(len(plan['settings']), 7)
                    self.assertGreaterEqual(len(plan['personal']), 3)
                    self.assertIn('코치 제안', plan['selection_reason'])
                    followup = scout_coach.answer(None, None, '그럼 크로스 위주로는?', reply['conversation'])
                    self.assertEqual(followup['tactics']['formation'], plan['formation'])
                    complete = scout_coach.answer(None, None, '팀 전술 및 개인 전술 알려줘', followup['conversation'])
                    self.assertEqual(complete['coach_tactics']['formation'], plan['formation'])
                    self.assertIn('측면 크로스', complete['coach_tactics']['selection_reason'])
        missing = scout_personal.personal_advice('formation', {}, '포메이션 추천해줘')
        self.assertIn('침투·크로스·짧은 패스', missing['answer'])

    def test_missing_coaching_topic_never_silently_answers_another_topic(self):
        metric = {'id': 'passing:overall', 'label': '패스 성공률', 'mine': {'value': .7, 'unit': 'rate'},
                  'reference': {'value': .8, 'unit': 'rate'}}
        profile = {'ranker': {'advice': [{'metric_id': 'discipline:offside', 'title': '파울·오프사이드 줄이기', 'play': '수비 라인 확인'}],
                              'strengths': [], 'weaknesses': [], 'by_group': {'passing': {'weaknesses': [metric]}}}}
        text, review = topic_review(profile, '패스 연결')
        self.assertEqual(review['priority']['title'], '패스 연결')
        self.assertEqual(review['priority']['comparison'], metric)
        self.assertIn('지원 선수', review['priority']['play'])
        text, review = topic_review({'ranker': {}}, '패스 연결')
        self.assertIsNone(review)
        self.assertIn('패스 연결', text)
        self.assertIn('전술에서 확인할 것', text)
        self.assertNotIn('오프사이드', text)

    def test_squad_calculation_explanation_keeps_the_board(self):
        state = {'squad_builder': {'settings': {'budget': 4_000_000_000}, 'board': {'formation': '4-2-3-1'}}}
        key = scout_coach._store(state)
        reply = scout_coach.answer(None, None, '스쿼드 준거 팀케미랑 강화 능력치 반영한건가?', key)
        self.assertIn('강화 단계별 증가분을 반영', reply['answer'])
        self.assertIn('적응도는 더하지 않았', reply['answer'])
        self.assertEqual(scout_coach._load(reply['conversation']), state)

    def test_upgrade_overview_names_actual_players_and_targeted_budget_question(self):
        profile = {'players': [{'position': 'LM', 'name': '왼쪽 선수', 'metrics': {'pass': {
            'label': '패스 성공률', 'trend': 'lower', 'value': .6, 'unit': 'rate', 'success': 6, 'trials': 10}}}]}
        reply = scout_personal.personal_advice('overview', profile, '선수분석을 통해서 바꿀 선수 추천')
        self.assertIn('LM 왼쪽 선수', reply['answer'])
        self.assertIn('6/10회', reply['answer'])
        self.assertIn('LM 보강, 예산 30억', reply['answer'])

    def test_upgrade_uses_current_coaching_evidence_without_inventing_a_historical_decline(self):
        profile = {'ranker': {'advice': [{'players': [
            {'position': 'RB', 'name': '오른쪽 풀백', 'label': '태클 성공률', 'success': 21, 'trials': 48},
            {'position': 'RB', 'name': '오른쪽 풀백', 'label': '태클 성공률', 'success': 21, 'trials': 48}]}]}}
        reply = scout_personal.upgrade_overview(profile)
        self.assertIn('과거 비교 기록이 부족', reply)
        self.assertEqual(reply.count('RB 오른쪽 풀백'), 1)
        self.assertIn('21/48회', reply)
        self.assertIn('RB 보강, 예산 30억', reply)
        empty = scout_personal.upgrade_overview({})
        self.assertIn('이름이나 자리와 구매 예산', empty)

    def test_goalkeeper_intrinsic_traits_are_not_erased_or_given_field_traits(self):
        inherent, extra, _ = scout_squad._trait_setup({57, 60, 1}, 'GK', 'balanced', {})
        self.assertEqual(inherent, (57, 60))
        self.assertIsNone(extra)

    def test_ambiguous_pair_traits_asks_about_the_named_positions(self):
        rules, error = position_trait_rules('rs ls은 라브트릭 두심스스', {'LS': ('ST',), 'RS': ('ST',)})
        self.assertFalse(rules)
        self.assertIn('rs', error.lower())
        self.assertIn('ls', error.lower())
        self.assertIn('자리별', error)


if __name__ == '__main__':
    unittest.main()
