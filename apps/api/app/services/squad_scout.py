from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from app.services.feed_features import GOLD_TRAIT_CODES
from app.services.player_datacenter import (
    POSITIONS, DatacenterError, card_ability, card_price, is_recruitable_card, ranker_appearances, search_cards,
)
from app.services.squad_feed import get_public_feed


PRIORITIES = {
    'dribble': (('드리블', 'dribbling'), ('민첩성', 'agility'), ('볼 컨트롤', 'ballcontrol'), ('가속력', 'acceleration')),
    'pass': (('짧은 패스', 'shortpassing'), ('시야', 'vision'), ('긴 패스', 'longpassing'), ('침착성', 'composure')),
    'shot': (('골 결정력', 'finishing'), ('슛 파워', 'shotpower'), ('위치 선정', 'positioning'), ('침착성', 'composure')),
    'defence': (('태클', 'standingtackle'), ('가로채기', 'interceptions'), ('대인 수비', 'marking'), ('몸싸움', 'strength')),
    'keeper': (('GK 반응속도', 'gkreflexes'), ('GK 다이빙', 'gkdiving'), ('GK 위치 선정', 'gkpositioning'), ('GK 핸들링', 'gkhandling')),
}
PRIORITY_TRAITS = {
    'dribble': {63, 65}, 'pass': {59, 68}, 'shot': {50, 51, 52, 66, 67},
    'defence': {53, 54, 56, 62, 64}, 'keeper': {57, 60},
}
METRIC_PRIORITIES = {
    'dribble': 'dribble', 'pass': 'pass', 'shot': 'shot', 'finishing': 'shot',
    'tackle': 'defence', 'block': 'defence', 'aerial': 'defence', 'ball_possession': 'dribble',
}
SALARY_RANGE = 3
MAX_REPLACEMENT_GRADE = 11
DEFAULT_MAX_REPLACEMENT_GRADE = 10
REPLACEMENT_LIMIT = 3
ENHANCEMENT_COLORS = ((11, 10004), (8, 10001), (5, 10002), (3, 10003))
RELATED_POSITIONS = {
    'LM': 'LW', 'LW': 'LM', 'RM': 'RW', 'RW': 'RM', 'LB': 'LWB', 'RB': 'RWB', 'LWB': 'LB', 'RWB': 'RB',
    'LS': 'ST', 'RS': 'ST', 'LF': 'CF', 'RF': 'CF', 'LCB': 'CB', 'RCB': 'CB', 'LDM': 'CDM', 'RDM': 'CDM',
    'LCM': 'CM', 'RCM': 'CM', 'LAM': 'CAM', 'RAM': 'CAM',
}
_pool = ThreadPoolExecutor(max_workers=4)


def _read(function, *args):
    try:
        return function(*args)
    except DatacenterError:
        return None


def _setup(squad: dict, player: dict) -> dict | None:
    if squad.get('adaptation') is None or player.get('ability_team_colors') is None:
        return None
    return {'adaptation': squad['adaptation'], 'colors': player['ability_team_colors']}


def _gold_traits(player: dict, ability: dict | None) -> list[dict]:
    traits = {f['code']: f for f in (ability or {}).get('gold_traits', [])}
    for category in ('intrinsic_features', 'acquired_traits'):
        for trait in player.get(category, {}).get('value') or []:
            if trait.get('code') in GOLD_TRAIT_CODES and trait.get('known'):
                traits[trait['code']] = trait
    return list(traits.values())


def _ability_args(sp_id: int, grade: int, setup: dict | None) -> tuple:
    return (sp_id, grade, setup) if setup is not None else (sp_id, grade)


def _lookup(player: dict, setup: dict | None = None) -> dict:
    sp_id, grade = player['sp_id'], player['grade']
    ability = _read(card_ability, *_ability_args(sp_id, grade, setup)) if grade else None
    price = _read(card_price, sp_id, grade) if grade else None
    return {'sp_id': sp_id, 'grade': grade, 'ability': ability, 'price': price,
            'adjusted': setup is not None and ability is not None,
            'gold_traits': _gold_traits(player, ability)}


def scout_squad(feed_id: str, sp_id: int | None = None, grade: int | None = None) -> dict:
    squad = get_public_feed(feed_id)
    if sp_id is not None:
        player = next((p for p in squad['players'] if (p['sp_id'], p['grade']) == (sp_id, grade)), None)
        if player is None:
            raise ValueError('피드에서 선택한 선수와 강화 단계를 확인할 수 없습니다.')
        return {'cards': [_lookup(player, _setup(squad, player))]}
    unique = {(player['sp_id'], player['grade']): player for player in squad['players'][:24]}
    return {'cards': list(_pool.map(lambda player: _lookup(player, _setup(squad, player)), unique.values()))}


