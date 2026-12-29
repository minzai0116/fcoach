import json
import unittest
from unittest.mock import Mock, patch

from app.services.cache import CacheClient
from app.services import card_catalog, season_recap_store as recap


class CacheReadReuseTest(unittest.TestCase):
    def cache(self):
        cache = CacheClient()
        cache._redis = Mock()
        return cache

    def test_read_reuse_expires_and_never_writes_to_redis(self):
        cache = self.cache()
        cache._redis.get.return_value = '{"value":1}'
        with patch('app.services.cache.time.time', return_value=100) as now:
            for _ in range(100):
                result = cache.get_json('card', local_ttl_sec=30)
                result['value'] = 999
            cache._redis.get.assert_called_once()
            self.assertEqual(cache.get_json('card', local_ttl_sec=30), {'value': 1})
            now.return_value = 131
            cache._redis.get.return_value = '{"value":2}'
            self.assertEqual(cache.get_json('card', local_ttl_sec=30), {'value': 2})
        self.assertEqual(cache._redis.get.call_count, 2)
        cache._redis.setex.assert_not_called()

    def test_sessions_without_read_reuse_still_read_fresh_shared_state(self):
        cache = self.cache()
        cache._redis.get.side_effect = ['{"turn":1}', '{"turn":2}']
        self.assertEqual(cache.get_json('session'), {'turn': 1})
        self.assertEqual(cache.get_json('session'), {'turn': 2})
        self.assertEqual(cache._redis.get.call_count, 2)

    def test_invalid_remote_data_is_not_retained_in_local_reads(self):
        cache = self.cache()
        cache._redis.get.return_value = 'invalid-json'
        with self.assertLogs('app.services.cache', level='WARNING'):
            self.assertIsNone(cache.get_json('card', local_ttl_sec=60))
        self.assertIsNone(cache.get_json('card', local_ttl_sec=60))
        cache._redis_retry_at = 0
        cache._redis.get.return_value = '{"value":1}'
        self.assertEqual(cache.get_json('card', local_ttl_sec=60), {'value': 1})

    def test_batch_only_fetches_uncached_keys_and_caches_absence_briefly(self):
        cache = self.cache()
        cache._redis.mget.side_effect = [['{"value":1}', None], ['{"value":3}']]
        with patch('app.services.cache.time.time', return_value=100):
            self.assertEqual(cache.get_many_json(['a', 'b'], local_ttl_sec=30), {'a': {'value': 1}})
            self.assertEqual(cache.get_many_json(['a', 'b', 'c'], local_ttl_sec=30), {'a': {'value': 1}, 'c': {'value': 3}})
        self.assertEqual(cache._redis.mget.call_args_list[1].args[0], ['c'])

    def test_successful_write_and_script_publication_invalidate_local_reads(self):
        cache = self.cache()
        cache._redis.get.return_value = '{"value":1}'
        cache.get_json('card', local_ttl_sec=60)
        cache.set_json('card', {'value': 2})
        cache._redis.get.return_value = '{"value":2}'
        self.assertEqual(cache.get_json('card', local_ttl_sec=60), {'value': 2})
        cache.invalidate_json('card')
        cache._redis.get.return_value = '{"value":3}'
        self.assertEqual(cache.get_json('card', local_ttl_sec=60), {'value': 3})

    def test_monthly_polling_batches_progress_without_increasing_remote_round_trips(self):
        cache = self.cache()
        state = {'ouid': 'test-ouid', 'nickname': '테스트', 'month': '2026-12', 'created': 100}
        report = None
        cache._redis.get.side_effect = lambda key: json.dumps(state if ':job:' in key else report)
        cache._redis.mget.side_effect = lambda keys: [json.dumps(report) if report is not None else None,
                                                     '{"active":"2026-12","stage":"collecting","collected":32}']
        with (patch.object(recap, '_CACHE', cache), patch.object(recap, 'recap_month', return_value='2026-12'),
              patch('app.services.cache.time.time', return_value=100) as now):
            for step in range(10):
                now.return_value = 100 + step * 3.05
                self.assertEqual(recap.report_job('job')['collected'], 32)
            self.assertEqual(cache._redis.get.call_count + cache._redis.mget.call_count, 6)
            report = [{'season': '2026-12', 'matches': 48,
                       'period': {'kind': 'recent_30_days', 'start': '2026-11-30', 'end': '2026-12-29'}}]
            now.return_value = 130
            self.assertEqual(recap.report_job('job')['collected'], 48)
            self.assertEqual(cache._redis.get.call_count + cache._redis.mget.call_count, 7)
            now.return_value = 1901
            self.assertIsNone(recap.report_job('job'))

    def test_registration_retries_failure_and_deduplicates_success(self):
        cache = Mock()
        cache.run_script.side_effect = [None, 0]
        with patch.object(recap, '_CACHE', cache), patch.object(recap.time, 'time', return_value=100):
            for _ in range(20):
                recap.register('test-ouid')
        self.assertEqual(cache.run_script.call_count, 2)

    def test_local_trait_reads_do_not_extend_the_source_expiry(self):
        cache = Mock()
        cache.get_many_json.return_value = {'scout-card-catalog:v1:123': {
            'checked_at': 100, 'ability': {'gold_traits': [{'code': 55}]}}}
        with patch.object(card_catalog, '_cache', cache), patch.object(card_catalog, 'time', return_value=2_000_000):
            self.assertEqual(card_catalog.published_gold_traits({123}), {})
