"""Find cards and affiliations that match a user's roster preferences."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from heapq import nsmallest
from itertools import product
from math import log10
import re

from app.services.metadata_catalog import season_meta_map as _season_meta_map
from app.services.attack_scout import DEFAULT_COLORS
from app.services.attack_timing import submit_profiled
from app.services.card_catalog import GRADE_OVR, published_attributes
from app.services.feed_features import GOLD_TRAIT_CODES
from app.services.full_card_market import lineup_catalog, lineup_evidence
from app.services.player_datacenter import (BASE, DatacenterError, affiliation_colors, attack_card_batch, attack_cards,
                                          card_ability, is_recruitable_card, popular_team_colors)
from app.services.scout_attack_chat import field_traits, parse_budget, read_grades, team_color_question, team_filters
from app.services.scout_card_compare import _card_grade, card_class, card_source, single_card_ref, uses_versus
from app.services.scout_lineup import parse_formation
from app.services.scout_notices import normalized
from app.services.scout_price import format_bp
from app.services.scout_team_names import mentions_common_team, team_mentions


_LIKED = re.compile(r'잘\s*맞(?:았|아|는|고)|손에\s*맞|잘\s*썼|비슷한\s*(?:선수|카드)|대체할')
_SOLD = re.compile(r'다\s*팔|안\s*맞|손에\s*안|쓰다가|쓰다\s*판')
_FIND_TEAM = re.compile(r'어디|어느팀|무슨팀|팀(?:도|이|은|을|컬러)?(?:추천|골라|찾|뭐|어디)|다른팀')
_TEAM_POSITIONS = re.compile(r'센터백|센백|수비진|공격진|전방')
_NO_FIT = re.compile(r'패치|훈련코치|확률|현질|전술|업글|팀컬러\s*효과')
_CB = ('CB', 'LCB', 'RCB')
_ST = ('ST', 'CF', 'LS', 'RS')
_SUPPORT = ('CAM', 'LW', 'RW', 'LM', 'RM')
_FIT_STATS = {
    'CAM': ('짧은 패스', '시야', '드리블', '볼 컨트롤', '민첩성', '가속력', '골 결정력'),
    'ST': ('골 결정력', '위치 선정', '침착성', '속력', '가속력', '볼 컨트롤'),
    'WING': ('드리블', '볼 컨트롤', '가속력', '크로스', '민첩성', '짧은 패스'),
    'CDM': ('가로채기', '태클', '몸싸움', '짧은 패스', '긴 패스', '시야'),
    'CB': ('대인 수비', '가로채기', '태클', '몸싸움', '가속력', '속력'),
}
_FIT_SLOTS = {'CAM': ('CAM',), 'ST': _ST, 'WING': _SUPPORT[1:], 'CDM': ('CDM', 'LDM', 'RDM'), 'CB': _CB}
_DATA = {'title': '넥슨 데이터센터 선수 능력치·시세', 'url': BASE + '/datacenter'}
_OUTFIELD_TRAITS = GOLD_TRAIT_CODES - {57, 60, 68}
_FALLBACK_POOL = ThreadPoolExecutor(max_workers=6)
_BALANCED_TEAM_SAMPLE = (1025, 1018, 1016, 1001, 2003)


def _market_options(rows, grades, budget, trades):
    for row in rows:
        if not is_recruitable_card(row[0]):
            continue
        for grade in grades:
            if row[2] == 'ICONTM' and grade >= 11 and f'{row[0]}:{grade}' not in trades:
                continue
            if (bp := int(row[6].get(str(grade), 0))) and (budget is None or bp <= budget):
                yield row, grade, bp


def _score(row, grade, slots) -> tuple[int, str]:
    ovr, slot = max(((row[5].get(slot, 0), slot) for slot in slots), default=(0, ''))
    return (ovr + GRADE_OVR[grade] - GRADE_OVR[8] if ovr else 0), slot


def _anchor_colors(ref: tuple[int, int] | None) -> list[int]:
    try:
        return card_ability(*ref)['color_ids'] if ref else []
    except DatacenterError:
        return []


def _base_stats(card: int) -> tuple[int, dict]:
    try:
        return card, card_ability(card, 1)['attributes']
    except DatacenterError:
        return card, {}


def _fallback_rows(ref: tuple[int, int] | None, allowed: dict, team_mode: bool) -> tuple[list, list[int]]:
    recent = _BALANCED_TEAM_SAMPLE if team_mode else popular_team_colors()
    colors = list(dict.fromkeys((*_anchor_colors(ref), *recent, *DEFAULT_COLORS, *allowed)))
    shortlist = [color for color in colors if color in allowed][:5]
    positions = (_CB, (*_ST, *_SUPPORT)) if team_mode else (tuple(dict.fromkeys((*_CB, *_ST, *_SUPPORT, 'CDM'))),)
    queries = [(color, 8, roles, None) for color in shortlist for roles in positions]
    rows = {}
    checked = set()
    with attack_card_batch(queries):
        pending = [(query[0], submit_profiled(_FALLBACK_POOL, attack_cards, *query)) for query in queries]
        for color, task in pending:
            try:
                page = task.result()
            except DatacenterError:
                continue
            checked.add(color)
            for card in page['cards']:
                sp_id = card['sp_id']
                row = rows.setdefault(sp_id, [sp_id, card['name'], card['season_code'], card['salary'], card.get('feet'),
                                              {}, card.get('grade_prices') or {'8': card.get('bp') or 0}, set(), [], 0])
                row[5].update(card['positions'])
                row[7].add(color)
    return list(rows.values()), [color for color in shortlist if color in checked]


def _player_fit(ref: tuple[int, int], rows: list, grades: range, budget: int | None, allowed: set[int],
                excluded: set[int], trades: set[str]) -> tuple[dict, set[int]]:
    reference, level = ref
    try:
        anchor = card_ability(reference, level)
    except DatacenterError:
        return {'answer': '기준 카드의 선수 능력치를 지금 조회하지 못했어요. 같은 질문을 잠시 뒤 다시 보내주세요.',
                'sources': [_DATA]}, set()
    position = max(_FIT_SLOTS, key=lambda role: max((anchor['positions'].get(slot, 0) for slot in _FIT_SLOTS[role]), default=0))
    slots, stats = _FIT_SLOTS[position], _FIT_STATS[position]
    keys = [key for key in stats if key in anchor['attributes']]
    if not keys or not set(slots).intersection(anchor['positions']):
        return {'answer': '이 카드의 등록 포지션과 추천에 필요한 능력치를 확인하지 못했어요.', 'sources': [_DATA]}, set()

    def profile(ovr, values):
        return tuple(values[key] - ovr for key in keys)

    anchor_ovr = max(anchor['positions'][slot] for slot in slots if slot in anchor['positions'])
    shape = profile(anchor_ovr, anchor['attributes'])
    wanted_traits = {item['code'] for item in anchor.get('gold_traits', [])}
    shortlist = {}
    for row, grade, bp in _market_options(rows, grades, budget, trades):
        identity = row[0] % 1_000_000
        if (identity == reference % 1_000_000 or allowed and not allowed.intersection(row[7])
                or excluded and not set(row[7]) - excluded):
            continue
        ovr, _ = _score(row, grade, slots)
        if not ovr:
            continue
        traits = len(wanted_traits.intersection(row[8]))
        rank = (abs(ovr - anchor_ovr) - min(traits, 2), bp, -ovr)
        if identity not in shortlist or rank < shortlist[identity][0]:
            shortlist[identity] = rank, row, grade, bp, ovr
    options = nsmallest(96, shortlist.values(), key=lambda item: item[0])
    abilities = published_attributes({row[0] for _, row, *_ in options})
    if sum(all(key in attrs for key in keys) for attrs in abilities.values()) < 3:
        missing = [row[0] for _, row, *_ in options if not all(key in abilities.get(row[0], {}) for key in keys)][:6]
        abilities.update(_FALLBACK_POOL.map(_base_stats, missing))
    matches = []
    for _, row, grade, bp, ovr in options:
        values = {key: value + GRADE_OVR[grade] for key, value in abilities.get(row[0], {}).items() if key in keys}
        if len(values) != len(keys):
            continue
        distance = sum(abs(a - b) for a, b in zip(shape, profile(ovr, values))) / len(keys)
        rank = (distance + abs(ovr - anchor_ovr) * .35, bp)
        matches.append((rank, row, grade, bp, ovr, values))
    top = nsmallest(3, matches, key=lambda item: item[0])
    label = f"{anchor['season_code']} {anchor['name']} {level}강"
    lines = [f'{label}처럼 쓸 카드 · {position}',
             f"비슷한 역할을 찾기 위해 {'·'.join(keys[:4])} 등 능력치 구성을 비교했어요."
             + (' 강화가 생략되면 기준 카드는 8강으로 비교해요.' if level == 8 else '')]
    sources = [card_source(reference, level, f'넥슨 데이터센터 · {label}')]
    card_colors = set()
    for _, row, grade, bp, _, values in top:
        name = f'{row[2]} {row[1]} {grade}강'
        stats_text = ' · '.join(f'{key} {values[key]}' for key in keys[:3])
        lines.append(f'• {name} · {format_bp(bp)} · 급여 {row[3]}\n  {stats_text}')
        sources.append(card_source(row[0], grade, f'넥슨 데이터센터 · {name}'))
        card_colors.update(row[7])
    if not top:
        lines.append('조건에 맞는 후보 중 기준가와 비교 능력치가 모두 확인된 카드를 찾지 못했어요.')
    return {'answer': '\n\n'.join(lines), 'sources': sources}, card_colors


def _team_fit(teams: dict, rows: list, grades: range, budget: int | None,
              player_anchor: tuple[int, int] | None, similar_colors: set[int], trades: set[str], *, partial: bool = False) -> dict:
    slots = (_CB, _ST, _SUPPORT)
    pools = defaultdict(lambda: ({}, {}, {}))
    anchored = set()
    for row, grade, bp in _market_options(rows, grades, budget, trades):
        memberships = teams.keys() & set(row[7])
        if not memberships:
            continue
        if player_anchor and row[0] == player_anchor[0]:
            anchored.update(memberships)
        has_new_trait = bool(_OUTFIELD_TRAITS.intersection(row[8]))
        for index, positions in enumerate(slots):
            ovr, _ = _score(row, grade, positions)
            if ovr < 125 or row[2].endswith('PLA'):
                continue
            for color_id in memberships:
                options = pools[color_id][index]
                player = (row[0] % 1_000_000, grade) if budget is not None else row[0] % 1_000_000
                current = options.get(player)
                if current is None or (ovr, -bp) > (current[0], -current[1]):
                    options[player] = ovr, bp, row, grade, has_new_trait

    def shortlist(options):
        distinct = []
        for limit, key in ((5, lambda item: (-item[0], item[1])), (3, lambda item: (item[1], -item[0]))):
            players = {}
            for option in options.values():
                player = option[2][0] % 1_000_000
                if player not in players or key(option) < key(players[player]):
                    players[player] = option
            distinct.extend(nsmallest(limit, players.values(), key=key))
        return list({(item[2][0], item[3]): item for item in distinct}.values())

    ranking = []
    for color, grouped in pools.items():
        defenders, strikers, attackers = map(shortlist, grouped)
        backs = [(left, right) for i, left in enumerate(defenders) for right in defenders[i + 1:]]
        if partial:
            backs.extend((left, None) for left in defenders)
            strikers.append(None)
            attackers.append(None)
        best_key, best = (), ()
        for pair, striker, support in product(backs, strikers, attackers):
            if not (striker or support):
                continue
            slots = (*pair, striker, support)
            squad = tuple(filter(None, slots))
            price = sum(item[1] for item in squad)
            if budget is not None and price > budget or len({item[2][0] % 1_000_000 for item in squad}) != len(squad):
                continue
            weakest = min(item[0] for item in squad)
            strength = sum(item[0] for item in squad)
            traits = sum(item[4] for item in squad)
            quality = weakest + strength / len(squad) + 2 * traits
            if not budget:
                quality -= 5 * log10(max(1, price / 100_000_000))
            key = (len(squad), quality, strength, -price)
            if key > best_key:
                best_key, best = key, slots
        if best:
            ranking.append(((best_key[0], color in anchored, color in similar_colors, *best_key[1:]), color, best))

    lines = ['센터백과 공격진을 같이 쓰기 좋은 팀',
             '센터백 2명·중앙 공격수 1명·2선 1명의 등록 OVR과 확인된 기준가를 비교했어요.'
             + (f' 표시된 카드 합계가 {format_bp(budget)} 이하인 예시예요. 선발 11명 예산은 별도로 계산해야 해요.' if budget else
                ' 금액은 표시된 카드의 합계예요.')]
    sources = [_DATA]
    for _, color, slots in sorted(ranking, key=lambda entry: entry[0], reverse=True)[:3]:
        cards = list(filter(None, slots))
        tags = []
        if color in anchored:
            tags.append('기준 카드 소속')
        elif color in similar_colors:
            tags.append('유사 후보 소속')
        if len(cards) < 4:
            tags.append(f'확인한 핵심 자리 {len(cards)}/4')
        selections = [(slot, item) for slot, item in zip(('CB', 'CB', 'ST', '2선'), slots) if item]
        examples = [f'{slot} {row[2]} {row[1]} {grade}강' for slot, (_, _, row, grade, _) in selections]
        lines.append(f"• {teams[color]} · {format_bp(sum(item[1] for item in cards))}"
                     + (' · ' + ' · '.join(tags) if tags else '') + '\n  ' + ' / '.join(examples))
        sources.extend(card_source(row[0], grade, f'넥슨 데이터센터 · {row[1]} {grade}강') for _, _, row, grade, _ in cards)
    if not ranking:
        lines.append('지금 확인한 시세와 등록 포지션으로 네 자리를 모두 채운 팀을 찾지 못했어요.')
    return {'answer': '\n\n'.join(lines), 'sources': list({source['url']: source for source in sources}.values())}


def fit_reply(message: str, previous: dict | None) -> tuple[dict, dict] | None:
    text = normalized(message)
    liked = _LIKED.search(message) and not re.search(r'안\s*맞|비교|vs', message, re.I)
    finding_team = bool(_FIND_TEAM.search(text))
    budget = parse_budget(message)
    general_team_budget = bool(budget and finding_team and '팀' in text and not (
        _TEAM_POSITIONS.search(text) or parse_formation(message) or field_traits(message) or mentions_common_team(message)))
    budget_change = previous and budget and re.fullmatch(
        r'(?:그럼|그러면|예산)?(?:\d+(?:\.\d+)?(?:조|억))+(?:bp)?(?:이하|까지)?(?:로|으로)?(?:다시)?', text)
    team_change = finding_team and (_TEAM_POSITIONS.search(text) or _SOLD.search(message) or '제외' in text or '빼고' in text
                                    or previous and (previous.get('anchor') or previous.get('teams_mode')))
    followup = budget_change or previous and previous.get('anchor') and (
        finding_team or re.fullmatch(r'(?:그럼|그러면)?(?:비슷한)?(?:선수|카드|후보)(?:도|만)?(?:추천(?:해줘)?|있어|어때)?', text))
    versus = uses_versus(message)
    team_versus = (versus and mentions_common_team(message) and not _TEAM_POSITIONS.search(text)
                   and not _card_grade(message) and not card_class(message)[1])
    if (_NO_FIT.search(text) or versus and not team_versus or not (liked or team_change or followup or team_versus or general_team_budget)
            or not (liked or _SOLD.search(message) or followup or general_team_budget) and team_color_question(message)):
        return None
    state = dict(previous or {})
    if liked and (anchor := single_card_ref(message, default_grade=8)):
        state['anchor'] = list(anchor)
    elif liked and not followup:
        state.pop('anchor', None)
    catalog = affiliation_colors()
    named, excluded = team_filters(message, catalog)
    mentioned = {color['id'] for color, _ in team_mentions(message, catalog)}
    if team_versus:
        if len(mentioned) != 2 or not finding_team and not re.search(r'추천|어느|누가|고민|골라', text):
            return None
    elif not (state.get('anchor') or team_change or budget_change or liked and mentioned or general_team_budget):
        return None
    removed = set(state.get('excluded', ())) | excluded
    if _SOLD.search(message) or liked and not state.get('anchor'):
        removed |= mentioned
    state['excluded'] = sorted(removed)
    if budget:
        state['budget'] = budget
    if general_team_budget:
        state['squad_budget'] = True
    state.setdefault('grade', 8)
    state.setdefault('max_grade', 11)
    if _card_grade(message) and not liked:
        if error := read_grades(message, state):
            return {'answer': error, 'sources': []}, state
    grades = range(state['max_grade'], state['grade'] - 1, -1)
    focus_team = bool(team_change or team_versus or not state.get('anchor') or finding_team or budget_change and state.get('teams_mode'))
    state['teams_mode'] = focus_team
    classes = {'tots', 'toty'}
    for item in _season_meta_map().values():
        classes.update(normalized(label) for label in re.split(r'\s*\(|\)\s*', item.get('name', '')) if label)
    allowed = {color['id']: color['name'] for color in catalog if color['id'] not in removed
               and (not named or not (named - removed) or color['id'] in named)
               and (color['id'] in named or normalized(color['name']) not in classes)}
    anchor = tuple(state['anchor']) if state.get('anchor') else None
    scope_note = ''
    team_budget = state.get('budget')
    budget_note = ''
    if team_budget and state.get('squad_budget'):
        budget_note = f'전체 예산 {format_bp(team_budget)} 중 핵심 네 자리는 {format_bp(team_budget // 2)} 이내로 잡았어요.\n\n'
        team_budget //= 2
    if loaded := lineup_catalog():
        active, rows = loaded
        trades = set(lineup_evidence(active).get('trades', {}).get('cards', ()))
    else:
        rows, searched = _fallback_rows(anchor, allowed, focus_team)
        if not rows:
            return {'answer': '갱신 중인 전체 시세와 데이터센터의 일부 팀 후보를 조회했지만, 지금 확인할 수 있는 카드가 없어요.',
                    'sources': [_DATA]}, state
        trades = set()
        scope_note = '\n\n전체 시세 갱신 중에는 데이터센터에서 먼저 확인한 후보를 보여줘요. 조회 팀 · ' + ' · '.join(allowed[key] for key in searched)
    if anchor:
        cards, similar_colors = _player_fit(anchor, rows, grades, state.get('budget') if not focus_team else None,
                                           (named - removed) if not focus_team else set(), removed, trades)
        if not focus_team:
            cards['answer'] += scope_note
            return cards, state
        teams = _team_fit(allowed, rows, grades, team_budget, anchor, similar_colors, trades, partial=bool(scope_note))
        if liked and re.search(r'선수|카드', text):
            teams['answer'] = cards['answer'] + '\n\n' + teams['answer']
            teams['sources'] = cards['sources'] + teams['sources']
    else:
        teams = _team_fit(allowed, rows, grades, team_budget, None, set(), trades, partial=bool(scope_note))
    teams['answer'] = budget_note + teams['answer'] + scope_note
    return teams, state
