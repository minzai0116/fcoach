import importlib
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import Mock, patch

from app.services import attack_market, full_card_market as market


class MarketLifetimeTest(unittest.TestCase):
    def test_six_hour_old_snapshot_remains_valid_and_twelve_hour_old_snapshot_is_rejected(self):
        now = int(time())
        generation = now - 6 * 3600
        payload = {'generation': generation, 'colors': [11], 'expected': 1, 'scout': market.pack([[]]),
                   'prices': [market.pack({})] * market.PRICE_SHARDS}
        cache = Mock(run_script=Mock(return_value=1))
        with patch.object(market, '_cache', cache):
            self.assertTrue(market.publish(payload, attack_market.PRICE_TTL))
            manifest = json.loads(cache.run_script.call_args.args[4])
            self.assertEqual(manifest['expires_at'], generation + 12 * 3600)
            with self.assertRaises(ValueError):
                market.publish({**payload, 'generation': now - 12 * 3600 - 1}, attack_market.PRICE_TTL)

    def test_reads_do_not_extend_expiry_or_change_the_actual_price_observation_time(self):
        generation = 1700000000
        cache = Mock(redis_enabled=True, get_json=Mock(return_value={
            'generation': generation, 'expires_at': generation + 12 * 3600}))
        with patch.object(market, '_cache', cache), \
             patch.object(market, '_price_rows', return_value={'13': [generation + 30, 800, 900, 1000, 1100]}):
            for age in (2 * 3600, 6 * 3600, 12 * 3600 - 16):
                with patch.object(market, 'time', return_value=generation + age):
                    quote = market.card_quote(13, 11)
                    self.assertEqual(quote['bp'], '1100')
                    self.assertEqual(quote['checked_at'], '2023-11-14T22:13:50+00:00')
            with patch.object(market, 'time', return_value=generation + 12 * 3600 + 1):
                self.assertIsNone(market.card_quote(13, 11))

    def test_mac_reuses_complete_data_before_twelve_hours_but_resumes_unfinished_work(self):
        script_dir = str(Path(__file__).resolve().parents[3] / 'scripts')
        with patch.object(sys, 'path', [script_dir, *sys.path]):
            publisher = importlib.import_module('publish_full_card_market')
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'market.sqlite3'
            with closing(sqlite3.connect(path)) as db:
                db.execute('CREATE TABLE run (started_at INTEGER, scope TEXT)')
                db.execute('INSERT INTO run VALUES (1000, "[]")')
                db.commit()
            with patch.object(publisher, 'time', return_value=1000 + 6 * 3600):
                self.assertTrue(publisher._recent_collection(path))
                path.with_suffix('.building').touch()
                self.assertFalse(publisher._recent_collection(path))
                path.with_suffix('.building').unlink()
            with patch.object(publisher, 'time', return_value=1000 + 12 * 3600):
                self.assertFalse(publisher._recent_collection(path))

    def test_interest_history_does_not_grow_with_the_price_cache(self):
        self.assertEqual(attack_market._HISTORY_BUCKETS, 25)
        self.assertEqual(attack_market._INTEREST_TTL, 2 * 3600)
