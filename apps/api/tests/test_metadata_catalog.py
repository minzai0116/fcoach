from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import Mock, patch

import requests

from app.services.metadata_catalog import MetadataCatalog, position_names, season_metadata


class MetadataCatalogTest(unittest.TestCase):
    def setUp(self):
        self.clock = Mock(return_value=0)
        self.fetch = self.enterContext(patch('app.services.metadata_catalog.requests.get'))

    def response(self, payload):
        return Mock(json=Mock(return_value=payload))

    def test_failed_initial_fetch_retries_and_then_refreshes_new_seasons(self):
        self.fetch.side_effect = [requests.Timeout(), self.response([{'seasonId': 1, 'className': 'DR'}]),
                                 self.response([{'seasonId': 2, 'className': 'NEW', 'seasonImg': '/new.png'}])]
        catalog = MetadataCatalog('https://example.test/seasons', season_metadata, clock=self.clock)
        self.assertEqual(catalog.get(), {})
        self.clock.return_value = 59
        self.assertEqual(catalog.get(), {})
        self.fetch.assert_called_once()
        self.clock.return_value = 60
        self.assertEqual(catalog.get(), {1: {'name': 'DR', 'image': ''}})
        self.clock.return_value = 3659
        self.assertIn(1, catalog.get())
        self.clock.return_value = 3660
        self.assertEqual(catalog.get(), {2: {'name': 'NEW', 'image': '/new.png'}})
        self.assertEqual(self.fetch.call_count, 3)

    def test_refresh_failures_preserve_last_good_positions_and_retry(self):
        error = self.response([])
        error.raise_for_status.side_effect = requests.HTTPError()
        self.fetch.side_effect = [self.response([{'spposition': 0, 'desc': 'GK'}]), error,
                                 self.response({}), self.response([]), self.response([None, {'desc': 'invalid'}]),
                                 self.response([{'spposition': 0, 'desc': '골키퍼'}])]
        catalog = MetadataCatalog('https://example.test/positions', position_names, clock=self.clock)
        self.assertEqual(catalog.get(), {0: 'GK'})
        for now in (3600, 3660, 3720, 3780):
            self.clock.return_value = now
            self.assertEqual(catalog.get(), {0: 'GK'})
        self.clock.return_value = 3840
        self.assertEqual(catalog.get(), {0: '골키퍼'})

    def test_parallel_reads_share_one_refresh(self):
        self.fetch.return_value = self.response([{'spposition': 0, 'desc': 'GK'}])
        catalog = MetadataCatalog('https://example.test/positions', position_names, clock=self.clock)
        with ThreadPoolExecutor(max_workers=32) as pool:
            results = list(pool.map(lambda _: catalog.get(), range(64)))
        self.assertTrue(all(result == {0: 'GK'} for result in results))
        self.fetch.assert_called_once_with('https://example.test/positions', timeout=5)

    def test_invalid_rows_do_not_discard_valid_metadata(self):
        self.assertEqual(position_names([None, {}, {'spposition': 'x'}, {'spposition': 0, 'desc': ' GK '}]), {0: 'GK'})
        self.assertEqual(season_metadata([None, {}, {'seasonId': 'x'}, {'seasonId': '1', 'className': ' '}]),
                         {1: {'name': '시즌 1', 'image': ''}})
