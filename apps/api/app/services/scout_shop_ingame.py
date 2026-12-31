"""Resolve PC-only package terms from official notices and verified in-game observations."""

from datetime import datetime
from functools import lru_cache
import json
from pathlib import Path
import re

from app.services.cache import CacheClient
from app.services.scout_notices import _notice_list, _official_page
from app.services.scout_shop_sources import _RESTRICTED_NAME, _SALE, _period, item_key


_CACHE = CacheClient()
_KEY = 'scout-shop:official-pc-notice:v2'
_PRICE = re.compile(r'([\d,]+)\s*(?:넥슨\s*캐시|캐시|CASH)', re.I)
_LIMIT = re.compile(r'(?:계정\s*(?:당)?\s*)?(\d+)\s*회')
_COMPONENT = re.compile(r'(.+?)\s*(?:[×xX]\s*(\d+)|(\d+)\s*(?:개|장))')
_HEADINGS = {'상품가격': '가격', '판매가격': '가격', '구매제한': '구매한도', '구매제한횟수': '구매한도',
             '기간': '판매기간', '상품구성': '구성품', '구성': '구성품'}
_DECEMBER_NOTICE = 'https://fconline.nexon.com/news/notice/view?n4ArticleSN=6403'
_DECEMBER_PACK = '[FCO 전용] 11강팩 or BP 패키지 X2'
_DECEMBER_PACK_TERMS = 'https://fcgg.kr/%ED%98%84%EC%A7%88%ED%9A%A8%EC%9C%A8/900302'


def _name(cell) -> str:
    return re.sub(r'(?<=\d)\s+(?=강)|\s+(?=])', '', cell.get_text(' ', strip=True))


def _details(row: dict, article_url: str) -> dict | None:
    name = _name(row['상품명'])
    price = _PRICE.fullmatch(row['가격'].get_text(' ', strip=True))
    limit = _LIMIT.fullmatch(row['구매한도'].get_text(' ', strip=True))
    period = _SALE.fullmatch(row['판매기간'].get_text(' ', strip=True))
    pieces = row['구성품'].get_text('\n', strip=True).splitlines()
    components = [_COMPONENT.fullmatch(piece) for piece in pieces]
    if not (price and limit and period and components and all(components)) or _RESTRICTED_NAME.search(name):
        return None
    try:
        start, end = _period(period)
    except ValueError:
        return None
    cost, cap = int(price[1].replace(',', '')), int(limit[1])
    if not (0 < cost <= 1_000_000 and 0 < cap <= 100 and end and start < end):
        return None
    items = [(item[1], int(item[2] or item[3])) for item in components]
    if any(not 0 < count <= 1000 for _, count in items):
        return None
    return {'id': 'pc:' + item_key(name), 'name': name, 'price': cost, 'currency': 'CASH', 'limit': cap,
            'start': start.isoformat(), 'end': end.isoformat(), 'components': items, 'url': article_url}


def _catalog_from_notice(page, article_url: str) -> dict:
    packages, terms = {}, {}
    for table in page.select('table'):
        headings = []
        for record in table.select('tr'):
            cells = record.find_all(['th', 'td'], recursive=False)
            values = [item_key(cell.get_text(' ', strip=True)) for cell in cells]
            if '상품명' in values:
                headings = [_HEADINGS.get(value, value) for value in values]
                continue
            if not headings:
                continue
            if len(cells) != len(headings):
                continue
            row = dict(zip(headings, cells))
            name = _name(row['상품명'])
            key = item_key(name)
            if {'fc온라인(pc)', 'fc온라인m(모바일)', '웹상점'} <= row.keys():
                pc, mobile, web = (item_key(row[column].get_text(' ', strip=True))
                                   for column in ('fc온라인(pc)', 'fc온라인m(모바일)', '웹상점'))
                if re.fullmatch(r'(?:판매(?:\[[^]]+\])?|o|○)', pc) and mobile in ('-', 'x', '×') and web in ('-', 'x', '×'):
                    packages[key] = name
            if {'가격', '구매한도', '판매기간', '구성품'} <= row.keys() and (product := _details(row, article_url)):
                terms[key] = product
    return {'notice_url': article_url, 'products': [terms[key] for key in packages if key in terms],
            'pending': [name for key, name in packages.items() if key not in terms]}


