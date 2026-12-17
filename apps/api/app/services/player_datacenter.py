from __future__ import annotations

import json
import re
import zlib
from base64 import b64decode, b64encode
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from math import ceil
from threading import Lock, local
from time import monotonic, thread_time, time
from urllib.parse import parse_qs, urlsplit

import requests
from bs4 import BeautifulSoup, SoupStrainer
from lxml import etree, html

from app.services.cache import CacheClient
from app.services.card_catalog import published_ability, published_gold_traits
from app.services.attack_timing import measure, submit_profiled
from app.services.feed_features import GOLD_TRAIT_CODES, feature, labels

BASE = 'https://fconline.nexon.com'
COACH_HELPER_URL = BASE + '/datacenter/coachhelper'
DAILY_SQUAD_URL = BASE + '/datacenter/dailysquad'
BOUND_MOMENT_SEASON_ID = 110
# Official supply restrictions, including the Man City ICON classes (notices 6213 and 1898).
_SUPPLY_RESTRICTED = frozenset({
    113, 114, 211, 212, 213, 215, 219, 220, 221, 222, 230, 238, 239, 240, 241, 242,
    250, 257, 258, 259, 260, 262, 267, 272, 273, 276, 277, 278, 279, 280, 287,
    *range(317, 325), *range(500, 517), 804, 805, 807, 808, 810, 815, 820, 830, 831, 832, 834, 844, 854, 855,
})
_SUPPLY_RESTRICTED_CARDS = frozenset({216247396, 216247432})
POSITIONS = (
    'GK SW RWB RB RCB CB LCB LB LWB RDM CDM LDM RM RCM CM LCM LM '
    'RAM CAM LAM RF CF LF RW RS ST LS LW'
).split()
_cache = CacheClient()
_pick_pool = ThreadPoolExecutor(max_workers=4)
_card_trait_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='card-traits')
_http = local()
_attack_load_lock = Lock()
_attack_loads: dict[str, Future] = {}
_attack_cache_pool = ThreadPoolExecutor(max_workers=4)
_attack_batch = ContextVar('attack_card_batch', default=None)
ATTACK_CACHE_TTL = 300
_ATTACK_CACHE_BATCH_SIZE = 16
_ATTACK_CACHE_ENCODING = 'z1:'
_ATTACK_ROWS = etree.XPath('//div[@class="tr"][.//input[starts-with(@name,"Strong")]]')
_ATTACK_EMPTY = etree.XPath('normalize-space(.//div[@class="tr empty"])')
_ATTACK_MARKER = etree.XPath('.//input[starts-with(@name,"Strong")]')
_ATTACK_ROLE_NODES = etree.XPath('.//span[starts-with(concat(@class," "),"position ")]')
_ATTACK_ROLE_NAME = etree.XPath('normalize-space(.//span[@class="txt"])')
_ATTACK_ROLE_OVR = etree.XPath('normalize-space(.//span[starts-with(@class,"skillData_")])')
_ATTACK_MAJOR_FOOT = etree.XPath('normalize-space(.//strong)')
_ATTACK_NAME = etree.XPath('normalize-space(.//div[@class="name"])')
_ATTACK_SALARY = etree.XPath('normalize-space(.//span[@class="pay"])')
_ATTACK_SHIRT = etree.XPath('.//div[@class="season"]//img/@src')
_ATTACK_PRICE_COLUMNS = {'span_bp' + str(level): str(level) for level in range(8, 12)}


class DatacenterError(Exception):
    pass


def is_bound_moment(sp_id: int) -> bool:
    return sp_id // 1_000_000 == BOUND_MOMENT_SEASON_ID


def is_recruitable_card(sp_id: int) -> bool:
    return (not is_bound_moment(sp_id) and sp_id // 1_000_000 not in _SUPPLY_RESTRICTED
            and sp_id not in _SUPPLY_RESTRICTED_CARDS)


