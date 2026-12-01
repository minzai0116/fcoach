"""Read PC-only package terms published in Nexon's monthly sales notice."""

from datetime import datetime
import re

from app.services.cache import CacheClient
from app.services.scout_notices import _notice_list, _official_page
from app.services.scout_shop_sources import _RESTRICTED_NAME, _SALE, _period, item_key


_CACHE = CacheClient()
_KEY = 'scout-shop:official-pc-notice:v1'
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


def ingame_catalog(now: datetime) -> dict:
    key = f'{_KEY}:{now:%Y-%m}'
    if (cached := _CACHE.get_json(key)) is not None:
        return cached
    notices = _notice_list('유료화 상품 판매 안내')
    notice = next((item for item in notices if re.search(rf'(?<!\d){now.month}월\s+유료화 상품 판매 안내', item['title'])), None)
    if not notice:
        _CACHE.set_json(key, {}, ttl_sec=60)
        return {}
    page = _official_page(notice['url'])
    result = _catalog_from_notice(page, notice['url']) if page else {}
    _CACHE.set_json(key, result, ttl_sec=600 if page else 60)
    return result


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
