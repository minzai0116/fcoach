from datetime import datetime
import json
import time
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from app.services import full_card_market as market
from app.services.player_datacenter import _attack_card_key


class FullCardMarketTest(unittest.TestCase):
    def test_prices_and_traits_are_shared_across_teams_and_position_groups(self):
        now = int(time.time())
        card = [881000001, '선수', 'DR', 26, {}, {'LW': 120, 'CF': 118},
                {'8': '10000', '10': '80000'}, [11, 12], [55], now]
        active = {'generation': now, 'colors': [11, 12], 'cards': 1}
        with patch.object(market, '_rows', return_value=[card]):
            pages = market.prepared_pages(active, [11, 12], 10, ((('LW',), None), (('LW',), 55), (('CF',), 63)))
        second = pages[_attack_card_key(12, 10, ('LW',), 55)]
        self.assertEqual(second['cards'][0]['positions'], {'LW': 124})
        self.assertEqual(second['cards'][0]['bp'], '80000')
        self.assertEqual(pages[_attack_card_key(11, 10, ('CF',), 63)]['cards'], [])
        self.assertFalse(second['limit_reached'])
        self.assertIsNone(market.prepared_pages(active, [13], 10, ()))

    def test_atomic_generation_must_include_all_candidate_rows_and_price_shards(self):
        cache = Mock(run_script=Mock(return_value=1))
        snapshot = {'generation': int(time.time()), 'colors': [11, 12], 'expected': 2,
                    'scout': market.pack([[], []]), 'prices': [market.pack({})] * market.PRICE_SHARDS}
        with patch.object(market, '_cache', cache):
            self.assertTrue(market.publish(snapshot, 7200))
            cache.run_script.assert_called_once()
            self.assertEqual(len(cache.run_script.call_args.args[1]), market.PRICE_SHARDS + 2)
            with self.assertRaises(ValueError):
                market.publish({**snapshot, 'expected': 3}, 7200)

    def test_card_quote_uses_the_cards_actual_observation_time(self):
        active = {'generation': 1700000000}
        with (patch.object(market, 'manifest', return_value=active),
              patch.object(market, '_price_rows', return_value={'13': [1700003600, 800, 900, 1000, 1100]}) as read):
            self.assertEqual(market.card_quote(13, 11), {'bp': '1100', 'checked_at': '2023-11-14T23:13:20+00:00'})
            read.assert_called_once_with(1700000000, 13)

    def test_squad_evidence_is_published_in_the_same_generation_as_prices(self):
        now = int(time.time())
        day = datetime.fromtimestamp(now, ZoneInfo('Asia/Seoul')).date().isoformat()
        evidence = {'ranker': {'date': day, 'rank_to': 1000, 'positions': {'CB': {'881000001:11': 1.2}}},
                    'trades': {'date': day, 'cards': ['881000001:11']}}
        snapshot = {'generation': now, 'colors': [11], 'expected': 1, 'scout': market.pack([[]]),
                    'prices': [market.pack({})] * market.PRICE_SHARDS, 'squad_evidence': evidence}
        cache = Mock(run_script=Mock(return_value=1), get_json=Mock(return_value=evidence))
        with patch.object(market, '_cache', cache):
            self.assertTrue(market.publish(snapshot, 7200))
            _, keys, _, _, manifest, *values = cache.run_script.call_args.args
            self.assertTrue(json.loads(manifest)['squad_evidence'])
            self.assertEqual(keys[-1], market._evidence_key(now))
            self.assertEqual(json.loads(values[-1]), evidence)
            self.assertEqual(market.lineup_evidence(json.loads(manifest)), evidence)
            self.assertEqual(market.lineup_evidence({'generation': now}), {})
