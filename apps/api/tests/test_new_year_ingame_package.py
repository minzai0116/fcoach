from copy import deepcopy
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from app.services import scout_shop as shop, scout_shop_ingame as ingame
from app.services.scout_shop_sources import item_key
from test_scout_shop import product


class NewYearIngamePackageTest(unittest.TestCase):
    def setUp(self):
        self.pack = deepcopy(ingame._verified_products()[0])
        self.now = datetime(2027, 1, 1, 12, tzinfo=shop.KST)
        clock = self.enterContext(patch.object(shop, 'datetime', wraps=datetime))
        clock.now.return_value = self.now
        self.enterContext(patch.object(ingame, '_notice_catalog', return_value={}))
        self.published = self.enterContext(patch.object(shop, '_published_sources', return_value={}))
        self.enterContext(patch.object(shop, 'available_special_shops', return_value=[]))
        self.enterContext(patch.object(shop, 'active_products', return_value=([
            product(1, '1,000 FC', 10_000, currency='CASH', fc=1000),
            product(2, 'BP 카드 1억', 1000),
        ], False, self.now.isoformat())))
        self.rewards = self.rewards_from_official_box_tables()
        self.enterContext(patch.object(shop, '_reward_catalog', return_value=(self.rewards, False)))

    def rewards_from_official_box_tables(self):
        data = json.loads((Path(__file__).parent / 'fixtures/new_year_2027_bundle_odds.json').read_text())
        index = {item_key(name): row['url'] for name, row in data.items()}
        tables = {item_key(name): row['groups'] for name, row in data.items()}
        self.pack_values = {
            '[천운] ICON TM, DR, 26KB Top Price 160 (11강, 119+)': 10_000_000_000,
            '[대길] 26KB 포함 Top Price 290 (11강, 117+)': 3_000_000_000,
            '[길] ICON TM 포함 Top Price 610 (9~10강, 112+)': 1_000_000_000,
            'DR, 26KB Top Price 80 (11강, 118+)': 2_000_000_000,
            '26UP, UC 포함 Top Price 190 (11강, 118+)': 3_000_000_000,
            'SPT 포함 Top Price 240 (11강, 118+)': 4_000_000_000,
        }
        for name in self.pack_values:
            key = item_key(name)
            index[key] = 'https://iteminfo.nexon.com/probability/fco?sn=1'
            tables[key] = [[{'name': '개봉일 0~1시 사이 기준가 TOP 1', 'rating': 'TEST',
                             'quantity': 1, 'probability': '1'}]]
        return shop.Rewards(index, tables, {item_key(name): str(value) for name, value in self.pack_values.items()})

    def test_picture_terms_and_user_reported_price_are_separate_from_official_odds(self):
        self.assertEqual((self.pack['price'], self.pack['currency'], self.pack['limit']), (99_000, 'CASH', 1))
        self.assertEqual(self.pack['end'], '2027-01-15T08:00:00+09:00')
        self.assertEqual([count for _, count in self.pack['components']], [1, 1, 1])
        self.assertEqual(self.pack['terms_source'], 'user_ingame_screenshot')
        self.assertEqual(self.pack['price_source'], 'user_report')
        self.assertFalse(self.pack['sale_start_confirmed'])

    def test_ingame_question_names_the_bundle_and_its_cash_price(self):
        result = shop.shop_answer('인게임 패키지는 뭐 있어?')
        self.assertIn(self.pack['name'], result['answer'])
        self.assertIn('99,000캐시', result['answer'])

    def test_screenshot_package_is_available_without_a_new_monthly_notice_or_snapshot(self):
        catalog = ingame.ingame_catalog(self.now)
        self.assertEqual(ingame.active_ingame_products(catalog, self.now), [self.pack])
        old = {'products': [], 'pending': [], 'notice_url': 'https://example.test/old'}
        self.published.return_value = {'ingame': old}
        result = shop.shop_answer('99000원 현질하면 뭐 사?')['shop_comparison']
        self.assertEqual(result['ingame']['items'][0]['name'], self.pack['name'])

    def test_before_observation_and_exact_expiry_do_not_activate_the_screenshot_terms(self):
        for at in (datetime(2026, 12, 31, tzinfo=shop.KST), datetime(2027, 1, 15, 8, tzinfo=shop.KST)):
            self.assertEqual(ingame.catalog_with_verified_products({}, at), {})

    def test_official_terms_replace_the_screenshot_without_duplicate_or_purchase_id_change(self):
        official = {**self.pack, 'name': '공식 공지의 표시명', 'id': 'pc:official', 'limit': 2,
                    'url': 'https://example.test/official'}
        official.pop('terms_source')
        result = ingame.catalog_with_verified_products({'products': [official]}, self.now)
        row, = result['products']
        self.assertEqual((row['name'], row['id'], row['limit']), ('공식 공지의 표시명', self.pack['id'], 2))
        self.assertNotIn('terms_source', row)

    def test_three_box_expectations_are_added_with_the_safes_thirty_bp_cards(self):
        values = [self.rewards.item(name) for name, _ in self.pack['components']]
        self.assertEqual(values[0].expected, Decimal(1_209_000_000))
        self.assertEqual(values[1].expected, Decimal(654_500_000))
        bp = self.rewards.item('행운의 BP 카드 (3000만~5000만)').expected
        expected_safe = Decimal('.0186') * 2_000_000_000 + Decimal('.067') * 3_000_000_000
        expected_safe += Decimal('.1144') * 4_000_000_000 + Decimal('.8') * 30 * bp
        self.assertEqual(values[2].expected, expected_safe)
        self.assertTrue(all(not value.partial for value in values))

    def test_exact_cash_budget_reserves_99000_before_any_fc_topup(self):
        result = shop.shop_answer('99000원 현질하면 뭐 사?')['shop_comparison']
        plan = result['ingame']['expected']
        self.assertEqual((plan['paid_won'], plan['direct_cash'], plan['spent_fc']), (99_000, 99_000, 0))
        self.assertEqual([(row['name'], row['quantity']) for row in plan['items']], [(self.pack['name'], 1)])
        self.assertEqual(result['ingame']['items'][0]['terms_source'], 'user_ingame_screenshot')

    def test_under_budget_cannot_buy_the_bundle_and_a_large_budget_still_buys_only_one(self):
        result = shop.shop_answer('98999원 현질하면 뭐 사?')['shop_comparison']
        self.assertIsNone(result['ingame']['expected'])
        result = shop.shop_answer('30만원 현질하면 뭐 사?')['shop_comparison']
        self.assertEqual(sum(row['quantity'] for row in result['ingame']['expected']['items'] if row.get('channel') == 'pc'), 1)
        self.assertLessEqual(result['ingame']['expected']['paid_won'], 300_000)

    def test_reported_purchase_exhausts_the_account_limit_on_the_next_turn(self):
        first = shop.shop_answer('30만원 현질하면 뭐 사?')
        second = shop.shop_answer('인게임 99000캐시 1개 샀어', previous=first['shop_context'])['shop_comparison']
        self.assertEqual(second['purchase_history'][0]['remaining'], 0)
        self.assertEqual(second['ingame']['items'][0]['limit'], 0)
        self.assertIsNone(second['ingame']['expected'])

    def test_fc_balance_is_not_treated_as_cash_for_a_pc_bundle(self):
        result = shop.shop_answer('9900 FC로 뭐 삼?')['shop_comparison']
        self.assertNotIn('ingame', result)
        self.assertFalse(any(row.get('channel') == 'pc' for row in result['expected']['items']))

    def test_target_bp_can_choose_the_cash_bundle(self):
        result = shop.shop_answer('30억 BP 필요한데 얼마 현질해야 해?')['shop_comparison']['target']
        pc = next(row for row in result['options'] if row['kind'] == 'ingame')
        self.assertEqual(pc['paid_won'], 99_000)
        self.assertTrue(pc['reaches_target'])


