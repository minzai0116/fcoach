from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from functools import lru_cache, partial
from math import ceil, comb
from random import Random

import requests

from app.services.scout_shop_sources import KST, SHOP, ShopSourceError, item_key, probability_groups
from app.services.cache import CacheClient
from app.services.scout_shop_exchange import ExchangeBox, exchange_quotes


_CACHE = CacheClient()
_KEY_URL = SHOP + 'Events/261126/PremiumKeyBox'
_SSS_URL = SHOP + 'Events/261105/TheOnlySSS'
RUDOLPH_URL = SHOP + 'Events/261203/TheOnlySSS'
RUDOLPH_LABEL = '루돌프의 비밀 상점'
RUDOLPH_FAQ = 'https://cs.nexon.com/helpBoard/popuphelpview/35257'
RUDOLPH_BOXES = ('황금 리본 상자', '은빛 리본 상자', '[선수팩 80%] 루돌프 상자', '[11강 or BP] 반반 상자')
_TOKEN = '_dpvmTldhsfkdls_xhfptm'
_BOARD_SIZE = 49
_SSS_SIZES, _SSS_COINS = (1, 2, 6, 10, 30), (15, 5, 3, 2, 1)
_BONUS_COINS = (_SSS_COINS[2], _SSS_COINS[1], _SSS_COINS[0])  # S, SS, SSS
_KEY_TRIALS = 16_000
_KEY_BOOST = (2, 3, 2, 3, 2, 3, 2, 5)
_KEY_BOX = 'DERBY 프리미엄 열쇠 상자'
_KEY_COPIER = '열쇠복사기 (열쇠 상점)'
_KEY_CASHOUT = '[열쇠 1개] 행운의 BP 카드 (400만~1200만)'
_KEY_EXCHANGES = (
    (20, '[열쇠 20개][선수팩 70%] 베이직 세컨드 찬스 드로우 상자 (11.26)'),
    (60, '[열쇠 60개][선수팩 70%] 세컨드 찬스 드로우 상자 (11.26)'),
    (120, '[열쇠 120개] 더블드로우 상자 (11.26)'),
    (360, '[열쇠 360개][선수팩 70%] 프리미엄 세컨드 찬스 드로우 상자 (11.26)'),
    (800, '[열쇠 800개] 프리미엄 더블드로우 상자 (11.26)'),
)
_KEY_SECOND_CHANCE = {20: (5, '[치얼업 열쇠 20개] BP 카드 5억'),
                      60: (15, '[치얼업 열쇠 60개] BP 카드 18억'),
                      360: (90, '[치얼업 열쇠 360개] BP 카드 113억')}
_SSS_B = '[스페셜B] 행운의 BP 카드 (3000만~7000만)'
_RUDOLPH_B = '[스페셜B] 행운의 BP 카드 (5000만~1억)'


@dataclass(frozen=True)
class Bundle:
    name: str
    fc: int
    tickets: int
    limit: int | None = None


_KEY_BUNDLES = (
    Bundle('특별할인 열쇠 상자 1개', 1590, 1, 2),
    Bundle('열쇠 상자 4개 묶음', 7000, 4),
    Bundle('열쇠 상자 9개 묶음', 14900, 9),
)
_NORMAL_BUNDLES = (Bundle('일반 게임 참여권 1개', 990, 1), Bundle('일반 게임 참여권 5개 묶음', 4950, 5))
_SSS_BUNDLES = (
    Bundle('특별할인 스페셜 참여권 1개', 1900, 1, 10),
    Bundle('스페셜 참여권 1개', 2100, 1),
    Bundle('스페셜 참여권 4개 묶음', 7500, 4),
    Bundle('스페셜 참여권 8개 묶음', 14900, 8),
)


