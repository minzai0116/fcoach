from datetime import date, datetime
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup

from app.services import scout_coach, scout_currency, scout_notices, scout_shop as shop
from app.services import scout_shop_market as market, scout_shop_sources as sources
from app.services.cache import CacheClient


class December23UpdateTest(TestCase):
    def test_completed_notice_keeps_all_major_updates_and_the_correct_event_time(self):
        notice = {'article_id': 6438, 'date': '2026-12-23', 'title': '(완료, 수정) 12/23(수) 정기점검',
                  'url': scout_notices._notice_url(6438), 'topics': ['이벤트 추가'], 'summary': []}
        self.assertEqual(scout_notices._maintenance_date(notice['title'], date(2026, 12, 23)), date(2026, 12, 23))
        self.assertIsNone(scout_notices._maintenance_date('12/23(수) 정기점검', date(2026, 12, 23)))
        with patch.object(scout_notices, '_recent_updates', return_value=[notice]):
            reply = scout_notices.patch_answer('12/23 점검 내용 알려줘', set())
            self.assertIn('12월 23일', reply['answer'])
            for term in ('크리스마스', '새해', '20판', '오전 9시', '유망주 원석 발굴', 'EVO'):
                self.assertIn(term, reply['answer'])
            self.assertIn('게임플레이·밸런스 변경이 따로 안내되지',
                          scout_notices.patch_answer('12/23 게임플레이 패치', set())['answer'])

    def test_today_does_not_fall_back_to_an_older_gameplay_patch(self):
        notices = [{'article_id': 6438, 'date': '2026-12-23', 'topics': ['신규 이벤트'], 'summary': [], 'title': '오늘'},
                   {'article_id': 6419, 'date': '2026-12-10', 'topics': ['게임 플레이 개선'], 'summary': [], 'title': '이전'}]
        with patch.object(scout_notices, '_recent_updates', return_value=notices), \
             patch.object(scout_notices, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 12, 23, 12, tzinfo=sources.KST)
            reply = scout_notices.patch_answer('오늘 밸런스 패치 뭐 바뀜?', set())
        self.assertIn('12월 23일', reply['answer'])
        self.assertIn('따로 안내되지', reply['answer'])

    def test_natural_maintenance_questions_route_to_official_notice_without_model(self):
        notice = {'article_id': 6438, 'date': '2026-12-23', 'topics': ['신규 이벤트'],
                  'summary': [], 'title': '(완료) 12/23(수) 정기점검', 'url': scout_notices._notice_url(6438)}
        with (patch.object(scout_notices, '_recent_updates', return_value=[notice]),
              patch.object(scout_notices, 'datetime', wraps=datetime) as clock,
              patch.object(scout_coach, '_ask_model') as model):
            clock.now.return_value = datetime(2026, 12, 23, 12, tzinfo=sources.KST)
            for message in ('오늘 점검 내용 알려줘', '이번 점검 뭐 바뀜?', '최근 점검 공지 알려줘', '12/23 점검 내용'):
                reply = scout_coach.answer(None, None, message)
                self.assertIn('12월 23일 정기점검', reply['answer'])
                self.assertIn('EVO', reply['answer'])
            model.assert_not_called()
        self.assertNotEqual(scout_coach._clear_intent('내 스쿼드 점검해줘', 0), 'patch')

    def test_struck_through_start_time_is_not_read_as_a_current_schedule(self):
        for removed in ('<s>0시</s>', '<span style="text-decoration: line-through;">0시</span>'):
            page = BeautifulSoup(f'<div class="content_body"><p>1. 공식경기 20판: 오전 {removed} 9시 시작</p></div>', 'lxml')
            with patch.object(scout_notices, '_official_page', return_value=page):
                notice = scout_notices._maintenance_content({'article_id': 7999, 'url': 'https://example.test'})
            self.assertIn('9시', notice['summary'][0])
            self.assertNotIn('0시', notice['summary'][0])

    def test_new_event_questions_route_without_card_comparison_or_model_inference(self):
        with (patch.object(scout_coach, 'maintenance_event_answer', side_effect=lambda message:
                           scout_notices.maintenance_event_answer(message, today=date(2026, 12, 23))),
              patch.object(scout_coach, '_ask_model') as model,
              patch.object(scout_coach, 'compare_cards') as cards):
            for question, expected in [('공경 20판 이벤트 언제 시작해?', '12/24 오전 9시'),
                                       ('크리스마스 버닝이랑 새해 버닝 언제야?', '1/6'),
                                       ('유망주 원석 발굴 언제까지야?', '1/28')]:
                reply = scout_coach.answer(None, None, question)
                self.assertIn(expected, reply['answer'])
                self.assertTrue(reply['sources'][0]['url'].endswith('6438'))
            model.assert_not_called()
            cards.assert_not_called()
        for day in (date(2026, 12, 22), date(2027, 1, 29)):
            self.assertIsNone(scout_notices.maintenance_event_answer('공식경기 20판 이벤트', today=day))
        self.assertIsNone(scout_notices.maintenance_event_answer('공식경기 최근 20판 분석해줘', today=date(2026, 12, 23)))

    def test_return_agent_reopening_is_separate_from_wave_one_deadlines(self):
        now = scout_currency._date('2026-12-23T13:00')
        reply = scout_currency.currency_answer('에보 반환 다시 되는거야?', now=now)
        self.assertIn('다시 추가', reply['answer'])
        self.assertIn('거래불가 EVO 11강', reply['answer'])
        self.assertTrue(any(source['url'].endswith('6429') for source in reply['sources']))
        older = scout_currency.currency_answer('1차 EVO 반환 언제까지였어?', now=now)
        self.assertIn('12월 10일', older['answer'])
        self.assertFalse(any(source['url'].endswith('6429') for source in older['sources']))

    def test_december_23_product_prices_limits_components_and_expiry(self):
        specs = [(44779, '[9~11월] DR, 26KB, 26UP, UC Top Price 210 (11강, 117+)', 14900, 3, 30, 1),
                 (44780, '[5~7월] SPT, 26FSL, PTG, TK Top Price 140 (11강, 112+)', 12900, 3, 26, 1),
                 (44781, '[2~4월] WG, 25UCL, 26HEROES Top Price 135 (11강, 109+)', 9900, 3, 20, 1),
                 (44782, '[3개 묶음] 행운의 반반 BP 카드 (1억 or 3억 각 50%) + 미니 보너스팩', 5500, 5, 11, 3),
                 (44783, '행운의 반반 BP 카드 (1억 or 3억 각 50%) + 미니 보너스팩', 1900, 5, 4, 1)]
        products = []
        for pid, label, price, limit, coins, quantity in specs:
            component = '[메인] 행운의 반반 BP 카드 (1억 or 3억 각 50%)' if pid >= 44782 else label
            components = [(component, quantity), ('[블랙페스타] 쓸돌 코인', coins)]
            if pid >= 44782:
                components.insert(1, ('[미니 보너스] PTG, 25UCL, 26PL Top Price 1406 (11강)', quantity))
            body = ''.join(f'<img alt="{name}"><span>x {count}</span><b>{name}</b>' for name, count in components)
            page = BeautifulSoup(f'''<img alt="[쓸돌]{label}"><p>구매제한 계정 {limit}회</p><h3>[쓸돌]{label}</h3>
                <p>2026.12.23(수) 08:00 ~ 12.31(목) 00:00</p><strong>{price:,} FC</strong>
                <p>수량</p><button>구매하기 (0/{limit})</button><h4>구성품</h4>{body}<p>구매 유의 사항</p>''', 'lxml')
            row = sources._product(page, pid)
            self.assertEqual((row['price'], row['limit'], row['components']), (price, limit, components))
            products.append(row)
        with patch.object(sources, '_CACHE', CacheClient()) as cache:
            cache.set_json('scout-shop:catalog:v3', {'products': products, 'partial': False, 'checked_at': '2026-12-23'})
            self.assertEqual(len(sources.active_products(datetime(2026, 12, 23, 12, tzinfo=sources.KST))[0]), 5)
            self.assertEqual(sources.active_products(datetime(2026, 12, 31, tzinfo=sources.KST))[0], [])

    def test_probability_table_pl_label_maps_to_official_market_class_and_prices_the_bonus(self):
        rows = [{'name': '개봉일 0~1시 사이 기준가 TOP 1', 'rating': 'PTG, 25UCL, 26PL',
                 'quantity': 1, 'probability': '0.5'},
                {'name': '개봉일 0~1시 사이 기준가 TOP 2', 'rating': 'PTG, 25UCL, 26PL',
                 'quantity': 1, 'probability': '0.5'}]
        with patch.object(market, '_seasons', return_value={'PTG': 863, '25UCL': 856, '26PLA': 519}), \
             patch.object(market, '_season_cards', side_effect=lambda season: [(season * 1000000 + 1, 120, {'11': 100})]):
            value = market.RankedMarket().estimate('[미니 보너스] PTG, 25UCL, 26PL Top Price 2 (11강)', rows)
        self.assertEqual(value, Decimal(100))
        key = sources.item_key('행운의 반반 BP 카드')
        tables = [[{'name': 'BP 카드 1억', 'rating': 'BP', 'quantity': 1, 'probability': '0.5'},
                   {'name': 'BP 카드 3억', 'rating': 'BP', 'quantity': 1, 'probability': '0.5'}]]
        rewards = shop.Rewards({key: sources.ODDS + '?sn=25992'}, {key: tables})
        main = rewards.item('행운의 반반 BP 카드')
        self.assertEqual((main.guaranteed, main.expected), (100_000_000, Decimal(200_000_000)))
        total = shop._sum_rewards([(3, main), (3, shop.Reward(expected=value)),
                                   (11, rewards.item('[블랙페스타] 쓸돌 코인'))])
        self.assertEqual(total.expected, Decimal(600_000_300))
        self.assertFalse(total.partial)
