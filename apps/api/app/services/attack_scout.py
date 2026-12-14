from __future__ import annotations

from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import chain, groupby
from time import perf_counter, thread_time, time

from app.services import full_card_market
from app.services.attack_market import PRICE_TTL, PRICE_WORKERS, market_profile, read_snapshot, read_trait_index
from app.services.attack_timing import measure, profile_attack, submit_profiled
from app.services.card_catalog import GRADE_OVR
from app.services.feed_features import GOLD_TRAIT_CODES, labels
from app.services.player_datacenter import (
    ATTACK_CACHE_TTL, DatacenterError, affiliation_colors, attack_card_batch, attack_cards, attack_ranker_counts, attack_ranker_pick_rates, card_ability,
    is_recruitable_card, popular_team_colors,
)
from app.services.scout_price import format_bp


DEFAULT_COLORS = (1018, 1016, 1005, 1010, 2002, 2003)
DEFAULT_FORMATION = '4-2-2-2'
WING_PAIR_SCOPE = 'wings'
SPEED, HEARTS = 63, 55
FOCUS = {'both': None, 'speed': SPEED, 'hearts': HEARTS}
DEFAULT_TRAITS = (SPEED, HEARTS)
_KEEPER_TRAITS = {19, 20, 21, 23, 43, 48, 49, 57, 60, 68}
ATTACK_TRAITS = frozenset(map(int, labels()['traits'])) - _KEEPER_TRAITS
MIN_ATTACK_OVR = 120
_MIN_VALUE_OVR = 125
_TARGET_BUDGET_PERCENT = 70
_MIN_UPGRADE_BUDGET_PERCENT = 10
_VALUE_BUDGET_PERCENT = 50
_MIN_VALUE_BUDGET_PERCENT = 30
SLOTS = {
    'LS': ('LS', 'ST', 'CF', 'LF'),
    'RS': ('RS', 'ST', 'CF', 'RF'),
    'LM': ('LM', 'LW'),
    'RM': ('RM', 'RW'),
}
_FRONT_THREE = {'LW': ('LW', 'LM'), 'ST': ('ST', 'CF'), 'RW': ('RW', 'RM')}
WING_SLOTS = frozenset(('LM', 'RM', 'LW', 'RW', 'LAM', 'RAM'))
DEFENCE_SLOTS = {'LB': ('LB', 'LWB'), 'LCB': ('LCB', 'CB'), 'RCB': ('RCB', 'CB'), 'RB': ('RB', 'RWB')}
FORMATIONS = {
    DEFAULT_FORMATION: SLOTS,
    '4-1-2-3': _FRONT_THREE,
    '4-3-3': _FRONT_THREE,
    '4-2-1-3': {**_FRONT_THREE, 'CAM': ('CAM',)},
    '4-2-3-1': {'ST': ('ST', 'CF'), 'LAM': ('LAM', 'LW', 'LM'), 'CAM': ('CAM',), 'RAM': ('RAM', 'RW', 'RM')},
    '4-2-2-1-1': {'LM': SLOTS['LM'], 'CAM': ('CAM', 'CF'), 'ST': _FRONT_THREE['ST'], 'RM': SLOTS['RM']},
}
SEARCH_SLOTS = {**FORMATIONS, WING_PAIR_SCOPE: {slot: _FRONT_THREE[slot] for slot in ('LW', 'RW')}}
# Team jobs can wait for data without occupying a worker in the shared request pool.
_team_pool = ThreadPoolExecutor(max_workers=24)
_card_pool = ThreadPoolExecutor(max_workers=PRICE_WORKERS)


@dataclass(frozen=True)
class Option:
    card: dict
    bp: int
    position: str
    overall: int
    identity: int
    intrinsic: frozenset[int]
    additional: int | None
    grade: int
    score: tuple[int, int, int, int]

    @property
    def salary(self) -> int:
        return self.card['salary']


def comparison_colors() -> dict:
    colors = affiliation_colors()
    available = {color['id'] for color in colors}
    return {'colors': colors, 'defaults': [color_id for color_id in DEFAULT_COLORS if color_id in available]}


def attack_trait_catalog() -> list[dict]:
    names = labels()['traits']
    return [{'code': code, 'label': names[str(code)], 'can_equip': code in GOLD_TRAIT_CODES}
            for code in sorted(ATTACK_TRAITS, key=lambda code: (code not in GOLD_TRAIT_CODES, names[str(code)]))]


def warm_default_attack_cards() -> dict:
    order = {color_id: index for index, color_id in enumerate(DEFAULT_COLORS)}
    colors = sorted(affiliation_colors(), key=lambda color: order.get(color['id'], len(order)))
    positions = tuple(dict.fromkeys(chain.from_iterable(FORMATIONS[DEFAULT_FORMATION].values())))
    # Base pages are shared by every trait combination. Warm filtered pages only for the default teams.
    queries = [(color['id'], 8, positions, trait) for color in colors
               for trait in ((None, *DEFAULT_TRAITS) if color['id'] in order else (None,))]
    failures = 0
    with attack_card_batch(queries):
        for offset in range(0, len(queries), 6):
            pending = [submit_profiled(_card_pool, attack_cards, *query) for query in queries[offset:offset + 6]]
            for future in as_completed(pending):
                try:
                    future.result()
                except DatacenterError:
                    failures += 1
    return {'team_colors': len(colors), 'failed_lists': failures}


