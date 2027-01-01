"""Select an eligible starting eleven from the published market."""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from heapq import nlargest
from itertools import combinations
from math import sqrt

from app.services.attack_scout import DEFENCE_SLOTS, SLOTS
from app.services.card_catalog import GRADE_OVR, published_attributes
from app.services.feed_features import GOLD_TRAIT_CODES, feature, labels
from app.services.full_card_market import lineup_catalog, lineup_evidence
from app.services.player_datacenter import is_recruitable_card
from app.services.ranker_squad_profiles import POSITION_GROUP, RankerProfile, summarize_lineups
from app.services.scout_price import format_bp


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
_CENTER_BACK = frozenset(_THREE)
_ATTACK_SLOTS = frozenset((*_STRIKER, 'CF', 'LW', 'RW', 'LM', 'RM', 'LAM', 'CAM', 'RAM'))
_REQUIRED_DUAL = _ATTACK_SLOTS | _CENTER_BACK
_OUTFIELD_NEW_TRAITS = GOLD_TRAIT_CODES - {57, 60, 68}
_CB_TRAITS = (67, 53, 62, 64, 56, 54, 55)
_DEFENCE_STATS = ('가로채기', '태클', '속력', '몸싸움')
_KEEPER_STATS = ('GK 반응속도', 'GK 다이빙', 'GK 위치 선정', 'GK 핸들링')
_WIDTH = 100
_TARGET_PERCENT = 90
_MAX_TARGET_SCORE_LOSS = 8
_LOW_BUDGET = 10_000_000_000
_ROLE_FIT_WEIGHTS = (1.4, 1.35, 1.0, .75, .45)
_ATTACK_MOBILITY = frozenset((52, 63, 65))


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
    trade_seen: bool
    rank_share: float | None
    intrinsic_new_traits: tuple[int, ...] = ()
    extra_new_trait: int | None = None
    ranker_lineup_uses: int = 0
    evidence: tuple[tuple[str, int], ...] = ()
    requested_traits_met: bool = False
    ranker_player_share: float | None = None
    attributes: tuple[tuple[str, int], ...] = ()
    ranker_card_share: float | None = None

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
    spent: tuple[int, ...] = (0, 0, 0, 0, 0)
    trait_matches: int = 0


def _role(slot: str) -> int:
    return 0 if slot in _STRIKER else 1 if slot in _FLANK else 2


def registered_roles(slot: str, formation: str) -> tuple[str, ...]:
    roles = _REGISTERED.get(slot, (slot,))
    # The two wide attacking midfielders in 4-2-2-2 may use registered CAM cards.
    return (*roles, 'CAM') if formation == '4-2-2-2' and slot in ('LM', 'RM') and 'CAM' not in roles else roles


def _trait_setup(traits: set[int], slot: str, style: str, rule: dict) -> tuple[tuple[int, ...], int | None, bool]:
    if slot == 'GK':
        return tuple(sorted(traits & {57, 60, 68})), None, False
    typical = _CB_TRAITS if slot in _CENTER_BACK else tuple(_STYLE_TRAITS[style][_role(slot)])
    available = traits & _OUTFIELD_NEW_TRAITS
    inherent = tuple(sorted(available, key=lambda code: (typical.index(code) if code in typical else len(typical), code)))
    requested = set(rule.get('codes', ()))
    wants_any = rule.get('match') == 'any'
    missing = () if wants_any and requested.intersection(traits) else tuple(code for code in rule.get('codes', ()) if code not in traits)
    preference = (*typical, 55, 63, 59, 67)
    if slot in _ATTACK_SLOTS:
        preference = (*[code for code in typical if code in _ATTACK_MOBILITY], 63, 52, 65, *preference)
    needs_mobility = slot in _ATTACK_SLOTS and not _ATTACK_MOBILITY.intersection(inherent)
    choices = (*missing, *preference) if len(inherent) < 2 or needs_mobility else missing
    add = next((code for code in choices if code in _OUTFIELD_NEW_TRAITS and code not in available), None)
    active = traits if add is None else traits | {add}
    matched = bool(requested and (requested.intersection(active) if wants_any else requested.issubset(active)))
    return inherent, add, matched


def _trait_rules(settings: dict, slots) -> dict:
    by_slot = settings.get('slot_traits', {})
    global_codes = settings.get('trait_codes', [])
    return {slot: rule for slot in slots
            if (rule := by_slot.get(slot) or ({'codes': global_codes, 'match': 'all'} if global_codes and slot in _ATTACK_SLOTS else None))}