def _markup(path: str, params: dict | None = None, *, query: dict | None = None) -> str:
    try:
        if not hasattr(_http, 'session'):
            _http.session = requests.Session()
        with measure('nexon_cards' if path == '/datacenter/PlayerList' else 'nexon_other'):
            response = _http.session.request('GET' if params is None else 'POST', BASE + path, params=query, data=params,
                                             headers={'Referer': BASE + '/datacenter'}, timeout=(3, 6), allow_redirects=False)
            if response.status_code != 200:
                raise DatacenterError('공식 데이터센터에 연결하지 못했습니다.')
            return response.text
    except requests.RequestException as error:
        raise DatacenterError('공식 데이터센터 조회가 지연되고 있습니다.') from error


def _page(path: str, params: dict | None = None, *, query: dict | None = None,
          parse_only: SoupStrainer | None = None) -> BeautifulSoup:
    return BeautifulSoup(_markup(path, params, query=query), 'html.parser', parse_only=parse_only)


def _number(value: str | None) -> int | None:
    value = (value or '').replace(',', '').strip()
    return int(value) if re.fullmatch(r'[0-9]{1,20}', value) else None


def _text(node, selector: str) -> str:
    element = node.select_one(selector)
    return element.get_text(' ', strip=True) if element else ''


def _stat(node) -> int | None:
    value = node.select_one('.value')
    return _number(next(value.stripped_strings, None)) if value else None


def _season_code(image) -> str:
    match = re.search(r'/season/([A-Za-z0-9_-]+)\.png$', image.get('src', '')) if image else None
    return match[1] if match else ''


def _profile(page) -> dict:
    height = re.fullmatch(r'(\d+)\s*cm', _text(page, '.info_etc .height'))
    weight = re.fullmatch(r'(\d+)\s*kg', _text(page, '.info_etc .weight'))
    return {'height_cm': int(height[1]) if height else None, 'weight_kg': int(weight[1]) if weight else None,
            **_feet(page.select_one('.info_etc .foot'))}


def _feet(node) -> dict:
    return _foot_ratings(node.get_text(' ', strip=True), _text(node, 'strong')) if node else _foot_ratings('', '')


def _foot_ratings(text: str, main: str) -> dict:
    ratings = re.search(r'L\s*([1-5])\D+R\s*([1-5])', text)
    dominant = main[:1]
    return {'left_foot': int(ratings[1]) if ratings else None, 'right_foot': int(ratings[2]) if ratings else None,
            'dominant_foot': dominant if ratings and dominant in ('L', 'R') else None}


def _card_traits(page) -> list[dict]:
    names = labels()['traits']
    traits = {}
    for image in page.select('.skill_wrap img'):
        marker = re.search(r'/traits/trait_icon_(\d+)\.png$', image.get('src', ''))
        if marker:
            code = int(marker[1])
            name = names.get(str(code)) or image.get('alt', '').strip()
            if name:
                traits[code] = {**feature(code, name, 'traits'), 'is_gold': code in GOLD_TRAIT_CODES}
    return list(traits.values())


