import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from app.services import scout_coach, scout_player_questions
from app.services.player_datacenter import _profile
from app.services.scout_notices import mentioned_traits, patch_notices


class ScoutCoachTest(unittest.TestCase):
    def test_market_watch_keeps_budget_for_position_followup(self):
        with patch.object(scout_coach, '_ask_model') as model:
            first = scout_coach.answer(None, None, '120억 이하로 코인으로 사놓을만한 선수를 알려줘')
            second = scout_coach.answer(None, None, '공격수중에', first['conversation'])
        self.assertIn('120억 BP 이하 공격수', second['answer'])
        self.assertIn('체결가와 거래량', second['answer'])
        model.assert_not_called()

    def test_ovr_asks_scope_then_uses_only_confirmed_bonus(self):
        card = {'sp_id': 881000001, 'name': '예시 공격수', 'season_code': 'DR',
                'positions': {'ST': 151}, 'grade_prices': {'8': '10000', '11': '50000'}}
        team = {'name': '레알 마드리드', 'id': 1018}
        with (patch.object(scout_player_questions, 'named_affiliation', return_value=team),
              patch.object(scout_player_questions, 'attack_cards', return_value={'cards': [card]}) as search):
            first = scout_coach.answer(None, None, '특성 팀캐미 포함 오버롤 157이상 공격수 두명 알려줘')
            self.assertIn('어떤 팀컬러 기준', first['answer'])
            search.assert_not_called()
            all_bonuses = scout_coach.answer(None, None, '모든 팀컬러', first['conversation'])
            self.assertIn('실제 발동 조합', all_bonuses['answer'])
            second = scout_coach.answer(None, None, '레알 팀컬러', all_bonuses['conversation'])
            self.assertIn('OVR 보너스', second['answer'])
            search.assert_not_called()
            last = scout_coach.answer(None, None, 'OVR +6', second['conversation'])
            self.assertIn('OVR 163', last['answer'])
            self.assertEqual(search.call_args.args[0], 1018)

    def test_numbered_candidate_reason_is_not_a_new_search(self):
        candidates = [{'ability': {'name': '티보 쿠르투아'}, 'grade': grade, 'relevant_traits': []} for grade in (8, 9)]
        key = scout_coach._store({'settings': {'feed_id': 'feed-1'}, 'result': {'candidates': candidates}})
        with (patch.object(scout_coach, '_ask_model', return_value=({'intent': 'change', 'emphasis': 'stats'}, {})),
              patch.object(scout_coach, '_explanation', return_value='둘째 선수 추천 근거') as explain,
              patch.object(scout_coach, '_recommend') as recommend):
            for message in ('2번 후보 티보 쿠르투아의 추천 이유를 알려줘.', '2번 후보 추천 이유'):
                with self.subTest(message=message):
                    reply = scout_coach.answer('feed-1', key, message)
                    self.assertEqual(reply['answer'], '둘째 선수 추천 근거')
                    self.assertIs(explain.call_args.args[0], candidates[1])
        recommend.assert_not_called()

    def test_review_question_keeps_the_selected_advice(self):
        profile = {'ranker': {'advice': [
            {'title': '슈팅 선택', 'metric_id': 'shooting', 'play': '한 번 더 확인'},
            {'title': '패스 연결', 'metric_id': 'passing', 'play': '지원 위치 확인'},
        ]}}
        key = scout_coach._store(profile)
        with (patch.object(scout_coach, '_ask_model', return_value=({'intent': 'review', 'review_metric': 'shooting'}, {})),
              patch.object(scout_coach, 'build_review', return_value=('답변', None)) as review):
            scout_coach.answer(None, None, '맞춤 코칭의 ‘패스 연결’ 제안이 나온 이유와 실천할 방법을 알려줘.', analysis_key=key)
        review.assert_called_once_with(profile, 'passing')

    def test_recommendation_explanation_mentions_budget_only_when_set(self):
        candidate = {'ability': {'name': '후보'}, 'price': {'bp': '200000000'}, 'salary_delta': 1,
                     'focus_stats': [{'label': '드리블', 'current': 145, 'candidate': 150, 'delta': 5}],
                     'tradeoffs': [], 'relevant_traits': [], 'grade': 8}
        with patch.object(scout_coach, '_record', return_value=None):
            automatic = scout_coach._explanation(candidate, {'budget': None}, 'stats')
            with_budget = scout_coach._explanation(candidate, {'budget': 300000000}, 'stats')
        self.assertIn('시세는 2억 BP', automatic)
        self.assertNotIn('구매 예산', automatic)
        self.assertIn('구매 예산 이내', with_budget)

    def test_both_grade_retains_compared_card_ids_and_context(self):
        question = '26FSL 호돈 8강 vs UC 카카 8강, 음바페 짝으로 비교해줘'
        comparison = {'answer': '비교', 'card_comparison': {'cards': [{'sp_id': 868037576}, {'sp_id': 877138449}]}}
        with (patch.object(scout_coach, '_ask_model', return_value=({'intent': 'card_compare', 'focus': 'finish'}, {})) as model,
              patch.object(scout_coach, 'compare_cards', return_value=comparison) as compare):
            first = scout_coach.answer(None, None, question)
            for followup, grade in (('둘다 9카', 9), ('11강', 11), ('그럼 둘 다 10강이면?', 10)):
                with self.subTest(followup=followup):
                    scout_coach.answer(None, None, followup, first['conversation'])
                    self.assertEqual(compare.call_args.args[0], question)
                    self.assertIsNone(compare.call_args.args[3])
                    self.assertEqual(compare.call_args.kwargs['confirmed_cards'], [(868037576, grade), (877138449, grade)])
        model.assert_not_called()

    def test_new_topic_clears_card_context_and_orphaned_grade_asks_which_cards(self):
        question = '26FSL 호돈 8강 vs UC 카카 8강 비교해줘'
        comparison = {'answer': '비교', 'card_comparison': {'cards': [{'sp_id': 1}, {'sp_id': 2}]}}
        with (patch.object(scout_coach, 'compare_cards', return_value=comparison) as cards,
              patch.object(scout_coach, '_ask_model') as model,
              patch.object(scout_coach, 'patch_answer', return_value={'answer': '최근 패치'})):
            first = scout_coach.answer(None, None, question)
            ambiguous = scout_coach.answer(None, None, '그럼 어떤 게 더 좋아요?', first['conversation'])
            switched = scout_coach.answer(None, None, '최근 패치 내용 알려줘', ambiguous['conversation'])
            orphaned = scout_coach.answer(None, None, '그럼 둘 다 10강이면?', switched['conversation'])
        self.assertIn('어떤 대상', ambiguous['answer'])
        self.assertEqual(ambiguous['conversation'], first['conversation'])
        self.assertIsNone(switched['conversation'])
        self.assertIn('어느 두 카드', orphaned['answer'])
        cards.assert_called_once()
        model.assert_not_called()

    def test_upgrade_reuses_budget_only_for_a_linked_followup_on_the_same_feed(self):
        feed = {'players': [
            {'sp_id': 7, 'name': '왼쪽 선수', 'position': 'LM', 'grade': 10, 'lineup_role': 'starter'},
            {'sp_id': 8, 'name': '오른쪽 선수', 'position': 'RM', 'grade': 10, 'lineup_role': 'starter'},
        ]}
        with (patch.object(scout_coach, 'get_public_feed', return_value=feed),
              patch('app.services.scout_upgrade.named_affiliation', return_value=None),
              patch.object(scout_coach, '_recommend', return_value={'grade_range': (8, 10), 'candidates': []}) as recommend,
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer('feed-1', None, 'LM 패스 우선으로 보강해줘. 예산 30억')
            scout_coach.answer('feed-1', None, '그럼 예산만 50억으로 바꿔줘', first['conversation'])
            scout_coach.answer('feed-1', None, '같은 조건에서 RM 보강해줘', first['conversation'])
            scout_coach.answer('feed-1', None, 'RM 보강해줘', first['conversation'])
            scout_coach.answer('feed-2', None, '같은 조건에서 RM 보강해줘', first['conversation'])
        settings = [call.args[0] for call in recommend.call_args_list]
        self.assertEqual([(row['position'], row['budget']) for row in settings],
                         [('LM', 3_000_000_000), ('LM', 5_000_000_000), ('RM', 3_000_000_000), ('RM', None), ('RM', None)])
        self.assertEqual(settings[1]['priority'], 'pass')
        model.assert_not_called()

    def test_analysis_insights_use_recorded_totals_and_ranker_group(self):
        metric = {'id': 'passing:overall', 'label': '전체 패스 성공률', 'direction': 'higher', 'unit': 'rate'}
        own = {**metric, 'value': .64, 'matches': 4}
        reference = {**metric, 'value': .81, 'matches': 30, 'ranker_count': 5}
        dates = [{'date': f'2026-11-{day:02d}T14:20:00+00:00', 'window_matches': day} for day in (1, 2, 3, 4)]
        history = [{'match': {'success': a, 'trials': b, 'total': 0, 'observed': 1}, 'observed_matches': 1,
                    'success': a, 'trials': b, 'value': a / b} for a, b in [(1, 1), (1, 9), (3, 6), (5, 10)]]
        group = {'id': 'passing', 'label': '패스'}
        key = scout_coach.remember_analysis({
            'coaching': {'players': []}, 'ranker_coaching': {'ranker_count': 5},
            'match_trends': {'points': dates, 'groups': [{**group, 'metrics': [{**metric, 'history': history}]}]},
            'comparison_metrics': {'all': [{**group, 'metrics': [own]}]},
            'ranker_benchmark': {'status': 'available', 'groups': [{**group, 'metrics': [reference]}]},
        })
        with patch.object(scout_coach, '_ask_model', side_effect=AssertionError('authoritative figures')):
            trend = scout_coach.answer(None, None, '최근 경기 추이에서 ‘패스’의 ‘전체 패스 성공률’을 기준 경기 3번째 전후로 설명해줘.', analysis_key=key)
            ranker = scout_coach.answer(None, None, '랭커랑 패스를 비교해줘.', analysis_key=key)
        pair = trend['insight']['pairs'][0]
        self.assertEqual((pair['reference']['value'], pair['mine']['value']), (.2, .5))
        self.assertEqual((pair['reference']['matches'], pair['mine']['matches']), (2, 2))
        self.assertEqual(ranker['insight']['pairs'], [{'mine': own, 'reference': reference}])
        self.assertIn('64.0%', ranker['answer'])
        self.assertIn('81.0%', ranker['answer'])
        self.assertIn('다음 경기에서도 전체 패스 성공률', ranker['insight']['action'])

    def test_profile_marks_explicit_main_foot_even_at_equal_ratings(self):
        page = BeautifulSoup('<div class="info_etc"><span class="height">183cm</span><span class="weight">78kg</span>'
                             '<span class="foot">L5 – <strong>R5</strong></span></div>', 'html.parser')
        self.assertEqual(_profile(page), {'height_cm': 183, 'weight_kg': 78, 'left_foot': 5,
                                          'right_foot': 5, 'dominant_foot': 'R'})
        page.select_one('strong').unwrap()
        self.assertIsNone(_profile(page)['dominant_foot'])

    def test_condition_changes_keep_unspecified_constraints(self):
        settings = {'budget': 100_000_000_000, 'keep_feature': True, 'required_trait': None, 'position': 'LM'}
        question = '예산 1조 500억 이하, 특성 팀컬러 변경 허용하고 스스 가진 선수만'
        changed, error = scout_coach._changed_settings(settings, question, mentioned_traits(question))
        self.assertIsNone(error)
        self.assertEqual(changed, {**settings, 'budget': 1_050_000_000_000, 'keep_feature': False, 'required_trait': 63})
        for question in ('예산 500 이하', '스피드스터 없는 선수만', '약발 5, 예산 500억',
                         '소속 팀컬러 포기하고 추천', '예산 500억 미만'):
            _, error = scout_coach._changed_settings(settings, question, mentioned_traits(question))
            self.assertTrue(error, question)

    def test_empty_upgrade_retry_changes_only_the_selected_feature_color_condition(self):
        settings = {'feed_id': 'feed-1', 'analysis_key': None, 'sp_id': 7, 'position': 'RM',
                    'budget': 3_000_000_000, 'priority': 'dribble', 'max_grade': 10,
                    'keep_feature': True, 'required_trait': None}
        context = scout_coach._store({'settings': settings, 'result': {'candidates': []}})
        conversation = scout_coach._store({'feed_id': 'feed-1', 'upgrade_settings': {**settings, 'position': 'LM'}})
        self.assertIn('같은 예산과 강화 범위', scout_coach._empty_recommendation({'keep_feature': True}))
        with (patch.object(scout_coach, '_recommend', return_value={'candidates': []}) as recommend,
              patch.object(scout_coach, '_ask_model') as model):
            scout_coach.answer('feed-1', context, '특성 팀컬러 변경 허용으로 다시 찾기', conversation)
        recommend.assert_called_once_with({**settings, 'keep_feature': False})
        model.assert_not_called()

    def test_squad_upgrade_with_team_color_phrase_does_not_trigger_comparison(self):
        question = '내 스쿼드에서 팀컬러 유지하고 LM 드리블 보강할 교체 후보 3명 추천해줘. 예산 500억이고 특성 팀컬러는 바뀌어도 돼.'
        self.assertEqual(scout_coach._clear_intent(question, 0), 'upgrade')
        self.assertEqual(scout_coach._clear_intent('LM 보강에 A 10강 vs B 10강 비교해줘', 0), 'card_compare')
        feed = {'players': [{'sp_id': 7, 'name': '선발 윙어', 'position': 'LM', 'grade': 10, 'lineup_role': 'starter'}]}
        with patch('app.services.scout_upgrade.named_affiliation', return_value=None):
            settings, error = scout_coach.upgrade_settings(feed, question, {}, None)
        self.assertIsNone(error)
        self.assertEqual(settings['budget'], 50_000_000_000)
        self.assertFalse(settings['keep_feature'])

    def test_explicit_upgrade_uses_the_question_without_calling_the_model(self):
        candidate = {'ability': {'name': '후보'}}
        with (patch.object(scout_coach, 'get_public_feed', return_value={}),
              patch.object(scout_coach, 'upgrade_settings', return_value=({'position': 'LM'}, None)),
              patch.object(scout_coach, '_ask_model') as model,
              patch.object(scout_coach, '_recommend', return_value={'grade_range': (8, 10), 'candidates': [candidate]}) as recommend,
              patch.object(scout_coach, '_explanation', return_value='가격 기준 추천 근거') as explanation):
            reply = scout_coach.answer('feed-1', None, 'LM 보강할 선수 추천해줘. 가격이 저렴하면 좋겠어.')
        model.assert_not_called()
        recommend.assert_called_once_with({'feed_id': 'feed-1', 'analysis_key': None, 'position': 'LM'})
        self.assertEqual(explanation.call_args.args[2], 'price')
        self.assertIn('가격 기준 추천 근거', reply['answer'])

    def test_patch_sources_use_trait_and_month(self):
        self.assertEqual([n['code'] for n in patch_notices('9월 두심 패치', {55})], [55])
        self.assertFalse(patch_notices('7월 스피드스터 패치', {63}))
        self.assertTrue(patch_notices('7월 특성 패치', set())[0]['url'].endswith('6110'))

    def test_card_trait_addition_uses_intrinsic_trait_and_single_extra_slot(self):
        q = '트릭스터와 다른 특성하나를 추가한다면 어떤 특성을 추가하는게 좋을까? SPT비니시우스 금카야'
        ability = {'season_code': 'SPT', 'name': '비니시우스', 'positions': {'LW': 137},
                   'gold_traits': [{'code': 65, 'label': '트릭스터'}]}
        usage = {'updated_at': '2026-11-25T10:00:00+09:00',
                 'traits': [{'code': 63, 'ratio': .6444, 'count': 30831, 'rank': 1}]}
        with (patch('app.services.scout_traits.single_card_ref', return_value=(867238794, 8)),
              patch('app.services.scout_traits.card_ability', return_value=ability),
              patch('app.services.scout_traits.acquired_trait_usage', side_effect=[usage, None]) as fetch,
              patch.object(scout_coach, '_ask_model', side_effect=AssertionError('explicit trait request'))):
            reply = scout_coach.answer(None, None, q)
            self.assertIsNone(scout_coach.answer(None, None, q)['trait_usage'])
        fetch.assert_called_with(867238794)
        self.assertIn('트릭스터 특성이 기본', reply['answer'])
        self.assertIn('한 칸', reply['answer'])
        self.assertIn('스피드스터', reply['answer'])
        self.assertIn('2개의 심장', reply['answer'])
        self.assertEqual(reply['trait_usage']['traits'], [{**usage['traits'][0], 'label': '스피드스터'}])
        self.assertTrue(reply['sources'])
        self.assertFalse(any(source['url'].endswith('5550') for source in reply['sources']))

    def test_recent_patch_does_not_require_a_trait_or_a_running_model(self):
        update = {'title': '11/26(목) 정기점검', 'date': '2026-11-26', 'summary': ['신규 클래스가 나왔어요.'],
                  'topics': ['신규 클래스'], 'url': 'https://fconline.nexon.com/news/notice/view?n4ArticleSN=6387'}
        with (patch('app.services.scout_notices._recent_updates', return_value=[update]),
              patch.object(scout_coach, '_ask_model', side_effect=AssertionError('patch should bypass model'))):
            recent = scout_coach.answer(None, None, '최근 패치 내용 알려줘')
            trait = scout_coach.answer(None, None, '9월 두심 패치 알려줘')
            outside_period = scout_coach.answer(None, None, '2025년 9월 두심 패치 알려줘')
        self.assertIn(update['summary'][0], recent['answer'])
        self.assertIn('11월 26일 정기점검', recent['answer'])
        self.assertEqual(recent['sources'], [update])
        self.assertIn('2026-09-30', trait['answer'])
        self.assertIn('찾지 못했어요', outside_period['answer'])

    def test_match_evidence_is_bound_to_same_feed_grade_and_position(self):
        player = {'sp_id': 7, 'sp_grade': 10, 'position_name': 'LM', 'measurements': [
            {'metric': 'dribble', 'label': '드리블 성공률', 'success': 20, 'trials': 25, 'value': .8, 'status': 'sufficient'}]}
        feed = {'snapshot': {'feed_id': 'feed-1'}, 'mode_status': 'matched', 'author_status': 'matched'}
        payload = {'coaching': {'squad_feed': feed, 'players': [player]}}
        settings = {'analysis_key': scout_coach.remember_analysis(payload), 'feed_id': 'feed-1', 'sp_id': 7,
                    'position': 'LM', 'priority': 'dribble'}
        self.assertEqual(scout_coach._record(settings, 10)['success'], 20)
        self.assertIsNone(scout_coach._record(settings, 9))
        self.assertIsNone(scout_coach._record({**settings, 'feed_id': 'feed-2'}, 10))
        self.assertIsNone(scout_coach._record({**settings, 'position': 'RM'}, 10))
        foreign_feed = scout_coach.remember_analysis({'coaching': {'players': [player], 'squad_feed': {**feed, 'author_status': 'mismatch'}}})
        self.assertIsNone(scout_coach._record({**settings, 'analysis_key': foreign_feed}, 10))

    def test_change_uses_real_fetch_and_persists_verified_condition(self):
        with patch.object(scout_coach, 'recommend_replacements', return_value={'candidates': []}) as fetch:
            result = scout_coach.recommendation_context('feed-1', 7, 'LM', 100_000_000_000, 'dribble', True, None)
            with patch.object(scout_coach, '_ask_model', return_value=({'intent': 'change', 'candidate': 0, 'emphasis': 'stats'}, {})):
                changed = scout_coach.answer('feed-1', result['coach_context'], '스피드스터 포함해서 다시 추천해줘')
            self.assertEqual(fetch.call_args.kwargs['required_trait'], 63)
            self.assertEqual(changed['recommendation']['required_trait'], '스피드스터')
            self.assertTrue(changed['recommendation']['keep_feature'])
            self.assertNotEqual(result['coach_context'], changed['recommendation']['coach_context'])
            self.assertTrue(changed['sources'][0]['url'].endswith('6286'))

    def test_formation_question_uses_saved_lineup_even_if_model_picks_candidate(self):
        def player(card, name, position, codes, acquired_status='unset'):
            return {'sp_id': card, 'name': name, 'position': position, 'lineup_role': 'starter',
                    'intrinsic_features': {'status': 'present', 'value': [{'code': code, 'known': True} for code in codes]},
                    'acquired_traits': {'status': acquired_status, 'value': []}}

        squad = {'formation': '4-2-2-2', 'source_url': 'https://fconline.nexon.com/SquadMaker/feed/all?feedId=feed-1',
                 'players': [player(1, '수미', 'LDM', [55]), player(2, '왼쪽윙', 'LM', [55, 63]),
                             player(3, '오른쪽윙', 'RM', [63], 'missing'), player(4, '투톱1', 'LS', [55, 63]),
                             player(5, '투톱2', 'RF', [55, 63])],
                 'team_colors': [{'category': 'affiliation', 'name': '소속 팀컬러', 'level': 4, 'member_ids': [1, 2, 3, 4, 5]},
                                 {'category': 'feature', 'name': '특성 팀컬러', 'level': 1, 'member_ids': [1, 2, 4, 5],
                                  'effects': [{'type': '속력', 'value': 3}]}]}
        candidate = {'ability': {'name': '관련 없는 후보'}, 'relevant_traits': []}
        key = scout_coach._store({'settings': {'feed_id': 'feed-1'}, 'result': {'candidates': [candidate]}})
        question = '4222포메이션으로 위 4명에서 스피드스터나 두개의심장 활용할 수 있는 팀컬러가 뭔지 알려줘'
        with (patch.object(scout_coach, '_ask_model', return_value=({'intent': 'explain', 'candidate': 1, 'emphasis': 'stats'}, {})),
              patch.object(scout_coach, 'get_public_feed', return_value=squad)):
            reply = scout_coach.answer('feed-1', key, question)
            ambiguous = scout_coach.answer('feed-1', key, '나한테 어떤 게 좋아?')
            other_formation = scout_coach.answer('feed-1', key, '4231 공격진의 스피드스터를 알려줘')
            wrong_count = scout_coach.answer('feed-1', key, '4222에서 위 3명 팀컬러는 뭐야?')
        self.assertIn('공격진 4명 (LS·RF·LM·RM)', reply['answer'])
        self.assertIn('특성 팀컬러 1단계 · 3/4명 · 속력 +3 · 미적용 오른쪽윙', reply['answer'])
        self.assertIn('스피드스터 4/4명', reply['answer'])
        self.assertIn('2개의 심장 3/4명', reply['answer'])
        self.assertIn('확인 불가 오른쪽윙', reply['answer'])
        self.assertNotIn('수미', reply['answer'])
        self.assertEqual(reply['sources'][0]['url'], squad['source_url'])
        self.assertNotIn('관련 없는 후보', ambiguous['answer'])
        self.assertIn('4-2-3-1', other_formation['answer'])
        self.assertIn('선발 자리를 특정하기 어렵습니다', wrong_count['answer'])