def _registered_role(slot: str, position: str) -> bool:
    return (slot == position or slot in ('LS', 'RS') and position == 'ST'
            or slot in ('LCB', 'RCB') and position == 'CB')


def _option(card: dict, slot: str, grade: int, preferred: int | None, intrinsic: frozenset[int], slots=SLOTS,
            *, traits: tuple[int, ...] = DEFAULT_TRAITS, base_grade: int | None = None,
            requirement: str | None = None) -> Option | None:
    positions = card['positions']
    boost = GRADE_OVR[grade] - GRADE_OVR[base_grade] if base_grade is not None else 0
    eligible = [position for position in slots[slot]
                if position in positions and positions[position] + boost >= MIN_ATTACK_OVR]
    if not eligible:
        return None
    position = max(eligible, key=lambda role: (role == slot, _registered_role(slot, role), positions[role]))
    additional = None
    if traits and grade >= 8 and not (requirement == 'any' and intrinsic):
        target = preferred if preferred is not None else (
            HEARTS if traits == DEFAULT_TRAITS and slot not in ('LM', 'RM', 'LW', 'RW', 'LAM', 'RAM') else traits[0])
        additional = next((trait for trait in (target, *traits) if trait in GOLD_TRAIT_CODES and trait not in intrinsic), None)
    active = intrinsic | {additional} if additional is not None else intrinsic
    if (requirement == 'any' and not active) or (requirement == 'all' and not set(traits).issubset(active)):
        return None
    overall = positions[position] + boost
    score = (int(bool(active)), int(preferred in active), int(len(active) == 2 and requirement != 'any'), overall)
    return Option(card, int(card['bp']), position, overall, card['sp_id'] % 1_000_000,
                  intrinsic, additional, grade, score)


def _sum_score(left: tuple, right: tuple) -> tuple:
    return (left[0] + right[0], left[1] + right[1], left[2] + right[2],
            left[3] + right[3], left[4] + right[4], left[5] + right[5])


def _slot_spend_limit(budget: int, size: int) -> int:
    return budget * 3 // (2 * size)


@measure('lineup_cpu', thread_time)
def _best_lineup(pools: dict[str, list[Option]], budget: int, minimum: int = 0, *,
                 dual_first: bool = False) -> tuple[tuple, dict[str, Option]] | None:
    if any(not options for options in pools.values()):
        return None
    # Spending above 1.5 equal shares costs one OVR-equivalent per 4% of the budget.
    soft_limit = _slot_spend_limit(budget, len(pools))

    def rank(slot: str, option: Option) -> tuple:
        adjusted = option.overall * budget - 25 * max(0, option.bp - soft_limit)
        covered, preferred, dual = option.score[:3]
        priority = (dual, preferred, covered) if dual_first else (covered, preferred, dual)
        return (*priority, int(_registered_role(slot, option.position)), adjusted, option.overall)

    ranked = {slot: sorted(((rank(slot, option), option) for option in options),
                           key=lambda pair: (pair[0], -pair[1].bp, -pair[1].salary), reverse=True)
              for slot, options in pools.items()}
    slots = sorted(ranked, key=lambda slot: len(ranked[slot]))
    n = len(slots)
    last_groups = []
    for quality, group in groupby(ranked[slots[-1]], key=lambda pair: pair[0]):
        ordered = sorted((option for _, option in group), key=lambda option: (option.bp, -option.salary))
        last_groups.append((quality, [option.bp for option in ordered], ordered))
    min_bp, max_bp, min_salary = [0] * (n + 1), [0] * (n + 1), [0] * (n + 1)
    max_score = [(0, 0, 0, 0, 0, 0)] * (n + 1)
    max_weakest = [float('inf')] * (n + 1)
    for i in reversed(range(n)):
        options = pools[slots[i]]
        min_bp[i] = min_bp[i + 1] + min(option.bp for option in options)
        max_bp[i] = max_bp[i + 1] + max(option.bp for option in options)
        min_salary[i] = min_salary[i + 1] + min(option.salary for option in options)
        max_score[i] = _sum_score(max_score[i + 1], ranked[slots[i]][0][0])
        max_weakest[i] = min(max_weakest[i + 1], max(option.overall for option in options))

    best = None
    picked = {}
    used = set()

    def search(i, bp, salary, score, weakest):
        nonlocal best
        if bp + min_bp[i] > budget or bp + max_bp[i] < minimum:
            return
        upper = (*_sum_score(score, max_score[i]), min(weakest, max_weakest[i]),
                 min(budget, bp + max_bp[i]), -salary - min_salary[i])
        if best and upper <= best[0]:
            return
        if i == n - 1:
            for quality, prices, options in last_groups:
                combined = _sum_score(score, quality)
                if best and combined < best[0][:len(score)]:
                    break
                j = bisect_right(prices, budget - bp) - 1
                while j >= 0 and options[j].identity in used:
                    j -= 1
                if j >= 0 and bp + prices[j] >= minimum:
                    option = options[j]
                    complete = (*combined, min(weakest, option.overall), bp + option.bp, -salary - option.salary)
                    if best is None or complete > best[0]:
                        best = (complete, {**picked, slots[i]: option})
                    break
            return
        slot = slots[i]
        for quality, option in ranked[slot]:
            next_score = _sum_score(score, quality)
            if best and _sum_score(next_score, max_score[i + 1]) < best[0][:len(score)]:
                break
            if bp + option.bp + min_bp[i + 1] > budget:
                continue
            if option.identity in used:
                continue
            picked[slot] = option
            used.add(option.identity)
            search(i + 1, bp + option.bp, salary + option.salary, next_score, min(weakest, option.overall))
            used.remove(option.identity)
        picked.pop(slot, None)

    search(0, 0, 0, max_score[n], float('inf'))
    if best and dual_first:
        score, lineup = best
        return (score[2], score[1], score[0], *score[3:]), lineup
    return best