class NewYearRewardRefreshTest(unittest.TestCase):
    def test_new_package_refreshes_an_old_snapshot_index_and_uses_official_probabilities(self):
        data = json.loads((Path(__file__).parent / 'fixtures/new_year_2027_bundle_odds.json').read_text())
        index = {item_key(name): row['url'] for name, row in data.items()}
        tables = {item_key(name): row['groups'] for name, row in data.items()}
        name = '[재물운] 2027 신년 운세 상자'
        with patch.object(shop, 'probability_index', return_value=index) as refresh:
            rewards, missing = shop._reward_catalog({'index': {'old': 'old-url'}, 'tables': tables},
                                                    datetime(2027, 1, 1, 12, tzinfo=shop.KST),
                                                    load_index=True, required_names={name})
        refresh.assert_called_once()
        self.assertFalse(missing)
        self.assertEqual(rewards.item(name).expected, Decimal(654_500_000))

    def test_failed_index_refresh_keeps_previously_published_reward_sources(self):
        with patch.object(shop, 'probability_index', side_effect=shop.ShopSourceError('temporary')):
            rewards, missing = shop._reward_catalog({'index': {'old': 'old-url'}},
                                                    datetime(2027, 1, 1, 12, tzinfo=shop.KST),
                                                    load_index=True, required_names={'new'})
        self.assertTrue(missing)
        self.assertEqual(rewards.index, {'old': 'old-url'})
