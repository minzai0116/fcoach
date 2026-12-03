"""Rudolph board reset estimates and sequential Black Festa funding."""

from collections import Counter
from functools import lru_cache
from random import Random

from app.services import scout_shop_black_festa as festa


RESET_LABELS = {
    'full': '49칸 모두 개봉',
    'sss': 'SSS가 나오면 리셋',
    'early_ss': 'SSS 또는 첫 두 칸에서 SS가 나오면 리셋',
}
RESET_TRIALS = 8192
# FC prices, ticket quantities and Black Festa coins from the Rudolph shop.
TICKET_PRODUCTS = (
    (990, 1, 2), (4950, 5, 10), (1900, 1, 4), (2100, 1, 5),
    (7500, 4, 15), (14900, 8, 30), (1400, 0, 3),
)


@lru_cache(maxsize=6)
def reset_outcomes(rule: str, sizes: tuple[int, ...], maximum: int):
    """Count outcomes for each paid prefix, including free openings on completed boards."""
    faces = [grade for grade, count in enumerate(sizes) for _ in range(count)]
    board_size = len(faces)
    seeds = Random(261203)
    rng = Random()
    history = [Counter() for _ in range(maximum + 1)]
    for _ in range(RESET_TRIALS):
        rng.seed(seeds.getrandbits(64))
        counts = [0] * len(sizes)
        board = faces.copy()
        history[0][tuple(counts)] += 1
        for tickets in range(1, maximum + 1):
            paid = True
            while paid:
                grade_index = rng.randrange(len(board))
                grade = board[grade_index]
                opened = board_size - len(board) + 1
                board[grade_index] = board[-1]
                board.pop()
                counts[grade] += 1
                completed = not board
                if completed or grade == 0 or (rule == 'early_ss' and grade == 1 and opened <= 2):
                    board = faces.copy()
                paid = completed
            history[tickets][tuple(counts)] += 1
    return history


class FestaWallet:
    def __init__(self, balance: int, progress: int):
        self.balance = balance
        self.progress = progress
        self.rebate = lru_cache(maxsize=512)(self.rebate)
        self.order = lru_cache(maxsize=32000)(self.order)

    def rebate(self, coins: int) -> int:
        return festa.minimum_fc(coins, self.progress)

    def gross_limit(self) -> int:
        cap = self.balance + self.rebate(1400)
        while True:
            # The most generous product awards one coin per 420 FC.
            tighter = self.balance + self.rebate(cap // 420)
            if tighter >= cap:
                return cap
            cap = tighter

    @staticmethod
    def tally(counts: tuple[int, ...]) -> tuple[int, int]:
        return (sum(count * row[0] for count, row in zip(counts, TICKET_PRODUCTS)),
                sum(count * row[2] for count, row in zip(counts, TICKET_PRODUCTS)))

    def order(self, counts: tuple[int, ...]) -> tuple[int, tuple[int, ...]]:
        if not any(counts):
            return 0, ()
        if counts[3] and counts[2] < 10:
            return self.balance + 1, ()
        gross, coins = self.tally(counts)
        candidates = sorted((gross - self.rebate(coins - row[2]), index)
                            for index, row in enumerate(TICKET_PRODUCTS) if counts[index])
        best = self.balance + 1, ()
        for final_payment, index in candidates:
            if final_payment >= best[0]:
                break
            previous = (*counts[:index], counts[index] - 1, *counts[index + 1:])
            if index == len(TICKET_PRODUCTS) - 1:
                tickets = sum(number * slot[1] for number, slot in zip(previous[2:6], TICKET_PRODUCTS[2:6]))
                if tickets < 7 * counts[-1]:
                    continue
            earlier_cost, earlier = self.order(previous)
            required = max(earlier_cost, final_payment)
            if required < best[0]:
                best = required, (*earlier, index)
        return best

    def receipt(self, counts: tuple[int, ...], names: tuple[str, ...]) -> dict:
        _, order = self.order(counts)
        steps = []
        coins = used = 0
        cashback = 0
        for index in order:
            cost, _, earned_coins = TICKET_PRODUCTS[index]
            spent_bonus = min(cost, cashback)
            credit = self.rebate(coins + earned_coins) - self.rebate(coins)
            coins += earned_coins
            used += spent_bonus
            cashback += credit - spent_bonus
            if steps and steps[-1]['name'] == names[index]:
                steps[-1]['quantity'] += 1
                steps[-1]['earned_fc'] += credit
            else:
                steps.append({'name': names[index], 'quantity': 1, 'unit_fc': cost, 'earned_fc': credit})
        return {'coins': coins, 'earned_fc': self.rebate(coins), 'used_fc': used,
                'prior_entries': self.progress, 'steps': steps, 'url': festa.URL}


def special_bundles(cap: int):
    """All legal bundle quantities within the gross bound, including smaller purchases."""
    for sale in range(min(10, cap // 1900) + 1):
        after_sale = cap - sale * 1900
        for singles in range((after_sale // 2100 if sale == 10 else 0) + 1):
            after_singles = after_sale - singles * 2100
            for large in range(after_singles // 14900 + 1):
                balance = after_singles - large * 14900
                for small in range(balance // 7500 + 1):
                    tickets = sale + singles + 4 * small + 8 * large
                    yield tickets, (cap - balance + small * 7500, (sale, singles, small, large))