def _lineup_card(slot: str, option: Option) -> dict:
    return {**{field: option.card[field] for field in ('sp_id', 'name', 'season_code', 'bp', 'salary')},
            'slot': slot, 'registered_position': option.position, 'overall': option.overall, 'grade': option.grade,
            'intrinsic_traits': sorted(option.intrinsic), 'additional_trait': option.additional, 'feet': option.card.get('feet')}


@measure('lineup_cpu', thread_time)
def _cheapest_lineup(pools: dict[str, list[Option]]) -> tuple[tuple, dict[str, Option]] | None:
    if any(not options for options in pools.values()):
        return None
    by_player = {}
    for i, (slot, options) in enumerate(pools.items()):
        for option in options:
            rank = (option.bp, -int(_registered_role(slot, option.position)), -option.overall, option.salary)
            choices = by_player.setdefault(option.identity, {})
            if i not in choices or rank < choices[i][0]:
                choices[i] = (rank, slot, option)
    # Each pass adds at most one card of the current player, even across different seasons.
    states = {0: ((0, 0, 0, 0), ())}
    for choices in by_player.values():
        for mask, (cost, picked) in tuple(states.items()):
            for i, (rank, slot, option) in choices.items():
                bit = 1 << i
                combined = mask | bit
                if combined == mask:
                    continue
                total = tuple(a + b for a, b in zip(cost, rank))
                if combined not in states or total < states[combined][0]:
                    states[combined] = (total, (*picked, (slot, option)))
    complete = states.get((1 << len(pools)) - 1)
    if complete is None:
        return None
    (bp, positions, overall, salary), picked = complete
    options = [option for _, option in picked]
    trait_score = tuple(sum(option.score[i] for option in options) for i in range(3))
    score = (*trait_score, -positions, -overall, -overall, min(option.overall for option in options), bp, -salary)
    return score, dict(picked)


def _weak_slot_upgrade(picked: dict[str, Option], pools: dict[str, list[Option]], budget: int, total: int, dual: int) -> dict | None:
    slot, current = min(picked.items(), key=lambda pair: (pair[1].overall, pair[1].bp))
    if not current.score[2] or current.bp * 2 * len(picked) >= budget:
        return None
    used = {option.identity for role, option in picked.items() if role != slot}
    affordable = min(budget - total + current.bp, _slot_spend_limit(budget, len(picked)))
    upgrade = max((option for option in pools[slot] if option.identity not in used
                   and option.bp <= affordable and option.overall >= current.overall + 2
                   and _registered_role(slot, option.position) >= _registered_role(slot, current.position)
                   and option.score[:2] == current.score[:2] and not option.score[2]),
                  key=lambda option: (option.overall, -option.bp, -option.salary), default=None)
    if upgrade:
        return {'player': _lineup_card(slot, upgrade), 'total_bp': str(total - current.bp + upgrade.bp), 'dual': dual - 1}
    return None


def _affordable_prices(card: dict, low: int, high: int, budget: int | None, price_floor: int) -> list[tuple[int, str]]:
    prices = card.get('grade_prices') or {str(low): card['bp']}
    return [(level, price) for level in range(low, high + 1)
            if (price := prices.get(str(level))) and int(price) >= price_floor and (budget is None or int(price) <= budget)]


def _active_traits(option: Option) -> frozenset[int]:
    return option.intrinsic if option.additional is None else option.intrinsic | {option.additional}