def _enhancement_color(grade: int, other_grades: list[int]) -> dict | None:
    for minimum, color_id in ENHANCEMENT_COLORS:
        count = sum(value >= minimum for value in other_grades) + 1
        if grade >= minimum and count >= 5:
            return {'id': color_id, 'level': 2 if minimum >= 5 and count >= 8 else 1}
    return None


def _lookup_candidate(sp_id: int, grade: int, setup: dict | None, options: dict, other_grades: list[int]) -> dict:
    if not setup:
        return _lookup({'sp_id': sp_id, 'grade': grade})
    colors = {name: color for name, color in setup['colors'].items() if name != 'enhance'}
    if enhance := _enhancement_color(grade, other_grades):
        colors['enhance'] = enhance
    candidate_setup = {**setup, 'colors': colors}
    card = _lookup({'sp_id': sp_id, 'grade': grade}, candidate_setup)
    ability = card['ability']
    if not ability:
        return card
    eligible = {name: color for name, color in colors.items() if name == 'enhance'}
    for category, available in options.items():
        if color := next((item for item in available if item['id'] in ability['color_ids']), None):
            eligible[category] = color
    if eligible != colors:
        card['ability'] = _read(card_ability, sp_id, grade, {**setup, 'colors': eligible})
        card['adjusted'] = card['ability'] is not None
    return card


def _color_changes(colors: list[dict], outgoing: int, candidate_colors: list[int]) -> list[dict]:
    return [{**color, 'remaining': color['players'] - 1} for color in colors
            if outgoing in color['member_ids'] and color['id'] not in candidate_colors]


