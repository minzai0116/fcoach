from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import re

from lxml import etree, html

from app.services.cache import CacheClient
from app.services.player_datacenter import DatacenterError, _markup, _number, _page, is_bound_moment


_CACHE = CacheClient()
_POOL = ThreadPoolExecutor(max_workers=6)
_ALIASES = {'26HEROES': '26HR', '25HEROES': '25HR', '24HEROES': '24HR', '23HEROES': '23HR',
            'NO.7': 'NO7', 'TKI': 'K', '26PL': '26PLA'}
_RANK = re.compile(r'개봉일\s*0\s*~\s*1시\s*사이\s*기준가\s*TOP\s*(\d+)', re.I)
_GRADES = re.compile(r'\((\d{1,2})(?:\s*~\s*(\d{1,2}))?강(?:\s*,\s*(\d{2,3})\+)?\)\s*$')
_ROWS = '//div[@class="tr"][.//input[starts-with(@name,"Strong")]]'


def _seasons() -> dict[str, int]:
    key = 'scout-shop:market-seasons:v1'
    if (cached := _CACHE.get_json(key)) is not None:
        return cached
    page = _page('/datacenter')
    seasons = {node['id'].removeprefix('season_').upper(): int(node['data-no'])
               for node in page.select('input.season_check[id^="season_"][data-no]') if node['data-no'].isdigit()}
    if not seasons:
        raise DatacenterError('데이터센터 시즌 목록을 확인하지 못했어요.')
    _CACHE.set_json(key, seasons, ttl_sec=600)
    return seasons


def _market_page(season: int, low: int, high: int) -> list[tuple[int, int, dict[str, int]]]:
    raw = _markup('/datacenter/PlayerList', {'n4PageNo': 1, 'n1Strong': 1, 'n1Grow': 0, 'n1TeamColor': 0,
                  'strSeason': f',{season},', 'n4OvrMin': low, 'n4OvrMax': high})
    try:
        doc = html.document_fromstring(raw)
    except etree.ParserError as error:
        raise DatacenterError('시세 목록을 확인하지 못했어요.') from error
    rows = doc.xpath(_ROWS)
    if not rows and '검색 결과가 없습니다' not in doc.xpath('normalize-space(//div[@class="tr empty"])'):
        raise DatacenterError('시세 목록을 확인하지 못했어요.')
    cards = []
    for row in rows:
        spid = _number(row.xpath('string(.//input[starts-with(@name,"Strong")]/@name)').removeprefix('Strong'))
        positions = row.xpath('.//div[@class="info_middle"]//span[starts-with(@class,"skillData_")]/text()')
        overall = max((_number(text) or 0 for text in positions), default=0)
        if spid is None or spid // 1_000_000 != season or not overall:
            raise DatacenterError('시세 목록의 선수 범위를 확인하지 못했어요.')
        prices = {tag.get('class').split()[0].removeprefix('span_bp'): bp
                  for tag in row.xpath('.//span[@title and starts-with(@class,"span_bp")]')
                  if (bp := _number(tag.get('title')))}
        cards.append((spid, overall, prices))
    return cards


def _season_cards(season: int) -> list:
    key = f'scout-shop:market-cards:v2:{season}'
    if (cached := _CACHE.get_json(key)) is not None:
        return cached

    def collect(low: int, high: int) -> list:
        cards = _market_page(season, low, high)
        if len(cards) < 200:
            return cards
        if low == high:
            raise DatacenterError('조회 상한으로 시즌 시세 전체를 확인하지 못했어요.')
        median = sorted(card[1] for card in cards)[len(cards) // 2]
        split = min(high - 1, max(low, median))
        return collect(low, split) + collect(split + 1, high)

    # A card with multiple positions can appear in two adjacent OVR ranges.
    cards = list({card[0]: card for card in collect(1, 999)}.values())
    _CACHE.set_json(key, cards, ttl_sec=300)
    return cards


class RankedMarket:
    def __init__(self):
        self.cards = {}
        self.seasons = None

    def _selected(self, rating: str) -> set[int]:
        if self.seasons is None:
            self.seasons = _seasons()
        codes = (''.join(code.upper().split()) for code in rating.split(','))
        return {self.seasons[_ALIASES.get(code, code)] for code in codes}

    def _load(self, selected: set[int]) -> None:
        def fetch(season: int):
            try:
                return _season_cards(season)
            except DatacenterError:
                return None

        missing = sorted(selected - self.cards.keys())
        self.cards.update(zip(missing, _POOL.map(fetch, missing)))

    def warm(self, ratings: set[str]) -> None:
        selected = set()
        for rating in ratings:
            try:
                selected.update(self._selected(rating))
            except (KeyError, DatacenterError):
                continue
        self._load(selected)

    def estimate(self, name: str, rows: list[dict]) -> Decimal | None:
        grade = _GRADES.search(name)
        ranks = [_RANK.fullmatch(row['name']) for row in rows]
        if grade is None or not rows or not all(ranks):
            return None
        ranks = [int(rank[1]) for rank in ranks]
        if sorted(ranks) != list(range(1, len(rows) + 1)) or len({row['rating'] for row in rows}) != 1:
            return None
        first, last, minimum = int(grade[1]), int(grade[2] or grade[1]), int(grade[3] or 0)
        if not 1 <= first <= last <= 13:
            return None
        try:
            selected = self._selected(rows[0]['rating'])
            self._load(selected)
        except (DatacenterError, KeyError):
            return None
        if any(self.cards[season] is None for season in selected):
            return None
        grades = tuple(str(level) for level in range(first, last + 1))
        values = sorted((prices[grade] for season in selected for spid, overall, prices in self.cards[season]
                         if overall >= minimum and not is_bound_moment(spid) for grade in grades if grade in prices), reverse=True)
        if len(values) < len(rows):
            return None
        probabilities = [Decimal(row['probability']) for row in rows]
        return sum(p * row['quantity'] * values[rank - 1]
                   for rank, row, p in zip(ranks, rows, probabilities)) / sum(probabilities)