def _event_state(url: str, endpoint: str) -> dict | None:
    cache_key = 'scout-shop:special:v1:' + url
    if (cached := _CACHE.get_json(cache_key)) is not None:
        return cached
    try:
        with requests.Session() as session:
            page = session.get(url, timeout=(2, 5), allow_redirects=False)
            token = session.cookies.get(_TOKEN)
            if page.status_code != 200 or not token:
                return None
            reply = session.post(url.rsplit('/', 1)[0] + '/' + endpoint,
                                 data={'strMethod': 'Init', '__RequestVerificationToken': token},
                                 headers={'X-Requested-With': 'XMLHttpRequest', 'Referer': url},
                                 timeout=(2, 5), allow_redirects=False)
            data = reply.json()
        state = data.get('ResultData')
        if reply.status_code != 200 or data.get('ResultCode') != 1 or not isinstance(state, dict):
            return None
    except (requests.RequestException, ValueError):
        return None
    # Retain only public rules and flags. The source also includes a recent winners feed.
    public = {key: state[key] for key in ('IsBeforeEvent', 'IsEndEventJoin', 'IsEndEventItem', 'IsEndTicket',
                                          'SSS_ItemsList_1', 'SSS_ItemsList_2', 'ChangeItemInfo') if key in state}
    if isinstance(state.get('BoxKeyInfo'), dict):
        public['initial_gauge'] = state['BoxKeyInfo'].get('boostgage')
    _CACHE.set_json(cache_key, public, ttl_sec=180)
    return public


def _ticket_options(bundles: tuple[Bundle, ...], budget: int) -> dict[int, tuple[int, tuple[int, ...]]]:
    best_bundle = max(bundles, key=lambda item: item.tickets / item.fc)
    maximum = budget * best_bundle.tickets // best_bundle.fc
    plans = {0: (0, (0,) * len(bundles))}
    for index, bundle in enumerate(bundles):
        chunks = (1,) * bundle.limit if bundle.limit else (1,)
        for _ in chunks:
            counts = range(maximum + 1) if bundle.limit is None else range(maximum, -1, -1)
            for count in counts:
                if count not in plans:
                    continue
                price, quantities = plans[count]
                total, target = price + bundle.fc, count + bundle.tickets
                if total > budget or target in plans and plans[target][0] <= total:
                    continue
                plans[target] = total, (*quantities[:index], quantities[index] + 1, *quantities[index + 1:])
    return plans


def _bundle_lines(bundles, plan):
    return [{'name': b.name, 'quantity': count, 'unit_fc': b.fc}
            for b, count in zip(bundles, plan[1]) if count]