def card_ability(sp_id: int, grade: int, setup: dict | None = None, *, fresh: bool = False) -> dict:
    colors = setup['colors'] if setup else {}
    affiliation, enhance, special = (colors.get(name, {}) for name in ('affiliation', 'enhance', 'feature'))
    modifiers = {'n1Grow': setup['adaptation'] if setup else 0,
                 'n4TeamColorId': affiliation.get('id', 0), 'n4TeamColorLv': affiliation.get('level', 0),
                 'n4TeamColorId_Enhance': enhance.get('id', 0), 'n4TeamColorLv_Enhance': enhance.get('level', 0),
                 'n4TeamColorId_Feature': special.get('id', 0)}
    modifier_key = ':'.join(str(value) for value in modifiers.values())
    key = f'squad-scout:ability:v7:{sp_id}:{grade}:{modifier_key}'
    if not fresh:
        if (cached := _cache.get_json(key)) is not None:
            return cached
        if setup is None and (published := published_ability(sp_id, grade)) is not None:
            return published
    page = _page('/datacenter/PlayerAbility', {'spid': sp_id, 'n1Strong': grade, **modifiers})
    name = _text(page, '.nameWrap .name')
    salary = _number(_text(page, '.playerCardInfoSide .pay'))
    overall = _number(_text(page, '.playerCardInfoSide .ovr'))
    attributes = {_text(row, '.txt'): value for row in page.select('li.ab[data-positon]')
                  if (value := _stat(row)) is not None and _text(row, '.txt')}
    summary = [{'label': label, 'value': value}
               for row in page.select('.content_middle > ul > li.ab:not([data-positon])')
               if (label := _text(row, '.txt')) and (value := _stat(row)) is not None]
    if (not name or not attributes or salary is None or overall is None
            or _number(_text(page, '.playerCardInfoSide .buildUp a')) != grade):
        raise DatacenterError('이 카드의 능력치를 확인하지 못했습니다.')
    season = page.select_one('.nameWrap .season img')
    intrinsic_traits = _card_traits(page)
    gold_traits = [feature(trait['code'], trait['label'], 'traits')
                   for trait in sorted(intrinsic_traits, key=lambda trait: trait['code']) if trait['is_gold']]
    positions = {role: value for row in page.select('.info_ab span.position')
                 if (role := _text(row, '.txt')) in POSITIONS
                 and (value := _number(_text(row, '.value'))) is not None}
    result = {'name': name, 'overall': overall, 'salary': salary, 'attributes': attributes, 'summary': summary,
              'gold_traits': gold_traits, 'intrinsic_traits': intrinsic_traits, 'profile': _profile(page), 'positions': positions,
              'nation': _text(page, '.etc.nation .txt') or None,
              'season_code': _season_code(season),
              'color_ids': sorted({color for link in page.select('.selector_item[data-no]')
                                   if (color := _number(link.get('data-no')))})}
    if not fresh:
        _cache.set_json(key, result, ttl_sec=6 * 3600)
    return result


def card_gold_traits(card_ids: set[int]) -> dict[int, list[dict] | None]:
    traits: dict[int, list[dict] | None] = published_gold_traits(card_ids)

    def load(card_id: int) -> list[dict] | None:
        try:
            return card_ability(card_id, 1)['gold_traits']
        except DatacenterError:
            return None

    missing = sorted(card_ids - traits.keys())
    traits.update(zip(missing, _card_trait_pool.map(load, missing)))
    return traits


def card_price(sp_id: int, grade: int) -> dict:
    from app.services.full_card_market import card_quote

    if (quote := card_quote(sp_id, grade)) is not None:
        return quote
    key = f'squad-scout:price:v1:{sp_id}:{grade}'
    if (cached := _cache.get_json(key)) is not None:
        return cached
    page = _page('/datacenter/PlayerPriceGraph', {'spid': sp_id, 'n1strong': grade})
    label = page.find('span', string=lambda value: value and value.strip() == '현재가')
    current = label.find_next_sibling('strong') if label else None
    bp = _number(current.get('title')) if current else None
    result = {'bp': str(bp), 'checked_at': datetime.now(timezone.utc).isoformat()} if bp else {
        'bp': None, 'checked_at': None}
    _cache.set_json(key, result, ttl_sec=300 if bp else 60)
    return result


def search_cards(position: str, grade: int, color: int, stat_codes: tuple[str, ...], min_salary: int, max_salary: int,
                 required_trait: int | None = None) -> list[dict]:
    key = f'squad-scout:search:v4:{position}:{grade}:{color}:{",".join(stat_codes)}:{min_salary}:{max_salary}:{required_trait}'
    if (cached := _cache.get_json(key)) is not None:
        return cached
    page = _page('/datacenter/PlayerList', {
        'n4PageNo': 1, 'n1Strong': grade, 'n1Grow': 0, 'n1TeamColor': 0,
        'strPosition': f',{POSITIONS.index(position)},', 'teamcolorid': color,
        'n4SalaryMin': min_salary, 'n4SalaryMax': max_salary,
        **({'strTrait1': labels()['traits'][str(required_trait)]} if required_trait is not None else {}),
        **{f'strSkill{i}': code for i, code in enumerate(stat_codes, start=1)},
    })
    result = []
    for row in page.select('div.tr'):
        marker = row.select_one('input[name^=Strong]')
        sp_id = _number(marker['name'].removeprefix('Strong')) if marker else None
        price = row.select_one(f'.span_bp{grade}[title]')
        bp = _number(price.get('title')) if price else None
        values = [_number(_text(row, f'[data-type="{code}"]')) for code in stat_codes]
        if sp_id and all(value is not None for value in values):
            result.append({'sp_id': sp_id, 'bp': str(bp) if bp else None, 'stat_total': sum(values)})
    if not result and '검색 결과가 없습니다' not in page.get_text(' ', strip=True):
        raise DatacenterError('공식 선수 검색 결과를 읽지 못했습니다.')
    _cache.set_json(key, result, ttl_sec=300)
    return result


