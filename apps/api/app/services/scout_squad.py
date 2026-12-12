"""Select an eligible starting eleven from the published market."""

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from heapq import nlargest
from itertools import combinations

from app.services.attack_scout import DEFENCE_SLOTS, SLOTS
from app.services.card_catalog import GRADE_OVR, published_attributes
from app.services.feed_features import labels
from app.services.full_card_market import lineup_catalog
from app.services.player_datacenter import is_recruitable_card


SALARY_LIMIT = 315
SALARY_NOTICE = {'title': '넥슨 공식 대표팀 급여 안내', 'url': 'https://fconline.nexon.com/news/notice/view?n4ArticleSN=6337'}

_FOUR = ('LB', 'LCB', 'RCB', 'RB')
_THREE = ('LCB', 'CB', 'RCB')
_FIVE = ('LWB', 'LCB', 'CB', 'RCB', 'RWB')
_STRIKERS = ('LS', 'RS')
_WINGERS = ('LW', 'ST', 'RW')
_PIVOT = ('LDM', 'RDM')
_MIDFIELD = ('LCM', 'CM', 'RCM')
_WIDE = ('LM', 'RM')
_HALF = ('LAM', 'RAM')
_FLAT_FOUR = ('LM', 'LCM', 'RCM', 'RM')

FORMATIONS = {
    '4-2-2-2': (_STRIKERS, _WIDE, _PIVOT, _FOUR),
    '4-2-2-1-1': (('ST',), ('CAM',), _WIDE, _PIVOT, _FOUR),
    '4-1-2-3': (_WINGERS, ('LCM', 'RCM'), ('CDM',), _FOUR),
    '4-2-1-3': (_WINGERS, ('CAM',), _PIVOT, _FOUR),
    '4-2-3-1': (('ST',), ('LAM', 'CAM', 'RAM'), _PIVOT, _FOUR),
    '4-3-3': (_WINGERS, _MIDFIELD, _FOUR),
    '4-4-2': (_STRIKERS, _FLAT_FOUR, _FOUR),
    '4-1-4-1': (('ST',), _FLAT_FOUR, ('CDM',), _FOUR),
    '4-1-2-1-2': (_STRIKERS, ('CAM',), ('LCM', 'RCM'), ('CDM',), _FOUR),
    '4-3-1-2': (_STRIKERS, ('CAM',), _MIDFIELD, _FOUR),
    '4-3-2-1': (('ST',), _HALF, _MIDFIELD, _FOUR),
    '4-2-4': (('LW', 'LS', 'RS', 'RW'), ('LCM', 'RCM'), _FOUR),
    '4-5-1': (('ST',), ('LM', 'LCM', 'CM', 'RCM', 'RM'), _FOUR),
    '3-4-3': (_WINGERS, _FLAT_FOUR, _THREE),
    '3-5-2': (_STRIKERS, ('LM', 'LCM', 'CAM', 'RCM', 'RM'), _THREE),
    '3-4-2-1': (('ST',), _HALF, _FLAT_FOUR, _THREE),
    '3-4-1-2': (_STRIKERS, ('CAM',), _FLAT_FOUR, _THREE),
    '3-1-4-2': (_STRIKERS, _FLAT_FOUR, ('CDM',), _THREE),
    '5-2-3': (_WINGERS, _PIVOT, _FIVE),
    '5-3-2': (_STRIKERS, _MIDFIELD, _FIVE),
    '5-4-1': (('ST',), _FLAT_FOUR, _FIVE),
    '5-2-1-2': (_STRIKERS, ('CAM',), _PIVOT, _FIVE),
    '5-2-2-1': (('ST',), _HALF, _PIVOT, _FIVE),
}
_REGISTERED = {
    **SLOTS, **DEFENCE_SLOTS, 'ST': ('ST', 'CF'), 'LW': ('LW', 'LM'), 'RW': ('RW', 'RM'),
    'LDM': ('LDM', 'CDM'), 'RDM': ('RDM', 'CDM'), 'LCM': ('LCM', 'CM'), 'RCM': ('RCM', 'CM'),
    'LAM': ('LAM', 'CAM', 'LM', 'LW'), 'RAM': ('RAM', 'CAM', 'RM', 'RW'),
    'LWB': ('LWB', 'LB'), 'RWB': ('RWB', 'RB'),
}
_STRIKER = frozenset(('LS', 'RS', 'ST'))
_FLANK = frozenset(('LM', 'RM', 'LW', 'RW', 'LAM', 'RAM', 'LWB', 'RWB', 'LB', 'RB'))
STYLE_LABELS = {'balanced': '밸런스', 'runs': '침투·역습', 'cross': '크로스', 'possession': '짧은 패스·점유',
                'press': '압박·수비'}
