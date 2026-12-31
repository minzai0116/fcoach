from __future__ import annotations

from base64 import b64decode, b64encode
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from math import gcd
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import time
import json
import os
import re
import zlib

from app.services.analysis import _season_meta_map
from app.services.cache import CacheClient
from app.services.player_datacenter import BASE as DATACENTER, DatacenterError, card_price, is_bound_moment
from app.services.player_names import player_name_catalog
from app.services.scout_coupon_events import CACHE_KEY as COUPON_CACHE_KEY, TTL as COUPON_TTL, refresh_coupon_events, valid_routes
from app.services.scout_currency import CURRENCY_ALIASES, PERIOD_GUIDE
from app.services import scout_shop_black_festa as black_festa
from app.services.scout_shop_ingame import active_ingame_products, catalog_with_verified_products, ingame_catalog
from app.services.scout_shop_market import RankedMarket
from app.services import scout_shop_reinvestment as reinvestment
from app.services.scout_price import format_bp
from app.services.scout_pachinko import RUDOLPH_RESET, RUDOLPH_RESET_LABEL
from app.services.scout_shop_purchases import apply_purchase_reports, split_purchase_reports
from app.services.scout_shop_sources import (
    KST, MEMBERSHIP, ODDS, SHOP, ShopMaintenance, ShopSourceError,
    active_products, item_key, membership_topups, probability_groups, probability_index, shop_product_url,
)
from app.services.scout_shop_special import (
    PACHINKO_COINS, RUDOLPH_BOXES, RUDOLPH_LABEL, RUDOLPH_URL, available_special_shops, pachinko_coin_gain,
    special_rewards, special_shop_plans,
)


_SOURCE_CACHE = CacheClient()
_SOURCE_KEY = 'scout-shop:published-sources:v1'
_SOURCE_TTL = 30 * 60
MAX_PUBLISHED_BYTES = 512 * 1024
_MAX_UNCOMPRESSED_BYTES = 16 * 1024 * 1024
_RANKED_REWARD = re.compile(r'기준가\s*TOP\s*\d+', re.I)

_MAX_WON = 1_000_000
_MIN_RETAIL_FC = 500
_BALANCE_CAP = {'FC': 120_000, 'MC': 120_000, 'MP': 1_000_000, 'CASH': _MAX_WON}
_SHOP_ALIASES = {alias: unit for alias, unit in CURRENCY_ALIASES.items() if unit in _BALANCE_CAP}
_SHOP_UNIT = '|'.join(_SHOP_ALIASES)
_SHOP_AMOUNT = r'\d+(?:\.\d+)?(?:\s*(?:만(?:\s*\d+\s*천)?|천))?'
_BALANCE = re.compile(rf'(?<![\d.])({_SHOP_AMOUNT})\s*({_SHOP_UNIT})(?![a-z])|(?<![a-z])({_SHOP_UNIT})\s*({_SHOP_AMOUNT})(?![\d.])', re.I)
_SPENDING = re.compile(r'현질|현금\s*(?:충전|결제)|(?:패키지|웹\s*샵|유료\s*상품)\s*(?:효율|추천|비교)|유료\s*아이템|열쇠\s*상점|빠칭코')
_IN_GAME_SHOP = re.compile(r'(?:인\s*게임|게임\s*내).{0,16}(?:상점|샵|전용|상품|패키지|캐시\s*템)')
_KEY_TARGET = re.compile(r'열쇠\s*(?:상자|상점|교환)|드로우\s*상자|열쇠\s*\d+\s*개')
_RUDOLPH = re.compile(r'루돌프(?:의)?\s*(?:비밀\s*(?:상점|샵)|빠칭코|상자)|(?:황금|은빛)\s*리본\s*상자')
_COIN_TARGET = re.compile(r'빠칭코|프리미엄\s*코인|붕어빵\s*상자')
_SPECIAL_REWARD = re.compile(r'빠칭코|루돌프|스페셜\s*(?:게임|SSS|SS|S|A|B)', re.I)
_REWARD_GRADE = re.compile(r'(?<![a-z])(?:SSS|SS|S|A|B)(?=\s*(?:등급|보상|\]|[, ?. !]|$))', re.I)
_REWARD_BOX_HINT = re.compile(r'(?P<season>\d{0,2}[a-z]{2,8})\s*(?P<grade>\d{1,2})\s*(?:강|카)\s*(?:기회\s*)?상자', re.I)
_REWARD_CHOICE = re.compile(
    r'(?:상자|아이템|보상).{0,12}(?:이랑|랑|와|하고|대|vs)\s*(?:프리미엄\s*)?코인|'
    r'코인(?:\s*\d+\s*개)?\s*(?:이랑|랑|하고|과|와|대|아니면|중|vs)', re.I
)
_HELD_PACHINKO_COINS = re.compile(
    r'(?:보유(?:한)?|지금|현재|이미)\s*(?:프리미엄\s*)?코인\s*(\d{1,4})\s*개|'
    r'(?:프리미엄\s*)?코인\s*(\d{1,4})\s*개\s*(?:있|보유)'
)
_COIN_BOX = re.compile(r'(?<!\d)([1-9]\d{0,2})\s*(?:개\s*(?:짜리\s*)?|코인\s*)(?:루돌프\s*)?상자')
_BEST_SPEND = re.compile(r'(?:가장|제일|최대한)\s*많이\s*(?:벌|버는|얻|뽑)|최고\s*(?:기댓?값|기대\s*BP)|기댓?값.{0,6}(?:가장|제일|최대)', re.I)
_BEST_FOLLOWUP = re.compile(r'(?:그럼|그래서|그러면)?(?:뭐가|어떤게)?(?:제일|가장)?'
                            r'(?:추천하는게뭐|추천하는건뭐|좋은게뭐|추천해줘|효율좋아|좋아|나아)(?:야|요|임|지)?$')
_PACHINKO_MODE_NAMES = {'일반': 'normal', '스페셜': 'special', '혼합': 'mixed'}
_PACHINKO_MODE = r'(?:일반|스페셜|혼합)'
_PACHINKO_MODE_COMPARISON = re.compile(
    rf'{_PACHINKO_MODE}(?:\s*만)?(?:\s*(?:vs\.?|대|이랑|랑|와|과|하고|/|·|,)\s*{_PACHINKO_MODE}(?:\s*만)?)+', re.I)
_PACHINKO_MODE_ONLY = re.compile(rf'({_PACHINKO_MODE})\s*(?:만|위주)|혼합')
_FESTA_EXCLUDE = re.compile(r'(?:쓸돌|블랙\s*페스타).{0,12}(?:제외|미적용|빼|없이)')
_BOX_QUESTION = re.compile(r'상자|교환|얼마|몇\s*(?:개|번)|기댓값|기대\s*(?:BP|값|금액)', re.I)
_SHOP_POLICY = SHOP + 'shop/PaidItemPolicy'
_MEMBERSHIP_LEVELS = {'실버': 'silver', '골드': 'gold', '플래티넘': 'gold', '다이아': 'gold', 'vip': 'gold'}
_MEMBERSHIP = re.compile(r'멤버[십쉽]|일반\s*충전', re.I)
_MEMBERSHIP_CHANGE = re.compile(r'적용|다시|포함|제외|빼|(?:으)?로는')
_WON = re.compile(
    r'(?<![\d.])(?:'
    r'(\d+(?:\.\d+)?)\s*(?:만(?:\s*(\d)\s*천)?\s*(?:원|넌|언)|마넌|마논)|'
    r'(\d+(?:\.\d+)?)\s*(?:천\s*(?:원|넌|언)|처넌)|'
    r'(\d+)\s*원)'
)
_IMPLIED_WON = re.compile(r'(?<![\d.])(\d+(?:\.\d+)?)\s*만(?=\s*(?:현질|(?:으로|정도|까지)?\s*(?:쓸|지를|지르|충전|결제|$)))')
_BUY = re.compile(
    r'사(?:는|면|야|지|려고|도|고|야할|[ ?!]|$)|구매|샀어|살까|살\s*수|쓸까|패키지|충전|결제|효율|기댓값|기대\s*bp|'
    r'어디(?:에|다)?\s*(?:쓰|쓸|사용)|얼마(?:나|\s*정도)?\s*(?:뜨|뜰|나와|나올|벌)|'
    r'(?:뭐|머)가\s*(?:(?:제일|젤|가장|더)\s*)?좋|상품\s*추천|(?:뭐|머)\s*(?:삼|살|지름|해야|할까|하면)|지르(?:면|려고|는데)', re.I
)
_BP_CARD = re.compile(r'BP\s*카드\s*(.+?)(?:\s*BP)?$', re.I)
_BP_NUMBER = re.compile(r'(\d+(?:\.\d+)?)\s*(경|조|억|만|천)?')
_BP_TERM = r'\d+(?:\.\d+)?\s*(?:(?:[천백십]\s*)?[경조억만]|천)'
_TARGET_AMOUNT = rf'(?:{_BP_TERM}\s*){{0,5}}(?:{_BP_TERM}|\d+(?:\.\d+)?)'
_TARGET_NOTATION = re.compile(rf'(?<![a-z0-9.])(?:bp|비피)\s*[가를은는]?\s*({_TARGET_AMOUNT})|(?<![0-9.])({_TARGET_AMOUNT})\s*(?:bp(?![a-z])|비피)', re.I)
_TARGET_LARGE = re.compile(rf'(?<![0-9.])({_TARGET_AMOUNT})(?![0-9.])')
_TARGET_FOLLOWUP = re.compile(
    rf'(?:그럼\s*|그러면\s*|목표\s*)?(?:(?:bp|비피)\s*)?({_TARGET_AMOUNT})\s*(?:bp|비피)?'
    r'(?:\s*[이가은는])?(?:\s*(?:이면|이라면|으로|로|필요해|필요한데|필요하면))?\s*[?!.]*', re.I
)
_TARGET_SPENDING = re.compile(r'현질|과금|(?:현금|캐시|넥슨캐시)\s*(?:얼마|충전|결제)|얼마(?:나)?\s*(?:더\s*)?(?:질러|지르|써|쓰|결제|충전)')
_TARGET_NEEDED = re.compile(r'\s*(?:이|가|는|은|정도)?\s*(?:필요(?:해요?|한데|하다|함|합니다|하면|하다면)?|모으고\s*싶어요?)\s*[?!.]*\s*$')
_BP_UNITS = {'경': 10**16, '조': 10**12, '억': 10**8, '만': 10**4, '천': 1000, None: 1}
_CARD_NAME = re.compile(r'(?:(?P<season>[A-Z0-9_]+)\s+)?(?P<name>.+?)\s+(?P<grade>[1-9]|1[0-3])\s*강', re.I)
_TOLERANCE = Decimal('0.00000001')
_ODDS_POOL = ThreadPoolExecutor(max_workers=10)


