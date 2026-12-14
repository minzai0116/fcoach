from datetime import date
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup

from app.services import scout_coach, scout_currency, scout_notices
from app.services.cache import CacheClient


class ScoutNoticeTests(TestCase):
    def test_forum_controls_and_attributes_use_official_guides(self):
        with patch.object(scout_coach, '_ask_model') as model:
            for prompt, phrase, article in (
                ('얼리 크로스는 멀리서 A 누르는 건가요?', 'Q+A', '160'),
                ('공 안뺐기기 키가 따로 있나요?', '키보드 C', '160'),
                ('수비할 때 달리기 키를 언제 떼야 하나요?', 'C+E', '160'),
                ('윙어 민첩성 159 vs 밸런스 156', '태클을 버티고', '162'),
                ('128짜리 12에서 13강 풀칸강화하려면 133인가요?', '1회 성공률 1%', '5106'),
                ('PTG 홀란 집훈 뭐 줘야 할까요?', '골 결정력·침착성', '5511'),
            ):
                with self.subTest(prompt=prompt):
                    reply = scout_coach.answer(None, None, prompt)
                    self.assertIn(phrase, reply['answer'])
                    self.assertTrue(any(source['url'].endswith(article) for source in reply['sources']))
            model.assert_not_called()

    def test_forum_event_answers_use_current_schedule_and_evo_trade_rules(self):
        now = scout_currency._date('2026-12-14T13:00')
        for prompt, expected in (
            ('FSL 앙리 11카 즉구는 저녁 8시 전에 안돼?', ('200개', '그 전에도')),
            ('교불 에보를 교가로 바꾸거나 반환 가능해?', ('2월 18일', '워크 퍼밋')),
            ('신규/복귀유저 보상 뭐 뽑지?', ('2027년 1월 13일', '25DP·24EP')),
        ):
            with self.subTest(prompt=prompt):
                reply = scout_currency.currency_answer(prompt, now=now)
                for phrase in expected:
                    self.assertIn(phrase, reply['answer'])

    def test_december_receiver_announcement_is_source_backed_and_preserves_recent_patch_routing(self):
        today = date(2026, 12, 2)
        with (patch.object(scout_coach, 'gameplay_announcement',
                           side_effect=lambda message: scout_notices.gameplay_announcement(message, today=today)),
              patch.object(scout_coach, '_ask_model') as model,
              patch.object(scout_coach, 'patch_answer', return_value={'answer': '최근 정기점검'}) as recent):
            reply = scout_coach.answer(None, None, '패스 삑사리 언제 패치됨?')
            self.assertIn('12월 10일 업데이트에 반영할 예정', reply['answer'])
            self.assertIn('옵션 7~9', reply['answer'])
            self.assertTrue(reply['sources'][0]['url'].endswith('6286'))
            recent.assert_not_called()
            self.assertEqual(scout_coach.answer(None, None, '최근 패치 알려줘')['answer'], '최근 정기점검')
            model.assert_not_called()
        self.assertIsNone(scout_notices.gameplay_announcement('9월 패스 리시버 패치', today=today))
        self.assertIsNone(scout_notices.gameplay_announcement('12월 3일 게임플레이 패치', today=today))
        self.assertIsNone(scout_notices.gameplay_announcement('12월 게임플레이 패치', today=date(2026, 12, 11)))
        self.assertIsNone(scout_notices.gameplay_announcement('12월 게임플레이 패치', today=date(2027, 12, 2)))

    def test_evo_exchange_and_token_shop_have_separate_deadlines(self):
        reply = scout_currency.currency_answer('EVO 선수 반환 언제까지야?', now=scout_currency._date('2026-12-02'))
        self.assertIn('12월 10일 정기점검 전', reply['answer'])
        self.assertIn('12월 17일 정기점검 전', reply['answer'])
        self.assertTrue(reply['sources'][0]['url'].endswith('6385'))
        self.assertIsNone(scout_currency.currency_answer('EVO 선수 반환 언제까지야?', now=scout_currency._date('2027-12-02')))

    def test_maintenance_date_checks_completion_and_handles_year_boundary(self):
        today = date(2027, 1, 7)
        self.assertEqual(scout_notices._maintenance_date('12/31(목) 정기점검', today), date(2026, 12, 31))
        self.assertIsNone(scout_notices._maintenance_date('1/7(목) 정기점검', today))
        self.assertEqual(scout_notices._maintenance_date('(조기 오픈) 1/7(목) 정기점검', today), today)
        self.assertIsNone(scout_notices._maintenance_date('12/31(목) 정기점검 업데이트 지연 안내', today))

    def test_december_10_uses_independently_confirmed_completion_and_full_gameplay_summary(self):
        title = '(14번 추가) 12/10(목) 정기점검 (오전 2시 30분 ~ 오후 1시)'
        day = date(2026, 12, 10)
        self.assertIsNone(scout_notices._maintenance_date(title, day))
        self.assertEqual(scout_notices._maintenance_date(title, day, article_id=6419), day)
        self.assertIsNone(scout_notices._maintenance_date(title, date(2026, 12, 9), article_id=6419))
        notice = {'article_id': 6419, 'title': title, 'date': day.isoformat(),
                  'url': scout_notices._notice_url(6419), 'topics': ['게임 플레이 개선'], 'summary': []}
        with patch.object(scout_notices, '_recent_updates', return_value=[notice]):
            reply = scout_notices.patch_answer('12월 10일 게임플레이 패치', set())
        for term in ('옵션 7~9', '체이서', '프레데터', 'GK 공중볼 장악'):
            self.assertIn(term, reply['answer'])
        self.assertTrue(reply['sources'][0]['url'].endswith('6412'))
        self.assertTrue(scout_notices.patch_notices('12/10 체이서 패치', {54}))
        self.assertFalse(scout_notices.patch_notices('12/3 체이서 패치', {54}))

    def test_community_phrasing_uses_verified_december_rules(self):
        day = date(2026, 12, 10)
        now = scout_currency._date('2026-12-10T15:30')
        with (patch.object(scout_coach, 'gameplay_announcement',
                           side_effect=lambda message: scout_notices.gameplay_announcement(message, today=day)),
              patch.object(scout_coach, 'currency_answer',
                           side_effect=lambda message: scout_currency.currency_answer(message, now=now)),
              patch.object(scout_coach, '_ask_model') as model):
            for prompt, phrase, source in (
                ('패스 삑사리 패치됨?', '옵션 7~9', '6412'),
                ('체이서 어때요?', '가속 효과가 상향', '6412'),
                ('프파 vs 프와', '스탠딩 태클', '6412'),
                ('프파랑 프와 중 뭐가 나아?', '스탠딩 태클', '6412'),
                ('즉구 고정이면 오늘 8시에도 이 가격임?', '100개', '6427'),
                ('2차 에보 워크퍼밋으로 거래 돼?', '거래 제한', '6421'),
                ('1차 EVO 워크 퍼밋 판매 언제까지였어?', '1차 EVO', '6385'),
                ('fsl 굴리트 에보로 진화 안됨?', '진화 대상에서 제외', '6421'),
                ('모바일 출석이랑 PC 출석 뭐부터 받음?', '모바일 보상부터', '6419'),
                ('킥오프 어디감?', '빠른 경기', '6419'),
                ('이벤트 공식경기 1vs1 친선경기도 가능 아님?', '별도 모드', 'matchtype.json'),
                ('감독모드 두심 민트색 게이지 안 나오는 거 고쳐짐?', '특성 효과는 정상', '2729'),
            ):
                with self.subTest(prompt=prompt):
                    reply = scout_coach.answer(None, None, prompt)
                    self.assertIn(phrase, reply['answer'])
                    self.assertTrue(any(item['url'].endswith(source) for item in reply['sources']))
            model.assert_not_called()
        ended = scout_currency.currency_answer('즉구 가격 고정임?', now=scout_currency._date('2026-12-17'))
        self.assertIsNone(ended)

    def test_recent_patch_skips_maintenance_without_game_updates(self):
        page = BeautifulSoup('''<div class="content_body"><table>
            <tr><td>업데이트 콘텐츠</td><td>PC</td><td>모바일</td><td>상세 내용</td></tr>
            <tr><td>게임 플레이 개선</td><td>O</td><td>X</td><td>세부 변경 사항</td></tr>
            <tr><td>신규 클래스 출시</td><td>O</td><td>O</td><td>새 선수</td></tr>
            </table></div>''', 'html.parser')
        recent = {'article_id': 102, 'url': 'https://example.test/102', 'title': '(완료) 1/2(금) 정기점검'}
        content = {'article_id': 101, 'url': 'https://example.test/101', 'title': '(완료) 1/1(목) 정기점검'}
        with (patch.object(scout_notices, '_cache', CacheClient()),
              patch.object(scout_notices, '_notice_list', return_value=[recent, content]),
              patch.object(scout_notices, '_official_page', side_effect=lambda url: page if url == content['url'] else None)):
            standard = scout_notices.patch_answer('최근 패치 내용 알려줘', set())
            gameplay = scout_notices.patch_answer('최근 게임플레이 패치', set())
        self.assertEqual([notice['article_id'] for notice in standard['sources']], [101])
        self.assertIn('신규 클래스', standard['answer'])
        self.assertNotIn('신규 클래스', gameplay['answer'])

    def test_numbered_notice_answers_recent_and_dated_queries(self):
        page = BeautifulSoup('''<div class="content_body">
            <p>12/3(목) 정기점검 안내</p>
            <p><span>1.</span> [ 스쿼드 메이커 챌린지 ]에서 새 스쿼드가 추가됩니다.
               [12/3(목) 정기점검 종료 후 ~ 12/9(수) 오후 11시 59분까지 진행 예정]</p>
            <ol><li><p>스페셜 접속 보상이 시작됩니다.</p></li><li>서버 재시작 작업</li></ol>
            <p>3. 넥슨 전체 서비스 점검</p>
        </div>''', 'html.parser')
        notice = {'article_id': 7001, 'title': '(조기 오픈) 12/3(목) 정기점검',
                  'date': '2026-12-03', 'url': 'https://example.test/7001'}
        with patch.object(scout_notices, '_official_page', return_value=page):
            update = scout_notices._maintenance_content(notice)
        self.assertEqual(update['summary'], ['[ 스쿼드 메이커 챌린지 ]에서 새 스쿼드가 추가됩니다.',
                                             '스페셜 접속 보상이 시작됩니다.'])
        with patch.object(scout_notices, '_recent_updates', return_value=[update]):
            self.assertIn('12월 3일 정기점검', scout_notices.patch_answer('최근 패치 알려줘', set())['answer'])
            self.assertIn('스페셜 접속', scout_notices.patch_answer('12/3 패치 알려줘', set())['answer'])
            self.assertIn('게임플레이·밸런스 변경이 따로 안내되지',
                          scout_notices.patch_answer('12월 3일 게임플레이 패치', set())['answer'])
            self.assertIn('찾지 못했어요', scout_notices.patch_answer('12월 10일 패치 알려줘', set())['answer'])

    def test_published_notices_are_validated_and_read_without_requesting_nexon(self):
        cache = CacheClient()
        newest = {'article_id': 6407, 'title': '(조기 오픈) 12/3(목) 정기점검', 'date': '2026-12-03',
                  'topics': ['신규 이벤트'], 'summary': ['신규 이벤트'], 'url': 'https://example.test'}
        with (patch.object(scout_notices, '_cache', cache),
              patch.object(scout_notices, 'datetime') as clock,
              patch.object(scout_notices.CacheClient, 'redis_enabled', True),
              patch.object(cache, 'set_json') as store,
              patch.object(scout_notices, 'fetch_recent_updates') as fetch):
            clock.now.return_value.date.return_value = date(2026, 12, 6)
            with self.assertRaises(ValueError):
                scout_notices.publish_updates([{**newest, 'date': '2026-11-26'}])
            store.assert_not_called()
            scout_notices.publish_updates([newest])
            key, notices = store.call_args.args
            self.assertEqual(notices[0]['url'], 'https://fconline.nexon.com/news/notice/view?n4ArticleSN=6407')
            with patch.object(cache, 'get_json', return_value=notices) as load:
                reply = scout_notices.patch_answer('최근 패치 내용 알려줘', set())
            load.assert_called_once_with(key)
            self.assertIn('앙리', reply['answer'])
            fetch.assert_not_called()