def _team_color_catalog() -> dict[str, list[dict]]:
    key = 'player-datacenter:team-colors:v1'
    if (cached := _cache.get_json(key)) is not None:
        return cached
    page = _page('/datacenter')
    catalog = {'affiliation': [], 'feature': []}
    for category, colors in catalog.items():
        by_id = {}
        for item in page.select(f'.tcboosts_{category}[data-no]'):
            color_id = _number(item.get('data-no'))
            name = item.get_text(' ', strip=True)
            if color_id and name:
                by_id[color_id] = {'id': color_id, 'name': name}
        colors.extend(by_id.values())
    if not catalog['affiliation']:
        raise DatacenterError('공식 소속 팀컬러 목록을 불러오지 못했습니다.')
    _cache.set_json(key, catalog, ttl_sec=3600)
    return catalog


def affiliation_colors() -> list[dict]:
    return _team_color_catalog()['affiliation']


def feature_colors() -> list[dict]:
    colors = _team_color_catalog()['feature']
    if not colors:
        raise DatacenterError('공식 특성 팀컬러 목록을 불러오지 못했습니다.')
    return colors


def _attack_text(node, tag: str, class_name: str) -> str:
    return node.xpath(f'normalize-space(.//{tag}[@class="{class_name}"])')


def _attack_card_key(color: int, grade: int, positions: tuple[str, ...], trait: int | None, season: int | None = None) -> str:
    key = f'attack-scout:cards:v5:{color}:{grade}:{",".join(positions)}:{trait}'
    return f'{key}:class:{season}' if season is not None else key


def _pack_attack_page(page: dict) -> str:
    payload = json.dumps(page, ensure_ascii=False, separators=(',', ':')).encode()
    return _ATTACK_CACHE_ENCODING + b64encode(zlib.compress(payload, 1)).decode('ascii')


def _unpack_attack_page(value) -> dict | None:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.startswith(_ATTACK_CACHE_ENCODING):
        try:
            page = json.loads(zlib.decompress(b64decode(value[len(_ATTACK_CACHE_ENCODING):], validate=True)))
            return page if isinstance(page, dict) else None
        except (ValueError, zlib.error):
            pass
    return None


class _AttackCardBatch:
    def __init__(self, keys: list[str], prepared=None):
        cached = dict(prepared or {})
        if _cache.redis_enabled:
            missing = [key for key in keys if key not in cached]
            reads = [submit_profiled(_attack_cache_pool, _cache.get_many_json, missing[offset:offset + _ATTACK_CACHE_BATCH_SIZE])
                     for offset in range(0, len(missing), _ATTACK_CACHE_BATCH_SIZE)]
            for read in reads:
                cached.update(read.result())
        self.cached = cached
        self.pending = {}
        self.writes = []
        self.lock = Lock()

    def store(self, key: str, data: dict) -> None:
        with self.lock:
            self.pending[key] = (data, monotonic() + ATTACK_CACHE_TTL)
            if len(self.pending) >= _ATTACK_CACHE_BATCH_SIZE:
                self._queue_write()

    def _queue_write(self):
        if self.pending:
            self.writes.append(submit_profiled(_attack_cache_pool, _write_attack_cache_batch, self.pending))
            self.pending = {}

    def flush(self):
        with self.lock:
            self._queue_write()
        for write in self.writes:
            write.result()


def _write_attack_cache_batch(entries):
    now = monotonic()
    _cache.set_many_json({key: (_pack_attack_page(data), ceil(expires - now)) for key, (data, expires) in entries.items()
                          if expires > now})