def recommend_replacements(feed_id: str, sp_id: int, position: str, budget: int | None,
                           priority: str, keep_feature: bool, required_trait: int | None = None,
                           allow_higher_grade: bool = False, max_grade: int | None = None,
                           allow_11_fallback: bool = False) -> dict:
    squad = get_public_feed(feed_id)
    starters = [p for p in squad['players'] if p['lineup_role'] == 'starter']
    outgoing = next((p for p in starters if p['sp_id'] == sp_id and p['position'] == position), None)
    if not outgoing or not outgoing['grade'] or position not in POSITIONS:
        raise ValueError('피드에서 교체할 선발 선수와 강화 단계를 확인해주세요.')
    colors = [c for c in squad['team_colors'] if c['category'] in ('affiliation', 'feature')]
    if (not any(c['category'] == 'affiliation' for c in colors)
            or any(not c.get('id') or c.get('member_ids') is None for c in colors)):
        raise ValueError('이 피드의 팀컬러 적용 선수를 확인하지 못했습니다. 공식 스쿼드 메이커에서 피드를 다시 저장해주세요.')
    tracked = [c for c in colors if sp_id in c['member_ids']]
    required = [c for c in tracked if c['category'] == 'affiliation' or keep_feature]
    filter_colors = required or [c for c in colors if c['category'] == 'affiliation']
    # A feature set is usually narrower. Detail lookups recheck every required color.
    anchor = min(filter_colors, key=lambda c: (c['category'] != 'feature', c['players']))
    setup = _setup(squad, outgoing)
    color_options = {category: sorted(
        ({'id': color['id'], 'level': color['level']} for color in colors
         if color['category'] == category and color.get('level')),
        key=lambda color: color['level'], reverse=True)
        for category in ('affiliation', 'feature')}
    for category, options in color_options.items():
        if applied := (setup or {}).get('colors', {}).get(category):
            options.insert(0, applied)
    other_grades = [p['grade'] for p in starters if p is not outgoing and p.get('grade')]
    base_grade = outgoing['grade']
    min_grade = 8 if max_grade is not None else min(base_grade, MAX_REPLACEMENT_GRADE)
    if max_grade is None:
        max_grade = min(MAX_REPLACEMENT_GRADE, min_grade + 3) if allow_higher_grade else min_grade
    current_price = _pool.submit(_read, card_price, sp_id, base_grade)
    baseline = card_ability(*_ability_args(sp_id, base_grade, setup))
    baseline_bp = int((current_price.result() or {}).get('bp') or 0)
    if budget is None and not baseline_bp:
        raise ValueError('보강할 선수의 시세를 확인하지 못했어요. 구매 예산을 직접 입력해주세요.')
    market_floor = baseline_bp * 4 // 5
    effective_budget = budget if budget is not None else baseline_bp * 12 // 5
    minimum_budget = market_floor if effective_budget >= market_floor else 0
    salary_min, salary_max = max(1, baseline['salary'] - SALARY_RANGE), baseline['salary'] + SALARY_RANGE
    current_trait_codes = {trait['code'] for trait in _gold_traits(outgoing, baseline)}
    relevant_trait_codes = PRIORITY_TRAITS[priority]
    labels, codes = zip(*PRIORITIES[priority])
    if any(label not in baseline['attributes'] for label in labels):
        raise DatacenterError('현재 선수의 비교 능력치를 읽지 못했습니다.')
    positions = [position]
    if position in RELATED_POSITIONS:
        positions.append(RELATED_POSITIONS[position])

    ranker_future = _pool.submit(_read, ranker_appearances)
    existing_players = {p['sp_id'] % 1_000_000 for p in starters if p['sp_id'] != sp_id}
    search_partial = False
    missing_prices = set()
    candidates = []
    checked_cards = {}

    def collect(search_trait: int | None, *, alternatives: bool = False, only_grade: int | None = None) -> None:
        nonlocal search_partial
        trait_args = (search_trait,) if search_trait is not None else ()
        grades = (only_grade,) if only_grade is not None else range(min_grade, max_grade + 1)
        searches = [(grade, _pool.submit(_read, search_cards, role, grade, anchor['id'], codes,
                                        salary_min, salary_max, *trait_args))
                    for grade in grades for role in positions]
        eligible = {}
        for grade, future in searches:
            found = future.result()
            if found is None:
                search_partial = True
                continue
            for entry in found:
                entry_id = entry['sp_id']
                if not is_recruitable_card(entry_id):
                    continue
                key = (entry_id, grade)
                price = int(entry['bp']) if entry['bp'] else None
                if (key not in checked_cards and key != (sp_id, base_grade)
                        and entry_id % 1_000_000 not in existing_players
                        and (price is None or minimum_budget <= price <= effective_budget)):
                    previous = eligible.get(key)
                    if previous is None or (previous['bp'] is None and price is not None):
                        eligible[key] = {**entry, 'bp': price}
        order = sorted(eligible, key=lambda key: (eligible[key]['bp'] is None, -eligible[key]['stat_total'],
                                                  eligible[key]['bp'] or 0, key))
        unpriced = [key for key in order if eligible[key]['bp'] is None][:2]
        priced = [key for key in order if eligible[key]['bp'] is not None]
        near_budget = [key for key in priced if eligible[key]['bp'] * 2 >= effective_budget][:5]
        cheaper = sorted(priced, key=lambda key: eligible[key]['bp'])[:3]
        by_grade = [key for grade in grades for key in [k for k in priced if k[1] == grade][:2]]
        shortlist = list(dict.fromkeys(order[:10] + near_budget + by_grade + cheaper + unpriced))[:22]
        checks = [(key, _pool.submit(_lookup_candidate, *key, setup, color_options, other_grades)) for key in shortlist]
        for key, future in checks:
            card = future.result()
            if candidate := evaluate(card, search_trait, alternatives):
                candidates.append(candidate)
            checked_cards[key] = card

    def evaluate(card: dict, search_trait: int | None, alternatives: bool) -> dict | None:
        nonlocal search_partial
        ability, price = card['ability'], card['price']
        if not ability:
            search_partial = True
            return None
        if not salary_min <= ability['salary'] <= salary_max:
            return None
        has_requested_trait = any(t['code'] == required_trait for t in card['gold_traits'])
        if search_trait is not None and not has_requested_trait:
            return None
        if any(label not in ability['attributes'] for label in labels):
            return None
        changes = _color_changes(colors, sp_id, ability['color_ids'])
        if any(c['category'] == 'affiliation' or keep_feature for c in changes):
            return None
        deltas = [{'label': name, 'current': value, 'candidate': ability['attributes'][name],
                   'delta': ability['attributes'][name] - value}
                  for name, value in baseline['attributes'].items() if name in ability['attributes']]
        improvements = [d for d in deltas if d['label'] in labels]
        score = sum(d['delta'] for d in improvements)
        relevant_traits = [trait for trait in card['gold_traits'] if trait['code'] in relevant_trait_codes]
        alternate_trait = alternatives and not has_requested_trait
        if alternate_trait and not relevant_traits:
            return None
        new_trait = any(trait['code'] not in current_trait_codes for trait in relevant_traits)
        if score < 0 or (score == 0 and (not new_trait or any(d['delta'] < 0 for d in improvements))):
            return None
        if not price or not price['bp']:
            missing_prices.add((card['sp_id'], card['grade']))
            return None
        if not minimum_budget <= int(price['bp']) <= effective_budget:
            return None
        if minimum_budget and score < 3 * len(labels) and not (new_trait or has_requested_trait):
            return None
        active_feature = (setup or {}).get('colors', {}).get('feature', {})
        affected = [{**{k: c[k] for k in ('name', 'players', 'remaining', 'level') if k in c},
                     'minimum': active_feature.get('minimum') if c['id'] == active_feature.get('id') else None}
                    for c in changes]
        return {**card, 'trait_alternative': alternate_trait, 'base_grade': base_grade, 'score': score,
                'focus_stats': improvements, 'tradeoffs': sorted(
                    (d for d in deltas if d['delta'] < 0 and d['label'] not in labels), key=lambda d: d['delta'])[:3],
                'salary_delta': ability['salary'] - baseline['salary'], 'relevant_traits': relevant_traits,
                'feature_changes': affected}

    collect(required_trait)
    if required_trait is not None and len({c['sp_id'] % 1_000_000 for c in candidates}) < REPLACEMENT_LIMIT:
        # The provider's filtered search can contain cards without the verified trait.
        for card in checked_cards.values():
            if not any(t['code'] == required_trait for t in card['gold_traits']):
                if candidate := evaluate(card, None, True):
                    candidates.append(candidate)
        collect(None, alternatives=True)
    if allow_11_fallback and not candidates and max_grade == 10 and not search_partial:
        collect(required_trait, only_grade=11)
        if required_trait is not None and not candidates:
            for card in checked_cards.values():
                if card['grade'] == 11 and (candidate := evaluate(card, None, True)):
                    candidates.append(candidate)
            collect(None, alternatives=True, only_grade=11)
        if candidates:
            max_grade = 11
    if search_partial and not checked_cards:
        raise DatacenterError('후보 목록 일부를 불러오지 못했습니다. 다시 조회해주세요.')
    ranker = ranker_future.result()
    appearances = (ranker or {}).get('counts', {})
    for card in candidates:
        card['ranker_appearances'] = appearances.get(f"{card['sp_id']}:{card['grade']}")
    def rank(candidate: dict) -> tuple:
        score = candidate['score']
        price = int(candidate['price']['bp'])
        popularity = candidate['ranker_appearances'] or 0
        relevant_codes = {trait['code'] for trait in candidate['relevant_traits']}
        other_codes = {trait['code'] for trait in candidate['gold_traits']} - relevant_codes
        impact = score // len(labels) + 2 * len(relevant_codes) + bool(other_codes)
        quality = (candidate['trait_alternative'], -impact)
        return (*quality, price, -score, -popularity)

    seasons = {}
    for candidate in candidates:
        seasons.setdefault(candidate['sp_id'], []).append(candidate)
    variants = []
    for cards in seasons.values():
        best = min(cards, key=rank)
        price = int(best['price']['bp'])
        affordable = [card for card in cards if card['trait_alternative'] == best['trait_alternative']
                      and card['grade'] < best['grade'] and int(card['price']['bp']) * 4 <= price * 3
                      and {t['code'] for t in best['relevant_traits']} <= {t['code'] for t in card['relevant_traits']}
                      and card['score'] >= max(best['score'] / 2, best['score'] - 4 * len(labels))]
        variants.append(min(affordable, key=rank) if affordable else best)

    distinct = {}
    for candidate in sorted(variants, key=rank):
        distinct.setdefault(candidate['sp_id'] % 1_000_000, candidate)
    recommendations = list(distinct.values())[:REPLACEMENT_LIMIT]
    if not minimum_budget and len(recommendations) == REPLACEMENT_LIMIT and all(
            int(card['price']['bp']) * 3 > effective_budget for card in recommendations):
        cheapest = min(distinct.values(), key=lambda candidate: (candidate['trait_alternative'], int(candidate['price']['bp'])))
        if cheapest['sp_id'] % 1_000_000 not in {card['sp_id'] % 1_000_000 for card in recommendations}:
            recommendations[-1] = cheapest
    return {'candidates': recommendations, 'checked': len(checked_cards), 'search_partial': search_partial, 'missing_prices': len(missing_prices),
            'adjusted': setup is not None, 'budget_bp': str(budget) if budget is not None else None,
            'auto_budget_bp': str(effective_budget) if budget is None else None,
            'auto_min_budget_bp': str(minimum_budget) if budget is None else None,
            'min_budget_bp': str(minimum_budget) if minimum_budget else None,
            'keep_feature': keep_feature,
            'grade_range': [min_grade, max_grade],
            'ranker_sample': {k: ranker[k] for k in ('date', 'rank_from', 'rank_to')} if appearances else None}
