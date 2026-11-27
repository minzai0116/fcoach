from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from math import comb
from random import Random

import requests

from app.services.scout_shop_sources import KST, SHOP, ShopSourceError, item_key, probability_groups
from app.services.cache import CacheClient


_CACHE = CacheClient()
_KEY_URL = SHOP + 'Events/261126/PremiumKeyBox'
_SSS_URL = SHOP + 'Events/261105/TheOnlySSS'
_TOKEN = '_dpvmTldhsfkdls_xhfptm'
_BOARD_SIZE = 49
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


def _exchange_table(limit: int, choices: list[tuple[int, float, int | None]]) -> list[float]:
    values = [0.0] * (limit + 1)
    for cost, value, cap in choices:
        for _ in range(cap or 1):
            balances = range(cost, limit + 1) if cap is None else range(limit, cost - 1, -1)
            for balance in balances:
                values[balance] = max(values[balance], value + values[balance - cost])
    return values


def _key_counts(boxes: int, distribution: list[tuple[int, float]], gauge: int) -> Counter[int]:
    generator = Random(261126)
    cut1, cut2, cut3 = [sum(p for _, p in distribution[:n]) for n in (1, 2, 3)]
    random = generator.random
    totals: Counter[int] = Counter()
    for _ in range(_KEY_TRIALS):
        keys, current, boost_index = 0, gauge, 0
        for _ in range(boxes):
            draw = random()
            amount = 1 if draw < cut1 else 3 if draw < cut2 else 20 if draw < cut3 else 800
            if current == 11:
                keys += amount * _KEY_BOOST[boost_index]
                boost_index = (boost_index + 1) % len(_KEY_BOOST)
                current = 4 if amount == 1 else 1 if amount == 3 else 0
            else:
                keys += amount
                current += 1
        totals[keys] += 1
    return totals


def _key_exchange_values(maximum: int, base: float, rewards) -> list[float]:
    double_draws = []
    second_chances = []
    copier_rows, *_ = rewards.tables.get(item_key(_KEY_COPIER)) or ((),)
    copier = [(float(row['name'].split()[0]), float(row['probability']))
              for row in copier_rows if row['name'].endswith(' 배')]
    if any(not 1 <= rate <= 4 for rate, _ in copier) or abs(sum(p for _, p in copier) - 1) > 1e-8:
        copier = []
    for cost, name in _KEY_EXCHANGES:
        if cost > maximum:
            continue
        tables = rewards.tables.get(item_key(name))
        if not tables or len(tables) != 1:
            continue
        rows = tables[0]
        chances = [float(row['probability']) for row in rows]
        if abs(sum(chances) - 1) > 1e-8:
            continue
        values = [float(rewards.item(row['name']).expected or 0) * row['quantity'] for row in rows]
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


def _key_plan(state: dict, allowance: int, rewards) -> dict | None:
    options = _ticket_options(_KEY_BUNDLES, allowance)
    boxes = max(options)
    odds = rewards.index.get(item_key(_KEY_BOX))
    gauge = state.get('initial_gauge')
    if not boxes or not odds or type(gauge) is not int or not 0 <= gauge <= 11:
        return None
    try:
        rows, = rewards.tables.get(item_key(_KEY_BOX)) or probability_groups(odds, _KEY_BOX)
        distribution = sorted((r['quantity'], float(r['probability'])) for r in rows)
    except (ShopSourceError, ValueError):
        return None
    if [count for count, _ in distribution] != [1, 3, 20, 800] or abs(sum(p for _, p in distribution) - 1) > 1e-8:
        return None
    cashout = rewards.item(_KEY_CASHOUT)
    if cashout.expected is None:
        return None
    totals = _key_counts(boxes, distribution, gauge)
    base = float(cashout.expected)
    best = _key_exchange_values(max(totals), base, rewards)
    expected_keys = sum(keys * n for keys, n in totals.items()) / _KEY_TRIALS
    expected = sum(best[keys] * n for keys, n in totals.items()) / _KEY_TRIALS
    return {'spent_fc': options[boxes][0], 'items': _bundle_lines(_KEY_BUNDLES, options[boxes]),
            'expected_bp': str(round(expected)), 'estimated': True, 'incomplete': True,
            'details': [{'label': '열쇠 획득', 'text': f'평균 {expected_keys:,.1f}개 · 스페셜 부스트 포함'},
                        {'label': '열쇠 교환으로 늘어난 기댓값', 'bp': str(round(max(0, expected - expected_keys * base)))}],
            'note': '새 계정 게이지에서 시작해 잔여 열쇠 BP, 치얼업, 보상 업그레이드와 복사기를 계산했어요. 더블 드로우의 두 보상은 독립 추첨으로 가정했어요.'}