def _notice_catalog(now: datetime) -> dict:
    key = f'{_KEY}:{now:%Y-%m}'
    if (cached := _CACHE.get_json(key)) is not None:
        return cached
    notices = [(item, match) for item in _notice_list('유료화 상품 판매 안내')
               if (match := re.search(r'(?<!\d)(\d{1,2})월\s+유료화 상품 판매 안내', item['title']))]
    latest = max(notices, key=lambda row: row[0]['article_id'], default=None)
    previous_month = now.month - 1 if now.month > 1 else 12
    if not latest or int(latest[1][1]) not in (now.month, previous_month):
        _CACHE.set_json(key, {}, ttl_sec=60)
        return {}
    notice, month = latest[0], int(latest[1][1])
    page = _official_page(notice['url'])
    result = _catalog_from_notice(page, notice['url']) if page else {}
    if result and month != now.month:
        # 이전 달 공지는 판매 기간이 확인된 상품만 이어 쓰고, 조건 미확인 상품은 이월하지 않는다.
        result['pending'] = []
    _CACHE.set_json(key, result, ttl_sec=600 if page else 60)
    return result


@lru_cache(maxsize=1)
def _verified_products() -> list[dict]:
    path = Path(__file__).resolve().parents[1] / 'data' / 'ingame-packages.json'
    return json.loads(path.read_text(encoding='utf-8'))['products']


def _same_package(left: dict, right: dict) -> bool:
    if left.get('id') == right['id'] or item_key(left['name']) == item_key(right['name']):
        return True
    return (all(left.get(key) == right[key] for key in ('price', 'currency', 'end'))
            and sorted((item_key(name), count) for name, count in left.get('components', []))
            == sorted((item_key(name), count) for name, count in right['components']))


def catalog_with_verified_products(catalog: dict, now: datetime) -> dict:
    products = list(catalog.get('products', []))
    for verified in _verified_products():
        if not datetime.fromisoformat(verified['start']) <= now < datetime.fromisoformat(verified['end']):
            continue
        match = next((i for i, product in enumerate(products) if _same_package(product, verified)), None)
        if match is None:
            products.append(verified)
        else:
            # 공지의 확인된 조건을 우선하고, 이전 대화의 구매 이력 ID는 유지한다.
            products[match] = {**products[match], 'id': verified['id']}
    return {**catalog, 'products': products} if products else catalog


def ingame_catalog(now: datetime) -> dict:
    return catalog_with_verified_products(_notice_catalog(now), now)


def active_ingame_products(catalog: dict, now: datetime) -> list[dict]:
    products = list(catalog.get('products', []))
    # The price is user-confirmed. Use the reference terms only while the official notice lists the PC-only package.
    if (catalog.get('notice_url') == _DECEMBER_NOTICE
            and any(item_key(name) == item_key(_DECEMBER_PACK) for name in catalog.get('pending', []))
            and not any(item_key(product['name']) == item_key(_DECEMBER_PACK) for product in products)):
        products.append({'id': 'pc:' + item_key(_DECEMBER_PACK), 'name': _DECEMBER_PACK, 'price': 99_000,
                         'currency': 'CASH', 'limit': 1, 'start': '2026-12-01T00:00:00+09:00',
                         'end': '2026-12-10T08:00:00+09:00', 'url': _DECEMBER_NOTICE,
                         'reference_url': _DECEMBER_PACK_TERMS,
                         'components': [('[11강 20%] 11강팩 or BP 상자', 2), ('DR Top Price ALL (1~7강)', 6),
                                        ('[동일 확률] 26KB Top Price ALL (1~7강)', 6), ('[블랙페스타] 쓸돌 코인', 40)]})
    return [product for product in products
            if datetime.fromisoformat(product['start']) <= now < datetime.fromisoformat(product['end'])]
