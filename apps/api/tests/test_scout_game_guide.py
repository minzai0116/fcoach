from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup
from app.models import ScoutCoachRequest
from app.services import player_datacenter, scout_coach
from app.services.scout_coupon_events import EVENTS, EVENT_LIST, _reward_rows, refresh_coupon_events
from app.services.scout_currency import KST, coupon_answer, currency_answer
from app.services.cache import CacheClient
from app.services.scout_game_guide import guide_answer


class ScoutGameGuideTest(TestCase):
    def test_ground_pass_followup_keeps_the_training_trait_and_new_topic_resets_it(self):
        with patch.object(scout_coach, '_ask_model') as model:
            first = scout_coach.answer(None, None, '티키타카 훈코 언제 발동해?')
            follow = scout_coach.answer(None, None, 'zw에도 발동해??', first['conversation'])
            self.assertIn('ZW 침투 쓰루 패스', follow['answer'])
            self.assertIn('세 번째 볼 터치 전에', follow['answer'])
            lob = scout_coach.answer(None, None, '그럼 QW는?', follow['conversation'])
            self.assertIn('적용 범위에서 제외', lob['answer'])
        model.assert_not_called()

    def test_new_official_event_is_discovered_and_uses_reward_deadlines(self):
        start = datetime(2026, 11, 27, 19, tzinfo=KST)
        listing = f'<a href="{EVENTS}/261126/NewEvent"><span class="date">2026-11-26 ~ 2026-12-10</span></a>'
        event = '<a href="/261126/s/EventRewards">보상 안내</a>'
        rewards = '''
        <section class="header"><h1>새 이벤트 보상 안내</h1>
        <p class="date">[참여] 2026.11.26(목) 점검 후 ~ 12.10(목) 23:59 [보상 수령] ~ 12.12(토) 23:59</p></section>
        <section class="content"><p class="title">누적 5일 접속 - 아래 아이템 모두 획득</p><div class="item">
          <dl><dt>유효기간 : 2026-12-14 23:59 까지</dt><dd>전체 수수료 40% 할인 쿠폰</dd></dl>
          <dl><dt>유효기간 : 2026-12-14 23:59 까지</dt><dd>FC 50% 할인 쿠폰</dd></dl>
        </div></section>'''
        pages = {f'{EVENT_LIST}?n4PageNo=1': listing, f'{EVENTS}/261126/NewEvent': event,
                 f'{EVENTS}/261126/s/EventRewards': rewards}
        cache = CacheClient()
        with patch('app.services.scout_coupon_events._get', side_effect=lambda url, *args: pages.get(url, '')):
            refreshed = refresh_coupon_events(cache, start)
        self.assertEqual(len(refreshed['routes']), 1)
        with patch('app.services.scout_currency.cached_routes', return_value=refreshed['routes']):
            answer = coupon_answer('40% 수수료 쿠폰 어디서 받아?', now=start)['answer']
        for item in ('새 이벤트', '누적 5일', '참여 12/10', '수령 12/12', '쿠폰 사용 12/14'):
            self.assertIn(item, answer)
        with patch('app.services.scout_coupon_events._get', return_value=''):
            self.assertEqual(refresh_coupon_events(cache, start.replace(hour=21)), refreshed)
        self.assertEqual(_reward_rows(BeautifulSoup(rewards.replace('12.10(목) 23:59', '12.10(목) 점검 전'), 'lxml'),
                                      '/261126/s/EventRewards', '2026-11-26'), [])

    def test_coupon_answers_filter_discount_and_keep_claim_window_separate(self):
        ongoing = coupon_answer('집에서 100퍼 수쿠 어디서 받아?', now=datetime(2026, 11, 27, 18, tzinfo=KST))
        self.assertIn('600P', ongoing['answer'])
        self.assertIn('보너스 토큰 2개', ongoing['answer'])
        self.assertNotIn('PC방', ongoing['answer'])
        self.assertTrue(all('events.fconline.nexon.com' in row['url'] for row in ongoing['sources']))
        claim_only = coupon_answer('100% 수수료 할인 쿠폰 얻는 법', now=datetime(2026, 12, 24, 9, tzinfo=KST))
        self.assertIn('참여 종료', claim_only['answer'])
        self.assertIn('수령 12/30', claim_only['answer'])
        self.assertNotIn('Road to the Final', claim_only['answer'])
        expired = coupon_answer('100% 수쿠 어디서 받아?', now=datetime(2026, 12, 31, 0, tzinfo=KST))
        self.assertNotIn('600P', expired['answer'])

    def test_coupon_percent_shorthand_keeps_the_requested_rate(self):
        now = datetime(2026, 11, 29, 3, tzinfo=KST)
        with patch('app.services.scout_currency.cached_routes', return_value=[]):
            shorthand = coupon_answer('집에서 30수쿠 어디서 더 받을 수 있어?', now=now)
            explicit = coupon_answer('집에서 30% 수수료 쿠폰 어디서 받아?', now=now)
        self.assertEqual(shorthand, explicit)
        self.assertIn('30% ·', shorthand['answer'])
        self.assertNotIn('50% ·', shorthand['answer'])
        self.assertNotIn('100% ·', shorthand['answer'])

    def test_currencies_and_fee_coupons_use_dedicated_guides(self):
        with patch.object(scout_coach, '_ask_model') as model:
            units = scout_coach.answer(None, None, 'CP, TC, SC는 어디에 써? 재화 차이 알려줘')
            use = scout_coach.answer(None, None, '이적시장 수수료 할인 쿠폰은 어디서 써?')
            bp = scout_coach.answer(None, None, 'FC온라인 BP는 어떻게 얻어?')
        for unit in ('CP', 'TC', 'SC'):
            self.assertIn(unit, units['answer'])
        self.assertIn('이적시장 거래 목록', use['answer'])
        self.assertTrue(bp['answer'].startswith('BP는'))
        self.assertIsNone(currency_answer('MC 시즌 호날두가 어떤 클래스야?'))
        model.assert_not_called()

    def test_training_question_returns_official_trigger_without_model_or_feed(self):
        with (patch.object(scout_coach, '_ask_model') as model,
              patch.object(scout_coach, 'get_public_feed') as feed):
            result = scout_coach.answer(None, None, '티키타카 훈련코치에 대해 알려줘')
        self.assertTrue(result['game_guide'])
        self.assertIn('세 번째 볼 터치 전에 짧은 패스', result['answer'])
        self.assertEqual([row['url'].split('=')[-1] for row in result['sources']], ['2562', '6367'])
        model.assert_not_called()
        feed.assert_not_called()

    def test_screenshot_followup_keeps_training_topic_and_uses_both_pivots(self):
        chart = {'updated_at': '2026-11-27T10:00:00+09:00', 'combinations': [
            {'rank': 1, 'codes': [2, 30, 6], 'ratio': .1681},
            {'rank': 3, 'codes': [12, 13, 44], 'ratio': .0933},
        ]}
        feed = {'formation': '4222', 'team_tactics': [
            {'key': 'offensive_style_buildup', 'value': '짧은 패스', 'status': 'present'},
        ], 'players': [
            {'position': 'LDM', 'name': '왼쪽 수미', 'lineup_role': 'starter',
             'training_coach': {'status': 'present', 'value': [{'code': 2, 'known': True}]},
             'personal_tactics': {'value': [{'code': 'AS', 'label': '공격 시 후방 대기', 'known': True}]}},
            {'position': 'RDM', 'name': '오른쪽 수미', 'lineup_role': 'starter',
             'training_coach': {'status': 'unset', 'value': []}},
            {'position': 'CDM', 'name': '후보 수미', 'lineup_role': 'substitute'},
        ]}
        with (patch.object(scout_coach, 'get_public_feed', return_value=feed) as source,
              patch.object(scout_coach, '_ask_model') as model,
              patch('app.services.scout_training.training_coach_usages',
                    side_effect=lambda positions: dict.fromkeys(positions, chart)) as usage):
            first = scout_coach.answer('publicfeed', None, '최근 랭커들은 수미에 훈련코치 조합 어떻게 해?')
            second = scout_coach.answer('publicfeed', None, '내 포메이션과 전술에서 추천해줘', first['conversation'])
            third = scout_coach.answer('publicfeed', None, '그럼 RDM은?', second['conversation'])
            off_topic = scout_coach.answer('publicfeed', None, '티키타카 훈련코치에 대해 알려줘', third['conversation'])
        self.assertIn('CDM\n1위', first['answer'])
        self.assertIn('16.81%', first['answer'])
        self.assertEqual([call.args[0] for call in usage.call_args_list], [('CDM', 'LDM', 'RDM'), ('LDM', 'RDM'), ('RDM',)])
        self.assertIn('4-2-2-2', second['answer'])
        self.assertIn('현재 장착 · 중거리 슛 향상', second['answer'])
        self.assertIn('스탠딩 태클 향상 + 재정비 (이 자리 3위', second['answer'])
        self.assertNotIn('후보 수미', second['answer'])
        self.assertNotIn('LDM', third['answer'])
        self.assertEqual(scout_coach._load(off_topic['conversation']), {'guide_topic': '티키타카 전술 이해'})
        self.assertEqual(source.call_count, 2)
        model.assert_not_called()

    def test_missing_feed_or_topic_has_specific_fallback(self):
        with patch('app.services.scout_training.training_coach_usages',
                   side_effect=lambda positions: dict.fromkeys(positions)):
            first = scout_coach.answer(None, None, '최근 랭커들은 훈련코치 조합 어떻게 해?')
            role = scout_coach.answer(None, None, '수미', first['conversation'])
            followup = scout_coach.answer(None, None, '내 전술에서는?', role['conversation'])
            without_history = scout_coach.answer(None, None, '내 포메이션과 전술에서 추천해줘')
        self.assertIn('어느 자리', first['answer'])
        self.assertIn('CDM', role['answer'])
        self.assertIn('공개 피드', followup['answer'])
        self.assertIn('팀 전술 설정', without_history['answer'])
        self.assertNotIn('두 카드', without_history['answer'])

    def test_explicit_tactic_question_takes_priority_over_training_context(self):
        with (patch('app.services.scout_training.training_coach_usages',
                    side_effect=lambda positions: dict.fromkeys(positions)) as usage,
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer(None, None, '수미 훈련코치 조합 추천해줘')
            tactic = scout_coach.answer(None, None, '그럼 4-1-2-3 크로스 전술 추천해줘', first['conversation'])
            missing_topic = scout_coach.answer(None, None, '내 전술에서는?', tactic['conversation'])
        self.assertEqual(tactic['tactics']['formation'], '4-1-2-3')
        self.assertEqual(scout_coach._load(tactic['conversation']),
                         {'tactic_formation': '4-1-2-3', 'tactic_style': '측면 크로스·헤딩', 'analysis_key': None})
        self.assertIn('특정 자리의 훈련코치 조합', missing_topic['answer'])
        usage.assert_called_once()
        model.assert_not_called()

    def test_public_position_chart_keeps_combination_rank_and_reuses_cache(self):
        payload = {'updatedate': '2026-11-27T10:00:00+09:00', 'GroupList': [
            {'rank': 2, 'ids': [{'id': '12'}, {'id': '30'}, {'id': '44'}], 'ratio': .13},
            {'rank': 1, 'ids': [{'id': '2'}, {'id': '30'}, {'id': '6'}], 'ratio': .17},
            {'rank': 3, 'ids': [{'id': '90'}, {'id': '30'}, {'id': '6'}], 'ratio': .1},
        ]}
        with (patch.object(player_datacenter, '_coach_helper_data', return_value=payload) as fetch,
              patch.object(player_datacenter, '_cache', player_datacenter.CacheClient())):
            chart = player_datacenter.training_coach_usage('CDM')
            self.assertEqual(player_datacenter.training_coach_usage('CDM'), chart)
        self.assertEqual(chart['combinations'], [
            {'rank': 1, 'codes': [2, 30, 6], 'ratio': .17}, {'rank': 2, 'codes': [12, 30, 44], 'ratio': .13},
        ])
        fetch.assert_called_once_with('CoachHelperRecommendCoachList', {'n4PositionNo': 10})

    def test_long_training_question_keeps_the_explicit_position_at_the_end(self):
        details = '상대 역습을 막기 위해 중원에서 수비를 우선하고 공을 따낸 뒤 가까운 동료로 이어가려고 해. '
        request = ScoutCoachRequest(message=details * 7 + ' 이 상황에서 내 전술에 맞게 CDM 훈련코치 조합 추천해줘.')
        with patch('app.services.scout_training.training_coach_usages',
                   side_effect=lambda positions: dict.fromkeys(positions)):
            reply = scout_coach.answer(None, None, request.message)
        self.assertGreater(len(request.message), 240)
        self.assertIn('CDM', reply['answer'])

    def test_compares_training_traits_and_tactical_settings(self):
        comparison = guide_answer('티키타카 전술 이해 vs 다이렉트 패스 전술 이해 차이')
        self.assertIn('세 번째 볼 터치', comparison['answer'])
        self.assertIn('후방이나 중앙', comparison['answer'])
        settings = guide_answer('빠른 빌드업이랑 느린 빌드업 차이 알려줘')
        self.assertIn('빠른 빌드업', settings['answer'])
        self.assertIn('느린 빌드업', settings['answer'])
        self.assertEqual(len(settings['sources']), 1)

    def test_general_gameplay_questions_use_topic_sources(self):
        cases = (
            ('박스 안 선수 수치는 뭐야?', '4~7', 'note_FCO_202307'),
            ('11카 훈련코치 추가 슬롯을 중복으로 달 수 있어?', '중복 장착', '6006'),
            ('11월 훈련코치 모집 뭐가 바뀌었어?', '최대 10성', '6367'),
            ('7강에서 8강 강화 확률이 부스트 게이지 50%면 몇 퍼센트야?', '3.5%', '5106'),
            ('7강 강화 실패하면 복구 확률이 어떻게 돼?', '동일한 선수를 재료', '5106'),
            ('크리티컬 강화 확률은 무슨 뜻이야?', '강화에 성공한 시도 중', '5106'),
            ('팀컬러는 어떻게 적용돼?', '강화 팀컬러', 'datacenter/teamcolor'),
            ('감독모드는 어떻게 하는 거야?', 'AI가 경기를 진행', 'n4articlesn=245'),
            ('이적시장 수수료 쿠폰은 언제 써?', '판매 대금', 'n4articlesn=95'),
        )
        for question, phrase, source in cases:
            with self.subTest(question=question):
                result = guide_answer(question)
                self.assertIn(phrase, result['answer'])
                self.assertTrue(any(source in item['url'] for item in result['sources']))

    def test_quick_squad_in_friendlies_reaches_the_official_guide(self):
        with (patch.object(scout_coach, '_ask_model') as model,
              patch.object(scout_coach, 'get_public_feed') as feed):
            result = scout_coach.answer(None, None, '친선에서 퀵스쿼드가 선택이 안 돼. 어떻게 써?')
            settings = scout_coach.answer(None, None, '퀵 스쿼드에서 훈련코치 변경 가능해?')
        self.assertTrue(result['game_guide'])
        for detail in ('이용 가능 모드', '일일 횟수', '팀·개인 전술', '초대 코드'):
            self.assertIn(detail, result['answer'])
        self.assertEqual([item['url'].split('=')[-1] for item in result['sources']], ['226', '6023'])
        self.assertIn('훈련코치는 변경할 수 없어요', settings['answer'])
        model.assert_not_called()
        feed.assert_not_called()

    def test_existing_card_tactic_ranker_and_patch_questions_keep_their_routes(self):
        for message in ('4-2-2-2 크로스 전술 추천해줘', '티키타카 전술 추천해줘', '수비 역습 막는 전술 추천해줘',
                        '모먼트 반바 금카 vs FSL 반바 10카 중 뭐가 나아?', '최근 패치 내용 알려줘',
                        '스피드스터 무슨 효과야?', '내 스쿼드에 어떤 팀컬러가 적용돼?', '랭커 비교에서 패스 설명해줘',
                        '반가워'):
            with self.subTest(message=message):
                self.assertIsNone(guide_answer(message))