def squad_trait_summary(settings: dict, rows: list) -> dict | None:
    cards = [card for row in rows for card in row]
    rules = _trait_rules(settings, (card['position'] for card in cards))
    if not rules:
        return None
    names = labels()['traits']
    details = []
    for card in cards:
        if rule := rules.get(card['position']):
            active = card.get('new_traits', {})
            details.append({
                'position': card['position'], 'name': card.get('name'), 'matched': bool(card.get('requested_traits_met')),
                'requested': [names[str(code)] for code in rule['codes']], 'match': rule['match'],
                'available': [*active.get('intrinsic', ()), *([active['additional']] if active.get('additional') else [])],
            })
    return {'matched': sum(item['matched'] for item in details), 'total': len(details), 'slots': details}


def _slot_price_guides(slots: tuple[str, ...], profile: RankerProfile) -> dict[str, int]:
    groups = {slot: POSITION_GROUP[slot] for slot in slots}
    counts = Counter(groups.values())
    return {slot: profile.bounds[group][1] * 7 // (5 * counts[group]) for slot, group in groups.items()}


def _option_pools(rows: list, slots: tuple[str, ...], settings: dict, evidence: dict,
                  profile: RankerProfile, price_guides: dict[str, int]) -> dict[str, list[Option]]:
    pools: dict[str, list[Option]] = {slot: [] for slot in slots}
    style = settings['style']
    pins = {pin['player']: (index, pin) for index, pin in enumerate(settings['pins'])}
    fixed_slots = {pin['slot']: pin['player'] for pin in settings['pins'] if pin.get('slot')}
    trades = set(evidence.get('trades', {}).get('cards', ()))
    position_usage = evidence.get('ranker', {}).get('positions', {})
    card_usage = evidence.get('ranker', {}).get('cards', {})
    player_usage = {}
    for role, usages in position_usage.items():
        shares = player_usage[role] = {}
        for key, share in usages.items():
            player = int(key.split(':', 1)[0]) % 1_000_000
            shares[player] = max(shares.get(player, 0), share)
    for role, usages in card_usage.items():
        shares = player_usage.setdefault(role, {})
        for key, share in usages.items():
            player = int(key) % 1_000_000
            shares[player] = max(shares.get(player, 0), share)
    excluded = {item['player'] for item in settings.get('excluded_players', [])}
    rules = _trait_rules(settings, slots)
    for sp_id, name, season, salary, feet, positions, prices, colors, traits, checked_at in rows:
        if settings['color_id'] and settings['color_id'] not in colors or not is_recruitable_card(sp_id):
            continue
        player = sp_id % 1_000_000
        if player in excluded:
            continue
        index, pin = pins.get(player, (-1, {}))
        if pin.get('sp_id') and pin['sp_id'] != sp_id or pin.get('classes') and sp_id // 1_000_000 not in pin['classes']:
            continue
        grade_choices = ([pin['grade']] if pin.get('grade') else range(settings['min_grade'], settings['max_grade'] + 1))
        valid_prices = [(grade, int(price)) for grade in grade_choices if (price := prices.get(str(grade)))
                        and 0 < int(price) <= settings['budget']]
        if not valid_prices or salary >= settings['salary']:
            continue
        known_traits = set(traits)
        for slot in slots:
            if (slot in fixed_slots and fixed_slots[slot] != player or pin.get('slot') and pin['slot'] != slot):
                continue
            roles = registered_roles(slot, settings.get('formation', ''))
            base = max((positions[role] for role in roles if role in positions), default=0)
            if not base:
                continue
            if (settings.get('two_foot_strikers') and slot in ('ST', 'LS', 'RS', 'CF')
                    and min(feet.get('left_foot') or 0, feet.get('right_foot') or 0) < 5):
                continue
            intrinsic, additional, matched = _trait_setup(known_traits, slot, style, rules.get(slot, {}))
            if slot in _ATTACK_SLOTS and not _ATTACK_MOBILITY.intersection((*intrinsic, additional)):
                continue
            dual = len(intrinsic) + int(additional is not None) >= 2
            if slot in _REQUIRED_DUAL and not dual:
                continue
            preferred = ({57: 2, 60: 1} if slot == 'GK' else _STYLE_TRAITS[style][_role(slot)])
            related = tuple(code for code in traits if code in preferred)
            bonus = sum(preferred[code] for code in related)
            guide = price_guides.get(slot)
            player_share = max((player_usage.get(role, {}).get(player, 0) for role in roles), default=0) or None
            player_bonus = 2 + min(4, sqrt(player_share)) if player_share is not None else 0
            card_share = max((card_usage.get(role, {}).get(str(sp_id), 0) for role in roles), default=0) or None
            if style == 'cross' and slot in _FLANK:
                side = 'left_foot' if slot.startswith('L') else 'right_foot'
                bonus += .5 * max(0, (feet.get(side) or 0) - 3)
            for grade, bp in valid_prices:
                key = f'{sp_id}:{grade}'
                trade_seen = key in trades
                if season == 'ICONTM' and grade >= 11 and not trade_seen and not pin.get('sp_id'):
                    continue
                shares = [usage[key] for role in roles if (usage := position_usage.get(role)) and usage.get(key, 0) > 0]
                rank_share = max(shares, default=None)
                exact_use, player_use = profile.usage(slot, sp_id, grade)
                if slot in _CENTER_BACK and season.endswith('PLA') and rank_share is None and not exact_use and not pin.get('sp_id'):
                    continue
                ovr = base + GRADE_OVR[grade] - GRADE_OVR[8]
                fit = ovr + min(5, bonus) + (1.5 if dual and slot not in _REQUIRED_DUAL else 0)
                if rank_share is not None:
                    fit += 12 + min(8, 2 * sqrt(rank_share))
                elif card_share is not None:
                    fit += 9 + min(6, 2 * sqrt(card_share))
                elif player_share is not None:
                    fit += player_bonus
                elif season.endswith('PLA') and slot != 'GK':
                    fit -= 11
                fit += min(7, 2 * exact_use + .6 * player_use)
                if (position_usage and season == 'ICONTM' and rank_share is None and card_share is None
                        and not exact_use and not pin.get('sp_id')):
                    fit -= 10
                group = POSITION_GROUP[slot]
                fit *= _ROLE_FIT_WEIGHTS[group]
                if guide and not pin.get('sp_id'):
                    fit -= 105 * max(0, bp - guide) / settings['budget']
                    if group < 2 and settings['budget'] > _LOW_BUDGET:
                        floor = guide * .24
                        fit -= 30 * max(0, floor - bp) / max(1, floor)
                if slot == 'GK':
                    fit -= .5 * max(0, salary - 16) + 70 * max(0, bp / settings['budget'] - .025)
                    if season == 'ICONTM':
                        fit -= 7
                pools[slot].append(Option(sp_id, name, season, grade, salary, bp, ovr, slot, fit,
                                          related, checked_at, 1 << index if index >= 0 else 0, trade_seen, rank_share,
                                          intrinsic, additional, exact_use, requested_traits_met=matched,
                                          ranker_player_share=player_share, ranker_card_share=card_share))
    if price_guides and (keepers := pools.get('GK')):
        affordable = [card.ovr for card in keepers if card.bp <= settings['budget'] * .025 and card.salary <= 25]
        if affordable:
            floor = max(affordable) - 5
            pools['GK'] = [card for card in keepers if card.ovr >= floor or card.pin]
    return pools


def _shortlist(options: list[Option], budget: int, price_guide: int = 0) -> list[Option]:
    if len(options) <= 40:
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

    ordered = sorted(options, key=quality, reverse=True)
    strong = diverse(ordered, 13)
    affordable = diverse(sorted(options, key=lambda o: (o.fit - 30 * o.bp / budget - .7 * o.salary, *quality(o)), reverse=True), 10)
    cheap = diverse(sorted(options, key=lambda o: (o.bp, o.salary, -o.fit)), 5)
    low_salary = diverse(sorted(options, key=lambda o: (o.salary, -o.fit, o.bp)), 6)
    bands = ((1, 3), (3, 7), (7, 13), (13, 22), (22, 38), (38, 59))
    price_bands = [option for low, high in bands for option in diverse(
        (card for card in ordered if low * budget <= 100 * card.bp < high * budget), 2)]
    value_eights = diverse((card for card in ordered if card.grade == 8 and card.bp <= price_guide), 5) if price_guide else []
    matching = [card for card in ordered if card.requested_traits_met]
    matches = [*diverse(matching, 8), *diverse(sorted(matching, key=lambda card: (card.bp, card.salary)), 6),
               *diverse(sorted(matching, key=lambda card: (card.salary, card.bp)), 6)] if matching else []
    pinned: dict[int, list[Option]] = defaultdict(list)
    for option in options:
        if option.pin:
            pinned[option.pin].append(option)
    keep = [item for choices in pinned.values()
            for item in (*nlargest(4, choices, key=quality), *sorted(choices, key=lambda o: (o.bp, o.salary))[:3])]
    return list(dict.fromkeys([*strong, *affordable, *cheap, *low_salary, *price_bands, *value_eights, *matches, *keep]))


def _style_evidence(pools: dict[str, list[Option]], style: str, price_guides: dict[str, int],
                    styles: tuple[str, ...] = ()) -> dict[str, list[Option]]:
    if style not in _STYLE_STATS:
        return pools
    keys = {sp_id for _, sp_id in nlargest(140, {(o.fit, o.sp_id) for items in pools.values() for o in items})}
    abilities = published_attributes(keys) if keys else {}
    for slot, options in pools.items():
        weights = (_KEEPER_STATS if slot == 'GK' else _DEFENCE_STATS if slot in _DEFENSIVE and style != 'press'
                   else _STYLE_STATS[style][_role(slot)])
        if styles and slot != 'GK' and slot not in _DEFENSIVE:
            weights = tuple(dict.fromkeys(stat for item in styles if item in _STYLE_STATS for stat in _STYLE_STATS[item][_role(slot)]))
        strongest = max(option.ovr for option in options)
        guide = price_guides.get(slot)
        if guide:
            affordable = max((option.ovr for option in options if option.bp <= guide), default=strongest)
            preferred_floor, gap_penalty = affordable - 5, 2
        else:
            preferred_floor, gap_penalty = strongest - 9, .7
        adjusted = []
        for option in options:
            attributes = abilities.get(option.sp_id, {})
            boost = GRADE_OVR[option.grade]
            evidence = tuple((stat, attributes[stat] + boost) for stat in weights if stat in attributes)
            fit = option.fit - gap_penalty * max(0, preferred_floor - option.ovr)
            if evidence:
                # Use the card's positional OVR as the baseline so incomplete detail data has no default penalty.
                difference = sum(value - option.ovr for _, value in evidence) / len(evidence)
                fit += max(-5, min(5, difference / 3))
            adjusted.append(replace(option, fit=fit, evidence=evidence,
                                    attributes=tuple((key, value + boost) for key, value in attributes.items())))
        pools[slot] = adjusted
    return pools


def _search(pools: dict[str, list[Option]], budget: int, cap: int, pin_count: int, target: int = 0,
            *, attack_first: bool = False, profile: RankerProfile) -> Selection | None:
    order = (sorted(pools, key=lambda slot: (slot not in _STRIKER, slot == 'GK', len(pools[slot]))) if attack_first
             else sorted(pools, key=lambda slot: len(pools[slot])))
    limits = (1 << pin_count) - 1
    min_bp, max_bp, min_pay, remaining_pins = ([0] * (len(order) + 1) for _ in range(4))
    for i in range(len(order) - 1, -1, -1):
        options = pools[order[i]]
        min_bp[i] = min_bp[i + 1] + min(option.bp for option in options)
        max_bp[i] = max_bp[i + 1] + max(option.bp for option in options)
        min_pay[i] = min_pay[i + 1] + min(option.salary for option in options)
        remaining_pins[i] = remaining_pins[i + 1]
        for option in options:
            remaining_pins[i] |= option.pin
    if min_bp[0] > budget or min_pay[0] > cap or remaining_pins[0] != limits:
        return None
    beam = [Selection(0, 0, 0, frozenset(), 0, ())]
    for i, slot in enumerate(order, 1):
        states = {}
        group = POSITION_GROUP[slot]
        needed = limits & ~remaining_pins[i]
        price_limit, salary_limit = budget - min_bp[i], cap - min_pay[i]
        for state in beam:
            group_bp = state.spent[group]
            old_cost = profile.allocation_cost(group, group_bp)
            for option in pools[slot]:
                bp, salary = state.bp + option.bp, state.salary + option.salary
                pins = state.pins | option.pin
                if (bp > price_limit or bp + max_bp[i] < target or salary > salary_limit or
                        option.player in state.used or pins & needed != needed):
                    continue
                used = state.used | {option.player}
                new_bp = group_bp + option.bp
                score = state.score + option.fit + (old_cost - profile.allocation_cost(group, new_bp))
                spent = (*state.spent[:group], new_bp, *state.spent[group + 1:])
                matches = state.trait_matches + option.requested_traits_met
                key = used, bp, salary, pins, spent
                if key not in states or (matches, score) > (states[key].trait_matches, states[key].score):
                    states[key] = Selection(bp, salary, score, used, pins, (*state.options, option), spent, matches)
        if not states:
            return None
        if i == len(order):
            return max(states.values(), key=lambda state: (state.trait_matches, state.score, -state.bp, -state.salary))
        # Keep inexpensive and low-salary paths alongside the best current scores.
        strategies = ((0, 0), (-40, .55), (-85, 1.1)) if target else ((0, 0), (18, .65), (45, 1.25))
        beam = list(dict.fromkeys(state for stress in strategies
                                 for state in nlargest(_WIDTH // 3, states.values(),
                                                       key=lambda s: (s.pins.bit_count(), s.trait_matches,
                                                                      s.score - stress[0] * s.bp / budget - stress[1] * s.salary))))
    return None


def _improve(chosen: Selection, pools: dict[str, list[Option]], budget: int, cap: int, target: int = 0,
             *, seek_target: bool = False, profile: RankerProfile) -> Selection:
    def rank(matches, bp, score):
        return (matches, min(bp, target), score) if seek_target else (matches, score)

    min_score = chosen.score - _MAX_TARGET_SCORE_LOSS if seek_target else 0
    for _ in range(3 if seek_target else 2):
        best = chosen
        best_rank = rank(best.trait_matches, best.bp, best.score)
        for left, right in combinations(chosen.options, 2):
            fixed = chosen.used - {left.player, right.player}
            open_bp = budget - chosen.bp + left.bp + right.bp
            min_bp = 0 if seek_target else target - chosen.bp + left.bp + right.bp
            open_salary = cap - chosen.salary + left.salary + right.salary
            left_group, right_group = POSITION_GROUP[left.position], POSITION_GROUP[right.position]
            left_spent, right_spent = chosen.spent[left_group], chosen.spent[right_group]
            possible = [[card for card in pools[old.position] if card.pin == old.pin and card.player not in fixed
                         and (not seek_target or old.position != 'GK' or card.bp <= old.bp)]
                        for old in (left, right)]
            separate = left_group != right_group
            offsets = [[(card, card.bp - old.bp,
                         profile.allocation_cost(group, spent) - profile.allocation_cost(group, spent + card.bp - old.bp)
                         if separate else 0) for card in cards]
                       for cards, old, group, spent in zip(possible, (left, right), (left_group, right_group), (left_spent, right_spent))]
            old_cost = 0 if separate else profile.allocation_cost(left_group, left_spent)
            for first, first_delta, first_gain in offsets[0]:
                for second, second_delta, second_gain in offsets[1]:
                    bp = first.bp + second.bp
                    if (not min_bp <= bp <= open_bp or
                            first.salary + second.salary > open_salary or first.player == second.player):
                        continue
                    score = chosen.score + first.fit + second.fit - left.fit - right.fit + first_gain + second_gain
                    if not separate:
                        score += old_cost - profile.allocation_cost(left_group, left_spent + first_delta + second_delta)
                    total = chosen.bp + bp - left.bp - right.bp
                    matches = chosen.trait_matches + first.requested_traits_met + second.requested_traits_met - left.requested_traits_met - right.requested_traits_met
                    if (matches == chosen.trait_matches and score < min_score) or (current := rank(matches, total, score)) <= best_rank:
                        continue
                    options = tuple(first if old is left else second if old is right else old for old in chosen.options)
                    spent = list(chosen.spent)
                    spent[left_group] += first_delta
                    spent[right_group] += second_delta
                    best = Selection(total,
                                     chosen.salary + first.salary + second.salary - left.salary - right.salary,
                                     score, fixed | {first.player, second.player}, chosen.pins, options, tuple(spent), matches)
                    best_rank = current
        if best is chosen:
            break
        chosen = best
    return chosen


def lineup_player(option: Option, traits: dict) -> dict:
    icons = [{**feature(code, traits[str(code)], 'traits'), 'source': 'intrinsic'} for code in option.intrinsic_new_traits]
    if option.extra_new_trait:
        icons.append({**feature(option.extra_new_trait, traits[str(option.extra_new_trait)], 'traits'), 'source': 'additional'})
    return {'position': option.position, 'sp_id': option.sp_id, 'name': option.name, 'season': option.season,
            'grade': option.grade, 'salary': option.salary, 'bp': str(option.bp), 'ovr': option.ovr,
            'locked': bool(option.pin), 'checked_at': datetime.fromtimestamp(option.checked_at, timezone.utc).isoformat(),
            'trade_status': 'trade_seen' if option.trade_seen else 'unverified', 'ranker_share': option.rank_share,
            'ranker_lineup_uses': option.ranker_lineup_uses,
            'ranker_player_share': option.ranker_player_share,
            'ranker_card_share': option.ranker_card_share,
            'requested_traits_met': option.requested_traits_met,
            'new_traits': {'intrinsic': [traits[str(code)] for code in option.intrinsic_new_traits],
                           'additional': traits[str(option.extra_new_trait)] if option.extra_new_trait else None,
                           'icons': icons},
            'style_traits': [traits[str(code)] for code in option.trait_codes if str(code) in traits],
            'style_stats': [{'label': label, 'value': value} for label, value in option.evidence],
            'attributes': dict(option.attributes)}


def selected_attributes(options: tuple[Option, ...]) -> tuple[Option, ...]:
    missing = {option.sp_id for option in options if not option.attributes}
    bases = published_attributes(missing) if missing else {}
    return tuple(replace(option, attributes=tuple((key, value + GRADE_OVR[option.grade])
                                                for key, value in bases[option.sp_id].items()))
                 if option.sp_id in bases and not option.attributes else option for option in options)


def squad_slot_options(settings: dict, slot: str, grade: int, rows, evidence: dict, already_used: set[int]) -> list[Option]:
    formation = settings['formation']
    slots = tuple(position for line in (*FORMATIONS[formation], ('GK',)) for position in line)
    profile = summarize_lineups(evidence.get('lineups', {}), formation, slots, settings['team'], settings['budget'])
    available = [row for row in rows if row[0] % 1_000_000 not in already_used]
    local = {**settings, 'pins': [], 'min_grade': grade, 'max_grade': grade}
    return _option_pools(available, (slot,), local, evidence, profile, {})[slot]


def _requested_positions_note(pools: dict[str, list[Option]], settings: dict, profile: RankerProfile) -> str:
    rules = _trait_rules(settings, pools)
    if not rules:
        return ''
    budget, salary = settings['budget'], settings['salary']
    options = {slot: _shortlist([replace(card, pin=0) for card in pools[slot]], budget)
               for slot in rules if pools[slot]}
    best = None
    for count in range(len(options), 0, -1):
        if best and best.trait_matches >= count:
            break
        for subset in combinations(options, count):
            if (result := _search({slot: options[slot] for slot in subset}, budget, salary, 0, profile=profile)) and (
                    best is None or (result.trait_matches, len(result.options), result.score) >
                    (best.trait_matches, len(best.options), best.score)):
                best = result
    if not best:
        return '\n\n지정한 자리에서 예산 안에 배치할 카드를 찾지 못했어요.'
    names = labels()['traits']
    items = [f"• {card.position} {card.season} {card.name} {card.grade}강 · "
             f"{'충족' if card.requested_traits_met else '대안'} · "
             + ' + '.join(names[str(code)] for code in (*card.intrinsic_new_traits,
                                                        *([card.extra_new_trait] if card.extra_new_trait else [])))
             for card in best.options]
    return (f'\n\n지정한 자리만 보면 요청 특성 {best.trait_matches}/{len(rules)}자리를 확인했어요. '
            f'아래 카드만 합산하면 {format_bp(best.bp)}예요.\n' + '\n'.join(items))


def build_squad(settings: dict, *, catalog: tuple | None = None) -> tuple[dict | None, str]:
    if not (catalog := catalog or lineup_catalog()):
        return None, '시세 데이터가 갱신 중이에요. 잠시 뒤 “같은 조건으로 다시”라고 물어보세요.'
    active, market = catalog
    evidence = lineup_evidence(active)
    rows = (*FORMATIONS[settings['formation']], ('GK',))
    slots = tuple(slot for row in rows for slot in row)
    budget, salary = settings['budget'], settings['salary']
    profile = summarize_lineups(evidence.get('lineups', {}), settings['formation'], slots, settings['team'], budget)
    price_guides = _slot_price_guides(slots, profile)
    pools = _option_pools(market, slots, settings, evidence, profile, price_guides)
    known_pins = {option.pin for options in pools.values() for option in options if option.pin}
    unavailable = [pin for i, pin in enumerate(settings['pins']) if 1 << i not in known_pins]
    if unavailable:
        refs = {row[0]: row for row in market}
        for pin in unavailable:
            row = refs.get(pin.get('sp_id'))
            if row and not _OUTFIELD_NEW_TRAITS.intersection(row[8]):
                relevant = [slot for slot in slots if (not pin.get('slot') or pin['slot'] == slot)
                            and set(registered_roles(slot, settings['formation'])) & row[5].keys()]
                if relevant and all(slot in _REQUIRED_DUAL for slot in relevant):
                    return None, (f"{row[2]} {pin['name']} 카드에 고유 신규 특성이 없어 해당 자리의 2신특 조건을 충족할 수 없어요. "
                                  '고유 신규 특성이 있는 시즌을 지정해 주세요.')
        names = ', '.join(pin['name'] for pin in unavailable)
        if any(pin.get('flexible_card') for pin in unavailable):
            return None, (f'필수 선수 {names}: 팀컬러·포지션·2신특·예산을 모두 충족하는 카드를 찾지 못했어요. '
                          '예산이나 해당 선수의 조건을 조정해 주세요.')
        return None, f'{names}의 고정 카드를 팀컬러·포지션·2신특·예산 조건에서 찾지 못했어요. 시즌과 강화를 확인해 주세요.'
    missing = [slot for slot, options in pools.items() if not options]
    if missing:
        label = '·'.join(missing)
        note = ' 공격진과 센터백은 2신특이 가능한 카드만 찾아요.' if any(slot in _REQUIRED_DUAL for slot in missing) else ''
        return None, (f'현재 시세와 팀컬러에서 {label} 자리에 맞는 카드를 찾지 못했어요.{note}'
                      + _requested_positions_note(pools, settings, profile))
    trimmed = {slot: _shortlist(options, budget, price_guides.get(slot, 0)) for slot, options in pools.items()}
    adjusted = _style_evidence(trimmed, settings['style'], price_guides, settings.get('styles', ()))
    candidates = adjusted
    target = (budget * _TARGET_PERCENT + 99) // 100
    pins = len(settings['pins'])
    rules = _trait_rules(settings, slots)
    strict = {slot: [option for option in adjusted[slot] if option.requested_traits_met] if slot in rules else candidates[slot]
              for slot in slots} if rules else {}
    strict_choice = _search(strict, budget, salary, pins, profile=profile) if strict and all(strict.values()) else None
    if strict_choice:
        candidates = strict
    chosen = strict_choice or _search(candidates, budget, salary, pins, profile=profile)
    choices = [_improve(chosen, candidates, budget, salary, profile=profile)] if chosen else []
    best_matches, best_score = max(((choice.trait_matches, choice.score) for choice in choices), default=(0, 0))
    if not any(choice.bp >= target and choice.trait_matches == best_matches and choice.score >= best_score - _MAX_TARGET_SCORE_LOSS for choice in choices):
        if choices:
            seed = max(choices, key=lambda choice: (choice.trait_matches, choice.score, choice.bp))
            if (larger := _improve(seed, adjusted, budget, salary, target, seek_target=True, profile=profile)).bp >= target:
                choices.append(larger)
        for first_attack in (False, True):
            if closer := _search(candidates, budget, salary, pins, target, attack_first=first_attack, profile=profile):
                choices.append(_improve(closer, candidates, budget, salary, target, profile=profile))
    chosen = max(choices, key=lambda choice: (choice.trait_matches, choice.score, -choice.bp, -choice.salary), default=None)
    if not chosen:
        advice = _requested_positions_note(pools, settings, profile) or ' 예산이나 급여 조건을 바꿔 다시 비교할 수 있어요.'
        required = '필수 선수 ' + ' · '.join(pin['name'] for pin in settings['pins']) + ' 포함과 ' if settings['pins'] else ''
        return None, (f'비교한 후보에서 {required}BP·급여·팀컬러·2신특 조건을 모두 충족하는 선발 11명을 찾지 못했어요.'
                      + advice)
    may_spend = [choice for choice in choices if choice.bp >= target and choice.trait_matches == chosen.trait_matches
                 and choice.score >= chosen.score - _MAX_TARGET_SCORE_LOSS]
    if may_spend:
        chosen = max(may_spend, key=lambda choice: (choice.score, -choice.bp, -choice.salary))
    traits = labels()['traits']
    players = {option.position: lineup_player(option, traits) for option in selected_attributes(chosen.options)}
    lineup = [[players[slot] for slot in row] for row in rows]
    return {
        'formation': settings['formation'], 'team': settings['team'], 'color_id': settings['color_id'],
        'style': ' · '.join(STYLE_LABELS[style] for style in settings['styles']) if settings.get('styles') else STYLE_LABELS[settings['style']],
        'style_key': settings['style'],
        'budget': str(settings['budget']), 'salary_cap': settings['salary'], 'total_bp': str(chosen.bp),
        'remaining_bp': str(budget - chosen.bp), 'budget_utilization': round(chosen.bp / budget * 100, 1),
        'budget_note': ('예산 90% 이상을 쓰면서 선수 적합도와 급여 조건을 유지한 조합을 찾지 못했어요.' if chosen.bp < target else ''),
        'ranker_date': evidence.get('ranker', {}).get('date'), 'trade_date': evidence.get('trades', {}).get('date'),
        'ranker_lineups': profile.matches, 'ranker_budget_lineups': profile.comparable, 'allocation_basis': profile.allocation_basis,
        'required_dual_traits': sum(slot in _REQUIRED_DUAL for slot in slots),
        'total_salary': chosen.salary, 'average_ovr': round(sum(o.ovr for o in chosen.options) / 11, 1),
        'rows': lineup, 'trait_request': squad_trait_summary(settings, lineup),
        'checked_at': datetime.fromtimestamp(min(o.checked_at for o in chosen.options), timezone.utc).isoformat(),
        'min_grade': settings['min_grade'], 'max_grade': settings['max_grade'],
    }, ''


def recommend_team_squad(settings: dict, teams: list[dict]) -> tuple[dict | None, str]:
    if not (catalog := lineup_catalog()):
        return None, '시세 데이터를 갱신하고 있어요. 잠시 후 같은 조건으로 다시 요청해주세요.'
    active, rows = catalog
    names = {team['id']: team['name'] for team in teams}
    grouped = defaultdict(list)
    for row in rows:
        for team in set(row[7]) & names.keys():
            grouped[team].append(row)
    slots = tuple(slot for line in FORMATIONS[settings['formation']] for slot in line) + ('GK',)
    ranked = []
    for team, members in grouped.items():
        candidates = {slot: {} for slot in slots}
        for row in members:
            prices = [int(row[6].get(str(grade), 0)) for grade in range(settings['min_grade'], settings['max_grade'] + 1)]
            price = min((bp for bp in prices if bp > 0), default=0)
            if not price or price * 3 > settings['budget'] or not is_recruitable_card(row[0]):
                continue
            for slot in slots:
                if (settings.get('two_foot_strikers') and slot in ('ST', 'LS', 'RS', 'CF')
                        and min(row[4].get('left_foot') or 0, row[4].get('right_foot') or 0) < 5):
                    continue
                ovr = max((row[5].get(role, 0) for role in registered_roles(slot, settings['formation'])), default=0)
                if ovr and (slot not in _REQUIRED_DUAL or _OUTFIELD_NEW_TRAITS.intersection(row[8])):
                    player = row[0] % 1_000_000
                    old = candidates[slot].get(player, (0, settings['budget']))
                    candidates[slot][player] = max(old[0], ovr), min(old[1], price)
        if not all(candidates.values()) or len(set().union(*(pool.keys() for pool in candidates.values()))) < 11:
            continue
        if sum(min(price for _, price in pool.values()) for pool in candidates.values()) > settings['budget']:
            continue
        score = sum(sum(nlargest(3, (ovr for ovr, _ in pool.values()))) / min(3, len(pool)) for pool in candidates.values())
        ranked.append((score, team))
    for _, team in nlargest(6, ranked):
        selected = {**settings, 'team': names[team], 'color_id': team}
        board, _ = build_squad(selected, catalog=(active, grouped[team]))
        if board:
            return board, ''
    return None, '비교한 소속 팀에서 예산·급여·요청 조건을 만족하는 선발 11명을 찾지 못했어요. 원하는 팀을 정하면 해당 팀에서 더 자세히 찾아볼 수 있어요.'
