"""Compare staged purchases using guaranteed Black Festa FC."""

from bisect import bisect_left, bisect_right
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from itertools import islice
import re

from app.services import scout_shop_black_festa as festa
from app.services.scout_notices import normalized
from app.services.scout_shop_sources import shop_product_url


_CART = re.compile(r'장바구니|(?:두|세|네|[2-9])\s*(?:상품|패키지).{0,14}(?:순서|먼저)|구매\s*순서')
_PRICE = r'[0-9,]+(?:\s*만(?:\s*[0-9,]+\s*천)?|\s*천)?'
_REFERENCE = re.compile(
    rf'(?:상품(?:번호|코드)\s*|[?&]strPid=)(?P<code>pc-[a-f0-9]{{12}}|[0-9]+)'
    rf'|(?<![0-9,])(?P<price>{_PRICE})\s*(?P<unit>FC(?![a-z])|캐시|CASH(?![a-z])|원(?=\s*짜리|\s*(?:패키지|상품)))',
    re.I,
)
_QUANTITY = re.compile(r'^\s*(?:짜리\s*)?(?:(?:상품|패키지|상자|묶음)\s*)?'
                       r'(?:(?P<digits>[0-9]{1,6})\s*개|(?P<word>하나|둘|셋|넷|[한두세네]\s*개))')
_COUNTS = {'하나': 1, '한': 1, '둘': 2, '두': 2, '셋': 3, '세': 3, '넷': 4, '네': 4}
_CONNECTOR = re.compile(r'(?:,|\+|그리고|하고|이랑|랑|및|와|과|\n)')
_MAX_QUANTITY = 100


def requested(text: str) -> bool:
    if _CART.search(text):
        return True
    mentions_rebate = festa.mentioned(text) or re.search(r'기간제\s*FC', text, re.I)
    if not mentions_rebate:
        return False
    prices = list(_REFERENCE.finditer(text))
    return len(prices) > 1 or bool(prices and re.search(r'짜리|개씩|하나씩|둘 다|사고', text))


def payment_text(text: str) -> str:
    return _REFERENCE.sub(' ', text)


def product_code(product: dict) -> str:
    pid = product['id']
    return str(pid) if isinstance(pid, int) else 'pc-' + sha256(pid.encode()).hexdigest()[:12]


def _plain_name(name: str) -> str:
    return re.sub(r'^(?:\s*\[[^]]+\])+\s*', '', name).strip()


def _quantity(tail: str) -> int:
    match = _QUANTITY.match(tail)
    if not match:
        return 1
    if match['digits']:
        return int(match['digits'])
    word = match['word']
    return _COUNTS[word[0] if word.endswith('개') else word]


def request_items(text, catalog, parse_amount):
    references = list(_REFERENCE.finditer(text))
    if not references:
        names = [(normalized(_plain_name(p['name'])), p) for p in catalog]
        for part in _CONNECTOR.split(text):
            key = normalized(part)
            found = [(name, p) for name, p in names if len(name) >= 4 and name in key]
            if found:
                references.append((part, found))
            elif re.search(r'(?:[0-9]+\s*개|하나|두\s*개)', part):
                return {}, '상품명과 수량을 확인할 수 있도록 아래에서 상품을 선택해 주세요.'
        if not references:
            return {}, ''
        picks = Counter()
        for part, found in references:
            options = [p for name, p in found if not any(name != other and name in other for other, _ in found)]
            if len(options) != 1:
                return {}, '상품명이 비슷한 상품이 여러 개예요. 아래에서 살 상품을 선택해 주세요.'
            name = _plain_name(options[0]['name'])
            quantity = _quantity(part.split(name, 1)[-1]) if name in part else 1
            picks[product_code(options[0])] += quantity
        return dict(picks), ''

    picks = Counter()
    for index, reference in enumerate(references):
        count = _quantity(text[reference.end(): references[index + 1].start() if index + 1 < len(references) else None])
        if code := reference['code']:
            options = [p for p in catalog if product_code(p) == code]
        else:
            currency = 'FC' if reference['unit'].upper() == 'FC' else 'CASH'
            price = parse_amount(reference['price'])
            options = [p for p in catalog if p['currency'] == currency and p['price'] == price]
        if len(options) != 1:
            unit = reference['unit']
            reason = ('원화로 적은 금액과 일치하는 캐시 상품을 확인하지 못했어요. FC 결제 상품은 실제 FC 가격이 필요해요.'
                      if not options and unit == '원' else '상품을 하나로 확인하지 못했어요.')
            return {}, reason + ' 아래에서 살 상품을 선택해 주세요.'
        picks[product_code(options[0])] += count
    return dict(picks), ''