def _budget_upgrade(result: tuple[tuple, dict[str, Option]], pools: dict[str, list[Option]], budget: int):
    score, picked = result
    target = (budget * _TARGET_BUDGET_PERCENT + 99) // 100
    if score[-2] >= target:
        return None
    minimum = min(target, score[-2] + (budget * _MIN_UPGRADE_BUDGET_PERCENT + 99) // 100)
    upgrades = {}
    for slot, current in picked.items():
        traits = _active_traits(current)
        registered = _registered_role(slot, current.position)
        options = []
        for option in pools[slot]:
            if option.overall < current.overall or registered and not _registered_role(slot, option.position):
                continue
            active = _active_traits(option)
            if traits <= active and (option.bp <= current.bp or option.overall > current.overall or traits < active):
                options.append(option)
        upgrades[slot] = options
    upper = sum(max(option.bp for option in options) for options in upgrades.values())
    if upper < minimum:
        return None
    # Compare the original slot's quality first. The price floor only guides the upgraded search.
    for floor in dict.fromkeys((target, minimum)):
        if upper >= floor and (candidate := _best_lineup(upgrades, budget, floor)):
            new_score, _ = candidate
            if new_score[4] >= score[4] and (new_score[:4] > score[:4] or new_score[5] > score[5]):
                return candidate
    return None


def _search_queries(slots, requirements, traits):
    def positions(roles):
        return tuple(dict.fromkeys(chain.from_iterable(slots[role] for role in roles)))
    attack = positions(role for role in slots if role not in DEFENCE_SLOTS)
    defence = positions(role for role in slots if role in DEFENCE_SLOTS)
    bases = tuple((roles, None) for roles in (attack, defence) if roles)
    filters = tuple((positions(role for role, rule in requirements.items() if trait in rule['codes']) if requirements
                     else attack, trait) for trait in traits)
    return bases, filters


def _scan_team(color_id, grade, max_grade, budget, slots, traits, preferred, allow_11_fallback, wide,
               wing_min_weak_foot=0, wing_dual_traits=False, *, requirements=None, queries=None, indexed_traits=None,
               find_trait_teams=False, exact_pair=False):
    requirements = requirements or {}
    base_keys, trait_keys = queries or _search_queries(slots, requirements, traits)
    pages = [submit_profiled(_card_pool, attack_cards, color_id, grade, positions, trait) for positions, trait in base_keys]
    base = {'cards': [], 'limit_reached': False}
    price_times = []
    legacy_checked_at = int(time()) - ATTACK_CACHE_TTL
    for query in pages:
        page = query.result()
        price_times.append(page.get('price_checked_at', legacy_checked_at))
        base['cards'].extend(page['cards'])
        base['limit_reached'] |= bool(page.get('limit_reached'))
    limit_reached = bool(base.get('limit_reached'))
    search_max = 11 if allow_11_fallback else max_grade
    cost_first = budget is None or find_trait_teams
    price_floor = 1 if cost_first or exact_pair else max(1, min(budget // 200, 100_000_000))
    affordable = {}

    def add(card):
        card_id = card['sp_id']
        if card_id in affordable:
            known, prices = affordable[card_id]
            if requirements:
                affordable[card_id] = ({**known, 'positions': {**known['positions'], **card['positions']}}, prices)
            return True
        prices = _affordable_prices(card, grade, search_max, budget, price_floor)
        if prices and is_recruitable_card(card_id):
            affordable[card_id] = (card, prices)
            return True
        return False

    for card in base['cards']:
        add(card)
    priced_roles = {role for card, prices in affordable.values() for role, overall in card['positions'].items()
                    if overall + GRADE_OVR[prices[-1][0]] - GRADE_OVR[grade] >= MIN_ATTACK_OVR}
    if not limit_reached and any(not priced_roles.intersection(roles) for roles in slots.values()):
        return (sum(len(prices) for _, prices in affordable.values()), None, None, None, None, limit_reached, False,
                min(price_times, default=None))
    # When one attachment covers each requirement, origins do not affect eligibility or ranking.
    attachable = (all(rule['match'] == 'any' and GOLD_TRAIT_CODES.intersection(rule['codes']) for rule in requirements.values())
                  if requirements else len(traits) == 1 and traits[0] in GOLD_TRAIT_CODES)
    defer_traits = not cost_first and wide and not limit_reached and attachable
    intrinsic = {}
    if not defer_traits and not limit_reached and indexed_traits and indexed_traits[0] == {card['sp_id'] for card in base['cards']}:
        for trait, card_ids in indexed_traits[1].items():
            with measure('catalog_trait_page'):
                for card_id in card_ids:
                    if card_id in affordable:
                        intrinsic.setdefault(card_id, set()).add(trait)
        trait_keys = ()
    queries = {} if defer_traits else {
        trait: submit_profiled(_card_pool, attack_cards, color_id, grade, positions, trait) for positions, trait in trait_keys
    }
    for trait, query in queries.items():
        page = query.result()
        price_times.append(page.get('price_checked_at', legacy_checked_at))
        limit_reached = limit_reached or bool(page.get('limit_reached'))
        for card in page['cards']:
            card_id = card['sp_id']
            if add(card):
                intrinsic.setdefault(card_id, set()).add(trait)
    eligible = [({**card, 'bp': price}, level, frozenset(intrinsic.get(card_id, ())))
                for card_id, (card, prices) in affordable.items() for level, price in prices]
    pools = {}
    for role in slots:
        wing = role in WING_SLOTS
        rule = requirements.get(role, {})
        role_traits = tuple(rule['codes']) if rule else () if requirements else traits if wing or not wing_dual_traits else ()
        min_foot = wing_min_weak_foot if wing else 0
        pools[role] = [
            option for card, level, owned in eligible
            if (not min_foot or _weak_foot(card) >= min_foot)
            and (option := _option(card, role, level, preferred, owned.intersection(role_traits) if requirements else owned,
                                  slots, traits=role_traits, base_grade=grade,
                                  requirement=rule.get('match') or ('all' if cost_first and role_traits else None))) is not None
            and (not (wing and wing_dual_traits) or option.score[2])
        ]
    active_pools = ({slot: [option for option in options if option.grade <= max_grade] for slot, options in pools.items()}
                    if allow_11_fallback else pools)
    if cost_first:
        result = _cheapest_lineup(active_pools)
        if allow_11_fallback and (result is None or (budget is not None and result[0][-2] > budget)):
            result = _cheapest_lineup(pools)
        if result and budget is not None and result[0][-2] > budget:
            result = None
        return len(eligible), result, None, None, None, limit_reached, False, min(price_times, default=None)
    result = _best_lineup(active_pools, budget, dual_first=exact_pair)
    if allow_11_fallback:
        trait_slots = len(WING_SLOTS.intersection(slots)) if wing_dual_traits else len(slots)
        ideal = ((len(requirements), 0, sum(rule['match'] == 'all' and len(rule['codes']) == 2 for rule in requirements.values()))
                 if requirements else (trait_slots if traits else 0, trait_slots if preferred is not None else 0,
                                       trait_slots if len(traits) == 2 else 0))
        if (not result or result[0][:3] < ideal) and any(option.grade == 11 for options in pools.values() for option in options):
            fallback = _best_lineup(pools, budget, dual_first=exact_pair)
            priority = (2, 1, 0) if exact_pair else (0, 1, 2)
            if fallback and (not result or tuple(fallback[0][idx] for idx in priority) > tuple(result[0][idx] for idx in priority)):
                result, active_pools = fallback, pools
    budget_upgrade = None
    if result and (stronger := _budget_upgrade(result, pools, budget)):
        previous = result[0]
        budget_upgrade = {'previous_bp': str(previous[-2]), 'previous_total_overall': previous[5],
                          'previous_lowest_overall': previous[-3]}
        result, active_pools = stronger, pools
    upgrade = (_weak_slot_upgrade(result[1], active_pools, budget, result[0][-2], result[0][2])
               if result and not exact_pair and not requirements and len(traits) == 2 and not wing_dual_traits else None)
    value = None
    if wide and result and result[0][-2] * 100 < budget * _VALUE_BUDGET_PERCENT:
        target = max(_MIN_VALUE_OVR, result[0][-3] - 5)
        value_pools = {slot: [option for option in options if option.overall >= target]
                       for slot, options in active_pools.items()}
        for percent in (_VALUE_BUDGET_PERCENT, _MIN_VALUE_BUDGET_PERCENT):
            floor = (budget * percent + 99) // 100
            if result[0][-2] >= floor:
                break
            variant = _best_lineup(value_pools, budget, floor, dual_first=exact_pair)
            if variant and variant[0][:4] == result[0][:4]:
                value = variant
                break
    return len(eligible), result, upgrade, budget_upgrade, value, limit_reached, defer_traits, min(price_times, default=None)


def _weak_foot(card: dict) -> int:
    feet = card.get('feet') or {}
    return min(feet.get('left_foot') or 0, feet.get('right_foot') or 0)


def _crossing_stats(lineups: list[dict]) -> None:
    keys = {(p['sp_id'], p['grade']) for lineup in lineups for p in lineup['players']
             if p['slot'] in WING_SLOTS or p['slot'] == 'ST'}
    pending = {key: submit_profiled(_card_pool, card_ability, *key) for key in keys}
    attributes = {}
    for key, future in pending.items():
        try:
            attributes[key] = future.result()['attributes']
        except DatacenterError:
            continue
    for lineup in lineups:
        for player in lineup['players']:
            fields = ('크로스', '커브') if player['slot'] in WING_SLOTS else ('헤더', '점프') if player['slot'] == 'ST' else ()
            stats = attributes.get((player['sp_id'], player['grade']), {})
            if evidence := {field: stats[field] for field in fields if field in stats}:
                player['role_stats'] = evidence


def _rank_crossing_lineups(lineups: list[dict]) -> None:
    if not lineups:
        return
    comparable_ovr = lineups[0]['lowest_overall'] - 2

    def quality(lineup):
        crossing_chain = [player.get('role_stats', {}).get('헤더' if player['slot'] == 'ST' else '크로스', 0)
                          for player in lineup['players'] if player['slot'] in WING_SLOTS or player['slot'] == 'ST']
        return lineup['registered_slots'], min(comparable_ovr, lineup['lowest_overall']), min(crossing_chain, default=0)

    lineups.sort(key=quality, reverse=True)


def _lineup_entry(result, slots, traits, color, allow_11_fallback, upgrade=None, budget_upgrade=None):
    score, picked = result
    rows = [_lineup_card(slot, picked[slot]) for slot in slots]
    counts = {str(trait): sum(trait in row['intrinsic_traits'] or row['additional_trait'] == trait for row in rows) for trait in traits}
    return score, {**color, 'total_bp': str(score[-2]), 'total_salary': -score[-1], 'trait_counts': counts,
                   'uses_gold_fallback': allow_11_fallback and any(row['grade'] == 11 for row in rows),
                   'covered': score[0], 'dual': score[2], 'total_overall': sum(row['overall'] for row in rows),
                   'registered_slots': score[3], 'lowest_overall': score[-3],
                   'speed_count': counts.get(str(SPEED), 0), 'hearts_count': counts.get(str(HEARTS), 0),
                   'players': rows, **({'weak_slot_upgrade': upgrade} if upgrade else {}),
                   **({'budget_upgrade': budget_upgrade} if budget_upgrade else {})}


def _fill_trait_origins(lineups, deferred, trait, grade, positions, prepared):
    by_color = {}
    for lineup in lineups:
        if lineup['id'] in deferred:
            by_color.setdefault(lineup['id'], []).extend(lineup['players'])
    with attack_card_batch([(color_id, grade, positions, trait) for color_id in by_color], prepared=prepared):
        return _read_trait_origins(by_color, trait, grade, positions)


def _read_trait_origins(by_color, trait, grade, positions):
    queries = {submit_profiled(_card_pool, attack_cards, color_id, grade, positions, trait): rows
               for color_id, rows in by_color.items()}
    for future in as_completed(queries):
        try:
            page = future.result()
            inherent = {card['sp_id'] for card in page['cards']}
            complete = not page.get('limit_reached')
        except DatacenterError:
            inherent, complete = set(), False
        for row in queries[future]:
            if row['sp_id'] in inherent:
                row['intrinsic_traits'] = [trait]
                row['additional_trait'] = None
            elif not complete:
                row['additional_trait'] = None
                row['trait_origin_unverified'] = True


def _fill_slot_trait_origins(lineups, deferred, rules):
    by_card = {}
    for lineup in lineups:
        if lineup['id'] in deferred:
            for player in lineup['players']:
                by_card.setdefault((player['sp_id'], player['grade']), []).append(player)
    pending = {submit_profiled(_card_pool, card_ability, *card): rows for card, rows in by_card.items()}
    for future in as_completed(pending):
        try:
            intrinsic = {trait['code'] for trait in future.result()['gold_traits']}
        except DatacenterError:
            for player in pending[future]:
                player['additional_trait'] = None
                player['trait_origin_unverified'] = True
            continue
        for player in pending[future]:
            player['intrinsic_traits'] = sorted(intrinsic.intersection(rules[player['slot']]['codes']))
            if player['intrinsic_traits']:
                player['additional_trait'] = None


@profile_attack
def recommend_attack(budget: int | None, grade: int, focus: str, color_ids: list[int] | None = None,
                     formation: str = DEFAULT_FORMATION, *, max_grade: int | None = None,
                     trait_codes: list[int] | None = None, preferred_trait: int | None = None,
                     all_colors: bool = False, allow_11_fallback: bool = False, allow_market_snapshot: bool = True,
                     excluded_color_ids: list[int] | None = None,
                     wing_min_weak_foot: int = 0, wing_dual_traits: bool = False, crossing: bool = False,
                     squad_budget: int | None = None, estimated_attack_budget: bool = False,
                     slot_traits: dict | None = None, find_trait_teams: bool = False,
                     progress: Callable[[int, int], None] | None = None) -> dict:
    started = perf_counter()
    cost_first = budget is None or find_trait_teams
    if formation not in SEARCH_SLOTS:
        raise ValueError('지원하는 공격진 포메이션을 선택해주세요.')
    max_grade = grade if max_grade is None else max_grade
    if not 8 <= grade <= max_grade <= 11:
        raise ValueError('공격진 조합의 강화 범위는 8~11강에서 선택해주세요.')
    if focus not in FOCUS:
        raise ValueError('특성 우선순위를 확인해주세요.')
    traits = tuple(trait_codes) if trait_codes is not None else DEFAULT_TRAITS
    if len(traits) > 2 or len(set(traits)) != len(traits) or any(code not in ATTACK_TRAITS for code in traits):
        raise ValueError('공격진 특성은 서로 다른 필드 선수 특성을 두 개까지 선택해주세요.')
    rules = slot_traits or {}
    exact_pair = trait_codes is not None and len(traits) == 2 and not rules and not wing_dual_traits
    default_slots = SEARCH_SLOTS[formation]
    slots = ({slot: roles for slot, roles in {**default_slots, **DEFENCE_SLOTS}.items() if slot in rules}
             if rules else default_slots)
    if rules:
        if any(slot not in slots or rule['match'] not in ('any', 'all') or not 1 <= len(rule['codes']) <= 2
               or any(code not in ATTACK_TRAITS for code in rule['codes']) for slot, rule in rules.items()):
            raise ValueError('자리와 필드 선수 특성을 다시 확인해주세요.')
        traits = tuple(dict.fromkeys(code for rule in rules.values() for code in rule['codes']))
    if wing_dual_traits and len(traits) != 2:
        raise ValueError('양쪽 윙에 적용할 특성을 두 개 골라주세요.')
    if not 0 <= wing_min_weak_foot <= 5 or (squad_budget is not None and (budget is None or squad_budget < budget)):
        raise ValueError('약발 조건과 공격진 예산을 확인해주세요.')
    preferred = preferred_trait if preferred_trait is not None else FOCUS[focus]
    if preferred is not None and preferred not in traits:
        raise ValueError('선택한 특성 중에서 우선순위를 지정해주세요.')
    if color_ids is not None and not 1 <= len(color_ids) <= 6:
        raise ValueError('소속 팀컬러를 1~6개 선택해주세요.')
    colors = comparison_colors()
    index = {color['id']: color for color in colors['colors']}
    popular = list(dict.fromkeys(color_id for color_id in popular_team_colors() if color_id in index)) if color_ids is None else []
    wide = all_colors and color_ids is None
    excluded = set(excluded_color_ids or ())
    ids = [color_id for color_id in dict.fromkeys(color_ids if color_ids is not None else
           [*popular, *index] if wide else [*popular, *colors['defaults']]) if color_id not in excluded]
    if not wide:
        ids = ids[:6]
    if not ids or any(color_id not in index for color_id in ids):
        raise ValueError('공식 데이터센터에 있는 소속 팀컬러를 선택해주세요.')
    catalog_ready = perf_counter()
    positions = tuple(dict.fromkeys(chain.from_iterable(slots.values())))
    base_keys, trait_keys = _search_queries(slots, rules, traits)
    rankings, value_variants, checked_by_id = [], [], {}
    deferred = set()
    if progress:
        progress(0, len(ids))
    profile = market_profile(formation, grade, traits) if wide and allow_market_snapshot and not rules else None
    market = None
    market_profile_used = None
    static_traits = {}
    price_times = []
    prepared = None
    if allow_market_snapshot and (full := full_card_market.manifest()):
        with measure('full_market_prepare_cpu', thread_time):
            prepared = full_card_market.prepared_pages(full, ids, grade, (*base_keys, *trait_keys))
        if prepared is not None:
            market = (prepared, full['expires_at'])
            market_profile_used = 'full-card-market'
    if market is None and profile:
        with measure('market_snapshot_read'):
            market = read_snapshot(profile, list(index))
            if market:
                market_profile_used = profile.key
            elif profile.traits:
                market = read_snapshot(profile.base(), list(index))
                if market:
                    market_profile_used = profile.base().key
                static_traits = read_trait_index(profile)
    if market:
        price_times.append(market[1] - PRICE_TTL)
        prepared = market[0]
    with attack_card_batch([(color_id, grade, roles, trait) for color_id in ids for roles, trait in (*base_keys, *trait_keys)],
                           prepared=prepared):
        pending = {
            submit_profiled(_team_pool, _scan_team, color_id, grade, max_grade, budget, slots, traits, preferred,
                            allow_11_fallback, wide, wing_min_weak_foot, wing_dual_traits,
                            requirements=rules, queries=(base_keys, trait_keys), indexed_traits=static_traits.get(color_id),
                            find_trait_teams=find_trait_teams, exact_pair=exact_pair): color_id
            for color_id in ids
        }
        for future in as_completed(pending):
            color = index[pending[future]]
            try:
                card_count, result, upgrade, budget_upgrade, value, limit_reached, defer_traits, checked_at = future.result()
            except DatacenterError:
                checked_by_id[color['id']] = {**color, 'status': 'unavailable'}
            else:
                if checked_at:
                    price_times.append(checked_at)
                checked_by_id[color['id']] = {**color, 'status': 'matched' if result else 'no_lineup', 'cards': card_count,
                                              'limit_reached': limit_reached}
                if defer_traits:
                    deferred.add(color['id'])
                if result:
                    rankings.append(_lineup_entry(result, slots, traits, color, allow_11_fallback, upgrade, budget_upgrade))
                if value:
                    value_variants.append(_lineup_entry(value, slots, traits, color, allow_11_fallback))
            if progress and (len(checked_by_id) % 8 == 0 or len(checked_by_id) == len(ids)):
                progress(len(checked_by_id), len(ids))
    checked = [checked_by_id[color_id] for color_id in ids]
    if all(color['status'] == 'unavailable' for color in checked):
        raise DatacenterError('공식 데이터센터에서 비교할 선수 데이터를 불러오지 못했습니다.')
    order = {color_id: idx for idx, color_id in enumerate(ids)}
    if cost_first:
        rankings.sort(key=lambda entry: (int(entry[1]['total_bp']), -entry[1]['registered_slots'],
                                          -entry[1]['total_overall'], order[entry[1]['id']]))
    elif rules:
        rankings.sort(key=lambda entry: (entry[1]['registered_slots'], entry[0][4], entry[1]['lowest_overall'],
                                          -order[entry[1]['id']]), reverse=True)
    elif wing_dual_traits:
        rankings.sort(key=lambda entry: (entry[1]['registered_slots'], entry[1]['lowest_overall'], entry[0][4],
                                          -int(entry[1]['total_bp']), -entry[1]['total_salary']), reverse=True)
    elif traits:
        rankings.sort(key=lambda entry: ((entry[0][2], entry[0][1], entry[0][0]) if exact_pair else entry[0][:3],
                                          not entry[1]['uses_gold_fallback'] or bool(entry[1].get('budget_upgrade')),
                                          entry[0][3:],
                                          -order[entry[1]['id']]), reverse=True)
    else:
        rankings.sort(key=lambda entry: (entry[1]['registered_slots'], entry[1]['lowest_overall'], entry[0][4],
                                          -int(entry[1]['total_bp']), -entry[1]['total_salary']), reverse=True)
    lineups = [result for _, result in (rankings[:8] if wide else rankings)]
    value_lineups = []
    if not cost_first and wide and rankings:
        reference_score, reference_lineup = rankings[0]
        weakest_target = max(_MIN_VALUE_OVR, reference_score[-3] - 5)
        total_target = reference_lineup['total_overall'] - 4 * len(slots)
        eligible_value = [(score, lineup) for score, lineup in (*rankings, *value_variants)
                          if score[:4] == reference_score[:4] and score[-3] >= weakest_target
                          and lineup['total_overall'] >= total_target
                          and score[-2] * 100 >= budget * _MIN_VALUE_BUDGET_PERCENT]
        if any(score[-2] * 100 >= budget * _VALUE_BUDGET_PERCENT for score, _ in eligible_value):
            eligible_value = [(score, lineup) for score, lineup in eligible_value if score[-2] * 100 >= budget * _VALUE_BUDGET_PERCENT]
        by_cost = sorted(eligible_value, key=lambda entry: (entry[0][-2], -entry[1]['total_overall']))
        best_overall = -1
        used_colors = set()
        for _, lineup in by_cost:
            if lineup['id'] in used_colors:
                continue
            if lineup['total_overall'] <= best_overall:
                continue
            best_overall = lineup['total_overall']
            used_colors.add(lineup['id'])
            value_lineups.append(lineup)
            if len(value_lineups) == 3:
                break
    combinations_ready = perf_counter()
    origins = None
    if deferred:
        shown = (*lineups, *value_lineups)
        origins = (submit_profiled(_team_pool, _fill_slot_trait_origins, shown, deferred, rules) if rules else
                   submit_profiled(_team_pool, _fill_trait_origins, shown, deferred, traits[0], grade, positions, prepared))
    crossing_stats = (submit_profiled(_team_pool, _crossing_stats, [*lineups, *value_lineups]) if crossing else None)
    players = [player for lineup in (*lineups, *value_lineups) for player in lineup['players']]
    rate_keys = {(player['sp_id'], player['grade'], player['registered_position']) for player in players}
    pick_scope, picks = attack_ranker_pick_rates(rate_keys) if rate_keys else (None, {})
    counts = attack_ranker_counts({card_id for card_id, grade, position in rate_keys
                                  if (card_id, grade, position) not in picks}) if rate_keys else {}
    for player in players:
        player['ranker_pick'] = picks.get((player['sp_id'], player['grade'], player['registered_position']))
        player['ranker_appearances'] = counts.get(player['sp_id']) if player['ranker_pick'] is None else None
    if origins:
        origins.result()
    if crossing_stats:
        crossing_stats.result()
        if not rules and not cost_first:
            _rank_crossing_lineups(lineups)
    timings = {'catalog': round((catalog_ready - started) * 1000),
               'combinations': round((combinations_ready - catalog_ready) * 1000),
               'ranker_and_traits': round((perf_counter() - combinations_ready) * 1000)}
    return {'timings_ms': timings,
            **({'price_checked_at': datetime.fromtimestamp(min(price_times), timezone.utc).isoformat()} if price_times else {}),
            **({'market_expires_at': market[1], 'market_profile': market_profile_used} if market else {}),
            'lineups': lineups, 'value_lineups': value_lineups, 'checked': checked, 'grade': grade, 'max_grade': max_grade, 'focus': focus,
            'traits': [{'code': trait, 'label': labels()['traits'][str(trait)]} for trait in traits],
            'preferred_trait': preferred, 'pick_scope': pick_scope, 'budget_bp': str(budget) if budget is not None else None,
            **({'wing_pair_only': True} if formation == WING_PAIR_SCOPE else {'formation': formation}),
            'slot_count': len(slots),
            **({'slot_traits': rules} if rules else {}),
            **({'wing_min_weak_foot': wing_min_weak_foot} if wing_min_weak_foot else {}),
            **({'wing_dual_traits': True} if wing_dual_traits else {}),
            **({'crossing': True} if crossing else {}),
            **({'squad_budget_bp': str(squad_budget), 'estimated_attack_budget': estimated_attack_budget}
               if squad_budget is not None else {}),
            **({'lowest_cost': True} if cost_first else {'budget_target_percent': _TARGET_BUDGET_PERCENT}),
            'excluded_teams': [color['name'] for color in index.values() if color['id'] in excluded],
            'team_scope': 'all' if wide else 'selected' if color_ids is not None else 'daily' if ids == popular[:6] else 'default'}


def chat_attack_summary(result: dict) -> str:
    count = result.get('slot_count', 4)
    targeted = result.get('slot_traits')
    scope = ('양쪽 윙' if result.get('wing_pair_only') else
             f"{result.get('formation', DEFAULT_FORMATION)} {'요청 포지션' if targeted else '공격진'} {count}명")
    if not result['lineups']:
        if result.get('budget_bp', '') is None:
            return f'조회한 소속 팀컬러에서 요청한 특성을 모두 적용할 수 있는 {scope} 조합을 찾지 못했어요.'
        return f'조회한 소속 팀컬러에서 예산에 맞는 {scope} 조합을 찾지 못했어요.'
    lines = [f'{scope} 조합을 찾았어요.']
    for lineup in result['lineups'][:3]:
        players = ', '.join(f"{player['slot']} {player['name']} {player['grade']}강" for player in lineup['players'])
        coverage = (f'포지션별 특성 {len(targeted)}자리 충족' if targeted else
                    '양쪽 윙 두 특성 동시' if result.get('wing_dual_traits') else
                    f"두 특성 동시 {lineup['dual']}/{count}명" if len(result['traits']) == 2 else
                    f"{result['traits'][0]['label']} {lineup['covered']}/{count}명" if result['traits'] else
                    f"등록 포지션 {lineup['registered_slots']}/{count}명 · 최저 OVR {lineup['lowest_overall']}")
        lines.append(f"• {lineup['name']} · {coverage} · {format_bp(int(lineup['total_bp']))} · 급여 {lineup['total_salary']}\n{players}")
    return '\n\n'.join(lines)