@contextmanager
def attack_card_batch(keys: list[tuple[int, int, tuple[str, ...], int | None] |
                                 tuple[int, int, tuple[str, ...], int | None, int]], *, prepared=None):
    if prepared is None and not _cache.redis_enabled:
        yield
        return
    with measure('cache_preload'):
        batch = _AttackCardBatch([_attack_card_key(*key) for key in keys], prepared)
    token = _attack_batch.set(batch)
    try:
        yield
    finally:
        try:
            with measure('cache_flush'):
                batch.flush()
        finally:
            _attack_batch.reset(token)


def attack_cards(color: int, grade: int, positions: tuple[str, ...], required_trait: int | None, season: int | None = None) -> dict:
    key = _attack_card_key(color, grade, positions, required_trait, season)
    with _attack_load_lock:
        pending = _attack_loads.get(key)
        if pending is None:
            _attack_loads[key] = future = Future()
    if pending is not None:
        return pending.result()
    try:
        batch = _attack_batch.get()
        result = _unpack_attack_page(batch.cached.get(key) if batch is not None else _cache.get_json(key))
        if result is None:
            query = (color, grade, positions, required_trait)
            if season is not None:
                query = (*query, season)
            result = _fetch_attack_cards(*query)
            if batch is None:
                _cache.set_json(key, _pack_attack_page(result), ttl_sec=ATTACK_CACHE_TTL)
            else:
                batch.store(key, result)
        future.set_result(result)
        return result
    except BaseException as error:
        future.set_exception(error)
        raise
    finally:
        with _attack_load_lock:
            _attack_loads.pop(key)


def _fetch_attack_cards(color: int, grade: int, positions: tuple[str, ...], required_trait: int | None, season: int | None = None) -> dict:
    filters = ','.join(str(POSITIONS.index(position)) for position in positions)
    checked_at = int(time())
    markup = _markup('/datacenter/PlayerList', {
        'n4PageNo': 1, 'n1Strong': grade, 'n1Grow': 0, 'n1TeamColor': 0, 'strPosition': f',{filters},',
        'teamcolorid': color,
        **({'strSeason': f',{season},'} if season is not None else {}),
        **({'strTrait1': labels()['traits'][str(required_trait)]} if required_trait is not None else {}),
    })
    return {**_parse_attack_cards(markup, grade, positions), 'price_checked_at': checked_at}


@measure('card_parse_cpu', thread_time)
def _parse_attack_cards(markup: str, grade: int, positions: tuple[str, ...], *, audit_listing: bool = False) -> dict:
    try:
        page = html.document_fromstring(markup)
    except etree.ParserError as error:
        raise DatacenterError('공식 공격진 검색 결과를 확인하지 못했습니다.') from error
    cards, price_column = [], False
    rows = _ATTACK_ROWS(page)
    if not rows and '검색 결과가 없습니다' not in _ATTACK_EMPTY(page):
        raise DatacenterError('공식 공격진 검색 결과를 확인하지 못했습니다.')
    grade_text = str(grade)
    grade_column = f'span_bp{grade_text}'
    position_set = set(positions)
    listing = {}
    for row in rows:
        info = row.find("./div[@class='td default']/div[@class='player_info']")
        if info is None:
            info = row
        top = info.find('div[@class="info_top"]')
        if top is None:
            top = row.find('.//div[@class="info_top"]')
        top_markers = _ATTACK_MARKER(top) if top is not None else []
        marker = (top_markers or _ATTACK_MARKER(row))[0]
        card_id = _number(marker.get('name').removeprefix('Strong'))
        if not card_id or marker.get('value', '').split('/')[0] != grade_text:
            continue
        if audit_listing:
            listing[card_id] = (_number(_ATTACK_SALARY(row)),
                                _number(row.findtext("./div[@class='td td_ar ']")))
        price_cell = next((child for child in row.iterchildren('div')
                           if child.get('class', '').startswith('td td_ar_bp ')), None)
        price_nodes = (price_cell if price_cell is not None else row).iter('span')
        grade_prices = {}
        for tag in price_nodes:
            css_class = tag.get('class', '')
            price_column = price_column or grade_column in css_class
            if css_class.startswith('span_bp') and (level := _ATTACK_PRICE_COLUMNS.get(css_class.split()[0])):
                if bp := _number(tag.get('title')):
                    grade_prices[level] = str(bp)
        if not grade_prices or top is None:
            continue
        name = _ATTACK_NAME(top)
        pay = row.find("./div/span[@class='pay']")
        salary = _number(pay.text if pay is not None and not len(pay) else _ATTACK_SALARY(row))
        role_overall = {role: overall for middle in info.iterfind('.//div[@class="info_middle"]')
                        for tag in _ATTACK_ROLE_NODES(middle) if (role := _ATTACK_ROLE_NAME(tag)) in position_set
                        and (overall := _number(_ATTACK_ROLE_OVR(tag))) is not None}
        if name and salary and role_overall:
            foot = info.find('.//div[@class="foot"]')
            feet = _foot_ratings(foot.text_content(), _ATTACK_MAJOR_FOOT(foot)) if foot is not None else None
            shirt = _ATTACK_SHIRT(top)
            cards.append({'sp_id': card_id, 'name': name, 'bp': grade_prices.get(grade_text), 'grade_prices': grade_prices,
                          'salary': salary, 'positions': role_overall, 'feet': feet,
                          'season_code': _season_code({'src': shirt[0]}) if shirt else ''})
    if rows and not price_column:
        raise DatacenterError('선택한 강화 단계의 시세 열을 확인하지 못했습니다.')
    return {'cards': cards, 'limit_reached': len(rows) >= 200, **({'listing': listing} if audit_listing else {})}


