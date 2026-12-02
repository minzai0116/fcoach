from datetime import date
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup

from app.services import scout_coach, scout_currency, scout_notices
from app.services.cache import CacheClient


class ScoutNoticeTests(TestCase):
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
