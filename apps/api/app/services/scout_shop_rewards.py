"""Value official reward trees and player-card rewards for one shop calculation."""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
import re

from app.services.metadata_catalog import season_meta_map as _season_meta_map
from app.services.player_datacenter import BASE as DATACENTER, DatacenterError, card_price, is_bound_moment
from app.services.player_names import player_name_catalog
from app.services import scout_shop_black_festa as black_festa
from app.services.scout_shop_market import RankedMarket
from app.services.scout_shop_sources import ShopSourceError, item_key, probability_groups


_BP_CARD = re.compile(r'BP\s*카드\s*(.+?)(?:\s*BP)?$', re.I)
_BP_NUMBER = re.compile(r'(\d+(?:\.\d+)?)\s*(경|조|억|만|천)?')
_BP_UNITS = {'경': 10**16, '조': 10**12, '억': 10**8, '만': 10**4, '천': 1000, None: 1}
_CARD_NAME = re.compile(r'(?:(?P<season>[A-Z0-9_]+)\s+)?(?P<name>.+?)\s+(?P<grade>[1-9]|1[0-3])\s*강', re.I)
_TOLERANCE = Decimal('0.00000001')
_RANKED_REWARD = re.compile(r'기준가\s*TOP\s*\d+', re.I)
_ODDS_POOL = ThreadPoolExecutor(max_workers=10)


@dataclass(frozen=True)
class Reward:
    guaranteed: int = 0
    expected: Decimal | None = None
    sources: frozenset[str] = frozenset()
    estimated: bool = False
    partial: bool = False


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
        self._items: OrderedDict[tuple[str, str, tuple[str, ...]], Reward] = OrderedDict()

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
                self._items.clear()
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
            self._items.clear()

    def item(self, name: str, rating: str = '', parents: tuple[str, ...] = ()) -> Reward:
        key = name, rating, parents
        if key in self._items:
            self._items.move_to_end(key)
            return self._items[key]
        reward = self._resolve(name, rating, parents)
        self._items[key] = reward
        if len(self._items) > 128:
            self._items.popitem(last=False)
        return reward

    def _resolve(self, name: str, rating: str, parents: tuple[str, ...]) -> Reward:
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
