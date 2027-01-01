from decimal import Decimal
import gc
import unittest
from unittest.mock import patch
import weakref

from app.services import scout_shop_rewards as rewards
from app.services.scout_shop_sources import item_key


URL = 'https://iteminfo.nexon.com/probability/fco?sn=1'
BP_GROUPS = [[{'name': 'BP 카드 1억', 'rating': '', 'quantity': 1, 'probability': '1'}]]


class ShopRewardCacheTest(unittest.TestCase):
    def test_completed_calculation_does_not_leave_its_object_in_a_global_cache(self):
        calculation = rewards.Rewards({})
        reference = weakref.ref(calculation)
        self.assertEqual(calculation.item('BP 카드 1억').expected, Decimal(100_000_000))
        del calculation
        gc.collect()
        self.assertIsNone(reference())

    def test_repeated_reward_uses_the_same_request_cache(self):
        calculation = rewards.Rewards({'상자': URL})
        with patch.object(rewards, 'probability_groups', return_value=BP_GROUPS) as fetch:
            first = calculation.item('상자')
            again = calculation.item('상자')
        self.assertEqual(first.expected, Decimal(100_000_000))
        self.assertEqual(again, first)
        fetch.assert_called_once()

    def test_another_calculation_uses_its_own_published_probabilities(self):
        first = rewards.Rewards({'상자': URL}, {'상자': BP_GROUPS})
        second = rewards.Rewards({'상자': URL}, {'상자': [[{**BP_GROUPS[0][0], 'name': 'BP 카드 2억'}]]})
        self.assertEqual(first.item('상자').expected, Decimal(100_000_000))
        self.assertEqual(second.item('상자').expected, Decimal(200_000_000))

    def test_a_failed_lookup_is_replaced_when_official_tables_become_available(self):
        calculation = rewards.Rewards({'상자': URL})
        with patch.object(rewards, 'probability_groups', side_effect=[rewards.ShopSourceError('temporary'), BP_GROUPS]) as fetch:
            self.assertIsNone(calculation.item('상자').expected)
            calculation.prepare({'상자'})
            self.assertEqual(calculation.item('상자').expected, Decimal(100_000_000))
        self.assertEqual(fetch.call_count, 2)

    def test_refreshed_market_value_replaces_a_temporary_missing_estimate(self):
        rows = [{'name': '기준가 TOP 1', 'rating': 'TEST', 'quantity': 1, 'probability': '1'}]
        calculation = rewards.Rewards({'상자': URL}, {'상자': [rows]})
        with (patch.object(calculation.market, 'estimate', side_effect=[None, Decimal(200_000_000)]),
              patch.object(calculation.market, 'warm')):
            self.assertIsNone(calculation.item('상자').expected)
            calculation.prepare({'상자'})
            self.assertEqual(calculation.item('상자').expected, Decimal(200_000_000))

    def test_one_request_has_a_bounded_cache_and_keeps_recently_used_rewards(self):
        names = [f'상자 {index}' for index in range(129)]
        index = {item_key(name): URL for name in names}
        calculation = rewards.Rewards(index, market_values={key: '1' for key in index})
        groups = [[{'name': '기준가 TOP 1', 'rating': 'TEST', 'quantity': 1, 'probability': '1'}]]
        with patch.object(rewards, 'probability_groups', return_value=groups) as fetch:
            for name in names[:128]:
                calculation.item(name)
            calculation.item(names[0])
            calculation.item(names[128])
            calculation.item(names[0])
            self.assertEqual(fetch.call_count, 129)
            calculation.item(names[1])
            self.assertEqual(fetch.call_count, 130)
