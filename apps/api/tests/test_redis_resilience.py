import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

from app.services.cache import CacheClient
from app.services import full_card_market as market
from scripts.collect_season_recaps import refresh_production


class RedisResilienceTest(unittest.TestCase):
    def test_connection_setup_failure_retries_after_cooldown_without_ping(self):
        redis = Mock()
        with (patch.dict(os.environ, {'REDIS_URL': 'redis://unused'}),
              patch('app.services.cache._connection', side_effect=[ConnectionError('temporary'), redis]) as connect,
              patch('app.services.cache.time.monotonic', return_value=100) as clock):
            cache = CacheClient()
            self.assertFalse(cache.redis_enabled)
            self.assertEqual(connect.call_count, 1)
            clock.return_value = 102
            self.assertTrue(cache.redis_enabled)
            self.assertIs(cache._redis, redis)
            self.assertEqual(connect.call_count, 2)
            redis.ping.assert_not_called()

    def test_quota_failure_is_safely_identified_and_suppresses_repeated_requests(self):
        cache = CacheClient()
        cache._redis = Mock()
        cache._redis.eval.side_effect = RuntimeError('ERR max requests limit exceeded. Limit: 500000')
        with patch('app.services.cache.time.monotonic', return_value=100):
            self.assertIsNone(cache.run_script('return 1', []))
            self.assertEqual(cache.last_failure, 'quota_exceeded')
            self.assertIsNone(cache.run_script('return 1', []))
        cache._redis.eval.assert_called_once()
        self.assertEqual(cache._redis_retry_at, 400)

    def test_non_quota_failure_has_short_recovery_and_never_logs_credentials(self):
        cache = CacheClient()
        with self.assertLogs('app.services.cache', level='WARNING') as log:
            cache._defer_redis(ConnectionError('rediss://secret@private-host'))
        self.assertEqual(cache.last_failure, 'connection')
        self.assertNotIn('secret', str(log.output))
        cache._defer_redis(RuntimeError('WRONGPASS invalid password'))
        self.assertEqual(cache.last_failure, 'authentication')

    def test_repeated_quotes_read_manifest_once_without_extending_price_expiry(self):
        cache = Mock(redis_enabled=True)
        cache.get_json.side_effect = [dict(generation=1, expires_at=200), dict(generation=2, expires_at=300)]
        with patch.object(market, '_cache', cache), patch.object(market, 'time', return_value=100):
            for _ in range(100):
                self.assertEqual(market.manifest()['generation'], 1)
            cache.get_json.assert_called_once()
            with patch.object(market, 'time', return_value=131):
                self.assertEqual(market.manifest()['generation'], 2)
            with patch.object(market, 'time', return_value=290):
                cache.get_json.return_value = dict(generation=2, expires_at=300)
                cache.get_json.side_effect = None
                self.assertIsNone(market.manifest())

    def test_collector_persists_cooldown_between_mac_processes_and_recovers(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'HABIT_LAB_SEASON_RECAP_DIR': folder}):
            with (patch('scripts.collect_season_recaps.time', return_value=100),
                  patch('scripts.collect_season_recaps._refresh_production', side_effect=requests.ConnectionError) as publish):
                self.assertEqual(refresh_production('https://example.test', Path('unused')), 1)
                self.assertEqual(refresh_production('https://example.test', Path('unused')), 0)
                publish.assert_called_once()
            with (patch('scripts.collect_season_recaps.time', return_value=401),
                  patch('scripts.collect_season_recaps._refresh_production', return_value=0) as publish):
                self.assertEqual(refresh_production('https://example.test', Path('unused')), 0)
                publish.assert_called_once()
            self.assertFalse(Path(folder, 'publication-retry-at').exists())
