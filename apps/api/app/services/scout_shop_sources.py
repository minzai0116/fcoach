from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
import logging
import re
import unicodedata
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
import requests

from app.services.cache import CacheClient


SHOP = 'https://shop.fconline.nexon.com/'
MEMBERSHIP = SHOP + 'Membership'
ODDS = 'https://iteminfo.nexon.com/probability/fco'
FEE_CALCULATOR = 'https://fconline.nexon.com/common/calculator'
KST = ZoneInfo('Asia/Seoul')
_LOG = logging.getLogger(__name__)
_CACHE = CacheClient()
_POOL = ThreadPoolExecutor(max_workers=6)

_DATE = r'(?:(?P<year>20\d{2})\s*\.\s*)?(?P<month>\d{1,2})\s*\.\s*(?P<day>\d{1,2})\s*\.?\s*(?:\([^)]{1,3}\)\s*)?(?P<hour>\d{1,2}):(?P<minute>\d{2})'
_SALE = re.compile(_DATE + r'\s*~\s*(?P<end>' + re.sub(r'\(\?P<[^>]+>', '(?:', _DATE) + r')?')
_PRICE = re.compile(r'(?<![\d,])([\d,]+)\s*(CASH|FC|MC|MP)\b', re.I)
_RESTRICTED_NAME = re.compile(r'멤버십|신규\s*[·/·]?\s*복귀|복귀\s*전용|VIP|쿠폰\s*전용', re.I)


class ShopSourceError(Exception):
    pass


class ShopMaintenance(ShopSourceError):
    pass


def item_key(name: str) -> str:
    return ''.join(unicodedata.normalize('NFKC', name).casefold().split())


def shop_product_url(product_id: int) -> str:
    return urljoin(SHOP, f'Shop/View?strPid={product_id}')


def _html(url: str) -> BeautifulSoup:
    try:
        response = requests.get(url, timeout=(2, 5), allow_redirects=False)
        response.raise_for_status()
    except requests.RequestException as error:
        _LOG.warning('Shop source %s failed: %s (status=%s)', urlsplit(url).hostname,
                     type(error).__name__, getattr(error.response, 'status_code', None))
        raise ShopSourceError('공식 상품 정보를 조회하지 못했어요.') from error
    if '현재 서비스 점검중입니다' in response.text:
        raise ShopMaintenance('넥슨 웹샵 점검 중이라 현재 판매 상품을 확인할 수 없어요.')
    if response.status_code != 200:
        raise ShopSourceError('공식 상품 정보를 조회하지 못했어요.')
    return BeautifulSoup(response.content, 'lxml', from_encoding='utf-8' if urlsplit(url).hostname == 'iteminfo.nexon.com' else response.encoding)


def _period(match: re.Match) -> tuple[datetime, datetime | None]:
    def date(parts, default_year):
        return datetime(int(parts['year'] or default_year),
                        *(int(parts[k]) for k in ('month', 'day', 'hour', 'minute')), tzinfo=KST)

    start_parts = match.groupdict()
    if not start_parts['year']:
        raise ValueError('sale period has no start year')
    start = date(start_parts, start_parts['year'])
    if not match['end']:
        return start, None
    end_parts = re.fullmatch(_DATE, match['end']).groupdict()
    end = date(end_parts, start.year)
    if end < start and end_parts['year'] is None:
        end = date(end_parts, start.year + 1)
    return start, end