@lru_cache(maxsize=16)
def _ticket_costs(bundles: tuple[Bundle, ...], maximum: int) -> tuple[int, ...]:
    repeatable = [(-(-maximum // b.tickets) * b.fc) for b in bundles if b.limit is None]
    options = _ticket_options(bundles, min(repeatable))
    costs = [0] * (maximum + 1)
    cheapest = float('inf')
    for count in range(max(options), 0, -1):
        if count in options:
            cheapest = min(cheapest, options[count][0])
        if count <= maximum:
            costs[count] = int(cheapest)
    return tuple(costs)


def _exchange_table(limit: int, choices: list[tuple[int, float, int | None]]) -> list[float]:
    values = [0.0] * (limit + 1)
    for cost, value, cap in choices:
        for _ in range(cap or 1):
            balances = range(cost, limit + 1) if cap is None else range(limit, cost - 1, -1)
            for balance in balances:
                values[balance] = max(values[balance], value + values[balance - cost])
    return values


def _key_counts(boxes: int, distribution: list[tuple[int, float]], gauge: int,
                prefixes: dict[int, Counter[int]] | None = None) -> Counter[int]:
    generator = Random()
    seeds = Random(261126)
    cut1, cut2, cut3 = [sum(p for _, p in distribution[:n]) for n in (1, 2, 3)]
    random = generator.random
    totals: Counter[int] = Counter()
    for _ in range(_KEY_TRIALS):
        # Give each trial the same draws at every budget so the two quote directions agree.
        generator.seed(seeds.getrandbits(64))
        keys, current, boost_index = 0, gauge, 0
        for index in range(1, boxes + 1):
            draw = random()
            amount = 1 if draw < cut1 else 3 if draw < cut2 else 20 if draw < cut3 else 800
            if current == 11:
                keys += amount * _KEY_BOOST[boost_index]
                boost_index = (boost_index + 1) % len(_KEY_BOOST)
                current = 4 if amount == 1 else 1 if amount == 3 else 0
            else:
                keys += amount
                current += 1
            if prefixes is not None and (histogram := prefixes.get(index)) is not None:
                histogram[keys] += 1
        totals[keys] += 1
    return totals


@lru_cache(maxsize=8)
def _key_first_hits(chances: tuple[float, ...], gauge: int, targets: tuple[int, ...], trials: int) -> dict[int, tuple[float, ...]]:
    random = Random(261126).random
    cut1, cut2, cut3 = chances[0], sum(chances[:2]), sum(chances[:3])
    hits = [[0] * (cost + 1) for cost in targets]
    for _ in range(trials):
        keys, current, boost, boxes, tier = 0, gauge, 0, 0, 0
        while tier < len(targets):
            draw = random()
            amount = 1 if draw < cut1 else 3 if draw < cut2 else 20 if draw < cut3 else 800
            boxes += 1
            if current == 11:
                keys += amount * _KEY_BOOST[boost]
                boost = (boost + 1) % len(_KEY_BOOST)
                current = 4 if amount == 1 else 1 if amount == 3 else 0
            else:
                keys += amount
                current += 1
            while tier < len(targets) and keys >= targets[tier]:
                hits[tier][boxes] += 1
                tier += 1
    return {cost: tuple(count / trials for count in row) for cost, row in zip(targets, hits)}


def _key_exchange_rewards(rewards) -> tuple[list[ExchangeBox], list, list]:
    boxes = []
    double_draws = []
    second_chances = []
    copier_rows, *_ = rewards.tables.get(item_key(_KEY_COPIER)) or ((),)
    copier = [(float(row['name'].split()[0]), float(row['probability']))
              for row in copier_rows if row['name'].endswith(' 배')]
    if any(not 1 <= rate <= 4 for rate, _ in copier) or abs(sum(p for _, p in copier) - 1) > 1e-8:
        copier = []
    for cost, name in _KEY_EXCHANGES:
        tables = rewards.tables.get(item_key(name))
        rows = tables[0] if tables and len(tables) == 1 else []
        chances = [float(row['probability']) for row in rows]
        if abs(sum(chances) - 1) > 1e-8:
            boxes.append(ExchangeBox(name, cost, None, True))
            continue
        items = [rewards.item(row['name']) for row in rows]
        values = [float(item.expected or 0) * row['quantity'] for item, row in zip(items, rows)]
        partial = any(item.expected is None or item.partial for item in items)
        known = any(item.expected is not None for item in items)
        expected = sum(p * value for p, value in zip(chances, values))
        if cost not in _KEY_SECOND_CHANCE:
            # The official table gives the marginal distribution for each offered reward.
            expected = sum(p * q * max(a, b) for p, a in zip(chances, values) for q, b in zip(chances, values))
            copy_cost = cost // 4
            double_draws.append((cost, expected, copy_cost, [(round(copy_cost * rate) - copy_cost, p) for rate, p in copier]))
        elif len(rows) == 3 and '행운의 BP 카드' in rows[2]['name']:
            fee, cheer = _KEY_SECOND_CHANCE[cost]
            a, b, c = values
            p, q, r = chances
            second_chances.append((cost, fee, p * a + q * b, r, b, c, float(rewards.item(cheer).expected or 0)))
        boxes.append(ExchangeBox(name, cost, expected if known else None, partial))
    return boxes, double_draws, second_chances


def _key_exchange_values(maximum: int, base: float, double_draws: list, second_chances: list) -> list[float]:
    double_draws = [row for row in double_draws if row[0] <= maximum]
    second_chances = [row for row in second_chances if row[0] <= maximum]
    # One ternary digit per shop tracks its two remaining Cheer Up choices.
    tiers = 3 ** len(second_chances)
    states = [[0.0] * (maximum + 1) for _ in range(tiers)]
    tiers_available = [(row, 3**i) for i, row in enumerate(second_chances)]
    for state_index, values in enumerate(states):
        for keys in range(1, maximum + 1):
            best = base + values[keys - 1]
            for cost, reward, fee, copies in double_draws:
                if keys >= cost:
                    balance = keys - cost
                    continuation = values[balance]
                    if copies and balance >= fee:
                        continuation = max(continuation, sum(p * values[balance + gain] for gain, p in copies))
                    best = max(best, reward + continuation)
            for (cost, fee, ab, p, b, c, cheer), digit in tiers_available:
                if keys < cost:
                    continue
                balance = keys - cost
                remaining = values[balance]
                fallback = c + remaining
                if balance >= fee:
                    fallback = max(fallback, b + values[balance - fee])
                if state_index // digit % 3:
                    fallback = max(fallback, cheer + states[state_index - digit][balance])
                best = max(best, ab + (1 - p) * remaining + p * fallback)
            values[keys] = best
    return states[-1]


def _key_plan(state: dict, allowance: int | None, rewards, *, topups=(), cash_budget=None, cash_unit='KRW',
              target_bp: int | None = None, purchase_frontier: list | None = None) -> dict | None:
    odds = rewards.index.get(item_key(_KEY_BOX))
    gauge = state.get('initial_gauge')
    if not odds or type(gauge) is not int or not 0 <= gauge <= 11:
        return None
    try:
        rows, = rewards.tables.get(item_key(_KEY_BOX)) or probability_groups(odds, _KEY_BOX)
        distribution = sorted((r['quantity'], float(r['probability'])) for r in rows)
    except (ShopSourceError, ValueError):
        return None
    if [count for count, _ in distribution] != [1, 3, 20, 800] or abs(sum(p for _, p in distribution) - 1) > 1e-8:
        return None
    exchange_boxes, double_draws, second_chances = _key_exchange_rewards(rewards)
    exchange = {}
    if target_bp is None:
        targets = tuple(box.cost for box in exchange_boxes)
        first_hits = _key_first_hits(tuple(p for _, p in distribution), gauge, targets, _KEY_TRIALS)
        quotes = exchange_quotes(exchange_boxes, first_hits, _ticket_costs(_KEY_BUNDLES, max(targets)), allowance, topups, cash_budget, cash_unit=cash_unit)
        exchange = {'exchange_boxes': quotes, 'exchange_note': '보유 열쇠 0개와 기본 게이지에서 한 종류의 상자를 모으는 추정치예요. '
                    '상자 1개 값에는 유료 재도전과 치얼업을 포함하지 않았어요.'}
    if allowance is None or (cashout := rewards.item(_KEY_CASHOUT)).expected is None:
        return exchange
    options = _ticket_options(_KEY_BUNDLES, allowance)
    boxes = max(options)
    if not boxes:
        return exchange
    prefixes = ({count: Counter() for count in options if 0 < count < boxes}
                if target_bp is not None or purchase_frontier is not None else None)
    totals = _key_counts(boxes, distribution, gauge, prefixes)
    base = float(cashout.expected)
    best = _key_exchange_values(max(totals), base, double_draws, second_chances)
    if prefixes is not None:
        prefixes[boxes] = totals
        high = 0
        lead = None
        for count in sorted(prefixes, key=lambda count: (options[count][0], -count)):
            histogram = prefixes[count]
            points = round(sum(best[keys] * n for keys, n in histogram.items()) / _KEY_TRIALS)
            if points <= high:
                continue
            high = points
            if purchase_frontier is not None:
                purchase_frontier.append((options[count][0], points, _key_purchase(options[count], points, histogram, base)))
            if lead is None and target_bp is not None and points >= target_bp:
                lead = count
                if purchase_frontier is None:
                    break
        if lead is not None:
            boxes, totals = lead, prefixes[lead]
    expected = round(sum(best[keys] * n for keys, n in totals.items()) / _KEY_TRIALS)
    return {**exchange, **_key_purchase(options[boxes], expected, totals, base)}


def _key_purchase(option, expected, totals, base):
    expected_keys = sum(keys * n for keys, n in totals.items()) / _KEY_TRIALS
    return {'spent_fc': option[0], 'items': _bundle_lines(_KEY_BUNDLES, option),
            'expected_bp': str(expected), 'estimated': True, 'incomplete': True,
            'details': [{'label': '열쇠 획득', 'text': f'평균 {expected_keys:,.1f}개 · 스페셜 부스트 포함'},
                        {'label': '열쇠 교환으로 늘어난 기댓값', 'bp': str(round(max(0, expected - expected_keys * base)))}],
            'note': '새 계정 게이지에서 시작해 잔여 열쇠 BP, 치얼업, 보상 업그레이드와 복사기를 계산했어요. 더블 드로우의 두 보상은 독립 추첨으로 가정했어요.'}


def _coin_distribution(coins, sizes) -> list[dict[int, float]]:
    distributions = [Counter({0: 1})] + [Counter() for _ in range(_BOARD_SIZE)]
    size_so_far = 0
    for amount, count in zip(coins, sizes):
        for _ in range(count):
            size_so_far += 1
            for selected in range(size_so_far, 0, -1):
                for balance, ways in distributions[selected - 1].items():
                    distributions[selected][balance + amount] += ways
    return [{balance: ways / comb(_BOARD_SIZE, n) for balance, ways in row.items()}
            for n, row in enumerate(distributions)]


def _pachinko_draws(tickets: int) -> int:
    return tickets + max(0, tickets - 1) // (_BOARD_SIZE - 1)


@lru_cache(maxsize=32)
def _board_coin_policy(policy: int) -> tuple[tuple[int, ...], int, list[dict[int, float]]]:
    amounts = tuple(amount if policy & (1 << index) else 0 for index, amount in enumerate(_SSS_COINS))
    return amounts, sum(amount * size for amount, size in zip(amounts, _SSS_SIZES)), _coin_distribution(amounts, _SSS_SIZES)


@lru_cache(maxsize=8)
def _coin_first_hits(targets: tuple[int, ...], bonus_coins: int = 0) -> dict[int, tuple[float, ...]]:
    _, per_board, board = _board_coin_policy((1 << len(_SSS_SIZES)) - 1)
    result = {}
    for target in targets:
        maximum = (-(-target // per_board)) * _BOARD_SIZE
        hits = [0.0]
        previous = 0.0
        for tickets in range(1, maximum + 1):
            draws = _pachinko_draws(tickets)
            full, remaining = divmod(draws, _BOARD_SIZE)
            needed = target - full * per_board - (draws // 7) * bonus_coins
            reached = min(1.0, sum(p for coins, p in board[remaining].items() if coins >= needed)) if needed > 0 else 1.0
            hits.append(max(0.0, reached - previous))
            previous = max(previous, reached)
            if previous >= 1 - 1e-12:
                break
        result[target] = tuple(hits)
    return result


def _sss_returns(maximum: int, values: list[float], choices: list[tuple[int, float, int | None]],
                 bonus: float) -> list[tuple[float, float, float, float]]:
    sizes, coins = _SSS_SIZES, _SSS_COINS
    max_draws = _pachinko_draws(maximum)
    per_board = sum(c * n for c, n in zip(coins, sizes))
    exchanges = _exchange_table((max_draws // _BOARD_SIZE + 1) * per_board, choices)
    best = [(0.0, 0.0, 0.0, 0.0)] * (maximum + 1)
    for policy in range(1 << len(sizes)):
        coin_amounts, coins_per_board, distribution = _board_coin_policy(policy)
        bp_per_draw = sum(value * n for value, n, coin in zip(values, sizes, coin_amounts) if not coin) / _BOARD_SIZE
        for tickets in range(1, maximum + 1):
            draws = _pachinko_draws(tickets)
            boards, remainder = divmod(draws, _BOARD_SIZE)
            initial = boards * coins_per_board
            exchange = sum(weight * exchanges[initial + amount] for amount, weight in distribution[remainder].items())
            average_coins = draws * coins_per_board / _BOARD_SIZE
            direct = draws * bp_per_draw
            if direct + exchange > best[tickets][0] + best[tickets][1]:
                best[tickets] = direct, exchange, average_coins, draws // 7 * bonus
    return best


def _sss_bonus_comparison(chosen: tuple, normal_per_draw: float, values: list[float],
                          exchanges: list[tuple[int, float, int | None]], boxes: list[ExchangeBox]) -> dict | None:
    _, item_total, _, _, _, normal_draws, special_draws, _, _, _, ss, sss = chosen
    bonuses = special_draws // 7
    if not bonuses:
        return None
    base_coins, ss_coins, sss_coins = _BONUS_COINS
    extra = (bonuses - ss - sss) * base_coins + ss * ss_coins + sss * sss_coins
    full, remainder = divmod(special_draws, _BOARD_SIZE)
    _, full_coins, _ = _board_coin_policy((1 << len(_SSS_SIZES)) - 1)
    coin_values = _exchange_table((full + 1) * full_coins + extra, exchanges)
    best = {offset: (-1.0, 0, {}) for offset in (0, extra)}
    for policy in range(1 << len(_SSS_SIZES)):
        amounts, per_board, board = _board_coin_policy(policy)
        bp_per_draw = sum(value * count for value, count, coins in zip(values, _SSS_SIZES, amounts)
                          if not coins) / _BOARD_SIZE
        for offset in best:
            start = full * per_board + offset
            remaining = board[remainder]
            exchange = sum(chance * coin_values[start + coins] for coins, chance in remaining.items())
            total = special_draws * bp_per_draw + exchange
            if total > best[offset][0]:
                best[offset] = total, start, remaining
    chances = []
    for box in boxes:
        item_pct, coin_pct = [round(100 * min(1.0, sum(p for count, p in remaining.items() if start + count >= box.cost)), 2)
                             for _, start, remaining in best.values()]
        chances.append({'name': box.name, 'cost': box.cost, 'item_pct': item_pct, 'coin_pct': coin_pct})
    coin_total = normal_draws * normal_per_draw + best[extra][0]
    return {'item_expected_bp': str(round(item_total)), 'coin_expected_bp': str(round(coin_total)),
            'coins': extra, 'exchange_chances': chances}


def _best_items(rewards, pool) -> dict[str, float]:
    by_grade = {}
    for row in pool:
        value = rewards.item(row['name']).expected
        if value is not None:
            by_grade[row['grade']] = max(by_grade.get(row['grade'], 0), float(value) * row['cnt'])
    return by_grade


def _sss_plan(state: dict, allowance: int | None, rewards, *, topups=(), cash_budget=None, cash_unit='KRW', target_bp: int | None = None,
              purchase_frontier: list | None = None, floor_name: str = _SSS_B, fixed_lower_grades: bool = False,
              excluded: str = '붕어빵 틀은 제외했어요.', modes: tuple[str, ...] = ('normal', 'special', 'mixed'),
              compare_bonus: bool = False) -> dict | None:
    try:
        variants = []
        exchange_boxes = []
        for reward in state['ChangeItemInfo']:
            name, coin, item_count = reward['name'], reward['coin'], reward['itemcnt']
            if coin <= 0 or '쿠폰' in name:
                continue
            item = rewards.item(name)
            cap = reward['limit'] or None
            if item.expected is not None:
                variants.append((coin, float(item.expected) * item_count, cap))
            if '상자' in name:
                exchange_boxes.append(ExchangeBox(name, coin, float(item.expected) if item.expected is not None else None,
                                                  item.expected is None or item.partial, item_count, cap))
    except (KeyError, TypeError, ValueError):
        return None
    exchange_info = {'exchange_note': '보유 코인 0개부터 스페셜 칸마다 아이템 대신 코인을 받아 상자 1회 교환을 노리는 기준이에요.'}
    if target_bp is None:
        targets = tuple(sorted({box.cost for box in exchange_boxes}))
        hits = _coin_first_hits(targets)
        costs = _ticket_costs(_SSS_BUNDLES, max(map(len, hits.values()), default=1) - 1)
        quotes = exchange_quotes(exchange_boxes, hits, costs, allowance, topups, cash_budget, cash_unit=cash_unit)
        if compare_bonus and quotes:
            bonus_hits = _coin_first_hits(targets, _BONUS_COINS[0])
            coin_quotes = exchange_quotes(exchange_boxes, bonus_hits, costs, allowance, topups, cash_budget, cash_unit=cash_unit)
            for item, coin in zip(quotes, coin_quotes):
                item['coin_bonus_quote'] = {key: coin[key] for key in ('reach_pct', 'budget_50', 'budget_90') if key in coin}
            exchange_info['exchange_note'] += ' 스페셜 참여권만 사고, 기본 S 보너스를 아이템 또는 코인 3개로 받을 때를 비교했어요.'
        exchange_info['exchange_boxes'] = quotes
    if allowance is None:
        return exchange_info
    normal_options = _ticket_options(_NORMAL_BUNDLES, allowance if 'normal' in modes or 'mixed' in modes else 0)
    special_options = _ticket_options(_SSS_BUNDLES, allowance if 'special' in modes or 'mixed' in modes else 0)
    if not (max(normal_options) or max(special_options)):
        return exchange_info
    try:
        normal = _best_items(rewards, state['SSS_ItemsList_1'])
        special = _best_items(rewards, state['SSS_ItemsList_2'])
        floor = rewards.item(floor_name).expected
        normal_per_draw = (9 * normal['SSS'] + 40 * normal['A']) / _BOARD_SIZE
        items = [special[grade] for grade in ('SSS', 'SS', 'S', 'A')] + [float(floor)]
        if fixed_lower_grades:
            # Rudolph splits S and A equally between a player pack and a BP card.
            for index, grade in ((2, 'S'), (3, 'A')):
                choices = [float(rewards.item(row['name']).expected) * row['cnt']
                           for row in state['SSS_ItemsList_2'] if row['grade'] == grade]
                if len(choices) != 2:
                    return exchange_info
                items[index] = sum(choices) / 2
    except (KeyError, TypeError, ValueError):
        return exchange_info
    bonus_reward, upgraded_reward, sss_reward = special['S'], special['SS'], special['SSS']
    returns = _sss_returns(max(special_options), items, variants, bonus_reward)
    ticket_strategies = {}
    for bought in special_options:
        strategies = []
        for upgrades in range(bought // 4 + 1):
            games = bought - 4 * upgrades
            draws = _pachinko_draws(games)
            available_bonuses = draws // 7
            if upgrades > available_bonuses:
                break
            direct, exchange, coins, bonus = returns[games]
            bonus += upgrades * (sss_reward - bonus_reward)
            strategies.append((draws, upgrades, direct, exchange, coins, bonus))
        ticket_strategies[bought] = strategies
    best = {}
    by_cost = {} if purchase_frontier is not None else None
    for normal_count, normal_plan in normal_options.items():
        normal_draws = _pachinko_draws(normal_count)
        special_choices = special_options.items() if not normal_count or 'mixed' in modes else ((0, special_options[0]),)
        for special_count, special_plan in special_choices:
            mode = 'mixed' if normal_count and special_count else 'normal' if normal_count else 'special'
            if mode not in modes or not (normal_count or special_count) or (cost := normal_plan[0] + special_plan[0]) > allowance:
                continue
            for draws, sss_upgrades, direct, exchange, coins, initial_bonus in ticket_strategies[special_count]:
                upgrade_value = upgraded_reward - bonus_reward
                max_upgrades = min((allowance - cost) // 1400, draws // 7 - sss_upgrades) if upgrade_value > 0 else 0
                points = normal_draws * normal_per_draw + direct + exchange + initial_bonus
                if target_bp is not None and max_upgrades and round(points + max_upgrades * upgrade_value) >= target_bp:
                    upgrades = min(max_upgrades, max(0, ceil((target_bp - 0.5 - points) / upgrade_value)))
                    if round(points + upgrades * upgrade_value) < target_bp:
                        upgrades += 1
                else:
                    upgrades = max_upgrades
                choices = range(max_upgrades + 1) if by_cost is not None else (upgrades,)
                for count in choices:
                    total_cost = cost + count * 1400
                    total = points + count * upgrade_value
                    if total <= 0:
                        continue
                    score = _shop_plan_score(total, total_cost, target_bp)
                    record = (score, total, total_cost, normal_plan, special_plan, normal_draws,
                              draws, exchange, coins, initial_bonus + count * upgrade_value, count, sss_upgrades)
                    if mode not in best or score > best[mode][0]:
                        best[mode] = record
                    if by_cost is not None and (total_cost not in by_cost or total > by_cost[total_cost][1][1]):
                        by_cost[total_cost] = mode, record
    if by_cost:
        highest = 0
        for cost, (mode, record) in sorted(by_cost.items()):
            value = round(record[1])
            if value > highest:
                purchase_frontier.append((cost, value, _sss_purchase_plan(mode, record)))
                highest = value
    if not best:
        return exchange_info

    strategies = [_sss_purchase_plan(mode, best[mode]) for mode in ('normal', 'special', 'mixed') if mode in best]
    if compare_bonus and target_bp is None:
        for plan in strategies:
            comparison = _sss_bonus_comparison(best[plan['strategy']], normal_per_draw, items, variants, exchange_boxes)
            if comparison:
                plan['bonus_comparison'] = comparison
    leading = max(strategies, key=lambda plan: best[plan['strategy']][0])
    return {**exchange_info, **leading, 'strategies': strategies,
            'exchange_note': exchange_info['exchange_note'] + ' 구매 구성의 기대 BP와 교환 확률은 각각 따로 계산했어요.',
            'note': '49칸을 채운 뒤 새 판을 여는 기준이에요. 아이템과 코인 중 하나를 고르고, 코인 교환 한도와 7회 보상, SS·SSS 업그레이드를 계산했어요. ' + excluded}


def _shop_plan_score(value: float, cost: int, target: int | None) -> tuple:
    if target is not None and round(value) >= target:
        return True, -cost, value
    return False, value, -cost


def _sss_purchase_plan(mode: str, chosen: tuple) -> dict:
    _, total, total_cost, normal_plan, special_plan, normal_draws, special_draws, exchange, coins, bonus, upgrades, sss_upgrades = chosen
    lines = _bundle_lines(_NORMAL_BUNDLES, normal_plan) + _bundle_lines(_SSS_BUNDLES, special_plan)
    if upgrades:
        lines.append({'name': '7회 보너스 SS 업그레이드', 'quantity': upgrades, 'unit_fc': 1400})
    if sss_upgrades:
        lines.append({'name': '7회 보너스 SSS 업그레이드 · 구매한 스페셜 참여권 4개 사용', 'quantity': sss_upgrades})
    return {'strategy': mode, 'spent_fc': total_cost, 'items': lines, 'expected_bp': str(round(total)),
            'normal_draws': normal_draws, 'special_draws': special_draws,
            'estimated': True, 'incomplete': True,
            'details': [{'label': '개봉', 'text': f'일반 {normal_draws}회 · 스페셜 {special_draws}회'},
                        {'label': '프리미엄 코인 교환', 'text': f'평균 {coins:,.1f}개 획득', 'bp': str(round(exchange))},
                        {'label': '7회 누적 보상', 'text': f'{special_draws // 7:,}회', 'bp': str(round(bonus))}]}


def available_special_shops(now: datetime, allowance: int, *, published: dict | None = None,
                            rudolph_only: bool = False, kinds: tuple[str, ...] = ()) -> list:
    events = (
        ('keys', '열쇠 상점', _KEY_URL, 'AjaxInfoForKey', (11, 26), (12, 31), 1590, _key_plan),
        ('pachinko', RUDOLPH_LABEL, RUDOLPH_URL, 'AjaxInfo', (12, 3), (12, 31), 990,
         partial(_sss_plan, floor_name=_RUDOLPH_B, fixed_lower_grades=True, compare_bonus=True,
                 excluded='코인 복사기, 쓸돌 적립, 기초 훈련 교재는 기대 BP에서 제외했어요.')),
        ('pachinko', '빠칭코', _SSS_URL, 'AjaxInfo', (11, 5), (12, 4), 990, _sss_plan),
    )
    available = []
    for kind, label, url, endpoint, start, end, minimum, plan in events:
        if not datetime(2026, *start, tzinfo=KST) <= now < datetime(2026, *end, tzinfo=KST) or allowance < minimum:
            continue
        if (kinds and kind not in kinds) or (rudolph_only and url != RUDOLPH_URL) or any(event[0] == kind for event in available):
            continue
        cached = (published or {}).get(url)
        if cached is None and url != RUDOLPH_URL:
            cached = (published or {}).get(kind)
        state = cached if cached is not None else _event_state(url, endpoint)
        if not state and url == RUDOLPH_URL and not rudolph_only:
            continue
        if state and any(state.get(key) for key in ('IsBeforeEvent', 'IsEndEventJoin', 'IsEndEventItem', 'IsEndTicket')):
            continue
        available.append((kind, label, url, state, plan))
    return available


def special_rewards(events: list) -> set[str]:
    names = set()
    for kind, _, url, state, _ in events:
        if not state:
            continue
        if kind == 'keys':
            names.update((_KEY_BOX, _KEY_CASHOUT, _KEY_COPIER, *(item for _, item in _KEY_EXCHANGES)))
        else:
            names.add(_RUDOLPH_B if url == RUDOLPH_URL else _SSS_B)
            names.update(item['name'] for key in ('SSS_ItemsList_1', 'SSS_ItemsList_2', 'ChangeItemInfo')
                         for item in state.get(key) or () if isinstance(item, dict) and isinstance(item.get('name'), str))
    return names


def special_shop_plans(events: list, allowance: int | None, rewards, *, topups=(), cash_budget=None, cash_unit='KRW',
                       target_bp: int | None = None, purchase_frontiers: dict | None = None,
                       pachinko_modes: tuple[str, ...] = ()) -> list[dict]:
    results = []
    for kind, label, url, state, plan in events:
        extra = {'purchase_frontier': purchase_frontiers.setdefault(kind, [])} if purchase_frontiers is not None else {}
        if kind == 'pachinko' and pachinko_modes:
            extra['modes'] = pachinko_modes
        if not state:
            computed = {}
        elif target_bp is not None:
            computed = plan(state, allowance, rewards, target_bp=target_bp, **extra) or {}
        else:
            computed = plan(state, allowance, rewards, topups=topups, cash_budget=cash_budget, cash_unit=cash_unit, **extra) or {}
        boxes = computed.pop('exchange_boxes', [])
        note = computed.pop('exchange_note', None)
        results.append({'kind': kind, 'label': label, 'url': url, 'plan': computed or None,
                        'exchange_boxes': boxes, 'exchange_note': note,
                        **({'bonus_rules_url': RUDOLPH_FAQ} if url == RUDOLPH_URL else {})})
    return results
