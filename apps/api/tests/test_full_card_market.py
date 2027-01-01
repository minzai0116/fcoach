from datetime import datetime
import json
import time
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from app.services import full_card_market as market
from app.services.player_datacenter import _attack_card_key


class PublishedCache:
    redis_enabled = True

    def __init__(self):
        self.values = {}
        self.expirations = {}

    def run_script(self, script, keys, expires, generation, manifest, *payloads):
        for key, payload in zip(keys, [manifest, *payloads]):
            self.values[key] = json.loads(payload)
            self.expirations[key] = expires
        return 1

    def get_json(self, key):
        return self.values.get(key)


class FullCardMarketTest(unittest.TestCase):
    def test_feature_scope_changes_revision_and_legacy_scope_stays_unavailable(self):
        cache = PublishedCache()
        with patch.object(market, '_cache', cache), patch.object(market, 'time', return_value=1000):
            snapshot = self.snapshot(1000)
            market.publish(snapshot, 43200)
            old = market.manifest()
            snapshot['feature_memberships'] = True
            market.publish(snapshot, 43200)
            current = market.manifest()
            self.assertNotEqual(old['revision'], current['revision'])
            self.assertNotIn('feature_memberships', old)
            self.assertTrue(current['feature_memberships'])
            snapshot['feature_memberships'] = 'yes'
            with self.assertRaises(ValueError):
                market.publish(snapshot, 43200)

    def setUp(self):
        for cache in (market._rows, market._price_rows, market._active_manifest):
            cache.cache_clear()
            self.addCleanup(cache.cache_clear)

    def snapshot(self, generation, name='before', bp=800):
        prices = [{} for _ in range(market.PRICE_SHARDS)]
        prices[13]['13'] = [generation - 20, bp, bp, bp, bp]
        return {'generation': generation, 'colors': [11], 'expected': 1,
                'scout': market.pack([[13, name, 'DR', 26, {}, {'LW': 120}, {'8': str(bp)}, [11], [55], generation - 20]]),
                'prices': [market.pack(shard) for shard in prices]}

    def test_corrected_same_generation_uses_new_rows_prices_and_immutable_old_keys(self):
        cache = PublishedCache()
        with patch.object(market, '_cache', cache), patch.object(market, 'time', return_value=1000):
            self.assertTrue(market.publish(self.snapshot(1000), 43200))
            first, rows = market.lineup_catalog()
            self.assertEqual(rows[0][1], 'before')
            self.assertEqual(market.card_quote(13, 8)['bp'], '800')
            self.assertTrue(market.publish(self.snapshot(1000, 'after', 900), 43200))
            second, rows = market.lineup_catalog()
            self.assertEqual(rows[0][1], 'after')
            self.assertNotEqual(first['revision'], second['revision'])
            self.assertEqual(first['generation'], second['generation'])
            self.assertEqual(first['expires_at'], second['expires_at'])
            self.assertEqual(market.card_quote(13, 8), {'bp': '900', 'checked_at': '1970-01-01T00:16:20+00:00'})
            market._rows.cache_clear()
            market._price_rows.cache_clear()
            self.assertEqual(market._rows(*market.catalog_version(first))[0][1], 'before')
            self.assertEqual(market._rows(*market.catalog_version(second))[0][1], 'after')
            with patch.object(market, 'manifest', return_value=first):
                self.assertEqual(market.card_quote(13, 8)['bp'], '800')
            self.assertEqual(set(cache.expirations.values()), {44200})

    def test_identical_publication_is_idempotent_and_expired_data_is_not_revived(self):
        cache = PublishedCache()
        with patch.object(market, '_cache', cache), patch.object(market, 'time', return_value=1000) as clock:
            snapshot = self.snapshot(1000)
            market.publish(snapshot, 43200)
            first, _ = market.lineup_catalog()
            keys = set(cache.values)
            market.publish(snapshot, 43200)
            self.assertEqual(first, market.lineup_catalog()[0])
            self.assertEqual(keys, set(cache.values))
            clock.return_value = 44200
            self.assertIsNone(market.lineup_catalog())
            with self.assertRaises(ValueError):
                market.publish(snapshot, 43200)

    def test_legacy_generation_remains_readable_until_a_revision_is_published(self):
        cache = PublishedCache()
        snapshot = self.snapshot(1000)
        cache.values = {market._MANIFEST: {'generation': 1000, 'expires_at': 44200, 'colors': [11], 'cards': 1},
                        market._scout_key(1000): snapshot['scout'], market._price_key(1000, 13): snapshot['prices'][13]}
        with patch.object(market, '_cache', cache), patch.object(market, 'time', return_value=1000):
            self.assertEqual(market.lineup_catalog()[1][0][1], 'before')
            self.assertEqual(market.card_quote(13, 8)['bp'], '800')
            market.publish(self.snapshot(1000, 'after', 900), 43200)
            self.assertEqual(market.lineup_catalog()[1][0][1], 'after')
            self.assertEqual(market.card_quote(13, 8)['bp'], '900')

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
            read.assert_called_once_with(1700000000, 13, None)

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
            self.assertEqual(keys[-1], market._evidence_key(now, json.loads(manifest)['revision']))
            self.assertEqual(json.loads(values[-1]), evidence)
            self.assertEqual(market.lineup_evidence(json.loads(manifest)), evidence)
            self.assertEqual(market.lineup_evidence({'generation': now}), {})