@dataclass(frozen=True)
class Reward:
    guaranteed: int = 0
    expected: Decimal | None = None
    sources: frozenset[str] = frozenset()
    estimated: bool = False
    partial: bool = False


def _membership_request(message: str) -> str | None:
    if not _MEMBERSHIP.search(message):
        return None
    if re.search(r'일반\s*충전|멤버[십쉽](?:\s*할인)?\s*(?:빼|제외|미적용|없이|없)', message):
        return 'none'
    match = re.search(r'실버|골드|플래티넘|다이아|vip', message, re.I)
    return _MEMBERSHIP_LEVELS[match[0].lower()] if match else None


def _target_bp(message: str) -> int | None:
    text = message.replace(',', '')
    explicit = list(_TARGET_NOTATION.finditer(text))
    if not _TARGET_SPENDING.search(text):
        if len(explicit) == 1 and _TARGET_NEEDED.fullmatch(text[explicit[0].end():]):
            return _target_value(explicit[0][1] or explicit[0][2])
        return None
    amounts = [m[1] or m[2] for m in explicit]
    amounts.extend(m[1] for m in _TARGET_LARGE.finditer(text) if re.search(r'[경조억]', m[1])
                   and not any(m.start() < found.end() and found.start() < m.end() for found in explicit))
    return _target_value(amounts[0]) if len(amounts) == 1 else None


def _target_value(amount: str) -> int | None:
    scale = {'천': 1_000, '백': 100, '십': 10}
    text = re.sub(r'(\d+)\s*([천백십])\s*(?=[경조억만])',
                  lambda match: str(int(match[1]) * scale[match[2]]), amount)
    return _bp_amount(text)


def shop_target_followup(message: str) -> int | None:
    match = _TARGET_FOLLOWUP.fullmatch(message.replace(',', '').strip())
    if not match or not re.search(r'[경조억]|bp|비피', message, re.I):
        return None
    return _target_value(match[1])


def shop_question(message: str) -> bool:
    text = message.replace(',', '').strip(' ?!.,')
    return bool(_pachinko_reward_request(text) or reinvestment.requested(text) or black_festa.mentioned(text) or _SPENDING.search(text) or _IN_GAME_SHOP.search(text) or _KEY_TARGET.search(text) or _COIN_TARGET.search(text)
                or _RUDOLPH.search(text) or _COIN_BOX.search(text)
                or _target_bp(text) or (_TARGET_SPENDING.search(text) and (_TARGET_NOTATION.search(text) or re.search(r'\d\s*[경조억]', text)))
                or (_WON.search(text) or _BALANCE.search(text)) and (_BUY.search(text) or _BEST_SPEND.search(text))
                or _membership_request(text) or _MEMBERSHIP.search(text) and _MEMBERSHIP_CHANGE.search(text)
                or _BALANCE.fullmatch(text))


def shop_best_followup(message: str) -> bool:
    compact = re.sub(r'[^가-힣a-z0-9]', '', message.lower())
    return bool(_BEST_FOLLOWUP.fullmatch(compact))


def shop_budget_followup(message: str) -> bool:
    text = re.sub(r'\s*(?:으로|로|이야|야|요|있어)\s*[?!]*$', '', message.replace(',', '').strip())
    return bool(_BALANCE.fullmatch(text) or _WON.fullmatch(text))


def _budget_won(message: str) -> int | None:
    text = message.replace(',', '').strip(' ?!.,')
    hits = _WON.findall(text)
    if not hits and '현질' in text:
        amounts = _IMPLIED_WON.findall(text)
        hits = [(amount, '', '', '') for amount in amounts]
    if len(hits) != 1:
        return None
    man, extra, thousand, won = hits[0]
    value = Decimal(man or '0') * 10_000 + int(extra or 0) * 1000 + Decimal(thousand or '0') * 1000 + int(won or 0)
    return int(value) if value.is_finite() and value == int(value) else None


def _bp_amount(value: str) -> int | None:
    value = re.sub(r'[\s,]', '', value)
    matches = list(_BP_NUMBER.finditer(value))
    if not matches or ''.join(match[0] for match in matches) != value:
        return None
    units = [_BP_UNITS[match[2]] for match in matches]
    if units != sorted(set(units), reverse=True):
        return None
    total = sum(Decimal(match[1]) * unit for match, unit in zip(matches, units))
    return int(total) if total == int(total) else None


def _shop_budget(message: str) -> tuple[str, int] | None:
    text = message.replace(',', '')
    balances = list(_BALANCE.finditer(text))
    if len(balances) > 1 or (balances and (_WON.search(text) or '현질' in text and _IMPLIED_WON.search(text))):
        return None
    if balances:
        amount, unit, prefix, trailing = balances[0].groups()
        currency = _SHOP_ALIASES[(unit or prefix).lower()]
        value = _bp_amount(amount or trailing)
        return (currency, value) if value and value <= _BALANCE_CAP[currency] else None
    won = _budget_won(text)
    return ('KRW', won) if won and won <= _MAX_WON else None


def _sum_rewards(parts: list[tuple[int, Reward]]) -> Reward:
    return _weighted_rewards([(Decimal(quantity), reward) for quantity, reward in parts],
                             sum(quantity * reward.guaranteed for quantity, reward in parts))


def _weighted_rewards(parts: list[tuple[Decimal, Reward]], guaranteed: int) -> Reward:
    known = [weight * reward.expected for weight, reward in parts if reward.expected is not None]
    return Reward(guaranteed, sum(known) if known else None,
                  frozenset().union(*(reward.sources for _, reward in parts)),
                  any(reward.estimated for _, reward in parts),
                  any(reward.partial or reward.expected is None for _, reward in parts))