def _product(page: BeautifulSoup, product_id: int, *, membership: bool = False) -> dict | None:
    fragments = list(page.stripped_strings)
    text = ' '.join(fragments)
    match = _SALE.search(text)
    if not match or '구매하기' not in text:
        return None
    try:
        start, end = _period(match)
    except ValueError:
        return None
    header = text[:match.start()].strip()
    after_period = re.split(r'수량|총 금액|적립 마일리지', text[match.end():], maxsplit=1)[0]
    prices = list(_PRICE.finditer(after_period[:300]))
    if not prices:
        return None
    price, currency = prices[-1].groups()
    header_key = item_key(header)
    image_names = [image['alt'].strip() for image in page.select('img[alt]') if image['alt'].strip()]
    name = next((name for name in image_names if header_key.endswith(item_key(name))),
                next((value for value in reversed(fragments) if value and header.endswith(value)), ''))
    if not name or len(name) > 160 or not membership and _RESTRICTED_NAME.search(name):
        return None
    eligibility = header[-220:] + ' ' + after_period[:250]
    if re.search(r'판매\s*종료|품절|판매\s*예정|구매\s*불가', eligibility):
        return None
    if not membership and re.search(r'\S+\s*등급\s*이상|(?:실버|골드|프레스티지|VIP|브론즈)\s*이상', eligibility, re.I):
        return None
    limit = re.search(r'구매\s*제한\s*(?:계정\s*(?:당)?|월|주|일)?\s*(\d+)\s*회|구매하기\s*\(\s*\d+\s*/\s*(\d+)\s*\)', text)
    if not limit and '구매제한' in re.sub(r'\s+', '', header):
        return None
    components = Counter()
    heading = page.find(string=lambda value: value and value.strip() == '구성품')
    if heading:
        title, following = '', []

        def add_component():
            short = ' '.join(following)
            if title and item_key(title) in item_key(short):
                quantity = re.match(r'[xX×]\s*([\d,]+)\b', short)
                components[title] += int(quantity[1].replace(',', '')) if quantity else 1

        for node in heading.next_elements:
            if getattr(node, 'name', None) == 'img' and node.get('alt'):
                add_component()
                title, following = node['alt'].strip(), []
            elif isinstance(node, str) and node.strip():
                if node.strip().startswith(('전체 클래스 정보', '구매 유의')):
                    break
                if title and len(following) < 4:
                    following.append(node.strip())
        add_component()
    fc_name = name
    tier = None
    if membership:
        grade = re.search(r'(실버|골드)\s*이상', eligibility)
        monthly = re.search(r'구매\s*제한\s*월\s*1\s*회', eligibility)
        if not (grade and monthly and name.startswith('[멤버십할인]') and end):
            return None
        tier = {'실버': 'silver', '골드': 'gold'}[grade[1]]
        fc_name = name.removeprefix('[멤버십할인]').strip()
    fc_match = re.fullmatch(r'([\d,]+)\s*(?:\(\s*\+\s*([\d,]+)\s*\))?\s*FC', fc_name, re.I) if currency.upper() == 'CASH' else None
    if membership and not fc_match:
        return None
    return {'id': product_id, 'name': name, 'price': int(price.replace(',', '')), 'currency': currency.upper(),
            'start': start.isoformat(), 'end': end.isoformat() if end else None,
            'limit': 1 if membership else int(next(group for group in limit.groups() if group)) if limit else None,
            **({'membership_tier': tier} if tier else {}),
            'components': list(components.items()),
            'fc': sum(int(group.replace(',', '')) for group in fc_match.groups() if group) if fc_match else None}


def _product_ids(page: BeautifulSoup) -> set[int]:
    ids = set()
    for row in page.select('section.list-product ul.product > li'):
        link = row.select_one('a.bt-view-product-03[href]')
        title = row.select_one('.product-inner > p.text')
        if link is None or (title is not None and _RESTRICTED_NAME.search(title.get_text(' ', strip=True))):
            continue
        url = urlsplit(link['href'])
        if url.path.casefold() == '/shop/view':
            ids.update(int(pid) for pid in parse_qs(url.query).get('strPid', []) if re.fullmatch(r'\d{5,8}', pid))
    return ids


def _listed_products(tab: int) -> tuple[set[int], bool]:
    all_ids: set[int] = set()
    for number in range(1, 11):
        params = urlencode({'n1TabType': tab, 'n1OrderType': 1, 'n1PageNo': number, 'strSType': '[]'})
        page = _html(SHOP + 'Shop/List?' + params)
        if page.select_one('section.list-product ul.product > li.none'):
            return all_ids, False
        ids = _product_ids(page)
        if not ids or ids <= all_ids:
            return all_ids, True
        all_ids.update(ids)
    return all_ids, True


def active_products(now: datetime) -> tuple[list[dict], bool, str]:
    key = 'scout-shop:catalog:v3'
    cached = _CACHE.get_json(key)
    if cached is None:
        sale, topups, mileage = _POOL.map(_listed_products, (1, 2, 3))
        if not sale[0] and sale[1]:
            raise ShopSourceError('공식 웹샵의 판매 목록에서 상품을 확인하지 못했어요.')

        def detail(product_id):
            try:
                return _product(_html(shop_product_url(product_id)), product_id)
            except ShopSourceError:
                return None

        checked = list(_POOL.map(detail, sorted(sale[0] | topups[0] | mileage[0])))
        cached = {'products': [product for product in checked if product],
                  'partial': sale[1] or topups[1] or mileage[1] or any(product is None for product in checked),
                  'checked_at': now.isoformat(timespec='seconds')}
        if not cached['products']:
            raise ShopSourceError('공식 웹샵 상품 상세에서 가격과 판매 기간을 확인하지 못했어요.')
        _CACHE.set_json(key, cached, ttl_sec=120)
    products = [p for p in cached['products'] if datetime.fromisoformat(p['start']) <= now
                and (p['end'] is None or now < datetime.fromisoformat(p['end']))]
    return products, cached['partial'], cached['checked_at']