def ranker_appearances() -> dict:
    """Counts for exact cards visible in the official daily chart."""
    key = 'squad-scout:ranker:v2'
    if (cached := _cache.get_json(key)) is not None:
        return cached
    page = _page('/datacenter/dailyrecord')
    filters = {key: node.get('value') for key, selector in (
        ('strDate', '#strDate'), ('n1Type', '#hidType'), ('n4StartRanking', '#sRank'), ('n4EndRanking', '#eRank'),
    ) if (node := page.select_one(selector))}
    if len(filters) != 4 or any(not value for value in filters.values()):
        raise DatacenterError('공식 데일리 차트의 집계 범위를 확인하지 못했습니다.')
    detail = _page('/Datacenter/BestPlayerStatDetail', query={**filters, 'strOrderBy': 'MATCHCOUNT'})
    counts = {}
    for row in detail.select('.tr'):
        marker = row.select_one('.position span[class^=skillData_]')
        grade = _number(_text(row, '.info_bottom .ability'))
        appearances = _number(_text(row, '.td.p_at'))
        if marker and grade and appearances is not None:
            sp_id = marker['class'][0].removeprefix('skillData_')
            if _number(sp_id):
                counts[f'{sp_id}:{grade}'] = appearances
    result = {'counts': counts, 'date': filters['strDate'],
              'rank_from': filters['n4StartRanking'], 'rank_to': filters['n4EndRanking']}
    _cache.set_json(key, result, ttl_sec=600)
    return result


def popular_team_colors() -> list[int]:
    key = 'attack-scout:popular-colors:v1'
    if (cached := _cache.get_json(key)) is not None:
        return cached
    try:
        page = _page('/datacenter/dailysquad')
    except DatacenterError:
        return []
    mode = page.select_one('#hidType')
    if not mode or mode.get('value') != '50':
        return []
    colors = [int(match[1]) for link in page.select('#divTeamColorInfo .swiper-slide .show_link[onclick]')
              if (match := re.fullmatch(r"DailyChart\.GetTeamColorVsInfo\('([0-9]+)'\);?", link['onclick']))]
    if colors:
        _cache.set_json(key, colors, ttl_sec=900)
    return colors