_STYLE_TRAITS = {
    'balanced': ({51: 2, 52: 2, 55: 1, 63: 2, 66: 1}, {55: 1, 63: 2, 65: 2}, {53: 1, 55: 1, 59: 2, 62: 1, 67: 1}),
    'runs': ({52: 3, 63: 3, 55: 1}, {63: 2, 65: 1, 55: 1}, {59: 2, 55: 1}),
    'cross': ({51: 4, 50: 3, 64: 1}, {10: 2, 63: 1, 65: 1}, {59: 2}),
    'possession': ({59: 3, 65: 2}, {65: 3, 59: 2}, {59: 3, 65: 1}),
    'press': ({55: 2, 54: 1}, {55: 2, 54: 2}, {53: 2, 54: 2, 55: 2, 56: 1, 62: 1, 67: 1}),
}
_STYLE_STATS = {
    'balanced': (('골 결정력', '가속력', '침착성'), ('가속력', '드리블', '크로스'), ('짧은 패스', '볼 컨트롤', '가로채기')),
    'runs': (('가속력', '속력', '위치 선정'), ('가속력', '속력', '드리블'), ('시야', '긴 패스', '가속력')),
    'cross': (('헤더', '점프', '위치 선정'), ('크로스', '커브', '가속력'), ('짧은 패스', '긴 패스', '시야')),
    'possession': (('짧은 패스', '볼 컨트롤', '밸런스'), ('짧은 패스', '볼 컨트롤', '드리블'), ('짧은 패스', '시야', '볼 컨트롤')),
    'press': (('스태미너', '가속력', '적극성'), ('스태미너', '가속력', '가로채기'), ('가로채기', '태클', '스태미너')),
}
_DEFENSIVE = frozenset((*_FOUR, *_THREE, *_FIVE))
_DEFENCE_STATS = ('가로채기', '태클', '속력')
_KEEPER_STATS = ('GK 반응속도', 'GK 다이빙', 'GK 위치 선정')
_WIDTH = 100
_CANDIDATES_PER_SLOT = 36


@dataclass(frozen=True, slots=True)
class Option:
    sp_id: int
    name: str
    season: str
    grade: int
    salary: int
    bp: int
    ovr: int
    position: str
    fit: float
    trait_codes: tuple[int, ...]
    checked_at: int
    pin: int
    evidence: tuple[tuple[str, int], ...] = ()

    @property
    def player(self) -> int:
        return self.sp_id % 1_000_000


@dataclass(frozen=True, slots=True)
class Selection:
    bp: int
    salary: int
    score: float
    used: frozenset[int]
    pins: int
    options: tuple[Option, ...]


def _role(slot: str) -> int:
    return 0 if slot in _STRIKER else 1 if slot in _FLANK else 2


def _option_pools(rows: list, slots: tuple[str, ...], settings: dict) -> dict[str, list[Option]]:
    pools: dict[str, list[Option]] = {slot: [] for slot in slots}
    style = settings['style']
    pins = {pin['player']: (index, pin) for index, pin in enumerate(settings['pins'])}
    fixed_slots = {pin['slot']: pin['player'] for pin in settings['pins'] if pin.get('slot')}
    for sp_id, name, season, salary, feet, positions, prices, colors, traits, checked_at in rows:
        if settings['color_id'] and settings['color_id'] not in colors or not is_recruitable_card(sp_id):
            continue
        player = sp_id % 1_000_000
        index, pin = pins.get(player, (-1, {}))
        if pin.get('sp_id') and pin['sp_id'] != sp_id or pin.get('classes') and sp_id // 1_000_000 not in pin['classes']:
            continue
        grade_choices = ([pin['grade']] if pin.get('grade') else range(settings['min_grade'], settings['max_grade'] + 1))
        valid_prices = [(grade, int(price)) for grade in grade_choices if (price := prices.get(str(grade)))
                        and 0 < int(price) <= settings['budget']]
        if not valid_prices or salary >= settings['salary']:
            continue
        for slot in slots:
            if (slot in fixed_slots and fixed_slots[slot] != player or pin.get('slot') and pin['slot'] != slot):
                continue
            roles = _REGISTERED.get(slot, (slot,))
            base = max((positions[role] for role in roles if role in positions), default=0)
            if not base:
                continue
            preferred = ({57: 2, 60: 1} if slot == 'GK' else _STYLE_TRAITS[style][_role(slot)])
            related = tuple(code for code in traits if code in preferred)
            bonus = sum(preferred[code] for code in related)
            if style == 'cross' and slot in _FLANK and len(feet) == 2:
                bonus += .5 * max(0, int(feet[0 if slot.startswith('L') else 1]) - 3)
            for grade, bp in valid_prices:
                ovr = base + GRADE_OVR[grade] - GRADE_OVR[8]
                pools[slot].append(Option(sp_id, name, season, grade, salary, bp, ovr, slot, ovr + min(5, bonus),
                                          related, checked_at, 1 << index if index >= 0 else 0))
    return pools