class Rewards:
    def __init__(self, index: dict[str, str], tables: dict | None = None, market_values: dict | None = None):
        self.index = index
        self.card_lookups = 0
        self.market = RankedMarket()
        self.market_values = {key: Decimal(value) if value is not None else None
                              for key, value in (market_values or {}).items()}
        self.tables = dict(tables or {})

    def _table(self, name: str, url: str):
        try:
            return probability_groups(url, name)
        except ShopSourceError:
            return ()

    def prepare(self, names: set[str]) -> None:
        ranked, visited = {}, set()
        for _ in range(6):
            by_key = {item_key(name): name for name in names if not black_festa.is_coin(name)}
            batch = {key: name for key, name in by_key.items() if key in self.index and key not in self.tables}
            if batch:
                tables = _ODDS_POOL.map(lambda key: self._table(batch[key], self.index[key]), batch)
                self.tables.update(zip(batch, tables))
            keys = by_key.keys() & self.tables.keys() - visited
            if not keys:
                break
            visited.update(keys)
            names = set()
            for key in keys:
                for group in self.tables[key]:
                    if _RANKED_REWARD.search(group[0]['name']):
                        if key not in self.market_values:
                            ranked[key] = by_key[key], group
                    else:
                        names.update(row['name'] for row in group)
        if ranked:
            self.market.warm({rows[0]['rating'] for _, rows in ranked.values()})
            self.market_values.update({key: self.market.estimate(name, rows) for key, (name, rows) in ranked.items()})

    @lru_cache(maxsize=128)
    def item(self, name: str, rating: str = '', parents: tuple[str, ...] = ()) -> Reward:
        name = name.strip()
        direct = _BP_CARD.fullmatch(re.sub(r'^\[[^]]+\]\s*', '', name))
        amount = _bp_amount(direct[1]) if direct else _bp_amount(name) if item_key(rating) == 'bp' else None
        if amount is not None:
            return Reward(amount, Decimal(amount))
        if black_festa.is_coin(name):
            return Reward(expected=Decimal(0))
        if '시뮬레이션권' in name and not re.search(r'\bBP\b|선수', name, re.I):
            return Reward(expected=Decimal(0))
        key = item_key(name)
        if key in parents or len(parents) >= 6:
            return Reward()
        if url := self.index.get(key):
            groups = self.tables[key] if key in self.tables else self._table(name, url)
            if not groups:
                return Reward()
            group_rewards = [(1, self._group(name, rows, (*parents, key))) for rows in groups]
            combined = _sum_rewards(group_rewards)
            return Reward(combined.guaranteed, combined.expected, combined.sources | {url}, combined.estimated, combined.partial)
        return self._player_reward(name, rating)

    def _group(self, name: str, rows: list[dict], parents: tuple[str, ...]) -> Reward:
        probabilities = [Decimal(row['probability']) for row in rows]
        total = sum(probabilities)
        simultaneous = all(probability == 1 for probability in probabilities)
        if not simultaneous and (any(p > 1 for p in probabilities) or abs(total - 1) > _TOLERANCE):
            return Reward()
        if any(_RANKED_REWARD.search(row['name']) for row in rows):
            key = item_key(name)
            value = self.market_values[key] if key in self.market_values else self.market.estimate(name, rows)
            return Reward(expected=value, estimated=value is not None, sources=frozenset({DATACENTER + '/DataCenter/PlayerStat'})
                          if value is not None else frozenset())
        outcomes = [(row['quantity'], self.item(row['name'], row['rating'], parents)) for row in rows]
        if simultaneous:
            return _sum_rewards(outcomes)
        guaranteed = min(quantity * reward.guaranteed for quantity, reward in outcomes)
        return _weighted_rewards([(p * quantity / total, reward) for p, (quantity, reward) in zip(probabilities, outcomes)], guaranteed)

    def _player_reward(self, name: str, rating: str) -> Reward:
        match = _CARD_NAME.fullmatch(name)
        if not match or self.card_lookups >= 24:
            return Reward()
        season_code = match['season'] or rating
        if not re.fullmatch(r'[A-Z0-9_]+', season_code, re.I) or re.search(r'거래\s*불가|교환\s*불가|임대', name):
            return Reward()
        seasons = [season for season, meta in _season_meta_map().items()
                   if meta['image'].rsplit('/', 1)[-1].split('.')[0].casefold() == season_code.casefold()]
        if len(seasons) != 1:
            return Reward()
        cards = [spid for spid, player in player_name_catalog.get().items()
                 if spid // 1_000_000 == seasons[0] and item_key(player) == item_key(match['name'])]
        if len(cards) != 1 or is_bound_moment(cards[0]):
            return Reward()
        self.card_lookups += 1
        try:
            price = card_price(cards[0], int(match['grade']))['bp']
        except DatacenterError:
            return Reward()
        if not price:
            return Reward()
        return Reward(expected=Decimal(price), sources=frozenset({DATACENTER + '/DataCenter/PlayerStat'}), estimated=True)


def _topups(products: list[dict], cash_budget: int) -> list[tuple[int, int, tuple[int, ...]]]:
    unit = gcd(*(p['price'] for p in products))
    affordable = [None] * (cash_budget // unit + 1)
    affordable[0] = (0, ())
    regular = [(i, p) for i, p in enumerate(products) if p['limit'] is None]
    for paid in range(len(affordable)):
        if affordable[paid] is None:
            continue
        fc, chosen = affordable[paid]
        for i, product in regular:
            cost = paid + product['price'] // unit
            added_fc = fc + product['fc']
            if cost < len(affordable) and (affordable[cost] is None or added_fc > affordable[cost][0]):
                affordable[cost] = added_fc, (*chosen, i)
    for i, product in enumerate(products):
        for _ in range(product['limit'] or 0):
            cost = product['price'] // unit
            for paid in range(len(affordable) - 1, cost - 1, -1):
                if available := affordable[paid - cost]:
                    fc, chosen = available
                    added_fc = fc + product['fc']
                    if affordable[paid] is None or added_fc > affordable[paid][0]:
                        affordable[paid] = added_fc, (*chosen, i)
    frontier = []
    for paid, state in enumerate(affordable):
        if state is not None and (not frontier or state[0] > frontier[-1][1]):
            frontier.append((paid * unit, *state))
    return frontier


def _pack_frontier(products: list[tuple[dict, Reward]], limit: int, use_expected_value: bool) -> list[tuple[int, Decimal, tuple]]:
    if not products:
        return [(0, Decimal(0), ())]
    unit = gcd(*(product['price'] for product, _ in products))
    states = [None] * (limit // unit + 1)
    states[0] = (Decimal(0), ())
    for i, (product, reward) in enumerate(products):
        value = reward.expected if use_expected_value else Decimal(reward.guaranteed)
        if value is None or value <= 0:
            continue
        max_count = limit // product['price']
        remaining = min(max_count, product['limit']) if product['limit'] is not None else max_count
        chunk = 1
        while remaining:
            count = min(chunk, remaining)
            cost = count * product['price'] // unit
            points = count * value
            for next_cost in range(len(states) - 1, cost - 1, -1):
                tail = states[next_cost - cost]
                if tail is not None and (states[next_cost] is None or tail[0] + points > states[next_cost][0]):
                    states[next_cost] = (tail[0] + points, (*tail[1], (i, count)))
            remaining -= count
            chunk *= 2
    frontier = [(0, Decimal(0), ())]
    for cost, state in enumerate(states):
        if state is not None and state[0] > frontier[-1][1]:
            frontier.append((cost * unit, *state))
    return frontier


def _best_pack_plan(products: list[tuple[dict, Reward]], fc_limit: int, use_expected_value: bool) -> tuple[int, tuple[tuple[int, int], ...]] | None:
    cost, score, selection = _pack_frontier(products, fc_limit, use_expected_value)[-1]
    return (cost, selection) if score > 0 else None


def _plan(products, topups, funding, best, currency='FC', budget_unit='KRW', *, cash_products=(), cash_pick=None, festa_progress=None):
    if best is None and cash_pick is None:
        return None, set()
    spend, picks = best or (0, ())
    cash_spend, cash_picks = cash_pick or (0, ())
    paid, available, topup_ids = next(state for state in funding if state[1] >= spend)
    counts = Counter()
    for i, count in picks:
        counts[i] += count
    cash_counts = Counter()
    for i, count in cash_picks:
        cash_counts[i] += count
    reward = _sum_rewards([(count, products[i][1]) for i, count in counts.items()] +
                          [(count, cash_products[i][1]) for i, count in cash_counts.items()])
    charges = Counter(topup_ids)
    lines = [{'name': products[i][0]['name'], 'quantity': n, 'unit_price': products[i][0]['price'],
              **({'unit_fc': products[i][0]['price']} if currency == 'FC' else {}),
              'url': shop_product_url(products[i][0]['id'])} for i, n in counts.items()]
    lines.extend({'name': cash_products[i][0]['name'], 'quantity': count, 'unit_price': cash_products[i][0]['price'],
                  'channel': 'pc', 'url': cash_products[i][0]['url']} for i, count in cash_counts.items())
    reference = any(cash_products[i][0].get('reference_url') for i in cash_counts)
    festa = {}
    if festa_progress is not None:
        coins = sum(n * black_festa.product_coins(products[i][0]) for i, n in counts.items())
        coins += sum(n * black_festa.product_coins(cash_products[i][0]) for i, n in cash_counts.items())
        if coins:
            festa['black_festa'] = black_festa.estimate(coins, festa_progress)
    return ({'paid_won': paid + cash_spend if budget_unit == 'KRW' else 0, 'remaining_amount': available - spend, 'spent_amount': spend,
             **({'spent_cash': paid + cash_spend} if budget_unit == 'CASH' else {}),
             **({'direct_cash': cash_spend, 'topup_cash': paid} if cash_spend else {}),
             **({'remaining_fc': available - spend, 'spent_fc': spend} if currency == 'FC' else {}),
             'guaranteed_bp': str(reward.guaranteed),
             'expected_bp': str(int(reward.expected)) if reward.expected is not None else None,
             'estimated': reward.estimated, 'incomplete': reward.partial or reference,
             **({'reference_terms': True} if reference else {}),
             **festa, 'items': lines, 'topups': [{'name': topups[i]['name'], 'quantity': n, 'unit_won': topups[i]['price'],
                                         'url': shop_product_url(topups[i]['id'])} for i, n in sorted(charges.items())]}, reward.sources)


def _retail_plans(rated, game_rated, topups, funding, budget, currency, budget_unit, *, estimate: bool, festa_progress=None):
    if not game_rated:
        web, sources = _plan(rated, topups, funding, _best_pack_plan(rated, funding[-1][1], estimate), currency, budget_unit,
                             festa_progress=festa_progress)
        return web, None, sources
    web_frontier = _pack_frontier(rated, funding[-1][1], estimate)
    web_costs = [row[0] for row in web_frontier]
    funding_cash, funding_fc, _ = zip(*funding)
    web_cost, _, web_picks = web_frontier[-1]
    web, sources = _plan(rated, topups, funding, (web_cost, web_picks) if web_cost else None, currency, budget_unit,
                         festa_progress=festa_progress)

    best = None
    for cash, game_bp, game_picks in _pack_frontier(game_rated, budget, estimate)[1:]:
        fc_cap = funding_fc[bisect_right(funding_cash, budget - cash) - 1]
        fc, web_bp, picks = web_frontier[bisect_right(web_costs, fc_cap) - 1]
        paid = cash + funding_cash[bisect_left(funding_fc, fc)]
        score = (game_bp + web_bp, -paid)
        if best is None or score > best[0]:
            best = (score, (fc, picks), (cash, game_picks))
    mixed, mixed_sources = _plan(rated, topups, funding, best[1], currency, budget_unit,
                                 cash_products=game_rated, cash_pick=best[2],
                                 festa_progress=festa_progress) if best else (None, set())
    return web, mixed, sources | mixed_sources


def _target_retail_plans(rated, game_rated, topups, funding, budget, target, web_frontier, pc_frontier, *, festa_progress=None):
    web_costs, web_values, _ = zip(*web_frontier)
    funding_cash, funding_fc, _ = zip(*funding)

    def pick(game_cash, game_bp):
        fc_cap = funding_fc[bisect_right(funding_cash, budget - game_cash) - 1]
        last = bisect_right(web_costs, fc_cap) - 1
        index = min(last, bisect_left(web_values, target - game_bp))
        fc, points, picks = web_frontier[index]
        cash = game_cash + funding_cash[bisect_left(funding_fc, fc)]
        score = (True, -cash, points + game_bp) if points + game_bp >= target else (False, points + game_bp, -cash)
        return (fc, picks) if fc else None, score

    web_pick, _ = pick(0, 0)
    web, _ = _plan(rated, topups, funding, web_pick, festa_progress=festa_progress)
    best = None
    for cash, points, game_picks in pc_frontier[1:]:
        web_pick, score = pick(cash, points)
        if best is None or score > best[0]:
            best = score, web_pick, (cash, game_picks)
    mixed, _ = _plan(rated, topups, funding, best[1], cash_products=game_rated, cash_pick=best[2],
                     festa_progress=festa_progress) if best else (None, set())
    return web, mixed


def _target_comparison(rated, game_rated, topups, funding, budget, target, events, rewards, *, festa_progress=None, pachinko_modes=(),
                       pachinko_festa=None):
    web_frontier = _pack_frontier(rated, funding[-1][1], True)
    pc_frontier = _pack_frontier(game_rated, budget, True)
    web, mixed = _target_retail_plans(rated, game_rated, topups, funding, budget, target, web_frontier, pc_frontier,
                                     festa_progress=festa_progress)
    rows = [
        {'kind': kind, 'label': label, 'plan': plan, 'paid_won': plan['paid_won'], 'url': ''}
        for kind, label, plan in [('retail', '웹샵 패키지', web), ('ingame', '인게임 포함', mixed)] if plan
    ]
    funding_fc = [state[1] for state in funding]
    frontiers = {} if rated or game_rated or len(events) > 1 else None
    for event in special_shop_plans(events, funding[-1][1], rewards, target_bp=target,
                                    purchase_frontiers=frontiers, pachinko_modes=pachinko_modes, pachinko_festa=pachinko_festa):
        if plan := event['plan']:
            paid, _, _ = funding[bisect_left(funding_fc, plan.get('funded_fc', plan['spent_fc']))]
            rows.append({'kind': event['kind'], 'label': event['label'], 'plan': plan, 'paid_won': paid, 'url': event['url']})
    for row in rows:
        row['reaches_target'] = int(row['plan']['expected_bp']) >= target
    rows.sort(key=lambda row: (not row['reaches_target'], row['paid_won'] if row['reaches_target'] else
                               -int(row['plan']['expected_bp']), -int(row['plan']['expected_bp']), row['paid_won']))
    result = {'target_bp': str(target), 'search_limit_won': budget, 'options': rows, 'festa_progress': festa_progress}
    ceiling = rows[0]['paid_won'] if rows and rows[0]['reaches_target'] else budget
    result['reinvestment'] = _optimized_plans(rated, game_rated, funding, topups, ceiling, festa_progress, frontiers,
                                               target=target, pc_frontier=pc_frontier)
    return result


def _optimized_plans(rated, game_rated, funding, topups, budget, progress, frontiers, *, target=None, pc_frontier=None):
    if not any((frontiers or {}).values()) and (progress is None or not any(
            black_festa.product_coins(product) for product, _ in rated + game_rated)):
        return []
    maximum_fc = funding[bisect_right(funding, budget, key=lambda row: row[0]) - 1][1]
    pc_options = _pack_frontier(game_rated, budget, True) if pc_frontier is None else pc_frontier
    pc_options = [row for row in pc_options if row[0] <= budget]
    carts, exhaustive = reinvestment.purchase_options(rated, game_rated, maximum_fc, budget, progress,
                                                     _pack_frontier, pc_options)
    tickets = reinvestment.ticket_options(frontiers or {}, maximum_fc)
    plans = reinvestment.optimize_plans(rated, game_rated, carts, tickets, funding, topups, budget, progress, target)
    if not exhaustive and target is not None and plans and plans[0]['reaches_target'] and plans[0]['paid_won'] < budget:
        ceiling = plans[0]['paid_won']
        limit = funding[bisect_right(funding, ceiling, key=lambda row: row[0]) - 1][1]
        exact, exhaustive = reinvestment.purchase_options(rated, game_rated, limit, ceiling, progress, _pack_frontier,
                                                          [row for row in pc_options if row[0] <= ceiling], exact_only=True)
        if exact and exhaustive:
            refined = reinvestment.optimize_plans(rated, game_rated, exact, tickets, funding, topups, ceiling, progress, target)
            leading = refined[0] if refined else None
            if leading and leading['reaches_target'] and (leading['paid_won'], -int(leading['expected_bp'])) < (
                    plans[0]['paid_won'], -int(plans[0]['expected_bp'])):
                plans = [leading, *(plan for plan in plans if (plan['kind'] == 'packages') != (leading['kind'] == 'packages'))]
    return plans


def _budget_recommendation(expected, pc_expected, special, checkout_plans, funding, unit):
    options = []
    for kind, label, plan in [('retail', '웹샵 패키지', expected), ('ingame', '인게임 포함', pc_expected),
                              *((row['kind'], row['label'], row['plan']) for row in special)]:
        if not plan or not plan['expected_bp']:
            continue
        spent = plan.get('spent_amount', plan.get('spent_fc', 0))
        paid = plan.get('spent_cash', plan.get('paid_won'))
        if paid is None:
            paid = funding[bisect_left(funding, plan.get('funded_fc', spent), key=lambda row: row[1])][0]
        options.append({'kind': kind, 'label': label, 'expected_bp': plan['expected_bp'], 'spent': spent,
                        'paid_won': paid, 'items': plan['items'], 'incomplete': bool(plan.get('incomplete')),
                        'reference_terms': bool(plan.get('reference_terms'))})
    for checkout in checkout_plans:
        options.append({'kind': checkout['kind'], 'expected_bp': checkout['expected_bp'], 'spent': checkout['needed_fc'],
                        'paid_won': checkout['paid_won'], 'checkout': checkout})
    return max(options, key=lambda row: (int(row['expected_bp']), -row['paid_won'] if unit in ('KRW', 'CASH') else -row['spent']),
               default=None)


def _market_day(now: datetime) -> str:
    # The daily Top X selection uses basis prices from the midnight-to-01:00 KST window.
    return (now - timedelta(hours=1)).date().isoformat()


def _eligible_retail_product(product: dict) -> bool:
    minimum = _MIN_RETAIL_FC if product['currency'] == 'FC' else 1
    return product['price'] >= minimum and product['limit'] != 0


def refresh_shop_sources(publish_cache: CacheClient, *, local_path: Path | None = None,
                         publish_production: Callable[[str], None] | None = None) -> dict:
    now = datetime.now(KST)
    coupons = refresh_coupon_events(publish_cache, now)
    products, _, _ = active_products(now)
    pc_catalog = ingame_catalog(now)
    index = probability_index()
    events = available_special_shops(now, float('inf'))
    names = {name for p in products if p['currency'] in ('FC', 'MC', 'MP') and _eligible_retail_product(p)
             for name, _ in (p['components'] or [(p['name'], 1)])}
    names.update(name for product in active_ingame_products(pc_catalog, now) for name, _ in product['components'])
    rewards = Rewards(index)
    if any(item_key(name) in index for name in RUDOLPH_BOXES):
        names.update(RUDOLPH_BOXES)
    rewards.prepare(names | special_rewards(events))
    tables = {key: groups for key, groups in rewards.tables.items() if groups}
    event_states = {url: state for _, _, url, state, _ in events if state}
    if not tables:
        raise ShopSourceError('공유할 공식 보상 정보를 확인하지 못했어요.')
    market_values = {key: str(value) if value is not None else None for key, value in rewards.market_values.items()}
    payload = json.dumps({'index': index, 'tables': tables, 'events': event_states,
                          'market_day': _market_day(now), 'market_values': market_values, 'checked_at': now.isoformat(),
                          **({'ingame': pc_catalog} if pc_catalog else {}),
                          **({'coupon_events': coupons} if coupons else {})},
                         ensure_ascii=False, separators=(',', ':'))
    snapshot = b64encode(zlib.compress(payload.encode())).decode()
    if local_path is not None:
        with NamedTemporaryFile(mode='w', dir=local_path.parent, delete=False) as output:
            output.write(snapshot)
        Path(output.name).replace(local_path)
    publish_cache.set_json(_SOURCE_KEY, snapshot, ttl_sec=_SOURCE_TTL)
    shared = publish_cache.get_json(_SOURCE_KEY) == snapshot and publish_cache.redis_enabled
    if publish_production:
        publish_production(snapshot)
    if not shared:
        raise ShopSourceError('Redis에 공식 보상 정보를 저장하지 못했어요.')
    return {'catalog_items': len(products), 'probability_tables': len(tables),
            'event_feeds': len(event_states), 'priced_ranked_packs': sum(v is not None for v in market_values.values()),
            'ranked_packs': len(market_values), 'snapshot_bytes': len(snapshot), 'coupon_routes': len((coupons or {}).get('routes', []))}


def _decode_shop_snapshot(encoded: str) -> dict:
    if not encoded or len(encoded) > MAX_PUBLISHED_BYTES:
        return {}
    try:
        stream = zlib.decompressobj()
        raw = stream.decompress(b64decode(encoded, validate=True), _MAX_UNCOMPRESSED_BYTES)
        if not stream.eof or stream.unused_data:
            return {}
        decoded = json.loads(raw)
    except (ValueError, zlib.error):
        return {}
    return decoded if isinstance(decoded, dict) else {}


def accept_shop_publication(encoded: str) -> None:
    snapshot = _decode_shop_snapshot(encoded)
    try:
        checked = datetime.fromisoformat(snapshot['checked_at'])
        age = (datetime.now(KST) - checked).total_seconds()
    except (KeyError, TypeError, ValueError):
        raise ValueError('Invalid shop snapshot.') from None
    index = snapshot.get('index')
    if (not -60 <= age < _SOURCE_TTL or not isinstance(index, dict) or not index
            or any(not isinstance(url, str) or not re.fullmatch(re.escape(ODDS) + r'\?sn=\d+', url) for url in index.values())
            or not isinstance(snapshot.get('tables'), dict) or not snapshot['tables']
            or not isinstance(snapshot.get('events'), dict) or not isinstance(snapshot.get('market_values'), dict)):
        raise ValueError('Invalid shop snapshot.')
    _SOURCE_CACHE.set_json(_SOURCE_KEY, encoded, ttl_sec=min(_SOURCE_TTL, max(1, _SOURCE_TTL - int(age))))
    if _SOURCE_CACHE.get_json(_SOURCE_KEY) != encoded or not _SOURCE_CACHE.redis_enabled:
        raise ShopSourceError('Shop snapshot storage unavailable.')
    coupons = snapshot.get('coupon_events')
    if isinstance(coupons, dict) and type(epoch := coupons.get('checked_epoch')) in (int, float):
        coupon_age = time() - epoch
        if -60 <= coupon_age < COUPON_TTL and (rows := coupons.get('routes')) and valid_routes(rows):
            previous = _SOURCE_CACHE.get_json(COUPON_CACHE_KEY) or {}
            if previous.get('checked_epoch', 0) <= epoch:
                _SOURCE_CACHE.set_json(COUPON_CACHE_KEY, coupons, ttl_sec=max(1, COUPON_TTL - int(coupon_age)))


def _published_sources() -> dict:
    encoded = _SOURCE_CACHE.get_json(_SOURCE_KEY)
    if not isinstance(encoded, str):
        path = os.getenv('HABIT_LAB_SHOP_SNAPSHOT_FILE')
        if not path:
            return {}
        snapshot = Path(path)
        try:
            if time() - snapshot.stat().st_mtime >= _SOURCE_TTL:
                return {}
            encoded = snapshot.read_text()
        except OSError:
            return {}
    return _decode_shop_snapshot(encoded)


def _reward_catalog(published: dict, now: datetime, *, load_index: bool,
                    required_names: set[str] | frozenset[str] = frozenset()) -> tuple[Rewards, bool]:
    missing = False
    index = published.get('index') or {}
    if load_index and (not index or any(item_key(name) not in index for name in required_names)):
        try:
            index = {**index, **probability_index()}
        except ShopSourceError:
            missing = True
    market_values = published.get('market_values') if published.get('market_day') == _market_day(now) else None
    return Rewards(index, published.get('tables'), market_values), missing


def _standard_topups(products: list[dict]) -> list[dict]:
    return [p for p in products if p['currency'] == 'CASH' and p['fc'] and p['price'] and p['limit'] is None]


def _cash_rates(products: list[dict]) -> tuple[tuple[int, ...], ...]:
    regular = sorted({(p['price'], p['fc']) for p in products if p['limit'] is None})
    discounts = sorted((p['price'], p['fc'], p['limit']) for p in products if p['limit'])
    return (*regular, *discounts) if regular else ()


def _available_discounts(tier: str, now: datetime) -> tuple[list[dict], bool]:
    if tier == 'none':
        return [], True
    try:
        rows = membership_topups(now)
    except ShopSourceError:
        return [], False
    return [p for p in rows if p['membership_tier'] == 'silver' or tier == 'gold'], bool(rows)


def _exchange_answer(keys: bool, coins: bool, sources: list[dict], tier: str = 'none', *,
                     rudolph_question: str | None = None) -> dict:
    now = datetime.now(KST)
    published = _published_sources()
    events = [event for event in available_special_shops(now, float('inf'), published=published.get('events'), rudolph_only=bool(rudolph_question))
              if (keys if event[0] == 'keys' else coins)]
    if not any(event[3] for event in events):
        if rudolph_question:
            return _rudolph_box_answer(now, rudolph_question)
        return {'answer': '현재 공식 교환소에서 이 상자의 교환 조건을 확인하지 못했어요.', 'sources': sources}
    try:
        products, _, _ = active_products(now)
        discounts, _ = _available_discounts(tier, now)
        rates = _cash_rates(_standard_topups(products) + discounts)
    except ShopSourceError:
        rates = ()
    rewards, partial = _reward_catalog(published, now, load_index=True)
    rewards.prepare(special_rewards(events))
    sources.extend({'title': label, 'url': url} for _, label, url, _, _ in events)
    plans = special_shop_plans(events, None, rewards, topups=rates)
    if not any(event['exchange_boxes'] for event in plans):
        if rudolph_question:
            return _rudolph_box_answer(now, rudolph_question)
        return {'answer': '교환 조건과 상자 보상에 필요한 공식 정보를 확인하지 못했어요.', 'sources': sources}
    return {'answer': '', 'sources': sources, 'shop_comparison': {
        'status': 'ready', 'exchange_only': True, 'checked_at': now.isoformat(timespec='seconds'),
        'partial': partial, 'guaranteed': None, 'expected': None, 'special': plans}}


def _rudolph_box_answer(now: datetime, question: str) -> dict:
    question_key = item_key(question)
    boxes = [name for name in RUDOLPH_BOXES if item_key(name).rsplit(']', 1)[-1] in question_key] or RUDOLPH_BOXES
    published = _published_sources()
    if not all(item_key(name) in published.get('index', {}) for name in boxes):
        published = {}
    rewards, _ = _reward_catalog(published, now, load_index=True)
    rewards.prepare(set(boxes))
    sources = [{'title': RUDOLPH_LABEL, 'url': RUDOLPH_URL}]
    lines = []
    for name in boxes:
        reward = rewards.item(name)
        if reward.expected is not None and not reward.partial:
            lines.append(f'• {name} · 약 {format_bp(int(round(reward.expected, -6)))}')
        if url := rewards.index.get(item_key(name)):
            sources.append({'title': f'{name} 공식 확률', 'url': url})
    if lines:
        answer = '\n'.join([f'{RUDOLPH_LABEL} · 상자 1개당 기대 BP', *lines])
        answer += '\n\n선수팩은 판매 수수료 차감 전 기준가로 계산했어요.'
    else:
        answer = f'{RUDOLPH_LABEL}의 공식 확률표와 선수팩 기준가를 확인하고 있어요.'
    return {'answer': answer + '\n참여권 가격과 교환 조건을 확인하면 예산별 기대 BP도 계산할 수 있어요.',
            'sources': sources}


def _pachinko_reward_request(question: str) -> bool:
    return bool(_SPECIAL_REWARD.search(question) and _REWARD_CHOICE.search(question)
                and re.search(r'보상|상자|아이템', question)
                and re.search(r'기댓?값|기대\s*bp|비교|뭐|뭘|어느|받을까', question, re.I))


def _pachinko_reward_answer(now: datetime, question: str) -> dict:
    published = _published_sources()
    events = available_special_shops(now, float('inf'), published=published.get('events'), kinds=('pachinko',))
    event = next((entry for entry in events if entry[3]), None)
    if event is None:
        return {'answer': '현재 스페셜 게임의 공식 보상표를 확인할 수 없어요.',
                'sources': [{'title': RUDOLPH_LABEL, 'url': RUDOLPH_URL}]}
    _, label, url, state, _ = event
    sources = [{'title': label, 'url': url}]
    rows = state.get('SSS_ItemsList_2') or []
    grade_match = _REWARD_GRADE.search(question)
    compact = item_key(question)
    boxes = [row for row in rows if '상자' in row['name']
             and item_key(row['name']).split('][')[-1].replace('[', '').replace(']', '') in compact]
    if not boxes and (hint := _REWARD_BOX_HINT.search(question)):
        key = re.compile(r'(?<![a-z0-9])' + re.escape(hint['season']) + r'\s*' + hint['grade'] + r'\s*강', re.I)
        boxes = [row for row in rows if '상자' in row['name'] and key.search(row['name'])]
    if grade_match:
        grade = grade_match[0].upper()
    elif boxes and len({row['grade'] for row in boxes}) == 1:
        grade = boxes[0]['grade']
    else:
        return {'answer': '지금 뜬 스페셜 보상의 등급이 뭔가요? 화면에 표시된 SSS·SS·S·A·B 중 하나만 알려주세요.',
                'sources': sources, '_needs_budget': True, 'shop_context': {'reward_question': question[:540]}}
    choices = [row for row in rows if row['grade'] == grade]
    items = [row for row in choices if row in boxes or ('상자' in question and '상자' in row['name'])] or choices
    coins = PACHINKO_COINS[grade]
    held = _HELD_PACHINKO_COINS.search(question)
    balance = int(held[1] or held[2]) if held else 0
    exchanges = state.get('ChangeItemInfo') or []
    rewards, _ = _reward_catalog(published, now, load_index=True)
    rewards.prepare({row['name'] for row in items} | {row['name'] for row in exchanges
                    if 0 < row['coin'] <= balance + coins and '쿠폰' not in row['name']})
    gain = pachinko_coin_gain(coins, balance, exchanges, rewards) if exchanges else None
    lines = [f'{label} 스페셜 {grade} 보상']
    comparison = []
    for row in items:
        reward = rewards.item(row['name'])
        name = row['name']
        if reward.expected is not None and not reward.partial:
            value = reward.expected * row['cnt']
            comparison.append((name, value))
            lines.append(f'• {name} · 기대 약 {format_bp(int(round(value, -5)))}')
        else:
            lines.append(f'• {name} · 보상 일부의 시세 또는 확률이 확인되지 않았어요.')
        if item_url := rewards.index.get(item_key(name)):
            sources.append({'title': f'{name} 공식 확률', 'url': item_url})
    if gain is not None:
        lines.append(f'• 프리미엄 코인 {coins}개 · 보유 {balance:,}개에서 즉시 교환할 때 추가 기대 약 {format_bp(int(round(gain, -5)))}')
        if comparison and len(comparison) == len(items):
            best_item, value = max(comparison, key=lambda item: item[1])
            recommendation = best_item if value > gain else f'코인 {coins}개' if value < gain else None
            lines.append(f'지금 교환하는 기준으로는 {recommendation} 쪽이 기대 BP가 높아요.' if recommendation
                         else '지금 교환하는 기준으로는 두 선택의 기대 BP가 같아요.')
    else:
        lines.append(f'프리미엄 코인 {coins}개를 받을 수 있어요. 현재 자료로는 즉시 교환 가치를 확정하기 어려워요.')
    lines.append('선수팩은 판매 수수료 차감 전 기준가예요. 교환 한도는 남아 있다고 가정했어요. '
                 '코인을 모으는 중이라면 보유량에 따라 결과가 달라져요.')
    return {'answer': '\n\n'.join(lines), 'sources': sources}


def _requested_pachinko_modes(question: str) -> tuple[str, ...]:
    comparison = _PACHINKO_MODE_COMPARISON.search(question)
    names = re.findall(_PACHINKO_MODE, comparison[0]) if comparison else (
        match[1] or match[0] for match in _PACHINKO_MODE_ONLY.finditer(question))
    return tuple(dict.fromkeys(_PACHINKO_MODE_NAMES[name] for name in names))


def shop_answer(message: str, *, previous: dict | None = None) -> dict:
    sources = [{'title': '넥슨 공식 웹 상점', 'url': SHOP}]
    previous = previous or {}
    question, reports = split_purchase_reports(message)
    now = datetime.now(KST)
    if _pachinko_reward_request(question):
        return _pachinko_reward_answer(now, question)
    wants_keys = bool(_KEY_TARGET.search(question))
    coin_box = _COIN_BOX.search(question) if not wants_keys else None
    exchange_cost = int(coin_box[1]) if coin_box else None
    if not exchange_cost and shop_budget_followup(question):
        exchange_cost = previous.get('pending_exchange_cost')
    rudolph = bool(_RUDOLPH.search(question))
    wants_pachinko = rudolph or bool(_COIN_TARGET.search(question)) or exchange_cost is not None
    wants_packages = bool(re.search(r'패키지|인게임|게임\s*내\s*상점', question))
    pachinko_modes = _requested_pachinko_modes(question) if wants_pachinko else ()
    asks_festa = black_festa.mentioned(question)
    pachinko_followup = previous.get('target_shops') in (['pachinko'], ('pachinko',))
    festa_request = asks_festa and (wants_pachinko or pachinko_followup) and (
        _FESTA_EXCLUDE.search(question) or re.search(r'적용|포함|재사용|써|반영', question) or _shop_budget(question))
    ticket_rebate = (not bool(_FESTA_EXCLUDE.search(question))) if festa_request else previous.get('ticket_rebate', False)
    setting_change = pachinko_followup and festa_request
    festa_active = black_festa.active(now)
    reported_progress = black_festa.reported_progress(question) if asks_festa and festa_active else None
    progress_update = reported_progress is not None and black_festa.held_coins(question) is None
    prior_festa = previous.get('black_festa_progress', 0) if reported_progress is None else reported_progress
    membership = _membership_request(question)
    tier = membership or previous.get('membership', 'none')
    membership_change = bool(_MEMBERSHIP.search(question) and _MEMBERSHIP_CHANGE.search(question))
    parsed = _shop_budget(question)
    target = None if parsed else _target_bp(question)
    cart_request = reinvestment.requested(question)
    cart_followup = 'cart' in previous and not parsed and not target and bool(
        reports or membership or membership_change or progress_update and previous['cart'])
    cart_mode = cart_request or cart_followup
    if cart_mode:
        parsed = ('KRW', _MAX_WON)
        target = None
    if not parsed and not cart_mode and not target and not reports and shop_best_followup(question):
        if best := previous.get('budget_best'):
            amount = f"{best['spent']:,} {best['unit']}" if best['unit'] not in ('KRW', 'CASH') else (
                f"{best['paid_won']:,}{'원' if best['unit'] == 'KRW' else '캐시'}")
            return {'answer': f"앞서 비교한 구매 구성 중 {best['label']}의 기댓값이 가장 높았어요. "
                              f"예상 사용액 {amount} · 기대 BP 약 {format_bp(int(best['expected_bp']))}. {best['basis']}",
                    'sources': sources}
    if not parsed and not target and exchange_cost:
        parsed = previous.get('budget')
        if not parsed:
            return {'answer': f'프리미엄 코인 {exchange_cost}개가 필요한 상자의 교환 확률을 보려면 '
                              f'보유 FC나 결제 예산을 알려주세요. “20,000 FC로 {exchange_cost}개 상자 가능?”처럼 물어볼 수 있어요.',
                    'sources': sources, '_needs_budget': True,
                    'shop_context': {**previous, 'pending_exchange_cost': exchange_cost}}
    target_shops = ()
    if wants_pachinko and not wants_packages:
        target_shops = ('keys', 'pachinko') if wants_keys else ('pachinko',)
    if not parsed:
        followup = shop_target_followup(question) if previous.get('target_bp') or previous.get('budget') else None
        target = target or followup
        if previous.get('target_bp'):
            if not target and (reports or membership or membership_change or progress_update):
                target = previous['target_bp']
                followup = target
        if target:
            parsed = ('KRW', _MAX_WON)
            if wants_keys and not wants_pachinko:
                target_shops = ('keys',)
            if not (wants_pachinko or wants_keys or wants_packages) and followup:
                target_shops = tuple(previous.get('target_shops', ()))
                pachinko_modes = tuple(previous.get('pachinko_modes', ()))
                rudolph = previous.get('rudolph', False)

    if not membership and tier == 'none' and _MEMBERSHIP.search(question) and (membership_change or parsed):
        return {'answer': '멤버십 등급을 알려주세요. 예를 들어 “5만 원 골드 멤버십 할인 적용”이나 “실버 멤버십 할인 적용”이라고 물어보세요.',
                'sources': sources}
    in_game = bool(_IN_GAME_SHOP.search(question))
    if in_game:
        sources.append({'title': '넥슨 인게임 상품 판매 위치 안내', 'url': _SHOP_POLICY})
    if (not parsed and (reports or membership or membership_change or progress_update or setting_change)
            and not (_WON.search(question) or _BALANCE.search(question) or _IMPLIED_WON.search(question))):
        parsed = previous.get('budget')
        if parsed and (setting_change or not (wants_pachinko or wants_keys or wants_packages)):
            target_shops = tuple(previous.get('target_shops', ()))
            pachinko_modes = pachinko_modes or tuple(previous.get('pachinko_modes', ()))
            rudolph = previous.get('rudolph', False)
    if not parsed:
        if rudolph and not (_WON.search(question) or _BALANCE.search(question) or _IMPLIED_WON.search(question)):
            return _exchange_answer(False, True, sources, tier, rudolph_question=question)
        if asks_festa:
            reply = {'answer': black_festa.answer(question, now, prior_festa, record_progress=progress_update),
                     'sources': [{'title': black_festa.TITLE, 'url': black_festa.URL}]}
            if reported_progress is not None:
                reply['shop_context'] = {**previous, 'black_festa_progress': reported_progress}
            return reply
        if in_game and not (_WON.search(question) or _BALANCE.search(question)):
            catalog = catalog_with_verified_products(_published_sources().get('ingame') or ingame_catalog(now), now)
            if url := catalog.get('notice_url'):
                sources.append({'title': '넥슨 유료화 상품 판매 공지', 'url': url})
            pc_products = active_ingame_products(catalog, now)
            if pc_products:
                first = pc_products[0]
                if url := first.get('reference_url'):
                    sources.append({'title': '인게임 상품 상세 조건 참고', 'url': url})
                count = '1회 구매 기준으로 ' if url else ''
                return {'answer': f"{first['name']}은 {first['price']:,}캐시예요. 현금 예산 질문에서 {count}웹샵 상품과 함께 비교할 수 있어요.", 'sources': sources}
            pending = f" {catalog['pending'][0]}은 PC 전용으로 확인됐고, 상세 구매 조건은 게임 내 상점에서 확인할 수 있어요." if catalog.get('pending') else ''
            return {'answer': '인게임 전용 상품도 넥슨 공지에서 가격·구매 한도·구성품·판매 기간을 확인하면 현금 예산 비교에 넣어요.' + pending,
                    'sources': sources}
        if (_BOX_QUESTION.search(question) and not reports and not (_WON.search(question) or _BALANCE.search(question)
                                                                    or _IMPLIED_WON.search(question))
                and (targets := (bool(_KEY_TARGET.search(question)), bool(_COIN_TARGET.search(question)))) != (False, False)):
            return _exchange_answer(*targets, sources, tier)
        if _TARGET_SPENDING.search(question) and re.search(r'bp|비피|[경조억]', question, re.I):
            return {'answer': '필요한 BP를 한 가지 금액으로 알려주세요. “50억 BP 필요한데 얼마 현질해야 해?”처럼 물어보세요.',
                    'sources': sources}
        return {'answer': '예산의 금액과 단위를 한 가지 알려주세요. “5,500 FC로 뭐 살까?”, “10만 MP로 뭐 살까?”, “3만 원이면 뭐 사?”처럼 적을 수 있어요.', 'sources': sources}
    unit, budget = parsed
    if exchange_cost and unit not in ('FC', 'KRW', 'CASH'):
        return {'answer': '이 상자의 교환 확률은 FC 또는 현금 예산으로 확인할 수 있어요. 예산을 알려주세요.', 'sources': sources}
    month = now.strftime('%Y-%m')
    prior_membership = previous.get('membership_purchases', {}) if previous.get('membership_month') == month else {}
    prior_counts = {**previous.get('purchases', {}), **prior_membership}
    request_context = {'budget': parsed}
    if cart_mode:
        requested_cash = _budget_won(reinvestment.payment_text(question)) if cart_request else None
        request_context = {'cart': previous.get('cart', {}),
                           'cart_cash': requested_cash or previous.get('cart_cash')}
    elif target:
        request_context = {'target_bp': target}
    if target_shops:
        request_context['target_shops'] = target_shops
    if pachinko_modes:
        request_context['pachinko_modes'] = pachinko_modes
    if rudolph:
        request_context['rudolph'] = True
    if exchange_cost:
        request_context['exchange_cost'] = exchange_cost
    if target_shops == ('pachinko',):
        request_context['ticket_rebate'] = ticket_rebate
    session = {'shop_context': {**request_context, 'purchases': previous.get('purchases', {}), 'membership': tier,
                                'membership_month': month, 'membership_purchases': prior_membership}}
    charged = unit in ('KRW', 'CASH')
    currency = 'FC' if charged else unit
    festa_progress = None
    if festa_active:
        if reported_progress is not None or 'black_festa_progress' in previous:
            session['shop_context']['black_festa_progress'] = prior_festa
        if currency == 'FC':
            festa_progress = prior_festa
    pachinko_only = target_shops == ('pachinko',)
    result = {'budget_unit': unit, 'budget_amount': budget, 'spend_unit': currency,
              **({'scope': 'pachinko'} if pachinko_only else {}),
              **({'budget_won': budget} if unit == 'KRW' else {}), 'checked_at': now.isoformat(timespec='seconds'),
              'guaranteed': None, 'expected': None, 'unpriced_count': 0, 'partial': False}
    try:
        products, partial, checked_at = active_products(now)
    except ShopMaintenance as error:
        return {**session, 'answer': str(error), 'sources': sources, 'shop_comparison': {**result, 'status': 'maintenance'}}
    except ShopSourceError as error:
        return {**session, 'answer': str(error), 'sources': sources, 'shop_comparison': {**result, 'status': 'unavailable'}}

    published = _published_sources()
    pc_catalog = (catalog_with_verified_products(published.get('ingame') or ingame_catalog(now), now)
                  if charged and not target_shops else {})
    pc_products = active_ingame_products(pc_catalog, now)
    if url := pc_catalog.get('notice_url'):
        sources.append({'title': '넥슨 유료화 상품 판매 공지', 'url': url})
    result['checked_at'] = checked_at
    retail = [p for p in products if p['currency'] == currency]
    discounts, membership_available = _available_discounts(tier, now) if charged else ([], True)
    if charged:
        result['membership'] = {'tier': tier, 'available': membership_available, 'url': MEMBERSHIP}
    catalog = retail + pc_products + discounts
    counts, error = apply_purchase_reports(catalog, prior_counts, reports)
    if error:
        return {**session, 'answer': error, 'sources': sources}
    member_ids = prior_membership.keys() | {str(p['id']) for p in discounts}
    session['shop_context']['purchases'] = {key: value for key, value in counts.items() if key not in member_ids}
    session['shop_context']['membership_purchases'] = {key: value for key, value in counts.items() if key in member_ids}
    history = []
    for index, product in enumerate(catalog):
        count = counts.get(str(product['id']), 0)
        if not count:
            continue
        remaining = max(0, product['limit'] - count) if product['limit'] is not None else None
        history.append({'name': product['name'], 'purchased': count, 'remaining': remaining})
        if remaining is not None:
            catalog[index] = {**product, 'limit': remaining}
    result['purchase_history'] = history
    pc_end = len(retail) + len(pc_products)
    retail, pc_products, discounts = catalog[:len(retail)], catalog[len(retail):pc_end], catalog[pc_end:]
    pc_candidates = [p for p in pc_products if p['price'] <= budget and _eligible_retail_product(p)]
    topups = []
    cash_rates = ()
    if charged:
        topups = _standard_topups(products) + [p for p in discounts if p['limit']]
        if not cart_mode and not pc_candidates and not any(product['price'] <= budget for product in topups):
            return {**session, 'answer': '이 예산에서 가격을 확인한 일반 FC 충전 상품이 없어요.', 'sources': sources,
                    'shop_comparison': {**result, 'status': 'no_topup', 'partial': partial}}
        cash_rates = _cash_rates(topups)
    funding = (_topups(topups, budget) if topups else [(0, 0, ())]) if charged else [(0, budget, ())]
    limit = funding[-1][1]
    if discounts:
        result['membership']['used'] = [{'fc': topups[i]['fc'], 'price': topups[i]['price'], 'url': shop_product_url(topups[i]['id'])}
                                        for i in funding[-1][2] if topups[i].get('membership_tier')]
    if cart_mode:
        package_catalog = retail + pc_products
        picks, error = reinvestment.request_items(question, package_catalog, _bp_amount) if cart_request else (previous['cart'], '')
        if picks:
            session['shop_context']['cart'] = picks
        plan = None
        if picks and not error:
            plan, error = reinvestment.cart_quote(package_catalog, picks, funding, topups, budget, festa_progress)
        cart = {'plan': plan, 'active': festa_progress is not None, 'progress': festa_progress, 'error': error,
                'requested_cash': session['shop_context']['cart_cash']}
        if not plan:
            cart['products'] = reinvestment.catalog_options(package_catalog)
            cart['items'] = picks or (previous.get('cart', {}) if '수정' in question else {})
        return {**session, 'answer': '', 'sources': sources, 'shop_comparison': {**result, 'status': 'ready', 'cart': cart}}
    candidates = []
    if not target_shops:
        eligible = [p for p in retail if _eligible_retail_product(p)]
        gross_limit = reinvestment.checkout_limit([(p, None) for p in eligible], [(p, None) for p in pc_candidates],
                                                   limit, budget, festa_progress)
        candidates = [p for p in eligible if p['price'] <= gross_limit]
    if not candidates and currency != 'FC':
        info = f'이 예산으로 살 수 있는 {currency} 가격 상품을 공식 웹 상점에서 확인하지 못했어요.'
        if currency == 'MC':
            info += ' FC 온라인 M 게임 내 상점의 MC 가격을 확인해 주세요.'
            sources.append({'title': '넥슨 FC·MC 사용 안내', 'url': PERIOD_GUIDE})
        return {**session, 'answer': info, 'sources': sources, 'shop_comparison': {**result, 'status': 'no_products', 'partial': partial}}
    states = published.get('events')
    events = (available_special_shops(now, float('inf') if exchange_cost else limit, published=states, kinds=target_shops,
                                      rudolph_only=rudolph and pachinko_only) if currency == 'FC' else [])
    if not exchange_cost and rudolph and pachinko_only and currency == 'FC' and not any(event[3] for event in events) and limit >= 990:
        return {**session, **_rudolph_box_answer(now, question)}
    pachinko_festa = None
    if pachinko_only and any(event[2] == RUDOLPH_URL and event[3] for event in events):
        if ticket_rebate and festa_active:
            pachinko_festa = prior_festa
            sources.append({'title': black_festa.TITLE, 'url': black_festa.URL})
        result['pachinko_settings'] = {'reset': RUDOLPH_RESET, 'reset_label': RUDOLPH_RESET_LABEL,
                                       'festa': pachinko_festa is not None,
                                       'festa_available': festa_active, 'progress': prior_festa}
    rewards, missing_odds = _reward_catalog(
        published, now, load_index=bool(candidates or pc_candidates or any(event[3] for event in events)),
        required_names={name for product in pc_candidates if product.get('terms_source') == 'user_ingame_screenshot'
                        for name, _ in product['components']})
    partial = partial or missing_odds
    if exchange_cost:
        rewards.prepare({item['name'] for kind, _, _, state, _ in events if kind == 'pachinko' and state
                         for item in (state.get('ChangeItemInfo') or ())
                         if item.get('coin') == exchange_cost and '상자' in item.get('name', '')})
        special = special_shop_plans(events, limit, rewards, topups=cash_rates, cash_budget=budget if cash_rates else None,
                                     cash_unit=unit, exchange_cost=exchange_cost)
        for event in special:
            matches = [box for box in event['exchange_boxes'] if box['cost'] == exchange_cost]
            if matches:
                sources.append({'title': event['label'], 'url': event['url']})
                return {**session, 'answer': '', 'sources': sources, 'shop_comparison': {
                    **result, 'status': 'ready', 'partial': partial, 'exchange_target': exchange_cost,
                    'special': [{**event, 'plan': None, 'exchange_boxes': matches}]}}
        return {**session, 'answer': f'현재 예산과 공식 교환 정보를 기준으로 코인 {exchange_cost}개 상자의 교환 확률을 확인하지 못했어요.',
                'sources': sources, 'shop_comparison': {**result, 'status': 'no_products', 'partial': True}}
    names = {name for p in candidates + pc_candidates for name, _ in (p['components'] or [(p['name'], 1)])}
    rewards.prepare(names | special_rewards(events))
    rated = [(p, _sum_rewards([(qty, rewards.item(name)) for name, qty in p['components']])
              if p['components'] else rewards.item(p['name'])) for p in candidates + pc_candidates]
    rated, game_rated = rated[:len(candidates)], rated[len(candidates):]
    if target:
        comparison = _target_comparison(rated, game_rated, topups, funding, budget, target, events, rewards,
                                        festa_progress=festa_progress, pachinko_modes=pachinko_modes,
                                        pachinko_festa=pachinko_festa)
        sources.extend([{'title': '넥슨 공식 보상 정보', 'url': ODDS}, *(
            {'title': event[1], 'url': event[2]} for event in events if event[3])])
        if any(plan['reused_fc'] for plan in comparison['reinvestment']):
            sources.append({'title': black_festa.TITLE, 'url': black_festa.URL})
        return {**session, 'answer': '', 'sources': sources, 'shop_comparison': {**result, 'status': 'ready',
                'partial': partial or any(reward.partial or reward.expected is None for _, reward in rated + game_rated),
                'target': comparison}}
    floor, pc_floor, floor_sources = _retail_plans(rated, game_rated, topups, funding, budget, currency, unit, estimate=False,
                                                     festa_progress=festa_progress)
    expected, pc_expected, expected_sources = _retail_plans(rated, game_rated, topups, funding, budget, currency, unit, estimate=True,
                                                                festa_progress=festa_progress)
    # A known immediate BP payment cannot stand in for unpriced probabilistic rewards.
    if expected and expected['expected_bp'] == expected['guaranteed_bp'] and any(
            reward.expected is None or reward.partial for _, reward in rated):
        expected, expected_sources = None, set()
    unpriced = [{'name': product['name'], 'url': shop_product_url(product['id'])}
                for product, reward in rated if reward.expected is None]
    frontiers = {} if currency == 'FC' and (rated or game_rated or len(events) > 1) else None
    special = special_shop_plans(events, limit, rewards, topups=cash_rates, cash_budget=budget if cash_rates else None,
                                 cash_unit=unit, purchase_frontiers=frontiers, pachinko_modes=pachinko_modes,
                                 pachinko_festa=pachinko_festa) if events else []
    checkout_plans = (_optimized_plans(rated, game_rated, funding, topups, budget, festa_progress, frontiers)
                      if currency == 'FC' else [])
    if best := _budget_recommendation(expected, pc_expected, special, checkout_plans, funding, unit):
        result['recommendation'] = best
        checkout = best.get('checkout') or {}
        checkout_names = ['패키지'] if checkout.get('steps') or checkout.get('pc_items') else []
        checkout_names.extend('열쇠 상점' if step['kind'] == 'keys' else '빠칭코' for step in checkout.get('ticket_steps', ()))
        label = best.get('label') or ' + '.join(checkout_names) or '계산된 구매 구성'
        session['shop_context']['budget_best'] = {
            **{key: best[key] for key in ('spent', 'paid_won', 'expected_bp')}, 'unit': unit, 'label': label,
            'basis': '확인한 보상 기준이며 실제 획득 BP는 달라질 수 있어요.',
        }
        if best.get('checkout', {}).get('reused_fc'):
            result['festa_progress'] = festa_progress
            sources.append({'title': black_festa.TITLE, 'url': black_festa.URL})
    if not candidates and not pc_candidates and not any(event['plan'] or event['exchange_boxes'] for event in special):
        missing = ('이 예산에서 구매할 수 있는 빠칭코 참여권이나 보상 정보를 확인하지 못했어요.' if pachinko_only else
                   f'이 예산에서 비교할 수 있는 {_MIN_RETAIL_FC:,} FC 이상 일반 상품이나 스페셜 상점 구성을 확인하지 못했어요.')
        return {**session, 'answer': missing,
                'sources': sources, 'shop_comparison': {**result, 'status': 'no_products', 'partial': partial}}
    partial = partial or any(reward.partial for _, reward in rated + game_rated)
    sources.extend({'title': event['label'], 'url': event['url']} for event in special
                   if event['plan'] or event['exchange_boxes'])
    if rewards.index and (expected or pc_expected or any(event['plan'] or event['exchange_boxes'] for event in special)):
        sources.append({'title': '넥슨 공식 보상 정보', 'url': ODDS})
    if any(event['plan'] for event in special) or any(url.startswith(DATACENTER) for url in floor_sources | expected_sources):
        sources.append({'title': '넥슨 데이터센터 기준가', 'url': DATACENTER + '/DataCenter/PlayerStat'})
    item_estimates = [{'name': p['name'], 'price': p['price'], 'url': shop_product_url(p['id']),
                       **({'price_fc': p['price']} if currency == 'FC' else {}),
                       'expected_bp': str(int(r.expected)), 'estimated': r.estimated, 'incomplete': r.partial}
                      for p, r in sorted(rated, key=lambda pair: pair[1].expected or 0, reverse=True) if r.expected and r.expected > 0]
    if pc_catalog:
        pc_valuations = {p['id']: reward for p, reward in game_rated}
        available_names = {item_key(p['name']) for p in pc_products}
        pc_items = []
        for product in pc_products:
            reward = pc_valuations.get(product['id'])
            pc_items.append({**{key: product[key] for key in ('name', 'price', 'limit', 'end', 'components', 'url')},
                             'reference_url': product.get('reference_url'), 'within_budget': product['price'] <= budget,
                             'terms_source': product.get('terms_source'), 'price_source': product.get('price_source'),
                             'expected_bp': str(int(reward.expected)) if reward and reward.expected is not None else None,
                             'incomplete': reward.partial if reward else False})
        result['ingame'] = {'notice_url': pc_catalog.get('notice_url'),
                            'pending': [name for name in pc_catalog.get('pending', []) if item_key(name) not in available_names],
                            'expected': pc_expected, 'guaranteed': pc_floor, 'items': pc_items}
    return {**session, 'answer': '', 'sources': sources, 'shop_comparison': {**result, 'status': 'ready', 'partial': partial,
            **({'retail_scope': 'web', 'retail_scope_url': _SHOP_POLICY} if not target_shops else {}),
            'spend_budget': limit, **({'fc_budget': limit} if currency == 'FC' else {}),
            'candidate_count': len(candidates), 'unpriced_count': len(unpriced), 'unpriced': unpriced,
            'item_estimates': item_estimates, 'guaranteed': floor, 'expected': expected, 'special': special}}
