"""Public daily trade and top-1,000 usage evidence for squad recommendations."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from app.services.player_datacenter import BASE, DAILY_SQUAD_URL, DatacenterError, _page, _position_pick_chart
from app.services.ranker_squad_profiles import current_lineups


DAILY_TRADE = BASE + '/datacenter/dailytrade'
MARKET_SOURCE = {'title': '넥슨 데이터센터 전일 이적시장 집계', 'url': DAILY_TRADE}
RANKER_SOURCE = {'title': '넥슨 데이터센터 상위 1,000위 포지션별 사용 집계', 'url': DAILY_SQUAD_URL}
LINEUP_SOURCE = {'title': '넥슨 데이터센터 1대1 공식경기 랭킹', 'url': BASE + '/datacenter/rank?rt=1vs1'}
TRAIT_SOURCE = {'title': '넥슨 고유·획득 신규 특성 안내', 'url': BASE + '/news/notice/view?n4ArticleSN=5447'}
MOMENT_SOURCE = {'title': '넥슨 ICON TM 11~13강 기준가 산정 안내', 'url': BASE + '/news/notice/view?n4ArticleSN=6198'}
_KST = ZoneInfo('Asia/Seoul')
_RANK_FIELDS = ('ST', 'CF', 'LW', 'RW', 'LM', 'RM', 'CAM', 'CM', 'CDM', 'LB', 'RB', 'CB', 'GK', 'LWB', 'RWB')
_CARD_KEY = re.compile(r'[1-9]\d{8}:(?:[1-9]|1[0-3])')
_CARD_ID = re.compile(r'[1-9]\d{8}')


def current_evidence(snapshot: object, today: date | None = None) -> dict:
    today = today or datetime.now(_KST).date()
    if not isinstance(snapshot, dict):
        return {}
    result = {}
    for field in ('ranker', 'trades'):
        item = snapshot.get(field)
        if not isinstance(item, dict):
            continue
        try:
            day = date.fromisoformat(item.get('date', ''))
        except (TypeError, ValueError):
            continue
        if not today - timedelta(days=2) <= day <= today:
            continue
        if field == 'trades':
            cards = item.get('cards')
            if isinstance(cards, list) and len(cards) <= 500 and all(isinstance(k, str) and _CARD_KEY.fullmatch(k) for k in cards):
                result[field] = {'date': day.isoformat(), 'cards': cards}
            continue
        positions = item.get('positions')
        if not isinstance(positions, dict) or len(positions) > len(_RANK_FIELDS) or item.get('rank_to') != 1000:
            continue
        choices = {pos: picks for pos, picks in positions.items() if pos in _RANK_FIELDS and isinstance(picks, dict)
                   and len(picks) <= 48 and all(_CARD_KEY.fullmatch(key) and type(value) in (int, float) and 0 <= value <= 100
                                               for key, value in picks.items())}
        if choices:
            result[field] = {'date': day.isoformat(), 'rank_to': 1000, 'positions': choices}
            grouped = item.get('cards', {})
            if isinstance(grouped, dict):
                cards = {pos: picks for pos, picks in grouped.items() if pos in _RANK_FIELDS and isinstance(picks, dict)
                         and len(picks) <= 48 and all(isinstance(key, str) and _CARD_ID.fullmatch(key) and type(value) in (int, float) and 0 <= value <= 100
                                                     for key, value in picks.items())}
                if cards:
                    result[field]['cards'] = cards
    if lineups := current_lineups(snapshot.get('lineups'), today):
        result['lineups'] = lineups
    return result


def _ranker_snapshot() -> dict:
    page = _page('/datacenter/dailysquad')
    day = page.select_one('#strDate')
    mode = page.select_one('#hidType')
    if not day or not day.get('value') or not mode or mode.get('value') != '50':
        return {}
    filters = {'strDate': day['value'], 'n1Type': '50', 'n4StartRanking': '1', 'n4EndRanking': '1000'}
    queries = [(position, group) for position in _RANK_FIELDS for group in (False, True)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        charts = dict(zip(queries, pool.map(lambda query: _position_pick_chart(filters, *query), queries)))
    picks = {position: {key: value['percent'] for key, value in chart.items()}
             for (position, group), chart in charts.items() if chart and not group}
    if not picks:
        return {}
    cards = {position: {key: value['percent'] for key, value in chart.items()}
             for (position, group), chart in charts.items() if chart and group}
    return {'date': day['value'].replace('.', '-'), 'rank_to': 1000, 'positions': picks, 'cards': cards}


def _trade_snapshot() -> dict:
    page = _page('/datacenter/dailytrade')
    day = page.select_one('#strDate')
    heading = page.find(string=lambda value: value and value.strip() == '최고가 거래 선수')
    scope = heading.find_parent('div', class_='rank_slider_wrap') if heading else None
    if not scope or not day or not day.get('value'):
        return {}
    cards = set()
    for link in scope.select('a[href*="PlayerInfo"]'):
        query = parse_qs(urlsplit(link['href']).query)
        key = f"{query.get('spid', [''])[0]}:{query.get('n1Strong', [''])[0]}"
        if _CARD_KEY.fullmatch(key):
            cards.add(key)
    return {'date': day['value'].replace('.', '-'), 'cards': sorted(cards)} if cards else {}


def refresh_evidence(path: Path) -> dict:
    try:
        cached = current_evidence(json.loads(path.read_text()))
        age = datetime.now(_KST).timestamp() - path.stat().st_mtime
    except (OSError, ValueError):
        cached, age = {}, float('inf')
    if age < 3 * 3600 and cached:
        return cached
    updated = dict(cached)
    fetched = False
    for key, fetch in (('ranker', _ranker_snapshot), ('trades', _trade_snapshot)):
        try:
            if result := fetch():
                updated[key] = result
                fetched = True
        except DatacenterError:
            continue
    updated = current_evidence(updated)
    if fetched and updated:
        with NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stage:
            json.dump(updated, stage, separators=(',', ':'))
        Path(stage.name).replace(path)
    return updated
