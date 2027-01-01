import json
import os
import unittest
from unittest.mock import Mock, patch

from app.services import attack_market as market, attack_search, card_catalog, player_datacenter


class AttackMarketTest(unittest.TestCase):
    def test_corrected_catalog_version_does_not_reuse_a_previous_search_result(self):
        cache = attack_search.CacheClient()
        active = {'generation': 1000, 'revision': 'before', 'expires_at': 44200}
        with (patch.dict(os.environ, {'VERCEL': '1', 'HABIT_LAB_REQUIRE_SHARED_COACH_STATE': '0'}),
              patch.object(attack_search, '_cache', cache), patch.object(attack_search, 'time', return_value=1010),
              patch.object(attack_search.full_card_market, 'manifest', return_value=active),
              patch.object(attack_search, 'record_interest'),
              patch.object(attack_search, 'recommend_attack', return_value={'market_expires_at': 44200}) as recommend):
            first = attack_search.start_search(budget=100)
            self.assertEqual(attack_search.start_search(budget=100)['id'], first['id'])
            active['revision'] = 'after'
            self.assertNotEqual(attack_search.start_search(budget=100)['id'], first['id'])
            self.assertEqual(recommend.call_count, 2)

    def test_hot_profile_is_claimed_by_recent_counts(self):
        cache = Mock(get_many_json=Mock(return_value={}))
        cache.run_script.side_effect = [[['4-2-2-2:8:52,65', '2'], ['4-1-2-3:8:55,63', '3']], 1]
        with patch.object(market, '_cache', cache):
            self.assertEqual(market.claim_refresh()['profile'], '4-1-2-3:8:55,63')
        self.assertIn(market._DAILY_LIMIT, cache.run_script.call_args.args)
        with patch.object(market, '_cache', Mock(run_script=Mock(return_value=[['4-1-2-3:8:55,63', '1']]))):
            self.assertIsNone(market.claim_refresh())

    def test_separate_trait_searches_can_trigger_a_shared_base_refresh(self):
        cache = Mock(get_many_json=Mock(return_value={}))
        cache.run_script.side_effect = [[['4-2-2-2:8:52,65', '1', '4-2-2-2:8:55,63', '1', '4-2-2-2:9:55,63', '1']], 1]
        with patch.object(market, '_cache', cache):
            self.assertEqual(market.claim_refresh()['profile'], '4-2-2-2:8:')

    def test_hourly_claim_keeps_a_full_hot_profile_when_it_can_replace_more_queries(self):
        rows = [['4-2-2-2:8:55,63', '3', '4-2-2-2:8:52,65', '2']]
        cache = Mock(get_many_json=Mock(return_value={}))
        cache.run_script.side_effect = [rows, 1]
        with patch.object(market, '_cache', cache), patch.object(market, 'time', return_value=7201):
            claim = market.claim_refresh()
        self.assertEqual(claim['profile'], '4-2-2-2:8:55,63')
        keys = cache.run_script.call_args_list[0].args[1]
        self.assertIn(market._bucket((7201 - market._INTEREST_TTL) // market._BUCKET_SECONDS), keys)
        self.assertIn(market._DAILY_LIMIT, cache.run_script.call_args.args)

    def test_hourly_claim_prefers_a_missing_hot_formation_and_skips_fresh_snapshots(self):
        standard = market.market_profile('4-2-2-2', 8)
        crossing = market.market_profile('4-2-2-1-1', 8)
        rows = [[standard.key, '9', crossing.key, '3']]
        cache = Mock()
        cache.run_script.side_effect = [rows, 1, rows]
        cache.get_many_json.side_effect = [{market._version(standard): 9500},
                                           {market._version(standard): 9500, market._version(crossing): 9900}]
        with patch.object(market, '_cache', cache), patch.object(market, 'time', return_value=10000):
            self.assertEqual(market.claim_refresh()['profile'], crossing.key)
            self.assertIsNone(market.claim_refresh())

    def test_snapshot_reuses_exact_pages_only_for_the_complete_fresh_catalog(self):
        profile = market.market_profile('4-2-2-2', 8, [65, 52])
        self.assertEqual(profile.key, '4-2-2-2:8:52,65')
        team_ids = [6, 2]

        def page(color, grade, positions, trait):
            return {'cards': [{'color': color, 'trait': trait}], 'limit_reached': False}

        with (patch.object(market, 'affiliation_colors', return_value=[{'id': x} for x in team_ids]),
              patch.object(market, '_fetch_attack_cards', side_effect=page)):
            packed, count = market.collect_snapshot(profile, 1000)
        self.assertEqual(count, 2)
        cache = Mock(run_script=Mock(return_value=json.dumps(packed)))
        query = profile.queries(team_ids)[2]
        with (patch.object(market, '_cache', cache), patch.object(market, 'time', return_value=1110),
              patch.object(player_datacenter, '_fetch_attack_cards') as fetch):
            prepared, expires = market.read_snapshot(profile, team_ids)
            self.assertEqual(expires, 1000 + market.PRICE_TTL)
            with player_datacenter.attack_card_batch([], prepared=prepared):
                self.assertEqual(player_datacenter.attack_cards(*query), page(*query))
            fetch.assert_not_called()
            self.assertIsNone(market.read_snapshot(profile, [2]))
        with patch.object(market, '_cache', cache), patch.object(market, 'time', return_value=1000 + market.PRICE_TTL - 10):
            self.assertIsNone(market.read_snapshot(profile, team_ids))

    def test_result_cache_cannot_outlive_the_market_snapshot(self):
        cache = attack_search.CacheClient()
        with (patch.dict(os.environ, {'VERCEL': '1', 'HABIT_LAB_REQUIRE_SHARED_COACH_STATE': '0'}),
              patch.object(attack_search, '_cache', cache),
              patch.object(attack_search, 'time', return_value=1010),
              patch.object(attack_search, 'record_interest'),
              patch.object(attack_search, 'recommend_attack', return_value={'market_expires_at': 1020}),
              patch.object(cache, 'set_json', wraps=cache.set_json) as write):
            job = attack_search.start_search(budget=100)
            self.assertEqual(job['status'], 'complete')
            self.assertEqual(write.call_args.kwargs['ttl_sec'], 10)

    def test_complete_hot_search_reuses_the_result_until_price_version_changes(self):
        cache = attack_search.CacheClient()
        profile = market.market_profile('4-2-2-2', 8)
        result = {'market_expires_at': 8200, 'market_profile': profile.key, 'price_checked_at': '1970-01-01T00:16:40+00:00',
                  'checked': [{'status': 'matched'}]}
        with (patch.dict(os.environ, {'VERCEL': '1', 'HABIT_LAB_REQUIRE_SHARED_COACH_STATE': '0'}),
              patch.object(attack_search, '_cache', cache),
              patch.object(attack_search, 'time', return_value=1010),
              patch.object(attack_search, 'record_interest'),
              patch.object(attack_search, 'snapshot_versions', return_value=(1000, 0)) as versions,
              patch.object(attack_search, 'recommend_attack', return_value=result) as recommend,
              patch.object(cache, 'set_json', wraps=cache.set_json) as write):
            first = attack_search.start_search(budget=100)
            self.assertEqual(write.call_args.kwargs['ttl_sec'], 7190)
            self.assertEqual(attack_search.start_search(budget=100)['id'], first['id'])
            versions.return_value = (1005, 0)
            self.assertNotEqual(attack_search.start_search(budget=100)['id'], first['id'])
            self.assertEqual(recommend.call_count, 2)

    def test_live_result_reuses_checked_prices_only_when_every_team_was_verified(self):
        cache = attack_search.CacheClient()
        result = {'checked': [{'status': 'matched'}], 'price_checked_at': '1970-01-01T00:16:40+00:00'}
        with (patch.dict(os.environ, {'VERCEL': '1', 'HABIT_LAB_REQUIRE_SHARED_COACH_STATE': '0'}),
              patch.object(attack_search, '_cache', cache),
              patch.object(attack_search, 'time', return_value=1100),
              patch.object(attack_search, 'record_interest'),
              patch.object(attack_search, 'snapshot_versions', return_value=(0, 0)),
              patch.object(attack_search, 'recommend_attack', return_value=result),
              patch.object(cache, 'set_json', wraps=cache.set_json) as write):
            attack_search.start_search(budget=100)
            self.assertEqual(write.call_args.kwargs['ttl_sec'], market.PRICE_TTL - 100)
            result['checked'].append({'status': 'unavailable'})
            attack_search.start_search(budget=200)
            self.assertEqual(write.call_args.kwargs['ttl_sec'], 300)

    def test_trait_index_requires_complete_pages_and_preserves_card_rows(self):
        profile = market.market_profile('4-2-2-2', 8, [52])
        card = {'sp_id': 20, 'bp': '100'}
        base = {'cards': [card], 'limit_reached': False}
        data = {'colors': [1, 2, 3], 'pages': [
            base, base, base, {**base, 'limit_reached': True},
            base, {**base, 'cards': [{**card, 'bp': '101'}]},
        ]}
        self.assertEqual(market._trait_index(profile, data), {'1': [[20], {'52': [20]}]})

    def test_published_ability_keeps_traits_and_applies_native_grade_bonuses(self):
        base = {'overall': 120, 'salary': 25, 'attributes': {'골 결정력': 121}, 'positions': {'ST': 122},
                'summary': [{'label': '슈팅', 'value': 123}], 'color_ids': [16],
                'intrinsic_traits': [{'code': 55, 'label': '두 개의 심장'}]}
        cache = Mock(redis_enabled=True, get_json=Mock(return_value={'checked_at': 1700000000, 'ability': base}))
        with (patch.object(card_catalog, '_cache', cache), patch.object(card_catalog, 'time', return_value=1700000500),
              patch.object(player_datacenter._cache, 'get_json', return_value=None),
              patch.object(player_datacenter, '_page') as request):
            ability = player_datacenter.card_ability(500000001, 11)
            request.assert_not_called()
        self.assertEqual(ability['overall'], 141)
        self.assertEqual(ability['attributes'], {'골 결정력': 142})
        self.assertEqual(ability['positions'], {'ST': 143})
        self.assertEqual(ability['summary'][0]['value'], 144)
        self.assertEqual(ability['color_ids'], [16, 10001, 10002, 10003, 10004])
        self.assertEqual(ability['intrinsic_traits'], base['intrinsic_traits'])

    def test_base_snapshot_loads_only_missing_trait_pages_from_redis(self):
        profile = market.market_profile('4-2-2-2', 8, [52])
        base, trait = profile.queries([10])
        base_page = {'cards': [], 'limit_reached': True}
        trait_page = {'cards': [], 'limit_reached': False}
        cache = Mock(redis_enabled=True)
        trait_key = player_datacenter._attack_card_key(*trait)
        cache.get_many_json.return_value = {trait_key: trait_page}
        prepared = {player_datacenter._attack_card_key(*base): base_page}
        with (patch.object(player_datacenter, '_cache', cache),
              patch.object(player_datacenter, '_fetch_attack_cards') as fetch,
              player_datacenter.attack_card_batch([base, trait], prepared=prepared)):
            self.assertEqual(player_datacenter.attack_cards(*base), base_page)
            self.assertEqual(player_datacenter.attack_cards(*trait), trait_page)
        cache.get_many_json.assert_called_once_with([trait_key])
        fetch.assert_not_called()

    def test_explicit_search_submissions_count_even_when_the_result_is_cached(self):
        cache = attack_search.CacheClient()
        with (patch.dict(os.environ, {'VERCEL': '1', 'HABIT_LAB_REQUIRE_SHARED_COACH_STATE': '0'}),
              patch.object(attack_search, '_cache', cache),
              patch.object(attack_search, 'record_interest') as record,
              patch.object(attack_search, 'recommend_attack', return_value={'lineups': []}) as recommend):
            first = attack_search.start_search(budget=100)
            self.assertEqual(attack_search.get_search(first['id']), first)
            self.assertEqual(attack_search.start_search(budget=100), first)
            self.assertEqual(record.call_count, 2)
            recommend.assert_called_once()
