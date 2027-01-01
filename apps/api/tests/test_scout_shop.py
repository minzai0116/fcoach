import json
import zlib
from base64 import b64encode
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup

from app.services import scout_coach, scout_shop as shop, scout_shop_ingame as ingame, scout_shop_market as market, scout_shop_sources as sources
from app.services import scout_shop_special as special
from app.services import scout_shop_rewards as reward_source, scout_shop_plans as plans
from app.services.scout_shop_exchange import ExchangeBox, exchange_quotes
from app.services.scout_pachinko import FestaWallet, RESET_TRIALS, reset_coin_hits, reset_outcomes, special_bundles


def product(pid, name, price, *, currency='FC', fc=None, limit=None):
    return {'id': pid, 'name': name, 'price': price, 'currency': currency,
            'fc': fc, 'limit': limit, 'components': []}


class ScoutShopTest(TestCase):
    def test_coin_threshold_focuses_one_box_and_keeps_budget_context(self):
        now = datetime(2026, 12, 7, tzinfo=shop.KST)
        state = {'ChangeItemInfo': [{'name': '목표 상자', 'coin': 45, 'itemcnt': 1, 'limit': 3},
                                    {'name': '다른 상자', 'coin': 20, 'itemcnt': 1, 'limit': 2}]}
        rewards = SimpleNamespace(index={}, prepare=lambda names: None, item=lambda name: shop.Reward(expected=Decimal(100_000_000)))
        with (patch.object(shop, 'datetime', wraps=datetime) as clock,
              patch.object(shop, 'active_products', return_value=([], False, now.isoformat())),
              patch.object(shop, '_published_sources', return_value={'events': {special.RUDOLPH_URL: state}}),
              patch.object(shop, '_reward_catalog', return_value=(rewards, False))):
            clock.now.return_value = now
            first = shop.shop_answer('45개 상자 교환이 가능할까?')
            self.assertTrue(first['_needs_budget'])
            result = shop.shop_answer('20000FC로', previous=first['shop_context'])['shop_comparison']
            self.assertEqual(result['exchange_target'], 45)
            event, = result['special']
            self.assertIsNone(event['plan'])
            box, = event['exchange_boxes']
            self.assertEqual(box['expected_bp'], '100000000')
            coin = box['coin_bonus_quote']
            self.assertGreaterEqual(coin['reach_pct'], box['reach_pct'])
            self.assertAlmostEqual(int(coin['expected_first_bp']), coin['reach_pct'] * 1_000_000, delta=5_000)

    def test_special_a_compares_direct_box_with_the_incremental_value_of_two_coins(self):
        now = datetime(2026, 12, 11, tzinfo=shop.KST)
        a_box = '[스페셜A][DR 9강 기회] 상자'
        state = {
            'SSS_ItemsList_2': [{'name': a_box, 'grade': 'A', 'cnt': 1}],
            'ChangeItemInfo': [{'name': '1코인 BP 카드', 'coin': 1, 'itemcnt': 1, 'limit': 0},
                               {'name': '20코인 상자', 'coin': 20, 'itemcnt': 1, 'limit': 2}],
        }
        values = {a_box: 190_000_000, '1코인 BP 카드': 75_000_000, '20코인 상자': 2_000_000_000}
        rewards = SimpleNamespace(index={}, prepare=lambda names: None,
                                  item=lambda name: shop.Reward(expected=Decimal(values[name])))
        with (patch.object(shop, 'datetime', wraps=datetime) as clock,
              patch.object(shop, '_published_sources', return_value={'events': {special.RUDOLPH_URL: state}}),
              patch.object(shop, '_reward_catalog', return_value=(rewards, False)),
              patch.object(scout_coach, 'compare_cards') as cards):
            clock.now.return_value = now
            answer = scout_coach.answer(None, None, '스페셜게임 A보상 코인이랑 상자중에 뭐가 더 기대값이 높아?')
            self.assertIn(f'{a_box} 쪽이 기대 BP가 높아요', answer['answer'])
            self.assertIn('1억 5천만 BP', answer['answer'])
            missing = scout_coach.answer(None, None, '스페셜 게임 상자랑 코인 뭐가 기대값이 높아?')
            self.assertIn('등급이 뭔가요', missing['answer'])
            resolved = scout_coach.answer(None, None, 'A', missing['conversation'])
            self.assertIn(f'{a_box} 쪽이 기대 BP가 높아요', resolved['answer'])
            answer = scout_coach.answer(None, None, '보유 코인 18개. 스페셜게임 DR 9강 기회상자랑 코인2개중에 뭐가 기대값이 더높아?')
            self.assertIn('코인 2개 쪽이 기대 BP가 높아요', answer['answer'])
            self.assertIn('6억 5천만 BP', answer['answer'])
            cards.assert_not_called()

    def test_conversational_bp_targets_and_fc_gain_questions(self):
        self.assertTrue(shop.shop_question('90억bp가 필요하면?'))
        self.assertTrue(shop.shop_question('5만FC면 얼마정도 뜰까'))
        self.assertEqual(shop.shop_target_followup('그럼 90억bp가 필요하면?'), 9_000_000_000)
        session = scout_coach._store({'shop': {'budget': ('FC', 20_000), 'target_shops': ('pachinko',)}})
        with (patch.object(shop, 'active_products', return_value=([], False, '2026-12-11')),
              patch.object(shop, 'available_special_shops', return_value=[])):
            reply = scout_coach.answer(None, None, '그럼 90억bp가 필요하면?', session)
        settings = scout_coach._load(reply['conversation'])['shop']
        self.assertEqual(settings['target_bp'], 9_000_000_000)
        self.assertEqual(tuple(settings['target_shops']), ('pachinko',))

    def test_budget_best_question_uses_saved_highest_plan(self):
        self.assertTrue(shop.shop_question('35851fc로 가장 많이 벌 수 있는게 뭔데?'))
        self.assertTrue(shop.shop_best_followup('그래서 제일 추천하는게 뭐야?'))
        with patch.object(shop, 'active_products') as products:
            reply = shop.shop_answer('그래서 제일 추천하는게 뭐야?', previous={'budget_best': {
                'label': '루돌프의 비밀 상점', 'spent': 19600, 'unit': 'FC', 'paid_won': 0,
                'expected_bp': '2380000000', 'basis': '확인한 보상 기준이에요.',
            }})
        self.assertIn('루돌프의 비밀 상점', reply['answer'])
        self.assertIn('19,600 FC', reply['answer'])
        products.assert_not_called()

    def setUp(self):
        self.pc_catalog = self.enterContext(patch.object(shop, 'ingame_catalog', return_value={}))
        self.enterContext(patch.object(ingame, '_verified_products', return_value=[]))

    def test_pc_notice_only_enables_official_packages_with_complete_terms(self):
        url = 'https://fconline.nexon.com/news/notice/view?n4ArticleSN=6403'
        page = BeautifulSoup('''<table>
            <tr><td colspan="4">1. 단품, 패키지 상품</td></tr>
            <tr><td>상품명</td><td>FC 온라인(PC)</td><td>FC 온라인 M(모바일)</td><td>웹 상점</td></tr>
            <tr><td>PC 판매 조건 확인</td><td>판매 [쓸돌]</td><td>-</td><td>-</td></tr>
            <tr><td>PC 조건 확인 대기</td><td>판매</td><td>-</td><td>-</td></tr>
            <tr><td>웹과 공통</td><td>판매</td><td>-</td><td>판매</td></tr>
            <tr><td>상품명</td><td>판매 가격</td><td>구매 제한</td><td>판매 기간</td><td>구성품</td></tr>
            <tr><td>PC 판매 조건 확인</td><td>99,000 넥슨캐시</td><td>계정당 1회</td>
              <td>2026.12.01(화) 00:00 ~ 12.10(목) 08:00</td><td>BP 카드 5천만 ×2<br>선수팩 6개</td></tr>
            <tr><td>PC 조건 확인 대기</td><td>99,000 넥슨캐시</td><td>-</td>
              <td>2026.12.01(화) 00:00 ~ 12.10(목) 08:00</td><td>BP 카드 5천만 ×2</td></tr>
            </table>''', 'lxml')
        catalog = ingame._catalog_from_notice(page, url)
        row, = catalog['products']
        self.assertEqual((row['price'], row['limit'], row['components']), (99_000, 1, [('BP 카드 5천만', 2), ('선수팩', 6)]))
        self.assertEqual(catalog['pending'], ['PC 조건 확인 대기'])
        self.assertEqual(ingame.active_ingame_products(catalog, datetime(2026, 12, 10, 8, tzinfo=shop.KST)), [])

    def test_december_pc_package_is_a_single_purchase_reference_until_its_end(self):
        catalog = {'notice_url': ingame._DECEMBER_NOTICE, 'pending': [ingame._DECEMBER_PACK], 'products': []}
        now = datetime(2026, 12, 1, 13, tzinfo=shop.KST)
        row, = ingame.active_ingame_products(catalog, now)
        self.assertEqual((row['price'], row['limit'], row['reference_url']), (99_000, 1, ingame._DECEMBER_PACK_TERMS))
        self.assertEqual([quantity for _, quantity in row['components']], [2, 6, 6, 40])
        self.assertFalse(ingame.active_ingame_products(catalog, datetime(2026, 12, 10, 8, tzinfo=shop.KST)))
        self.assertFalse(ingame.active_ingame_products({**catalog, 'pending': []}, now))
        official = {key: value for key, value in row.items() if key != 'reference_url'}
        self.assertEqual(ingame.active_ingame_products({**catalog, 'products': [official]}, now), [official])

    def test_verified_pc_purchase_reserves_cash_before_buying_web_products(self):
        now = datetime.now(shop.KST)
        url = 'https://fconline.nexon.com/news/notice/view?n4ArticleSN=6403'
        pc_product = {**product('pc:confirmed', 'PC 전용 상자', 99_000, currency='CASH', limit=1), 'url': url,
                      'components': [('BP 카드 5,000만', 2)], 'start': (now - timedelta(days=1)).isoformat(),
                      'end': (now + timedelta(days=1)).isoformat()}
        self.pc_catalog.return_value = {'notice_url': url, 'products': [pc_product], 'pending': []}
        rows = [product(100, '1,000 FC', 10_000, currency='CASH', fc=1000), product(101, 'BP 카드 300만', 500, limit=4)]
        with (patch.object(shop, 'active_products', return_value=(rows, False, now.isoformat())),
              patch.object(shop, '_published_sources', return_value={}), patch.object(shop, 'probability_index', return_value={}),
              patch.object(shop, 'available_special_shops', return_value=[])):
            first = shop.shop_answer('11만원 현질하면 뭐 사?')
            below = shop.shop_answer('98,999원이면 뭐 살까?')['shop_comparison']
            repeat = shop.shop_answer('인게임 99,000캐시 1개 샀어', previous=first['shop_context'])['shop_comparison']
            owned = shop.shop_answer('5500 FC로 뭐 삼?')['shop_comparison']
        comparison = first['shop_comparison']
        self.assertEqual(comparison['expected']['expected_bp'], '12000000')
        plan = comparison['ingame']['expected']
        self.assertEqual((plan['paid_won'], plan['direct_cash'], plan['spent_fc'], plan['expected_bp']),
                         (109_000, 99_000, 1000, '106000000'))
        self.assertEqual([r['quantity'] for r in plan['items']], [2, 1])
        self.assertIsNone(below['ingame']['expected'])
        self.assertEqual(repeat['purchase_history'][0]['remaining'], 0)
        self.assertIsNone(repeat['ingame']['expected'])
        self.assertNotIn('ingame', owned)

    def test_black_festa_counts_crossed_bonuses_and_excludes_previous_rewards(self):
        from app.services import scout_shop_black_festa as festa

        quote = festa.estimate(30, 20)
        self.assertEqual((quote['entries'], quote['bonus_fc'], quote['minimum_fc'], quote['expected_fc']),
                         (50, 4000, 4300, 4685.71))
        self.assertEqual([r['entries'] for r in quote['milestones']], [25, 40])
        self.assertEqual(quote['next_bonus'], {'entries': 55, 'fc': 2000, 'remaining': 5})
        self.assertEqual(festa.estimate(10, 0)['bonus_fc'], 900)
        self.assertIsNone(festa.estimate(1, 1400)['next_bonus'])
        self.assertIn('51,000,000 BP', festa.answer('쓸돌 코인 30개', datetime(2026, 12, 31, tzinfo=shop.KST), 0))

    def test_black_festa_is_included_in_forward_and_target_package_details(self):
        now = datetime(2026, 12, 1, 20, tzinfo=shop.KST)
        coin = '[블랙페스타] 쓸돌 코인'
        rows = [
            product(100, '1,000 FC', 10_000, currency='CASH', fc=1000),
            {**product(101, '쓸돌 패키지', 1000, limit=1), 'components': [('BP 카드 3억', 1), (coin, 11)]},
            {**product(102, '모바일 패키지', 1000, limit=1, currency='MC'), 'components': [('BP 카드 3억', 1), (coin, 11)]},
        ]
        self.pc_catalog.return_value = {'products': [
            {**product('pc:single', '인게임 쓸돌 패키지', 9000, currency='CASH', limit=1),
             'components': [('BP 카드 4억', 1), (coin, 16)], 'url': 'https://fconline.nexon.com/',
             'start': now.isoformat(), 'end': (now + timedelta(days=30)).isoformat()}
        ]}
        with (patch.object(shop, 'datetime', wraps=datetime) as clock,
              patch.object(shop, 'active_products', return_value=(rows, False, now.isoformat())),
              patch.object(shop, '_published_sources', return_value={}), patch.object(shop, 'probability_index', return_value={}),
              patch.object(shop, 'available_special_shops', return_value=[])):
            clock.now.return_value = now
            rule = scout_coach.answer(None, None, '쓸돌 코인 30개 있고 누적 참여 20회야. 몇 FC 받아?')
            self.assertIn('최소 4,300 FC', rule['answer'])
            comparison = scout_coach.answer(None, None, '1만 9천 원으로 뭐 사?', rule['conversation'])['shop_comparison']
            web, mixed = comparison['expected'], comparison['ingame']['expected']
            self.assertEqual((web['expected_bp'], web['incomplete'], web['black_festa']['bonus_fc']), ('300000000', False, 2000))
            self.assertEqual((mixed['expected_bp'], mixed['black_festa']['coins'], mixed['black_festa']['bonus_fc']),
                             ('700000000', 27, 4000))
            target = scout_coach.answer(None, None, '5억 BP 필요한데 얼마 현질해야 해?', rule['conversation'])['shop_comparison']['target']
            self.assertEqual((target['options'][0]['paid_won'], target['options'][0]['plan']['black_festa']['coins']), (19_000, 27))
            self.assertNotIn('black_festa', shop.shop_answer('1000 MC로 뭐 사?')['shop_comparison']['expected'])
            clock.now.return_value = datetime(2026, 12, 31, tzinfo=shop.KST)
            self.assertNotIn('black_festa', shop.shop_answer('1000 FC로 뭐 사?')['shop_comparison']['expected'])

    def test_fixed_cart_reuses_only_fc_received_before_each_payment(self):
        now = datetime(2026, 12, 2, tzinfo=shop.KST)
        rows = [
            product(100, '1,000 FC', 10_000, currency='CASH', fc=1000),
            {**product(101, '쓸돌 패키지', 1200, limit=1), 'components': [('[블랙페스타] 쓸돌 코인', 10)]},
            product(102, '선수팩 상자', 900, limit=1),
        ]
        with (patch.object(shop, 'datetime', wraps=datetime) as clock,
              patch.object(shop, 'active_products', return_value=(rows, False, now.isoformat())),
              patch.object(shop, '_published_sources', return_value={}),
              patch.object(shop, '_reward_catalog') as rewards):
            clock.now.return_value = now
            price_hint = scout_coach.answer(None, None, '10만원짜리 하나 5만원짜리 하나, 1만원 먼저 현질하고 쓸돌까지 써서 살 수 있어?')
            picker = price_hint['shop_comparison']['cart']
            self.assertIsNone(picker['plan'])
            self.assertEqual(picker['requested_cash'], 10_000)
            self.assertIn('실제 FC 가격', picker['error'])
            self.assertEqual({item['code'] for item in picker['products']}, {'101', '102'})
            reply = scout_coach.answer(None, None, '쓸돌 장바구니 1200 FC 하나랑 900 FC 하나', price_hint['conversation'])
            cart = reply['shop_comparison']['cart']
            plan = cart['plan']
            self.assertEqual(cart['requested_cash'], 10_000)
            self.assertEqual((plan['paid_won'], plan['baseline_won'], plan['needed_fc']), (20_000, 30_000, 1200))
            self.assertEqual([(row['id'], row['quantity'], row['used_fc'], row['earned_fc']) for row in plan['steps']],
                             [(101, 1, 0, 1000), (102, 1, 900, 0)])
            edit = scout_coach.answer(None, None, '쓸돌 장바구니 수정', reply['conversation'])
            self.assertEqual(edit['shop_comparison']['cart']['items'], {'101': 1, '102': 1})
            exceeded = scout_coach.answer(None, None, '쓸돌 장바구니 상품코드 101 2개, 상품코드 102 1개')
            self.assertIn('남은 구매 한도가 1개', exceeded['shop_comparison']['cart']['error'])
            clock.now.return_value = datetime(2026, 12, 31, tzinfo=shop.KST)
            expired = scout_coach.answer(None, None, '쓸돌 장바구니 상품코드 101 1개, 상품코드 102 1개')['shop_comparison']['cart']
            self.assertEqual((expired['active'], expired['plan']['paid_won'], expired['plan']['reused_fc']), (False, 30_000, 0))
        rewards.assert_not_called()

    def test_target_bp_reuses_only_guaranteed_fc_and_inherits_reported_progress(self):
        now = datetime(2026, 12, 2, tzinfo=shop.KST)
        coin = '[블랙페스타] 쓸돌 코인'
        rows = [
            product(100, '1,000 FC', 10_000, currency='CASH', fc=1000),
            {**product(101, '쓸돌 패키지', 1200, limit=1), 'components': [('BP 카드 20억', 1), (coin, 10)]},
            product(102, 'BP 카드 30억', 1900, limit=1),
        ]
        with (patch.object(shop, 'datetime', wraps=datetime) as clock,
              patch.object(shop, 'active_products', return_value=(rows, False, now.isoformat())),
              patch.object(shop, '_published_sources', return_value={}), patch.object(shop, 'probability_index', return_value={}),
              patch.object(shop, 'available_special_shops', return_value=[])):
            clock.now.return_value = now
            question = '50억비피 필요해'
            first = scout_coach.answer(None, None, question)['shop_comparison']['target']
            self.assertEqual(first['festa_progress'], 0)
            self.assertEqual(first['reinvestment'][0]['paid_won'], 30_000)
            report = scout_coach.answer(None, None, '쓸돌 20회 이미 진행했어')
            self.assertIn('누적 20회를 반영', report['answer'])
            self.assertIn('5회 더 참여', report['answer'])
            stored = scout_coach.answer(None, None, question, report['conversation'])
            result = stored['shop_comparison']['target']
            plan, = result['reinvestment']
            self.assertEqual(result['festa_progress'], 20)
            self.assertEqual((plan['expected_bp'], plan['paid_won'], plan['baseline_won']), ('5000000000', 20_000, 40_000))
            self.assertEqual([(step['earned_fc'], step['used_fc']) for step in plan['steps']], [(2_100, 0), (0, 1_900)])
            updated = scout_coach.answer(None, None, '쓸돌 40회까지 이미 했어', stored['conversation'])
            new_target = updated['shop_comparison']['target']
            self.assertEqual((new_target['festa_progress'], new_target['reinvestment'][0]['paid_won']), (40, 30_000))
            cart = scout_coach.answer(None, None, '쓸돌 장바구니 1200 FC 하나랑 1900 FC 하나', updated['conversation'])
            adjusted = scout_coach.answer(None, None, '쓸돌 20번 했어', cart['conversation'])['shop_comparison']['cart']
            self.assertEqual((adjusted['progress'], adjusted['plan']['paid_won']), (20, 20_000))
            self.assertIsNone(shop.black_festa.reported_progress('쓸돌 누적 20회 참여하면?'))
            self.assertFalse(shop.shop_question('50억 BP로 스쿼드 추천해줘'))

    def test_package_rebate_can_pay_for_pachinko_after_package_checkout(self):
        package = {**product(101, '쓸돌 패키지', 1200, limit=1), 'components': [('[블랙페스타] 쓸돌 코인', 10)]}
        products = [(package, shop.Reward(expected=Decimal(30)))]
        topups = [product(100, '1,000 FC', 10_000, currency='CASH', fc=1000)]
        funding = shop._topups(topups, 100_000)
        candidates, exhaustive = shop.reinvestment.purchase_options(products, [], funding[-1][1], 100_000, 20,
                                                                    shop._pack_frontier, shop._pack_frontier([], 100_000, True))
        self.assertTrue(exhaustive)
        ticket = {'spent_fc': 2200, 'expected_bp': '70', 'strategy': 'normal', 'items': []}
        tickets = shop.reinvestment.ticket_options({'pachinko': [(2200, 70, ticket)]}, 10_000)
        plan = shop.reinvestment.optimize_plans(products, [], candidates, tickets, funding, topups, 100_000, 20, 100)[0]
        self.assertEqual((plan['kind'], plan['expected_bp'], plan['paid_won'], plan['baseline_won']), ('pachinko', '100', 20_000, 40_000))
        ticket_step, = plan['ticket_steps']
        self.assertEqual((plan['steps'][0]['used_fc'], ticket_step['used_fc'], ticket_step['balance_fc']), (0, 2100, 700))
        affordable = shop.reinvestment.optimize_plans(products, [], candidates, tickets, funding, topups, 20_000, 20)[0]
        self.assertEqual((affordable['expected_bp'], affordable['paid_won']), ('100', 20_000))

    def test_budget_uses_cash_once_across_both_special_shops_and_reuses_coins(self):
        package = {**product(101, '쓸돌 패키지', 1200, limit=1),
                   'components': [('[블랙페스타] 쓸돌 코인', 10)]}
        products = [(package, shop.Reward(expected=Decimal(30)))]
        topups = [product(100, '1,000 FC', 10_000, currency='CASH', fc=1000)]
        funding = shop._topups(topups, 20_000)
        candidates, _ = shop.reinvestment.purchase_options(products, [], 2000, 20_000, 0,
                                                          shop._pack_frontier, shop._pack_frontier([], 20_000, True))
        frontiers = {'keys': [(600, 20, {'spent_fc': 600, 'items': []})],
                     'pachinko': [(800, 40, {'spent_fc': 800, 'items': []})]}
        tickets = shop.reinvestment.ticket_options(frontiers, 2000)
        plan = shop.reinvestment.optimize_plans(products, [], candidates, tickets, funding, topups, 20_000, 0)[0]
        self.assertEqual((plan['expected_bp'], plan['paid_won'], plan['reused_fc']), ('90', 20_000, 1000))
        self.assertEqual([(step['kind'], step['balance_fc']) for step in plan['ticket_steps']], [('keys', 1200), ('pachinko', 400)])
        winner = shop._budget_recommendation(None, None, [], [plan], funding, 'KRW')
        self.assertEqual(winner['checkout']['expected_bp'], '90')
        goal = shop.reinvestment.optimize_plans(products, [], candidates, tickets, funding, topups, 20_000, 0, 100)[0]
        self.assertFalse(goal['reaches_target'])
        self.assertEqual(goal['expected_bp'], '90')

    def test_membership_comparison_uses_grade_and_remaining_monthly_purchases(self):
        now = datetime.now(shop.KST)
        rows = [
            product(100, '500 (+10) FC', 5000, currency='CASH', fc=510),
            product(101, '5,000 (+400) FC', 50_000, currency='CASH', fc=5400),
            product(102, 'BP 카드 300만', 500, limit=4),
        ]
        discounts = [
            {**product(630039, '[멤버십할인] 1,000 (+40) FC', 5000, currency='CASH', fc=1040, limit=1), 'membership_tier': 'silver'},
            {**product(630040, '[멤버십할인] 3,000 (+180) FC', 15_000, currency='CASH', fc=3180, limit=1), 'membership_tier': 'silver'},
            {**product(630041, '[멤버십할인] 5,000 (+400) FC', 25_000, currency='CASH', fc=5400, limit=1), 'membership_tier': 'gold'},
        ]
        with (patch.object(shop, 'active_products', return_value=(rows, False, now.isoformat())),
              patch.object(shop, '_published_sources', return_value={}), patch.object(shop, 'probability_index', return_value={}),
              patch.object(shop, 'available_special_shops', return_value=[]),
              patch.object(shop, 'membership_topups', return_value=discounts) as source):
            first = scout_coach.answer(None, None, '5만원 현질하면 뭐 사?')
            self.assertEqual(first['shop_comparison']['fc_budget'], 5400)
            source.assert_not_called()
            gold = scout_coach.answer(None, None, '골드 멤버십 할인 적용', first['conversation'])
            self.assertEqual(gold['shop_comparison']['fc_budget'], 10_130)
            self.assertCountEqual([item['fc'] for item in gold['shop_comparison']['membership']['used']], [1040, 3180, 5400])
            silver = scout_coach.answer(None, None, '실버 멤버십 할인 적용', gold['conversation'])
            self.assertEqual(silver['shop_comparison']['fc_budget'], 7280)
            bought = scout_coach.answer(None, None, '25,000캐시 멤버십 상품 1개 샀어', gold['conversation'])
            self.assertEqual(bought['shop_comparison']['fc_budget'], 7280)
            self.assertEqual(bought['shop_comparison']['purchase_history'][0]['remaining'], 0)
            regular = scout_coach.answer(None, None, '일반 충전으로 다시 비교', bought['conversation'])
            again = scout_coach.answer(None, None, '골드 멤버십 할인 적용', regular['conversation'])
            self.assertEqual(again['shop_comparison']['fc_budget'], 7280)

    def test_target_bp_quotes_minimum_cash_and_supports_followups(self):
        now = datetime.now(shop.KST)
        rows = [
            product(100, '1,000 FC', 10_000, currency='CASH', fc=1000),
            product(101, '2,500 FC', 20_000, currency='CASH', fc=2500),
            product(102, 'BP 카드 30억', 1000, limit=1),
            product(103, 'BP 카드 24억', 700, limit=2),
        ]
        discount = {**product(104, '골드 할인 FC', 5000, currency='CASH', fc=1000, limit=1), 'membership_tier': 'gold'}
        self.pc_catalog.return_value = {'products': [
            {**product('pc:single', 'PC 전용 상자', 9000, currency='CASH', limit=1), 'components': [('BP 카드 45억', 1)],
             'start': (now - timedelta(days=1)).isoformat(), 'end': (now + timedelta(days=1)).isoformat(),
             'url': 'https://fconline.nexon.com/'}
        ]}
        with (patch.object(shop, 'active_products', return_value=(rows, False, now.isoformat())),
              patch.object(shop, '_published_sources', return_value={}), patch.object(shop, 'probability_index', return_value={}),
              patch.object(shop, 'available_special_shops', return_value=[]),
              patch.object(shop, 'membership_topups', return_value=[discount])):
            first = scout_coach.answer(None, None, '50억비피 필요한데 얼마 질러야됨?')
            comparison = first['shop_comparison']['target']
            self.assertEqual(comparison['target_bp'], '5000000000')
            self.assertEqual([(row['kind'], row['paid_won']) for row in comparison['options']], [('ingame', 19_000), ('retail', 20_000)])
            self.assertTrue(all(row['reaches_target'] for row in comparison['options']))
            lowered = scout_coach.answer(None, None, '그럼 25억은?', first['conversation'])
            self.assertEqual(lowered['shop_comparison']['target']['options'][0]['paid_won'], 9000)
            gold = scout_coach.answer(None, None, '골드 멤버십 할인 적용', lowered['conversation'])
            self.assertEqual(gold['shop_comparison']['target']['options'][0]['paid_won'], 5000)
            capped = scout_coach.answer(None, None, '그럼 1조 5천억 BP는?', first['conversation'])
            self.assertEqual(capped['shop_comparison']['target']['target_bp'], '1500000000000')
            self.assertFalse(any(row['reaches_target'] for row in capped['shop_comparison']['target']['options']))
            forward = scout_coach.answer(None, None, '3만원 현질하면 50억 BP 나와?', gold['conversation'])
            self.assertNotIn('target', forward['shop_comparison'])
            self.assertEqual(forward['shop_comparison']['budget_won'], 30_000)
        self.assertIsNone(shop._target_bp('10억 BP 있고 50억까지 얼마 현질해야 해?'))

    def test_official_monthly_discount_product_requires_grade_and_end_date(self):
        page = BeautifulSoup('''
            <img alt="[멤버십할인] 5,000 (+400) FC">
            <p>골드 이상 구매제한 월 1회 할인</p>
            <h3>[멤버십할인] 5,000 (+400) FC</h3>
            <p>2026.12.01(화) 00:00 ~ 12.31(목) 23:59</p>
            <p>25,000 CASH</p><p>수량</p><button>구매하기 (0/1)</button>
        ''', 'lxml')
        self.assertIsNone(sources._product(page, 630041))
        row = sources._product(page, 630041, membership=True)
        self.assertEqual((row['price'], row['fc'], row['limit'], row['membership_tier']), (25_000, 5400, 1, 'gold'))

    def test_production_snapshot_requires_fresh_official_sources(self):
        checked = datetime.now(shop.KST)
        snapshot = {'checked_at': checked.isoformat(), 'index': {'pack': shop.ODDS + '?sn=1'},
                    'tables': {'1': []}, 'events': {}, 'market_values': {}}

        def encode(data):
            return b64encode(zlib.compress(json.dumps(data).encode())).decode()

        encoded = encode(snapshot)
        with patch.object(shop, '_SOURCE_CACHE') as cache:
            cache.get_json.return_value = encoded
            cache.redis_enabled = True
            shop.accept_shop_publication(encoded)
            cache.set_json.assert_called_once_with(shop._SOURCE_KEY, encoded, ttl_sec=shop._SOURCE_TTL)
            cache.reset_mock()
            for invalid in ('invalid', encode({**snapshot, 'checked_at': (checked - timedelta(hours=1)).isoformat()}),
                            encode({**snapshot, 'index': {'pack': 'https://example.com'}})):
                with self.assertRaises(ValueError):
                    shop.accept_shop_publication(invalid)
            cache.set_json.assert_not_called()

    def test_published_shop_format_preserves_dates_price_and_purchase_limit(self):
        page = BeautifulSoup('''
          <img alt="BP 묶음"><span>구매제한 계정 2회</span><h3>BP 묶음</h3>
          <p>2026.11.26(목) 12:00 ~ 01.01(금) 00:00</p>
          <del>1,500</del><strong>1,000</strong><span>FC</span>
          <p>수량</p><button>구매하기 (0/2)</button>
          <h4>구성품</h4><img alt="BP 카드 1만"><span>x 3</span><b>BP 카드 1만</b>
          <p>구매 유의 사항</p>
        ''', 'lxml')
        row = sources._product(page, 900001)
        self.assertEqual((row['price'], row['currency'], row['limit']), (1000, 'FC', 2))
        self.assertEqual(row['components'], [('BP 카드 1만', 3)])
        self.assertEqual(row['end'], '2027-01-01T00:00:00+09:00')

    def test_regular_fc_cash_bundle_and_official_list_links(self):
        page = BeautifulSoup('''
          <img alt="3,000 (+180) FC"><h3><span>3,000</span> (+180) FC</h3>
          <p>2018.08.16(목) 00:00 ~</p><strong>30,000 CASH</strong>
          <p>수량</p><button>구매하기</button>
        ''', 'lxml')
        row = sources._product(page, 519225)
        self.assertEqual((row['name'], row['price'], row['fc'], row['end']),
                         ('3,000 (+180) FC', 30_000, 3_180, None))

    def test_shop_catalog_uses_public_listing_tabs_and_stops_at_empty_page(self):
        def listing(url):
            params = sources.parse_qs(sources.urlsplit(url).query)
            self.assertEqual((params['n1TabType'], params['strSType']), (['1'], ['[]']))
            if params['n1PageNo'] == ['2']:
                body = '<li class="none">상품 정보가 없습니다.</li>'
            else:
                body = '''<li><div class="product-inner"><p class="text">BP 카드 1만</p>
                  <a class="bt-view-product-03" href="/Shop/View?strPid=48227">상세</a></div></li>
                  <li><div class="product-inner"><p class="text">[멤버십] 상품</p>
                  <a class="bt-view-product-03" href="/Shop/View?strPid=519225">상세</a></div></li>'''
            return BeautifulSoup(f'<section class="list-product"><ul class="product">{body}</ul></section>', 'lxml')

        with patch.object(sources, '_html', side_effect=listing) as reader:
            self.assertEqual(sources._listed_products(1), ({48227}, False))
            self.assertEqual(reader.call_count, 2)

    def test_official_nested_bp_odds_track_minimum_and_weighted_average(self):
        leaf = BeautifulSoup('''<h3 class="name">행운의 BP 카드</h3><table><tbody>
          <tr><td class="rating" rowspan="2">BP</td><td class="name">10000</td>
          <td class="amount">1</td><td class="percent">25%</td></tr>
          <tr><td class="name">20000</td><td class="amount">1</td><td class="percent">75%</td></tr>
        </tbody></table>''', 'lxml')
        url = sources.ODDS + '?sn=999991'
        with (patch.object(sources, '_html', return_value=leaf), patch.object(sources, '_CACHE') as cache):
            cache.get_json.return_value = None
            reward = shop.Rewards({sources.item_key('행운의 BP 카드'): url}).item('행운의 BP 카드')
        self.assertEqual((reward.guaranteed, reward.expected, reward.sources), (10_000, Decimal(17_500), {url}))

    def test_immediate_bp_is_not_a_fallback_expected_value(self):
        rows = [product(519225, '3,000 FC', 30_000, currency='CASH', fc=3000),
                product(900001, 'BP 카드 50만', 1000, limit=1),
                product(900002, '확률 보상이 있는 선수팩', 1100)]
        with (patch.object(shop, 'active_products', return_value=(rows, False, '2026-11-27T12:00:00+09:00')),
              patch.object(shop, 'probability_index', side_effect=sources.ShopSourceError('unavailable')),
              patch.object(shop, 'available_special_shops', return_value=[])):
            result = shop.shop_answer('3만원 현질')['shop_comparison']
        self.assertIsNone(result['expected'])
        self.assertEqual(result['guaranteed']['guaranteed_bp'], '500000')

    def test_owned_fc_and_mileage_use_exact_currency_without_topup(self):
        rows = [product(519225, '5,000 (+400) FC', 50_000, currency='CASH', fc=5400),
                product(900001, 'BP 카드 100만', 5500, limit=1),
                product(900002, 'BP 카드 300만', 5000, currency='MP', limit=1)]
        with (patch.object(shop, 'active_products', return_value=(rows, False, '2026-11-27T18:00:00+09:00')),
              patch.object(shop, '_published_sources', return_value={}),
              patch.object(shop, 'probability_index', return_value={}),
              patch.object(shop, '_topups') as topups,
              patch.object(shop, 'available_special_shops', return_value=[]) as events,
              patch.object(scout_coach, '_ask_model') as model):
            fc = scout_coach.answer(None, None, '5500fc로 뭐사는게 좋을까?')['shop_comparison']
            mp = scout_coach.answer(None, None, '5천 마일리지로 뭐 살까?')['shop_comparison']
            mc = scout_coach.answer(None, None, '5500MC로 뭐 살까?')
        self.assertEqual((fc['budget_unit'], fc['fc_budget'], fc['expected']['spent_fc']), ('FC', 5500, 5500))
        self.assertEqual((fc['expected']['paid_won'], fc['expected']['topups']), (0, []))
        self.assertEqual((mp['budget_unit'], mp['guaranteed']['spent_amount'], mp['guaranteed']['guaranteed_bp']),
                         ('MP', 5000, '3000000'))
        self.assertEqual(mc['shop_comparison']['status'], 'no_products')
        self.assertIn('FC 온라인 M 게임 내 상점', mc['answer'])
        topups.assert_not_called()
        events.assert_called_once()
        model.assert_not_called()

    def test_wallet_parser_recognizes_units_without_routing_bp_squads_to_the_shop(self):
        for prompt, budget in [('5,500 에프씨로 뭐 살까?', ('FC', 5500)), ('MP 1만 2천으로 뭐 사?', ('MP', 12000)),
                               ('넥슨 캐시 5만으로 충전', ('CASH', 50000)), ('5만 원으로 뭐 사?', ('KRW', 50000))]:
            with self.subTest(prompt=prompt):
                self.assertTrue(shop.shop_question(prompt))
                self.assertEqual(shop._shop_budget(prompt), budget)
        self.assertIsNone(shop._shop_budget('5500 FC와 3만 원으로 뭐 사?'))
        self.assertFalse(shop.shop_question('100억 BP로 4-1-2-3 공격진 짜줘'))
        self.assertFalse(shop.shop_question('MC 시즌 호돈 특징 뭐야?'))

    def test_colloquial_cash_amount_opens_the_same_comparison_as_standard_won(self):
        prompt = '50마넌 현질하면 머가 젤 좋나요? 그리고 얼마정도 뜨나요'
        rows = [product(519225, '10,000 (+1,000) FC', 100_000, currency='CASH', fc=11_000),
                product(900001, 'BP 카드 2억', 11_000)]
        with (patch.object(shop, 'active_products', return_value=(rows, False, '2026-11-29T18:00:00+09:00')),
              patch.object(shop, '_published_sources', return_value={}),
              patch.object(shop, 'probability_index', return_value={}),
              patch.object(shop, 'available_special_shops', return_value=[]),
              patch.object(scout_coach, '_ask_model') as model):
            reply = scout_coach.answer(None, None, prompt)
            standard = scout_coach.answer(None, None, '50만 원 현질하면 뭐가 제일 좋아요?')
        comp = reply['shop_comparison']
        self.assertEqual(comp, standard['shop_comparison'])
        self.assertEqual((comp['status'], comp['budget_won'], comp['fc_budget']), ('ready', 500_000, 55_000))
        self.assertEqual(comp['expected']['expected_bp'], '1000000000')
        self.assertTrue(reply['sources'])
        model.assert_not_called()

    def test_colloquial_won_still_requires_one_budget_and_respects_the_cap(self):
        for prompt, amount in (('50 마넌으로 머가 젤 좋나요?', 500_000), ('5마논으로 뭐 삼?', 50_000),
                               ('3만넌 현질', 30_000), ('5처넌으로 뭐 삼?', 5_000),
                               ('5만 2천 원으로 뭐 사?', 52_000), ('1.5마넌으로 뭐 삼?', 15_000)):
            with self.subTest(prompt=prompt):
                self.assertTrue(shop.shop_question(prompt))
                self.assertEqual(shop._shop_budget(prompt), ('KRW', amount))
        for prompt in ('30마넌이랑 50마넌 비교', '50마넌이랑 5,500 FC', '101마넌 현질'):
            with self.subTest(prompt=prompt):
                self.assertIsNone(shop._shop_budget(prompt))

    def test_retail_uses_the_best_combination_without_small_fc_fillers(self):
        items = [product(900001, 'BP 카드 4천', 3000),
                 product(900002, 'BP 카드 2400', 1300, limit=2),
                 product(900003, 'BP 카드 1천', 100, limit=3),
                 product(900004, 'BP 카드 500', 100, currency='MP')]
        with (patch.object(shop, 'active_products', return_value=(items, False, '2026-11-29T18:00:00+09:00')),
              patch.object(shop, '_published_sources', return_value={}),
              patch.object(shop, 'probability_index', return_value={}),
              patch.object(shop, 'available_special_shops', return_value=[])):
            comp = shop.shop_answer('6300FC로 뭐 삼?')['shop_comparison']
            mileage = shop.shop_answer('100MP로 뭐 삼?')['shop_comparison']
            small = shop.shop_answer('300FC로 뭐 삼?')['shop_comparison']
        self.assertEqual(comp['candidate_count'], 2)
        self.assertEqual({item['price_fc'] for item in comp['item_estimates']}, {1300, 3000})
        for plan in (comp['guaranteed'], comp['expected']):
            self.assertEqual((plan['spent_fc'], plan['remaining_fc'], plan['expected_bp']), (5600, 700, '8800'))
            self.assertEqual([(row['unit_fc'], row['quantity']) for row in plan['items']], [(3000, 1), (1300, 2)])
        self.assertEqual(mileage['expected']['expected_bp'], '500')
        self.assertEqual(small['status'], 'no_products')

    def test_reported_purchases_reuse_budget_and_reduce_the_account_limit(self):
        items = [product(44750, '더블 선수팩 상자', 7900, limit=1),
                 product(44743, '확정 에디션', 14900, limit=3),
                 product(44744, '3스타 선수팩 패키지', 14900),
                 product(44749, 'SPT 포함 Top Price 1400 (5~10강, 106+)', 990, limit=1)]
        rewards = {'더블 선수팩 상자': 1_000_000, '확정 에디션': 800_000,
                   '3스타 선수팩 패키지': 500_000, items[-1]['name']: 100_000}
        with (patch.object(shop, 'active_products', return_value=(items, False, '2026-11-30T12:00:00+09:00')),
              patch.object(shop, '_published_sources', return_value={}),
              patch.object(shop, 'probability_index', return_value={}),
              patch.object(shop, 'available_special_shops', return_value=[]),
              patch.object(shop.Rewards, 'item', side_effect=lambda name: shop.Reward(rewards[name], Decimal(rewards[name]))),
              patch.object(scout_coach, '_ask_model') as model):
            first = scout_coach.answer(None, None, '45000FC로 뭐 삼?')
            one = scout_coach.answer(None, None, '7,900 FC 상자는 이미 1개 샀어', first['conversation'])
            ambiguous = scout_coach.answer(None, None, '14,900 FC 2개 샀어', one['conversation'])
            two = scout_coach.answer(None, None, '14,900 FC 확정 에디션 2개 샀어', ambiguous['conversation'])
            inline = scout_coach.answer(None, None, '5500FC로 뭐 삼? SPT 포함 Top Price 1400 (5~10강, 106+) 1회 구매했어')
        model.assert_not_called()
        self.assertEqual(first['shop_comparison']['purchase_history'], [])
        self.assertEqual(one['shop_comparison']['fc_budget'], 45000)
        self.assertEqual(one['shop_comparison']['purchase_history'],
                         [{'name': '더블 선수팩 상자', 'purchased': 1, 'remaining': 0}])
        self.assertIn('상품이 여러 개', ambiguous['answer'])
        self.assertEqual(two['shop_comparison']['purchase_history'][1],
                         {'name': '확정 에디션', 'purchased': 2, 'remaining': 1})
        chosen = {p['name']: p['quantity'] for p in two['shop_comparison']['expected']['items']}
        self.assertEqual(chosen['확정 에디션'], 1)
        self.assertNotIn('더블 선수팩 상자', chosen)
        self.assertEqual(inline['shop_comparison']['purchase_history'][0]['remaining'], 0)
        self.assertEqual([p['limit'] for p in items], [1, 3, None, 1])

    def test_mileage_price_parsing_does_not_read_fc_rewards_as_cash(self):
        page = BeautifulSoup('''<h1>BP 카드 500만</h1>
            <p>2026.11.05(목) 08:00 ~ 2027.01.01(금) 00:00</p><p>10,000 MP</p>
            <p>적립 마일리지 500 FC</p><button>구매하기</button>''', 'lxml')
        row = sources._product(page, 12345)
        self.assertEqual((row['price'], row['currency'], row['fc']), (10000, 'MP', None))

    def test_30k_recommendation_uses_full_card_prices_without_exposing_odds(self):
        rows = [product(519225, '3,000 (+180) FC', 30_000, currency='CASH', fc=3180),
                product(519224, '1,000 (+40) FC', 10_000, currency='CASH', fc=1040),
                product(900001, 'BP 카드 100만', 1000, limit=2),
                product(900002, '선수팩', 1050, limit=2),
                product(900003, '시세 없는 보상', 1200)]
        odds = {'선수팩': sources.ODDS + '?sn=999999'}
        outcomes = [[{'name': 'SPT 리베리 8강', 'rating': '', 'quantity': 1, 'probability': '1'}]]
        with (patch.object(shop, 'active_products', return_value=(rows, False, '2026-11-26T12:00:00+09:00')),
              patch.object(shop, 'probability_index', return_value=odds),
              patch.object(reward_source, 'probability_groups', return_value=outcomes),
              patch.object(reward_source, '_season_meta_map', return_value={100: {'image': '/SPT.png'}}),
              patch.object(reward_source.player_name_catalog, 'get', return_value={100001111: '리베리'}),
              patch.object(reward_source, 'card_price', return_value={'bp': '3000000'}),
              patch.object(shop, 'available_special_shops', return_value=[]),
              patch.object(scout_coach, '_ask_model') as model):
            reply = scout_coach.answer(None, None, '3만 원이면 뭐 사는 게 좋아?')
        model.assert_not_called()
        comp = reply['shop_comparison']
        self.assertEqual((comp['budget_won'], comp['fc_budget'], comp['unpriced_count']), (30_000, 3180, 1))
        self.assertEqual(comp['guaranteed']['guaranteed_bp'], '2000000')
        self.assertEqual((comp['expected']['expected_bp'], comp['expected']['guaranteed_bp']), ('7000000', '1000000'))
        self.assertEqual(comp['expected']['items'][0]['quantity'], 1)
        self.assertFalse(any(source['url'].startswith(sources.ODDS + '?') for source in reply['sources']))

    def test_rank_pricing_uses_official_weights_and_eligible_strengthened_prices(self):
        rows = [
            {'name': '개봉일 0~1시 사이 기준가 TOP 1', 'rating': 'SPT', 'quantity': 1, 'probability': '0.25'},
            {'name': '개봉일 0~1시 사이 기준가 TOP 2', 'rating': 'SPT', 'quantity': 1, 'probability': '0.75'},
        ]
        cards = [
            (867000001, 108, {'1': 1000, '5': 50, '6': 200}),
            (867000002, 110, {'5': 100}),
            (867000003, 105, {'5': 2000}),
        ]
        with (patch.object(market, '_seasons', return_value={'SPT': 867}),
              patch.object(market, '_season_cards', return_value=cards)):
            value = market.RankedMarket().estimate('SPT Top Price 2 (5~6강, 106+)', rows)
        self.assertEqual(value, Decimal(125))

    def test_unknown_rewards_keep_their_probability_in_the_total(self):
        rows = [
            {'name': 'BP 카드 1만', 'rating': '', 'quantity': 2, 'probability': '0.4'},
            {'name': '교환 재료', 'rating': '', 'quantity': 1, 'probability': '0.6'},
        ]
        reward = shop.Rewards({})._group('보상 상자', rows, ())
        self.assertEqual((reward.guaranteed, reward.expected, reward.partial), (0, Decimal(8000), True))

    def test_key_boost_and_exchange_use_each_realized_balance(self):
        with patch.object(special, '_KEY_TRIALS', 2):
            counts = special._key_counts(11, [(1, 1), (3, 0), (20, 0), (800, 0)], 2)
        self.assertEqual(counts, {12: 2})
        exchange = special._exchange_table(13, [(1, 2, None), (6, 50, 1)])
        self.assertEqual((exchange[5], exchange[6], exchange[13]), (10, 50, 64))

    def test_first_box_budget_uses_actual_topups_and_marginal_chance(self):
        box = ExchangeBox('교환 상자', 120, 100, False)
        hits = {120: (0, 0.2, 0.5, 0.3)}
        costs = (0, 50_000, 55_000, 60_000)
        topups = ((10_000, 1000), (500_000, 50_000))
        quote, = exchange_quotes([box], hits, costs, 50_000, topups, 500_000)
        self.assertEqual((quote['mean_budget'], quote['reach_pct'], quote['expected_bp']), (555_000, 20.0, '100'))
        self.assertEqual((quote['budget_50'], quote['budget_90']), (550_000, 600_000))
        self.assertEqual(quote['nearby'], {'extra_won': 50_000, 'total_won': 550_000, 'reach_pct': 70.0,
                                           'expected_box_gain_bp': '50'})
        estimate, = exchange_quotes([box], hits, costs, None, topups)
        self.assertEqual(estimate['budget_unit'], 'KRW')
        self.assertNotIn('reach_pct', estimate)
        self.assertNotIn('nearby', estimate)

    def test_exchange_probability_budgets_use_the_monthly_discount_once(self):
        box = ExchangeBox('교환 상자', 3, 100, False)
        quote, = exchange_quotes([box], {3: (0, 0.2, 0.3, 0.5)}, (0, 1000, 2000, 3000), 2000,
                                 ((10_000, 1000), (5000, 1000, 1)), 15_000, cash_unit='CASH')
        self.assertEqual((quote['budget_unit'], quote['budget_50'], quote['budget_90'], quote['reach_pct']),
                         ('CASH', 15_000, 25_000, 50.0))

    def test_first_exchange_respects_key_boost_and_coin_board(self):
        key_hits = special._key_first_hits((1, 0, 0, 0), 2, (12, 13), 10)
        self.assertEqual(key_hits[12][11], 1.0)
        self.assertEqual(key_hits[13][12], 1.0)
        coin_hits = special._coin_first_hits((1, 15, 94))
        self.assertEqual(coin_hits[1], (0, 1))
        self.assertAlmostEqual(coin_hits[15][1], 1 / 49)
        self.assertEqual(sum(coin_hits[94][:49]), 0)
        self.assertAlmostEqual(sum(coin_hits[94]), 1)

    def test_double_draw_single_box_value_uses_the_better_reward(self):
        name = dict(special._KEY_EXCHANGES)[120]
        rewards = SimpleNamespace(tables={sources.item_key(name): [[
            {'name': '낮은 보상', 'probability': '0.5', 'quantity': 1},
            {'name': '높은 보상', 'probability': '0.5', 'quantity': 1},
        ]]}, item=lambda name: shop.Reward(expected=Decimal(1 if name == '낮은 보상' else 3)))
        boxes, *_ = special._key_exchange_rewards(rewards)
        box = next(box for box in boxes if box.cost == 120)
        self.assertEqual(box.expected_bp, 2.5)
        self.assertFalse(box.incomplete)

    def test_fixed_pachinko_reset_matches_coin_exchange_calculation(self):
        sizes = (1, 1, 0, 3, 0)
        coins = (2, 1, 1, 1, 1)
        outcomes = reset_outcomes(sizes, 7)
        # Two SS grades in the first two paid draws require a reset after the first.
        self.assertGreater(outcomes[2][(0, 2, 0, 0, 0)], 0)
        item, bonus = reset_coin_hits(sizes, coins, (10,), 3)
        for hits, extra in ((item, 0), (bonus, 3)):
            expected = sum(weight for counts, weight in outcomes[7].items()
                           if sum(count * value for count, value in zip(counts, coins)) + extra >= 10)
            self.assertAlmostEqual(sum(hits[10][:8]), expected / RESET_TRIALS)
            self.assertAlmostEqual(sum(hits[10]), 1)

    def test_pachinko_festa_requires_earlier_purchase_and_bonus_eligibility(self):
        self.assertGreater(FestaWallet(14_500, 0).order((0, 0, 0, 0, 0, 1, 0))[0], 14_500)
        self.assertGreater(FestaWallet(33_400, 0).order((0, 0, 0, 1, 0, 0, 0))[0], 33_400)
        self.assertGreater(FestaWallet(33_400, 0).order((0, 0, 6, 0, 0, 0, 1))[0], 33_400)
        wallet = FestaWallet(33_400, 0)
        counts = (0, 0, 7, 0, 0, 2, 0)
        required, sequence = wallet.order(counts)
        self.assertLessEqual(required, 33_400)
        self.assertEqual(len(sequence), 9)
        self.assertIn((23, (43_100, counts[2:6])), special_bundles(wallet.gross_limit()))

    def test_lucky_seven_optimizes_item_and_coin_purchases_independently(self):
        normal_options = {0: (0, (0, 0))}
        special_options = special._ticket_options(special._SSS_BUNDLES, 33_400)
        board = special._sss_board_evaluator([100.0] * 5, [(1, 2.0, None)], 17)
        item, bonus_item, coin = special._select_pachinko_purchases(
            normal_options, special_options, 33_400, 0, board, (1000, 1500, 4000), ('special',), compare_bonus=True)
        item_plan = item['special'][1]
        self.assertEqual(item_plan, bonus_item['special'][1])
        upgrades = coin['special', True][1]
        draws = coin['special', False][1]
        self.assertEqual((item_plan.special_draws, item_plan.sss_upgrades, item_plan.expected_bp), (13, 1, 5300))
        self.assertEqual((upgrades.special_draws, upgrades.bonus_coins, upgrades.expected_bp), (13, 15, 1330))
        self.assertEqual((draws.special_draws, draws.bonus_coins, draws.expected_bp), (17, 8, 1716))
        self.assertEqual((upgrades.special_tickets, draws.special_tickets), (17, 17))
        self.assertEqual((draws.ss_upgrades, draws.spent_fc), (1, 33_100))
        self.assertEqual((item_plan.board.reach_pct(15), upgrades.board.reach_pct(15)), (0, 100))
        same_cost = special._pachinko_ticket_swap(upgrades, 0, board)
        self.assertEqual((same_cost.spent_fc, same_cost.special_draws, same_cost.bonus_coins, same_cost.expected_bp),
                         (upgrades.spent_fc, 17, 6, 1712))
        self.assertEqual((same_cost.ss_upgrades, same_cost.sss_upgrades), (0, 0))

    def test_lucky_seven_coin_only_increases_odds_at_bonus_draw(self):
        baseline = special._coin_first_hits((12,))[12]
        bonus = special._coin_first_hits((12,), 3)[12]
        self.assertEqual(bonus[:7], baseline[:7])
        self.assertGreater(sum(bonus[:8]), sum(baseline[:8]))

    def test_sss_coin_selection_replaces_items_and_adds_bonus_coins_once(self):
        evaluate = special._sss_board_evaluator([0] * 5, [(1, 2, None)], 7)
        board = evaluate(7, 3)
        self.assertEqual(board.direct, 0)
        self.assertAlmostEqual(board.average_coins, 7 * 93 / 49 + 3)
        self.assertAlmostEqual(board.exchange, board.average_coins * 2)

    def test_rudolph_request_can_quote_verified_boxes_without_ticket_rules(self):
        box = '[선수팩 80%] 루돌프 상자'
        url = sources.ODDS + '?sn=25912'
        rewards = SimpleNamespace(index={sources.item_key(box): url}, prepare=lambda names: None,
                                  item=lambda name: shop.Reward(expected=Decimal(4_172_700_000)))
        with (patch.object(shop, '_published_sources', return_value={}),
              patch.object(shop, '_reward_catalog', return_value=(rewards, False)),
              patch.object(special, '_event_state', return_value=None)):
            self.assertTrue(shop.shop_question('루돌프 비밀상점 기대금액'))
            reply = shop.shop_answer('루돌프 상자 기대금액')
        self.assertIn('41억 7,300만 BP', reply['answer'])
        self.assertIn('참여권 가격과 교환 조건', reply['answer'])
        self.assertIn(url, [source['url'] for source in reply['sources']])

    def test_rudolph_uses_its_published_feed_and_fixed_lower_grade_rewards(self):
        state = {
            'SSS_ItemsList_1': [{'name': 'normal', 'grade': grade, 'cnt': 1} for grade in ('SSS', 'A')],
            'SSS_ItemsList_2': [{'name': name, 'grade': grade, 'cnt': 1} for name, grade in
                               [('sss', 'SSS'), ('ss', 'SS'), ('pack', 'S'), ('bp', 'S'), ('pack', 'A'), ('bp', 'A')]],
            'ChangeItemInfo': [],
        }
        values = {'normal': 100, 'sss': 600, 'ss': 300, 'pack': 200, 'bp': 100, special._RUDOLPH_B: 50}
        rewards = SimpleNamespace(item=lambda name: shop.Reward(expected=Decimal(values[name])))
        now = datetime(2026, 12, 3, 12, tzinfo=shop.KST)
        with patch.object(special, '_event_state') as fetch:
            events = special.available_special_shops(now, 1900, rudolph_only=True,
                                                   published={special.RUDOLPH_URL: state, 'pachinko': {'IsEndTicket': 1}})
        fetch.assert_not_called()
        result, = special.special_shop_plans(events, 1900, rewards)
        self.assertEqual((result['label'], result['url']), (special.RUDOLPH_LABEL, special.RUDOLPH_URL))
        single = next(plan for plan in result['plan']['strategies'] if plan['strategy'] == 'special')
        self.assertEqual(single['spent_fc'], 1900)
        self.assertAlmostEqual(int(single['expected_bp']), (600 + 2 * 300 + 16 * 150 + 30 * 50) / 49, delta=4)

    def test_pachinko_budget_comparison_limits_shops_and_modes_and_keeps_them_on_membership_change(self):
        now = datetime(2026, 12, 3, 12, tzinfo=shop.KST)
        rows = [product(1, '일반 충전', 10_000, currency='CASH', fc=1000),
                product(2, 'BP 카드 100억', 900)]
        state = {
            'SSS_ItemsList_1': [{'name': '일반 보상', 'grade': grade, 'cnt': 1} for grade in ('SSS', 'A')],
            'SSS_ItemsList_2': [
                {'name': f'{grade} 보상 {idx}', 'grade': grade, 'cnt': 1}
                for grade, count in [('SSS', 1), ('SS', 1), ('S', 2), ('A', 2)] for idx in range(count)
            ],
            'ChangeItemInfo': [{'name': '반반 상자', 'coin': 20, 'itemcnt': 1, 'limit': 2}],
        }
        rewards = SimpleNamespace(index={}, prepare=lambda names: None,
                                  item=lambda name: shop.Reward(expected=Decimal(100_000_000)))
        with (patch.object(shop, 'datetime', wraps=datetime) as clock,
              patch.object(shop, 'active_products', return_value=(rows, False, now.isoformat())),
              patch.object(shop, '_published_sources', return_value={'events': {special.RUDOLPH_URL: state}}),
              patch.object(shop, '_reward_catalog', return_value=(rewards, False)),
              patch.object(shop, '_available_discounts', return_value=([], True)),
              patch.object(special, '_event_state') as fetch):
            clock.now.return_value = now
            first = shop.shop_answer('30만원으로 빠칭코 스페셜vs일반 뭐할까?')
            followup = shop.shop_answer('실버 멤버십 할인 적용', previous=first['shop_context'])
            rebate = shop.shop_answer('빠칭코 쓸돌 FC 적용', previous={**followup['shop_context'], 'pachinko_reset': 'full'})
            self.assertEqual(rebate['shop_comparison']['pachinko_settings']['reset'], 'early_ss')
            self.assertIn('첫 두 칸', first['shop_comparison']['pachinko_settings']['reset_label'])
            self.assertTrue(rebate['shop_comparison']['pachinko_settings']['festa'])
            self.assertIn('festa', rebate['shop_comparison']['special'][0]['plan'])
            for reply in (first, followup, rebate):
                comparison = reply['shop_comparison']
                self.assertEqual(comparison['scope'], 'pachinko')
                self.assertIsNone(comparison['expected'])
                self.assertNotIn('ingame', comparison)
                self.assertNotIn('retail_scope', comparison)
                event, = comparison['special']
                self.assertEqual(event['kind'], 'pachinko')
                self.assertEqual([p['strategy'] for p in event['plan']['strategies']], ['normal', 'special'])
                box, = event['exchange_boxes']
                self.assertEqual(box['cost'], 20)
                self.assertGreaterEqual(box['coin_bonus_quote']['reach_pct'], box['reach_pct'])
                self.assertIn('아이템 대신 코인', event['exchange_note'])
                self.assertIn('첫 두 칸', event['exchange_note'])
                self.assertIn('optimized_bonus', event['plan']['strategies'][1])
            fetch.assert_not_called()

    def test_pachinko_compares_each_mode_with_the_same_allowance(self):
        state = {'SSS_ItemsList_1': [], 'SSS_ItemsList_2': [], 'ChangeItemInfo': []}
        rewards = SimpleNamespace(item=lambda name: SimpleNamespace(expected=1))
        normal = {'SSS': 2, 'A': 2}
        special_items = {'SSS': 8, 'SS': 5, 'S': 80, 'A': 1}
        with patch.object(special, '_best_items', side_effect=[normal, special_items]):
            result = special._sss_plan(state, 14_290, rewards)
        normal_plan, special_plan, mixed_plan = result['strategies']
        self.assertEqual([plan['strategy'] for plan in result['strategies']], ['normal', 'special', 'mixed'])
        self.assertEqual((normal_plan['special_draws'], special_plan['normal_draws']), (0, 0))
        self.assertGreater(mixed_plan['normal_draws'], 0)
        self.assertGreater(mixed_plan['special_draws'], 0)
        self.assertTrue(all(plan['spent_fc'] <= 14_290 for plan in result['strategies']))
        self.assertEqual(result['expected_bp'], max((plan['expected_bp'] for plan in result['strategies']), key=int))
        with patch.object(special, '_best_items', side_effect=[normal, special_items]):
            normal_only = special._sss_plan(state, 14_290, rewards, modes=('normal',))
        single, = normal_only['strategies']
        self.assertEqual(single['strategy'], 'normal')
        self.assertEqual(single['details'][1]['bp'], '0')

    def test_special_shop_target_uses_cheapest_eligible_ticket_plan(self):
        state = {'SSS_ItemsList_1': [], 'SSS_ItemsList_2': [], 'ChangeItemInfo': []}
        rewards = SimpleNamespace(item=lambda name: SimpleNamespace(expected=100))
        normal = {'SSS': 100, 'A': 100}
        special_items = {grade: 100 for grade in ('SSS', 'SS', 'S', 'A')}
        frontier = []
        with patch.object(special, '_best_items', side_effect=[normal, special_items]):
            quote = special._sss_plan(state, 14_290, rewards, target_bp=200, purchase_frontier=frontier)
        self.assertEqual((quote['strategy'], quote['spent_fc'], quote['expected_bp']), ('normal', 1980, '200'))
        self.assertEqual([(cost, bp) for cost, bp, _ in frontier[:2]], [(990, 100), (1980, 200)])

        name = sources.item_key(special._KEY_BOX)
        tables = {name: [[{'quantity': count, 'probability': count == 1} for count in (1, 3, 20, 800)]]}
        rewards = SimpleNamespace(index={name: 'fixture'}, tables=tables, item=lambda name: SimpleNamespace(expected=100))
        with patch.object(special, '_KEY_TRIALS', 4):
            quote = special._key_plan({'initial_gauge': 0}, 20_000, rewards, target_bp=200)
        self.assertEqual((quote['spent_fc'], quote['expected_bp']), (3180, '200'))

    def test_discounted_ticket_bundle_limit_applies(self):
        choices = (special.Bundle('할인', 90, 1, 1), special.Bundle('일반', 100, 1))
        self.assertEqual(special._ticket_options(choices, 280)[2], (190, (1, 1)))
        self.assertNotIn(3, special._ticket_options(choices, 280))

    def test_published_ranked_pack_price_skips_live_season_scan(self):
        name = 'SPT Top Price 1 (8강)'
        key = sources.item_key(name)
        rows = [{'name': '개봉일 0~1시 사이 기준가 TOP 1', 'rating': 'SPT', 'quantity': 1, 'probability': '1'}]
        rewards = shop.Rewards({key: sources.ODDS + '?sn=1'}, {key: [rows]}, {key: '750000000'})
        with (patch.object(rewards.market, 'warm') as warm, patch.object(rewards.market, 'estimate') as estimate):
            rewards.prepare({name})
            self.assertEqual(rewards.item(name).expected, Decimal('750000000'))
        warm.assert_not_called()
        estimate.assert_not_called()

    def test_maintenance_and_missing_market_prices_never_rank_unpriced_packs(self):
        with patch.object(shop, 'active_products', side_effect=sources.ShopMaintenance('점검 중')):
            reply = shop.shop_answer('30000원이면 뭐 사는 게 좋아?')
        self.assertEqual(reply['shop_comparison']['status'], 'maintenance')
        self.assertIsNone(reply['shop_comparison']['expected'])
        url = sources.ODDS + '?sn=999990'
        with patch.object(reward_source, 'probability_groups', return_value=[[{'name': '기준가 TOP 1', 'rating': '',
                                                                       'quantity': 1, 'probability': '1'}]]):
            unknown = shop.Rewards({'순위상품': url}).item('순위 상품')
        self.assertIsNone(unknown.expected)
        self.assertEqual(plans._best_pack_plan([], 100, True), None)