def membership_topups(now: datetime) -> list[dict]:
    key = f'scout-shop:membership-topups:v2:{now:%Y-%m}'
    cached = _CACHE.get_json(key)
    if cached is None:
        params = urlencode({'n1TabType': 11, 'n1OrderType': 0, 'n1PageNo': 1, 'strSType': ''})
        page = _html(SHOP + 'Shop/List?' + params)
        ids = set()
        for row in page.select('li > .product-inner'):
            title = row.select_one('p.text')
            link = row.select_one('a.bt-view-product-03[href]')
            if title and link and title.get_text(' ', strip=True).startswith('[멤버십할인]'):
                match = re.fullmatch(r'/Shop/View\?strPid=(\d{5,8})', link['href'], re.I)
                if match:
                    ids.add(int(match[1]))
        def detail(product_id):
            try:
                return _product(_html(shop_product_url(product_id)), product_id, membership=True)
            except ShopSourceError:
                return None
        cached = [product for product in _POOL.map(detail, sorted(ids)) if product]
        _CACHE.set_json(key, cached, ttl_sec=600 if cached else 60)
    return [p for p in cached if datetime.fromisoformat(p['start']) <= now < datetime.fromisoformat(p['end'])]


def probability_index() -> dict[str, str]:
    key = 'scout-shop:odds-index:v1'
    if (cached := _CACHE.get_json(key)) is not None:
        return cached
    page = _html(ODDS)
    links: dict[str, set[str]] = {}
    for link in page.select('a[href^="/probability/fco?sn="]'):
        name = item_key(link.get_text(' ', strip=True))
        if name and re.fullmatch(r'/probability/fco\?sn=\d+', link['href']):
            links.setdefault(name, set()).add(urljoin(ODDS, link['href']))
    if not links:
        _LOG.warning('Nexon probability index returned no item links')
        raise ShopSourceError('넥슨 아이템 확률 목록을 확인하지 못했어요.')
    unique = {name: next(iter(urls)) for name, urls in links.items() if len(urls) == 1}
    _CACHE.set_json(key, unique, ttl_sec=300)
    return unique


def probability_groups(url: str, name: str) -> list[list[dict]]:
    key = f'scout-shop:odds:v1:{url}:{item_key(name)}'
    if (cached := _CACHE.get_json(key)) is not None:
        return cached
    page = _html(url)
    heading = page.select_one('h3.name')
    if heading is None or item_key(heading.get_text(' ', strip=True)) != item_key(name):
        raise ShopSourceError('상품과 일치하는 공식 확률표를 확인하지 못했어요.')
    groups = []
    for table in page.select('table'):
        rating = ''
        rows = []
        for row in table.find_all('tr'):
            if row.parent.name != 'tbody':
                continue
            cells = {cls: cell for cell in row.find_all('td', recursive=False) for cls in cell.get('class', ())}
            if cell := cells.get('rating'):
                rating = cell.get_text(' ', strip=True)
            values = [cells.get(column) for column in ('name', 'amount', 'percent')]
            if any(cell is None for cell in values):
                raise ShopSourceError('공식 확률표의 항목을 읽지 못했어요.')
            item, quantity, percent = (cell.get_text(' ', strip=True) for cell in values)
            if not re.fullmatch(r'[\d,]+', quantity) or not re.fullmatch(r'\d+(?:\.\d+)?%', percent):
                raise ShopSourceError('공식 확률표의 수량이나 확률이 비어 있어요.')
            probability = Decimal(percent[:-1]) / 100
            if probability > 0:
                rows.append({'name': item, 'rating': rating, 'quantity': int(quantity.replace(',', '')), 'probability': str(probability)})
        if rows:
            groups.append(rows)
    if len(groups) != 1:
        raise ShopSourceError('공식 확률표의 보상 구성을 확인하지 못했어요.')
    _CACHE.set_json(key, groups, ttl_sec=300)
    return groups
