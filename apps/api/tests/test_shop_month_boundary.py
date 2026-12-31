from datetime import datetime
import unittest
from unittest.mock import Mock, patch

from app.services import scout_shop_ingame as ingame
from app.services.scout_shop_sources import KST


class ShopMonthBoundaryTest(unittest.TestCase):
    def catalog(self, now, notices):
        cache = Mock(get_json=Mock(return_value=None))
        catalog = {'notice_url': 'https://example.test/december', 'pending': ['이전 달 미확인 상품'],
                   'products': [{'name': '기간 확인 상품', 'start': '2026-12-23T00:00:00+09:00',
                                 'end': '2027-01-28T08:00:00+09:00'}]}
        with (patch.object(ingame, '_CACHE', cache), patch.object(ingame, '_notice_list', return_value=notices),
              patch.object(ingame, '_official_page') as fetch,
              patch.object(ingame, '_catalog_from_notice', return_value=catalog),
              patch.object(ingame, '_verified_products', return_value=[])):
            result = ingame.ingame_catalog(now)
        return result, fetch

    def test_january_uses_latest_december_notice_instead_of_previous_years_january(self):
        result, fetch = self.catalog(datetime(2027, 1, 1, tzinfo=KST), [
            {'article_id': 6403, 'title': '[12/23 갱신] 12월 유료화 상품 판매 안내', 'url': 'https://example.test/december'},
            {'article_id': 5000, 'title': '1월 유료화 상품 판매 안내', 'url': 'https://example.test/old-january'}])
        fetch.assert_called_once_with('https://example.test/december')
        self.assertEqual(result['pending'], [])
        self.assertEqual(len(ingame.active_ingame_products(result, datetime(2027, 1, 1, tzinfo=KST))), 1)
        self.assertEqual(ingame.active_ingame_products(result, datetime(2027, 1, 28, 8, tzinfo=KST)), [])

    def test_new_january_notice_replaces_december_even_if_list_order_differs(self):
        result, fetch = self.catalog(datetime(2027, 1, 1, tzinfo=KST), [
            {'article_id': 6403, 'title': '12월 유료화 상품 판매 안내', 'url': 'https://example.test/december'},
            {'article_id': 6500, 'title': '1월 유료화 상품 판매 안내', 'url': 'https://example.test/january'}])
        fetch.assert_called_once_with('https://example.test/january')
        self.assertEqual(result['pending'], ['이전 달 미확인 상품'])

    def test_outdated_notice_is_not_matched_only_because_its_month_number_agrees(self):
        result, fetch = self.catalog(datetime(2027, 1, 1, tzinfo=KST), [
            {'article_id': 6300, 'title': '11월 유료화 상품 판매 안내', 'url': 'https://example.test/november'},
            {'article_id': 5000, 'title': '1월 유료화 상품 판매 안내', 'url': 'https://example.test/old-january'}])
        self.assertEqual(result, {})
        fetch.assert_not_called()
