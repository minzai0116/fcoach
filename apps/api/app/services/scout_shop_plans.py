"""Optimize cash top-ups and web/in-game package purchases within hard limits."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter
from decimal import Decimal
from math import gcd

from app.services import scout_shop_black_festa as black_festa
from app.services.scout_shop_rewards import Reward, _sum_rewards
from app.services.scout_shop_sources import shop_product_url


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