def _shortlist(options: list[Option], budget: int) -> list[Option]:
    if len(options) <= _CANDIDATES_PER_SLOT:
        return options
    def quality(option):
        return option.fit, -option.bp, -option.salary
    def diverse(items, limit):
        best = {}
        for item in items:
            best.setdefault(item.player, item)
            if len(best) == limit:
                break
        return list(best.values())

    strong = diverse(sorted(options, key=quality, reverse=True), 14)
    affordable = diverse(sorted(options, key=lambda o: (o.fit - 30 * o.bp / budget - .7 * o.salary, *quality(o)), reverse=True), 12)
    cheap = diverse(sorted(options, key=lambda o: (o.bp, o.salary, -o.fit)), 5)
    low_salary = diverse(sorted(options, key=lambda o: (o.salary, -o.fit, o.bp)), 5)
    pinned: dict[int, list[Option]] = defaultdict(list)
    for option in options:
        if option.pin:
            pinned[option.pin].append(option)
    keep = [item for choices in pinned.values()
            for item in (*nlargest(4, choices, key=quality), *sorted(choices, key=lambda o: (o.bp, o.salary))[:3])]
    return list(dict.fromkeys([*strong, *affordable, *cheap, *low_salary, *keep]))


def _style_evidence(pools: dict[str, list[Option]], style: str) -> dict[str, list[Option]]:
    if style not in _STYLE_STATS:
        return pools
    keys = {sp_id for _, sp_id in nlargest(140, {(o.fit, o.sp_id) for items in pools.values() for o in items})}
    abilities = published_attributes(keys) if keys else {}
    for slot, options in pools.items():
        weights = (_KEEPER_STATS if slot == 'GK' else _DEFENCE_STATS if slot in _DEFENSIVE and style != 'press'
                   else _STYLE_STATS[style][_role(slot)])
        preferred_floor = max(option.ovr for option in options) - 9
        adjusted = []
        for option in options:
            attributes = abilities.get(option.sp_id, {})
            boost = GRADE_OVR[option.grade]
            evidence = tuple((stat, attributes[stat] + boost) for stat in weights if stat in attributes)
            fit = option.fit - .7 * max(0, preferred_floor - option.ovr)
            if evidence:
                # Use the card's positional OVR as the baseline so incomplete detail data has no default penalty.
                difference = sum(value - option.ovr for _, value in evidence) / len(evidence)
                fit += max(-5, min(5, difference / 3))
            adjusted.append(replace(option, fit=fit, evidence=evidence))
        pools[slot] = adjusted
    return pools


def _search(pools: dict[str, list[Option]], budget: int, cap: int, pin_count: int) -> Selection | None:
    order = sorted(pools, key=lambda slot: len(pools[slot]))
    limits = (1 << pin_count) - 1
    min_bp, min_pay, remaining_pins = [0] * 12, [0] * 12, [0] * 12
    for i in range(10, -1, -1):
        options = pools[order[i]]
        min_bp[i] = min_bp[i + 1] + min(option.bp for option in options)
        min_pay[i] = min_pay[i + 1] + min(option.salary for option in options)
        remaining_pins[i] = remaining_pins[i + 1]
        for option in options:
            remaining_pins[i] |= option.pin
    if min_bp[0] > budget or min_pay[0] > cap or remaining_pins[0] != limits:
        return None
    beam = [Selection(0, 0, 0, frozenset(), 0, ())]
    for i, slot in enumerate(order, 1):
        states = {}
        needed = limits & ~remaining_pins[i]
        price_limit, salary_limit = budget - min_bp[i], cap - min_pay[i]
        for state in beam:
            for option in pools[slot]:
                bp, salary = state.bp + option.bp, state.salary + option.salary
                pins = state.pins | option.pin
                if bp > price_limit or salary > salary_limit or option.player in state.used or pins & needed != needed:
                    continue
                used = state.used | {option.player}
                score = state.score + option.fit
                key = used, bp, salary, pins
                if key not in states or score > states[key].score:
                    states[key] = Selection(bp, salary, score, used, pins, (*state.options, option))
        if not states:
            return None
        if i == len(order):
            return max(states.values(), key=lambda state: (state.score, -state.bp, -state.salary))
        # Keep inexpensive and low-salary paths alongside the best current scores.
        beam = list(dict.fromkeys(state for stress in ((0, 0), (18, .65), (45, 1.25))
                                 for state in nlargest(_WIDTH // 3, states.values(),
                                                       key=lambda s: (s.pins.bit_count(), s.score - stress[0] * s.bp / budget - stress[1] * s.salary))))
    return None


