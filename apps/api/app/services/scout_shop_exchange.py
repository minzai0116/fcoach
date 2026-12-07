from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from functools import lru_cache
from itertools import accumulate
from math import gcd


@dataclass(frozen=True)
class ExchangeBox:
    name: str
    cost: int
    expected_bp: float | None
    incomplete: bool
    quantity: int = 1
    limit: int | None = None


@lru_cache(maxsize=16)
def _cash_costs(topups: tuple[tuple[int, ...], ...], maximum_fc: int) -> tuple[int, tuple[int, ...]]:
    step = gcd(*(rate[1] for rate in topups))
    targets = (maximum_fc + step - 1) // step
    bundle_costs = [(won, fc // step) for won, fc, *cap in topups if not cap]
    costs = [0] * (targets + 1)
    for target in range(1, len(costs)):
        costs[target] = min(won + costs[max(0, target - units)] for won, units in bundle_costs)
    for won, fc, *cap in topups:
        if cap:
            units = fc // step
            for _ in range(cap[0]):
                for target in range(targets, 0, -1):
                    costs[target] = min(costs[target], won + costs[max(0, target - units)])
    return step, tuple(costs)


def exchange_quotes(boxes: list[ExchangeBox], hits: dict[int, tuple[float, ...]], ticket_costs: tuple[int, ...],
                    allowance: int | None, topups: tuple[tuple[int, ...], ...] = (), cash_budget: int | None = None,
                    *, cash_unit: str = 'KRW') -> list[dict]:
    if not boxes:
        return []
    if topups:
        step, cash_costs = _cash_costs(topups, ticket_costs[-1])
        budgets = tuple(cash_costs[(fc + step - 1) // step] for fc in ticket_costs)
        budget, unit = cash_budget, cash_unit
    else:
        budgets, budget, unit = ticket_costs, allowance, 'FC'
    draws_at_budget = bisect_right(budgets, budget) - 1 if budget is not None else None
    quotes = []
    for box in boxes:
        distribution = hits[box.cost]
        cdf = tuple(accumulate(distribution))
        middle = bisect_left(cdf, 0.5 - 1e-12)
        threshold = budgets[middle]
        quote = {'name': box.name, 'cost': box.cost, 'quantity': box.quantity, 'limit': box.limit,
                 'expected_bp': str(round(box.expected_bp)) if box.expected_bp is not None else None,
                 'incomplete': box.incomplete, 'budget_unit': unit,
                 'budget_50': threshold, 'budget_90': budgets[bisect_left(cdf, 0.9 - 1e-12)],
                 'mean_budget': round(sum(amount * chance for amount, chance in zip(budgets, distribution)))}
        if draws_at_budget is not None:
            current = min(1.0, cdf[min(draws_at_budget, len(cdf) - 1)])
            quote['reach_pct'] = round(current * 100, 2)
            if box.expected_bp is not None:
                quote['expected_first_bp'] = str(round(current * box.quantity * box.expected_bp))
        # An additional spending scenario is only shown near the requested cash budget.
        if unit == 'KRW' and budget is not None and 0 < threshold - budget <= 50_000:
            odds = min(1.0, cdf[min(bisect_right(budgets, threshold) - 1, len(cdf) - 1)])
            quote['nearby'] = {'extra_won': threshold - budget, 'total_won': threshold, 'reach_pct': round(odds * 100, 2),
                               'expected_box_gain_bp': str(round((odds - current) * box.expected_bp))
                               if box.expected_bp is not None else None}
        quotes.append(quote)
    return quotes