def catalog_options(products):
    return [{'code': product_code(p), 'name': p['name'], 'price': p['price'], 'currency': p['currency'],
             'limit': p['limit'], 'coins': festa.product_coins(p)}
            for p in sorted(products, key=lambda p: (not festa.product_coins(p), p['currency'] != 'FC', -p['price'], p['name']))
            if p['limit'] != 0]


def _counts(picks):
    counts = Counter()
    for index, quantity in picks:
        counts[index] += quantity
    return tuple(sorted(counts.items()))


def _all_carts(rated, limit, coins):
    available = [(i, product['price'], product['limit'], reward.expected or 0, coins[i])
                 for i, (product, reward) in enumerate(rated) if product['price'] <= limit
                 and (reward.expected or coins[i]) and product['limit'] != 0]

    def carts(index, remaining, picks, value, earned):
        if index == len(available):
            yield picks, (limit - remaining, value, earned)
            return
        sku, price, cap, points, per_pack = available[index]
        maximum = remaining // price
        if cap is not None:
            maximum = min(maximum, cap)
        for quantity in range(maximum + 1):
            yield from carts(index + 1, remaining - price * quantity,
                             (*picks, (sku, quantity)) if quantity else picks,
                             value + points * quantity, earned + per_pack * quantity)

    capacity = 40_000
    options = list(islice(carts(0, limit, (), 0, 0), capacity + 1))
    return dict(options) if len(options) <= capacity else None