def _position_pick_chart(filters: dict, position: str, group: bool) -> dict | None:
    key = f'attack-scout:picks:v2:{position}:{group}:{":".join(filters.values())}'
    if (cached := _cache.get_json(key)) is not None:
        return cached
    try:
        chart = _page('/Datacenter/BestUsePositionPlayer', query={**filters,
            'n4Position': POSITIONS.index(position) if position else -1, 'isGroup': str(group).lower()})
    except DatacenterError:
        return None
    picks = {}
    for row in chart.select('.item_list.swiper-slide'):
        card = row.select_one('a.outlink[href]')
        count = re.fullmatch(r'[\d,]+\s*명\s*\(([\d.]+)%\)', _text(row, 'p.txt'))
        if not card or not count:
            continue
        params = parse_qs(urlsplit(card['href']).query)
        sp_id = _number(params.get('spid', [''])[0])
        grade = _number(params.get('n1Strong', [''])[0])
        if sp_id and grade:
            picks[str(sp_id) if group else f'{sp_id}:{grade}'] = {
                'percent': float(count[1]), 'position': position or None, 'grade_specific': not group,
            }
    _cache.set_json(key, picks, ttl_sec=900)
    return picks


def attack_ranker_pick_rates(cards: set[tuple[int, int, str]]) -> tuple[dict | None, dict]:
    chart_positions = {'ST', 'CF', 'LW', 'RW', 'CAM', 'LM', 'RM'}
    positions = {position for _, _, position in cards if position in chart_positions}
    filters_key = 'attack-scout:daily-squad-filters:v1'
    filters = _cache.get_json(filters_key)
    if filters is None:
        try:
            page = _page('/datacenter/dailysquad')
        except DatacenterError:
            return None, {}
        filters = {key: node.get('value', '') for key, selector in (
            ('strDate', '#strDate'), ('n1Type', '#hidType'), ('n4StartRanking', '#sRank'), ('n4EndRanking', '#eRank'),
        ) if (node := page.select_one(selector))}
        if (len(filters) != 4 or not filters['strDate'] or filters['n1Type'] != '50'
                or not all(_number(filters[k]) for k in ('n4StartRanking', 'n4EndRanking'))):
            return None, {}
        _cache.set_json(filters_key, filters, ttl_sec=300)
    pending = {(position, group): submit_profiled(_pick_pool, _position_pick_chart, filters, position, group)
               for position in ('', *sorted(positions)) for group in (False, True)}
    chart_results = {key: future.result() for key, future in pending.items()}
    charts = {key: result or {} for key, result in chart_results.items()}
    picks = {}
    for sp_id, grade, position in cards:
        exact_key = f'{sp_id}:{grade}'
        candidates = [charts.get((position, False), {}).get(exact_key), charts['', False].get(exact_key),
                      charts.get((position, True), {}).get(str(sp_id)), charts['', True].get(str(sp_id))]
        if pick := next((pick for pick in candidates if pick is not None), None):
            picks[sp_id, grade, position] = pick
    scope = {'date': filters['strDate'], 'rank_from': int(filters['n4StartRanking']),
             'rank_to': int(filters['n4EndRanking']), 'url': DAILY_SQUAD_URL}
    return ({**scope, 'complete': all(chart is not None for chart in chart_results.values())}
            if any(chart is not None for chart in chart_results.values()) else None), picks


def attack_ranker_counts(card_ids: set[int]) -> dict:
    pending = {card_id: submit_profiled(_pick_pool, card_ranker_appearances, card_id) for card_id in card_ids}
    return {card_id: count for card_id, future in pending.items() if (count := future.result()) is not None}


def card_ranker_appearances(sp_id: int) -> dict | None:
    """The player detail publishes appearances per season card, without a grade breakdown."""
    key = f'squad-scout:card-ranker:v1:{sp_id}'
    if (cached := _cache.get_json(key)) is not None:
        return cached or None
    try:
        page = _page('/datacenter/PlayerInfo', query={'spid': sp_id},
                     parse_only=SoupStrainer('div', class_='ranker_record'))
    except DatacenterError:
        return None
    date = re.search(r'업데이트 일시\s*:\s*(\d{4}-\d{2}-\d{2})', _text(page, '.ranker_record .advice'))
    count = _number(_text(page, '.ranker_record .tbody .tr .td:first-child'))
    result = {'date': date[1], 'appearances': count} if date and count is not None else {}
    _cache.set_json(key, result, ttl_sec=600)
    return result or None