def _coin_distribution(coins: list[int], sizes: list[int]) -> list[dict[int, float]]:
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


def _sss_returns(maximum: int, values: list[float], choices: list[tuple[int, float, int | None]],
                 bonus: float) -> list[tuple[float, float, float, float]]:
    sizes, coins = [1, 2, 6, 10, 30], [15, 5, 3, 2, 1]
    max_draws = maximum + max(0, maximum - 1) // 48
    exchanges = _exchange_table(max_draws // _BOARD_SIZE * 93 + 93, choices)
    best = [(0.0, 0.0, 0.0, 0.0)] * (maximum + 1)
    for policy in range(1 << len(sizes)):
        coin_amounts = [amount if policy & (1 << index) else 0 for index, amount in enumerate(coins)]
        coins_per_board = sum(c * n for c, n in zip(coin_amounts, sizes))
        distribution = _coin_distribution(coin_amounts, sizes)
        bp_per_draw = sum(value * n for value, n, coin in zip(values, sizes, coin_amounts) if not coin) / _BOARD_SIZE
        for tickets in range(1, maximum + 1):
            draws = tickets + (tickets - 1) // 48
            boards, remainder = divmod(draws, _BOARD_SIZE)
            initial = boards * coins_per_board
            exchange = sum(weight * exchanges[initial + amount] for amount, weight in distribution[remainder].items())
            average_coins = draws * coins_per_board / _BOARD_SIZE
            direct = draws * bp_per_draw
            if direct + exchange > best[tickets][0] + best[tickets][1]:
                best[tickets] = direct, exchange, average_coins, draws // 7 * bonus
    return best


def _best_items(rewards, pool) -> dict[str, float]:
    by_grade = {}
    for row in pool:
        value = rewards.item(row['name']).expected
        if value is not None:
            by_grade[row['grade']] = max(by_grade.get(row['grade'], 0), float(value) * row['cnt'])
    return by_grade


def _sss_plan(state: dict, allowance: int, rewards) -> dict | None:
    normal_options = _ticket_options(_NORMAL_BUNDLES, allowance)
    special_options = _ticket_options(_SSS_BUNDLES, allowance)
    if not (max(normal_options) or max(special_options)):
        return None
    try:
        normal = _best_items(rewards, state['SSS_ItemsList_1'])
        special = _best_items(rewards, state['SSS_ItemsList_2'])
        floor = rewards.item(_SSS_B).expected
        normal_per_draw = (9 * normal['SSS'] + 40 * normal['A']) / _BOARD_SIZE
        items = [special[grade] for grade in ('SSS', 'SS', 'S', 'A')] + [float(floor)]
        variants = []
        for reward in state['ChangeItemInfo']:
            name, coin, item_count = reward['name'], reward['coin'], reward['itemcnt']
            if coin > 0 and '쿠폰' not in name and (value := rewards.item(name).expected) is not None:
                variants.append((coin, float(value) * item_count, reward['limit'] or None))
    except (KeyError, TypeError, ValueError):
        return None
    bonus_reward, upgraded_reward, sss_reward = special['S'], special['SS'], special['SSS']
    returns = _sss_returns(max(special_options), items, variants, bonus_reward)
    ticket_strategies = {}
    for bought in special_options:
        strategies = []
        for upgrades in range(bought // 4 + 1):
            games = bought - 4 * upgrades
            draws = games + max(0, games - 1) // 48
            available_bonuses = draws // 7
            if upgrades > available_bonuses:
                break
            direct, exchange, coins, bonus = returns[games]
            bonus += upgrades * (sss_reward - bonus_reward)
            strategies.append((draws, upgrades, direct, exchange, coins, bonus))
        ticket_strategies[bought] = strategies
    best = {}
    for normal_count, normal_plan in normal_options.items():
        normal_draws = normal_count + max(0, normal_count - 1) // 48
        for special_count, special_plan in special_options.items():
            if not (normal_count or special_count) or (cost := normal_plan[0] + special_plan[0]) > allowance:
                continue
            mode = 'mixed' if normal_count and special_count else 'normal' if normal_count else 'special'
            for draws, sss_upgrades, direct, exchange, coins, initial_bonus in ticket_strategies[special_count]:
                upgrades = min((allowance - cost) // 1400, draws // 7 - sss_upgrades) if upgraded_reward > bonus_reward else 0
                bonus = initial_bonus + upgrades * (upgraded_reward - bonus_reward)
                total_cost = cost + upgrades * 1400
                total = normal_draws * normal_per_draw + direct + exchange + bonus
                score = (total, -total_cost)
                if total > 0 and (mode not in best or score > best[mode][0]):
                    best[mode] = (score, normal_plan, special_plan, normal_draws, draws, exchange, coins, bonus, upgrades, sss_upgrades)
    if not best:
        return None

    strategies = [_sss_purchase_plan(mode, best[mode]) for mode in ('normal', 'special', 'mixed') if mode in best]
    leading = max(strategies, key=lambda plan: best[plan['strategy']][0])
    return {**leading, 'strategies': strategies,
            'note': '49칸을 채운 뒤 새 판을 여는 기준이에요. 아이템과 코인 중 하나를 고르고, 코인 교환 한도와 7회 보상, SS·SSS 업그레이드를 계산했어요. 붕어빵 틀은 제외했어요.'}


def _sss_purchase_plan(mode: str, chosen: tuple) -> dict:
    score, normal_plan, special_plan, normal_draws, special_draws, exchange, coins, bonus, upgrades, sss_upgrades = chosen
    lines = _bundle_lines(_NORMAL_BUNDLES, normal_plan) + _bundle_lines(_SSS_BUNDLES, special_plan)
    if upgrades:
        lines.append({'name': '7회 보너스 SS 업그레이드', 'quantity': upgrades, 'unit_fc': 1400})
    if sss_upgrades:
        lines.append({'name': '7회 보너스 SSS 업그레이드 · 구매한 스페셜 참여권 4개 사용', 'quantity': sss_upgrades})
    return {'strategy': mode, 'spent_fc': -score[1], 'items': lines, 'expected_bp': str(round(score[0])),
            'normal_draws': normal_draws, 'special_draws': special_draws,
            'estimated': True, 'incomplete': True,
            'details': [{'label': '개봉', 'text': f'일반 {normal_draws}회 · 스페셜 {special_draws}회'},
                        {'label': '코인 교환', 'text': f'평균 {coins:,.1f}코인', 'bp': str(round(exchange))},
                        {'label': '7회 누적 보상', 'text': f'{special_draws // 7:,}회', 'bp': str(round(bonus))}]}


def available_special_shops(now: datetime, allowance: int, *, published: dict | None = None) -> list:
    events = (
        ('keys', '열쇠 상점', _KEY_URL, 'AjaxInfoForKey', (11, 26), (12, 31), 1590, _key_plan),
        ('pachinko', '빠칭코', _SSS_URL, 'AjaxInfo', (11, 5), (12, 4), 990, _sss_plan),
    )
    available = []
    for kind, label, url, endpoint, start, end, minimum, plan in events:
        if not datetime(2026, *start, tzinfo=KST) <= now < datetime(2026, *end, tzinfo=KST) or allowance < minimum:
            continue
        state = published.get(kind) if published and kind in published else _event_state(url, endpoint)
        if state and any(state.get(key) for key in ('IsBeforeEvent', 'IsEndEventJoin', 'IsEndEventItem', 'IsEndTicket')):
            continue
        available.append((kind, label, url, state, plan))
    return available


def special_rewards(events: list) -> set[str]:
    names = set()
    for kind, _, _, state, _ in events:
        if not state:
            continue
        if kind == 'keys':
            names.update((_KEY_BOX, _KEY_CASHOUT, _KEY_COPIER, *(item for _, item in _KEY_EXCHANGES)))
        else:
            names.add(_SSS_B)
            names.update(item['name'] for key in ('SSS_ItemsList_1', 'SSS_ItemsList_2', 'ChangeItemInfo')
                         for item in state.get(key) or () if isinstance(item, dict) and isinstance(item.get('name'), str))
    return names


def special_shop_plans(events: list, allowance: int, rewards) -> list[dict]:
    return [{'kind': kind, 'label': label, 'url': url, 'plan': plan(state, allowance, rewards) if state else None}
            for kind, label, url, state, plan in events]