def _improve(chosen: Selection, pools: dict[str, list[Option]], budget: int, cap: int) -> Selection:
    for _ in range(2):
        best = chosen
        for left, right in combinations(chosen.options, 2):
            fixed = chosen.used - {left.player, right.player}
            open_bp = budget - chosen.bp + left.bp + right.bp
            open_salary = cap - chosen.salary + left.salary + right.salary
            possible = [[card for card in pools[old.position] if card.pin == old.pin and card.player not in fixed]
                        for old in (left, right)]
            for first in possible[0]:
                for second in possible[1]:
                    gained = first.fit + second.fit - left.fit - right.fit
                    if (chosen.score + gained <= best.score or first.bp + second.bp > open_bp or
                            first.salary + second.salary > open_salary or first.player == second.player):
                        continue
                    options = tuple(first if old is left else second if old is right else old for old in chosen.options)
                    best = Selection(chosen.bp + first.bp + second.bp - left.bp - right.bp,
                                     chosen.salary + first.salary + second.salary - left.salary - right.salary,
                                     chosen.score + gained, fixed | {first.player, second.player}, chosen.pins, options)
        if best is chosen:
            break
        chosen = best
    return chosen


def build_squad(settings: dict) -> tuple[dict | None, str]:
    if not (catalog := lineup_catalog()):
        return None, '시세 데이터가 갱신 중이에요. 잠시 뒤 “같은 조건으로 다시”라고 물어보세요.'
    _, market = catalog
    rows = (*FORMATIONS[settings['formation']], ('GK',))
    slots = tuple(slot for row in rows for slot in row)
    pools = _option_pools(market, slots, settings)
    missing = [slot for slot, options in pools.items() if not options]
    if missing:
        label = '·'.join(missing)
        return None, f'현재 시세와 팀컬러 안에서 {label}에 배치할 카드를 찾지 못했어요. 예산이나 고정 선수 조건을 확인해 주세요.'
    known_pins = {option.pin for options in pools.values() for option in options if option.pin}
    unavailable = [pin['name'] for i, pin in enumerate(settings['pins']) if 1 << i not in known_pins]
    if unavailable:
        return None, f'{", ".join(unavailable)}의 고정 카드를 이 팀컬러·등록 포지션·예산에서 확인하지 못했어요. 시즌과 강화를 확인해 주세요.'
    trimmed = {slot: _shortlist(options, settings['budget']) for slot, options in pools.items()}
    candidates = _style_evidence(trimmed, settings['style'])
    chosen = _search(candidates, settings['budget'], settings['salary'], len(settings['pins']))
    if not chosen:
        return None, '비교한 후보에서 BP·급여·팀컬러와 고정 조건을 모두 충족하는 선발 11명을 찾지 못했어요. 예산이나 급여 조건을 바꿔 다시 비교할 수 있어요.'
    chosen = _improve(chosen, candidates, settings['budget'], settings['salary'])
    traits = labels()['traits']
    players = {o.position: {'position': o.position, 'sp_id': o.sp_id, 'name': o.name, 'season': o.season, 'grade': o.grade,
                            'salary': o.salary, 'bp': str(o.bp), 'ovr': o.ovr, 'locked': bool(o.pin),
                            'style_traits': [traits[str(code)] for code in o.trait_codes if str(code) in traits],
                            'style_stats': [{'label': label, 'value': value} for label, value in o.evidence]} for o in chosen.options}
    return {
        'formation': settings['formation'], 'team': settings['team'], 'color_id': settings['color_id'],
        'style': STYLE_LABELS[settings['style']], 'style_key': settings['style'],
        'budget': str(settings['budget']), 'salary_cap': settings['salary'], 'total_bp': str(chosen.bp),
        'total_salary': chosen.salary, 'average_ovr': round(sum(o.ovr for o in chosen.options) / 11, 1),
        'rows': [[players[slot] for slot in row] for row in rows],
        'checked_at': datetime.fromtimestamp(min(o.checked_at for o in chosen.options), timezone.utc).isoformat(),
        'min_grade': settings['min_grade'], 'max_grade': settings['max_grade'],
    }, ''