def _coach_helper_data(path: str, filters: dict) -> dict | None:
    try:
        with requests.Session() as session:
            page = session.get(COACH_HELPER_URL, timeout=(2, 3), allow_redirects=False)
            # The public helper submits the verification cookie from its own page.
            token = session.cookies.get('_dpvmTldhsfkdls_xhfptm')
            if page.status_code != 200 or not token:
                return None
            response = session.post(BASE + '/datacenter/' + path,
                                    data={**filters, '__RequestVerificationToken': token},
                                    headers={'Referer': COACH_HELPER_URL, 'X-Requested-With': 'XMLHttpRequest'},
                                    timeout=(2, 3), allow_redirects=False)
            if response.status_code != 200:
                return None
            payload = response.json()
    except (requests.RequestException, ValueError):
        return None
    data = payload.get('ResultData', payload) if isinstance(payload, dict) else None
    return data if isinstance(data, dict) else None


def _coach_updated_at(data: dict) -> str | None:
    updated_at = data.get('updatedate')
    try:
        return updated_at if isinstance(updated_at, str) and datetime.fromisoformat(updated_at).tzinfo is not None else None
    except ValueError:
        return None


def acquired_trait_usage(sp_id: int) -> dict | None:
    key = f'squad-scout:acquired-traits:v1:{sp_id}'
    if (cached := _cache.get_json(key)) is not None:
        return cached if cached['traits'] else None
    data = _coach_helper_data('CoachHelperRecommendCoachListForPlayer', {'n8SpId': sp_id})
    if not data or not isinstance(data.get('TraitList_8'), list) or not (updated_at := _coach_updated_at(data)):
        return None

    traits = []
    for row in data['TraitList_8']:
        if not isinstance(row, dict):
            continue
        code = _number(str(row.get('id')))
        ratio, count, rank = row.get('ratio'), row.get('count'), row.get('rank')
        if (code in GOLD_TRAIT_CODES and type(ratio) in (int, float) and 0 <= ratio <= 1
                and type(count) is int and count >= 0 and type(rank) is int and rank > 0):
            traits.append({'code': code, 'ratio': ratio, 'count': count, 'rank': rank})
    result = {'updated_at': updated_at, 'traits': sorted(traits, key=lambda trait: trait['rank'])}
    _cache.set_json(key, result, ttl_sec=600)
    return result if traits else None


def training_coach_usage(position: str) -> dict | None:
    key = f'squad-scout:training-coach:v1:{position}'
    if (cached := _cache.get_json(key)) is not None:
        return cached or None
    data = _coach_helper_data('CoachHelperRecommendCoachList', {'n4PositionNo': POSITIONS.index(position)})
    if not data or not isinstance(data.get('GroupList'), list) or not (updated_at := _coach_updated_at(data)):
        return None

    names = labels()['training']
    combinations = []
    for row in data['GroupList']:
        if not isinstance(row, dict) or not isinstance(ids := row.get('ids'), list) or len(ids) != 3:
            continue
        codes = [str(item.get('id')) for item in ids if isinstance(item, dict)]
        ratio, rank = row.get('ratio'), row.get('rank')
        if (len(set(codes)) != 3 or any(code not in names for code in codes)
                or type(ratio) not in (int, float) or not 0 < ratio <= 1
                or type(rank) is not int or not 1 <= rank <= 5):
            continue
        combinations.append({'codes': [int(code) for code in codes], 'ratio': ratio, 'rank': rank})
    if not combinations:
        _cache.set_json(key, {}, ttl_sec=60)
        return None
    result = {'updated_at': updated_at, 'combinations': sorted(combinations, key=lambda row: row['rank'])}
    _cache.set_json(key, result, ttl_sec=600)
    return result


def training_coach_usages(positions: tuple[str, ...]) -> dict:
    if len(positions) == 1:
        position = positions[0]
        return {position: training_coach_usage(position)}
    pending = {position: _pick_pool.submit(training_coach_usage, position) for position in positions}
    return {position: future.result() for position, future in pending.items()}