def checkout_limit(rated, game_rated, maximum_fc, budget, progress):
    if progress is None:
        return maximum_fc
    ratio = max((festa.product_coins(p) / p['price'] for p, _ in rated), default=0)
    pc_ratio = max((festa.product_coins(p) / p['price'] for p, _ in game_rated), default=0)
    # Start above the largest possible bonus and then tighten the bound using the coin yield.
    pc_cap = sum(min(budget // p['price'], p['limit'] if p['limit'] is not None else budget // p['price'])
                 * festa.product_coins(p) for p, _ in game_rated)
    initial_coins = min(pc_cap, int(budget * pc_ratio) + 1)
    cap = int((maximum_fc + festa.minimum_fc(1400 + initial_coins, progress)) / max(0.1, 1 - 10 * ratio)) + 1
    while True:
        narrower = maximum_fc + festa.minimum_fc(int(cap * ratio) + initial_coins, progress)
        if narrower >= cap:
            return cap
        cap = narrower


def purchase_options(rated, game_rated, maximum_fc, budget, progress, pack_frontier, pc_frontier, *, exact_only=False):
    web_coins = [festa.product_coins(product) if progress is not None else 0 for product, _ in rated]
    pc_coins = [festa.product_coins(product) if progress is not None else 0 for product, _ in game_rated]
    has_web_coins = any(web_coins)
    gross_cap = checkout_limit(rated, game_rated, maximum_fc, budget, progress)
    web_options = _all_carts(rated, gross_cap, web_coins) if has_web_coins else None
    exhaustive = not has_web_coins or web_options is not None
    if exact_only and not exhaustive:
        return [], False
    if web_options is None:
        web_options = {}
        for credit_per_coin in ((0, 10, 55, 110) if has_web_coins else (0,)):
            weighted = [({**product, 'price': max(1, product['price'] - count * credit_per_coin)}, reward)
                        for (product, reward), count in zip(rated, web_coins)] if credit_per_coin else rated
            for _, value, picks in pack_frontier(weighted, gross_cap, True):
                key = _counts(picks)
                price = sum(rated[index][0]['price'] * count for index, count in key)
                if price <= gross_cap:
                    web_options[key] = (price, value, sum(web_coins[index] * count for index, count in key))

    if any(pc_coins) and (pc_options := _all_carts(game_rated, budget, pc_coins)) is not None:
        return [(cash, value, picks, coins, web_options) for picks, (cash, value, coins) in pc_options.items()], exhaustive
    return [(cash, value, _counts(picks), sum(pc_coins[i] * n for i, n in picks), web_options)
            for cash, value, picks in pc_frontier], exhaustive and not any(pc_coins)


def ticket_options(frontiers, allowance):
    options = [(0, 0, ())]
    for kind, frontier in frontiers.items():
        by_cost = {cost: (value, plans) for cost, value, plans in options}
        for fc, bp, plan in frontier:
            for cost, value, previous in options:
                total = fc + cost
                if total <= allowance and bp + value > by_cost.get(total, (0, ()))[0]:
                    by_cost[total] = bp + value, (*previous, (kind, plan))
        options = [(0, 0, ())]
        for total, (value, plans) in sorted(by_cost.items()):
            if value > options[-1][1]:
                options.append((total, value, plans))
    return options


def _purchase_order(products, quantities, rebate, initial_coins):
    prices = tuple(product['price'] for product in products)
    coins = tuple(festa.product_coins(product) for product in products)

    # The last payment can use only the coins earned by the preceding purchases.
    @lru_cache(maxsize=None)
    def solve(counts):
        if not any(counts):
            return 0, ()
        gross = sum(price * count for price, count in zip(prices, counts))
        earned = initial_coins + sum(coin * count for coin, count in zip(coins, counts))
        last_options = sorted((gross - rebate(earned - coins[i]), i) for i, count in enumerate(counts) if count)
        best = None
        for needed, index in last_options:
            if best is not None and needed >= best[0]:
                break
            start, earlier = solve(counts[:index] + (counts[index] - 1,) + counts[index + 1:])
            candidate = max(start, needed), (*earlier, index)
            if best is None or candidate < best:
                best = candidate
            if best[0] == max(0, last_options[0][0]):
                break
        return best

    needed, order = solve(quantities)
    steps = []
    for index in order:
        product = products[index]
        price = prices[index]
        earned_fc = rebate(initial_coins + coins[index]) - rebate(initial_coins)
        initial_coins += coins[index]
        if steps and steps[-1]['id'] == product['id']:
            steps[-1]['quantity'] += 1
            steps[-1]['earned_fc'] += earned_fc
        else:
            steps.append({'id': product['id'], 'name': product['name'], 'quantity': 1, 'unit_fc': price,
                          'earned_fc': earned_fc, 'url': shop_product_url(product['id'])})
    return needed, steps


def optimize_plans(rated, game_rated, candidates, tickets, funding, topups, budget, progress, target=None):
    cash_values, funded_fc, _ = zip(*funding)
    ticket_prices, ticket_values, _ = zip(*tickets)

    @lru_cache(maxsize=None)
    def rebate(coins):
        return festa.minimum_fc(coins, progress) if progress is not None else 0

    def score(points, paid, needed):
        if target is not None and points >= target:
            return True, -paid, points, -needed
        return False, points, -paid, -needed

    choices = {'packages': [], 'special': []}
    for cash, pc_value, pc_picks, pc_coins, web_options in candidates:
        available = funded_fc[bisect_right(cash_values, budget - cash) - 1]
        for picks, (gross, web_value, coins) in web_options.items():
            returned_fc = rebate(pc_coins + coins)
            remaining = available - gross + returned_fc
            if remaining < 0:
                continue
            points = pc_value + web_value
            most = bisect_right(ticket_prices, remaining) - 1
            ix = min(most, bisect_left(ticket_values, max(1, target - points))) if target is not None else most
            for option in ((0, ix) if ix else (0,)):
                ticket_cost, ticket_bp, ticket_plans = tickets[option]
                if not returned_fc and not ticket_plans:
                    continue
                if not picks and not pc_picks and len(ticket_plans) < 2:
                    continue
                total = gross + ticket_cost
                lower_fc = max(0, total - returned_fc)
                lower_cash = cash + cash_values[bisect_left(funded_fc, lower_fc)]
                kind = 'special' if ticket_plans else 'packages'
                value = int(points) + ticket_bp
                choices[kind].append((score(value, lower_cash, lower_fc), value, cash, pc_picks, pc_coins,
                                      picks, total, lower_fc, ticket_plans))

    results = []
    for options in choices.values():
        best, best_score = None, None
        for optimistic, points, cash, pc_picks, pc_coins, picks, total, lower_fc, ticket_plans in sorted(
                options, key=lambda row: row[0], reverse=True):
            if best_score is not None and optimistic <= best_score:
                break
            web = [(rated[i][0], count) for i, count in picks]
            needed, steps = _purchase_order(tuple(p for p, _ in web), tuple(n for _, n in web), rebate, pc_coins)
            needed = max(needed, lower_fc)
            ix = bisect_left(funded_fc, needed)
            if ix == len(funding) or cash + cash_values[ix] > budget:
                continue
            actual = score(points, cash + cash_values[ix], needed)
            if best_score is not None and actual <= best_score:
                continue
            pc = [(game_rated[i][0], count) for i, count in pc_picks]
            best = _quote(web, pc, steps, needed, total, cash, pc_coins, funding, ix, topups, rebate,
                          ticket_plans=ticket_plans)
            kinds = {kind for kind, _ in ticket_plans}
            kind = next(iter(kinds)) if len(kinds) == 1 else 'special' if kinds else 'packages'
            best.update(kind=kind, expected_bp=str(points), reaches_target=target is not None and points >= target)
            best_score = actual
        if best:
            results.append((best_score, best))
    return [plan for _, plan in sorted(results, key=lambda result: result[0], reverse=True)]


def cart_quote(catalog, picks, funding, topups, cash_limit, progress):
    if any(quantity < 1 for quantity in picks.values()) or sum(picks.values()) > _MAX_QUANTITY:
        return None, f'상품 수량은 1개 이상, 장바구니 전체 {_MAX_QUANTITY}개 이하로 선택해 주세요.'
    by_code = {product_code(p): p for p in catalog}
    web, pc = [], []
    for code, quantity in picks.items():
        product = by_code.get(code)
        if product is None:
            return None, '장바구니에 현재 판매를 확인할 수 없는 상품이 있어요.'
        if product['limit'] is not None and quantity > product['limit']:
            return None, f"{product['name']}은 현재 남은 구매 한도가 {product['limit']}개예요."
        (web if product['currency'] == 'FC' else pc).append((product, quantity))
    @lru_cache(maxsize=None)
    def rebate(coins):
        return festa.minimum_fc(coins, progress) if progress is not None else 0

    pc_cash = sum(p['price'] * n for p, n in pc)
    pc_coins = sum(festa.product_coins(p) * n for p, n in pc)
    gross_fc = sum(p['price'] * n for p, n in web)
    needed, steps = _purchase_order(tuple(p for p, _ in web), tuple(n for _, n in web), rebate, pc_coins)
    index = bisect_left(funding, needed, key=lambda row: row[1])
    if index == len(funding) or pc_cash + funding[index][0] > cash_limit:
        return None, f"이 장바구니에는 지원하는 계산 범위인 {cash_limit:,}원보다 많은 현금이 필요해요."
    return _quote(web, pc, steps, needed, gross_fc, pc_cash, pc_coins, funding, index, topups, rebate), ''


def _quote(web, pc, steps, needed, gross_fc, pc_cash, pc_coins, funding, index, topups, rebate, *, ticket_plans=()):
    charged_won, charged_fc, topup_ids = funding[index]
    baseline = bisect_left(funding, gross_fc, key=lambda row: row[1])
    baseline_won = pc_cash + funding[baseline][0] if baseline < len(funding) else None
    pc_fc = rebate(pc_coins)
    cashback_balance = pc_fc
    balance = charged_fc + pc_fc
    web_coins = {p['id']: festa.product_coins(p) for p, _ in web}
    for step in steps:
        cost = step['unit_fc']
        coins_per_item = web_coins[step['id']]
        step['used_fc'] = 0
        for _ in range(step['quantity']):
            used = min(cost, cashback_balance)
            step['used_fc'] += used
            newly_earned = rebate(pc_coins + coins_per_item) - rebate(pc_coins)
            pc_coins += coins_per_item
            cashback_balance += newly_earned - used
            balance += newly_earned - cost
        step['balance_fc'] = balance

    ticket_steps = []
    for kind, plan in ticket_plans:
        cost = plan['spent_fc']
        used = min(cost, cashback_balance)
        cashback_balance -= used
        balance -= cost
        ticket_steps.append({**plan, 'kind': kind, 'used_fc': used, 'balance_fc': balance})
    return {
        'paid_won': pc_cash + charged_won, 'baseline_won': baseline_won,
        'charged_won': charged_won, 'initial_fc': charged_fc, 'needed_fc': needed,
        'reused_fc': sum(step['used_fc'] for step in steps + ticket_steps), 'pc_cash': pc_cash,
        'pc_fc': pc_fc,
        'steps': steps, 'topups': [{'name': topups[i]['name'], 'quantity': count, 'unit_won': topups[i]['price'],
                                   'url': shop_product_url(topups[i]['id'])}
                                  for i, count in Counter(topup_ids).items()],
        'pc_items': [{'name': p['name'], 'quantity': n, 'url': p['url']} for p, n in pc],
        'reference_terms': any(p.get('reference_url') for p, _ in pc),
        **({'ticket_steps': ticket_steps} if ticket_steps else {}),
    }
