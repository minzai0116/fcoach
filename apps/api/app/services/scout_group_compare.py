"""Compare named cards and two-striker lineups under the same constraints."""

from collections import Counter
from dataclasses import dataclass, replace
from itertools import combinations, product
import re

from app.services.card_catalog import GRADE_OVR
from app.services.full_card_market import indexed_cards
from app.services.player_datacenter import DatacenterError, affiliation_colors, feature_colors, is_recruitable_card
from app.services.player_names import player_name_catalog
from app.services.scout_attack_chat import parse_budget
from app.services.scout_card_compare import (
    CF_NEARBY_POSITIONS, FOCUS_STATS, ROLE_SLOTS, _POOL, _VERSUS, _card, _card_grade, _find_ids, _focus, _match_affiliation,
    _season_at, _season_codes, _season_pattern, card_source, comparison_question, preferred_fsl, role_for_question,
)
from app.services.scout_notices import normalized
from app.services.scout_price import budget_clause, format_bp
from app.services.scout_team_names import mentions_common_team


_PAIR_JOIN = re.compile(r'\s*(?:[+·]|와\s+|과\s+|이랑\s*|랑\s*)\s*(?=[가-힣a-z])', re.I)
_LIST = re.compile(r'[?？/·]|(?<!\d),|,(?!\d)|\s+대\s+|(?:이랑|랑|와|과)\s+(?=[가-힣a-z])', re.I)
_CHOICE = re.compile(r'비교|뭐|누구|누가|누굴|어떤|어느|낫|나아|나을|추천|고민|선택|골라|쓸까|과연|갈아탈')
_SALARY = re.compile(r'급여\s*(?:는|가|를)?\s*(?:총합?|합계?|한도|제한)?\s*(\d{1,3})(?!\d)\s*(?:이하|까지|안|밑|제한|으로|로|(?=$|[,.?/]))')
_STYLE = re.compile(r'침투|뒷\s*공간|속가|헤딩|헤더|공중볼|크로스|마무리|골결|드리블|볼\s*운반|체감|연계|패스|'
                    r'태클|몸싸움|가성비|가격\s*우선|급여\s*우선')
_ADD = re.compile(r'(.+?)(?:도|까지)\s*(?:같이\s*|함께\s*)?(?:후보에\s*(?:추가|넣)|(?:같이\s*)?비교|넣어서|추가)')
_FIXED_AFTER_CHOICES = re.compile(r'(?P<choices>.+?)\s*중(?:에서)?\s*(?P<fixed>.+?)\s*투\s*톱')
_FIXED_MARKER = re.compile(r'\s*(?:고정(?:하고|한\s*채|해서|으로|해(?:줘)?)?|(?:쭉|계속|그대로)\s*(?:쓸\s*거고|쓰고|두고|유지하고))\s*')
_FIXED_PARTNER = re.compile(r'(?P<fixed>.+?)(?:이랑|랑|와|과)\s*(?:같이\s*)?투\s*톱')
_CURRENT_PAIR = re.compile(r'(?<![a-z])(?P<fixed_role>ST|CF)(?:\s*자리)?\s*(?:는|은|에)\s*(?P<fixed>.+?)\s*'
                           r'(?:쓰는데|쓰고\s*있는데|사용하는데)\s*(?P<partner_role>ST|CF)(?![a-z])\s*(?:자리(?:에|는)?\s*)?추천'
                           r'.*?(?:(?:지금은|현재는)\s+(?P<current>.+?)(?:쓰고|사용|급여|[,?.!]|$)|$)', re.I)
_FOLLOWUP_EXCLUSION = re.compile(r'전술|설정|훈련\s*코치|패치|쓰는\s*법|방법')
_FEATURE = re.compile(r'현역|특성\s*팀컬러|(?:2\d)\s*[-/]\s*(?:2\d)')
_PLATINUM = re.compile(r'백금\s*(?:[캐케]미|팀컬러|팀)')
_SETUP = re.compile(r'[?!。]\s*|\.\s+(?=[가-힣A-Z0-9])', re.I)
_POSITION = re.compile(r'(?<![a-z])(?:CDM|CAM|CM|CB|LB|RB|LW|RW|ST|CF|GK)(?![a-z])|수미|공미|중미|센터백|풀백|원톱|골키퍼', re.I)
_POSITION_ALIAS = {'수미': 'CDM', '공미': 'CAM', '중미': 'CM', '센터백': 'CB', '풀백': 'FB', '원톱': 'ST', '골키퍼': 'GK'}
_POSITION_SLOTS = {'CDM': ('CDM', 'LDM', 'RDM'), 'CM': ('CM', 'LCM', 'RCM'), 'CB': ('CB', 'LCB', 'RCB'),
                   'ST': ('ST', 'LS', 'RS'), 'CF': ('CF', 'LF', 'RF'), 'FB': ('LB', 'RB', 'LWB', 'RWB')}
_POSITION_FOCUS = {'CDM': ('가로채기', '태클', '짧은 패스', '몸싸움'), 'CAM': ('시야', '짧은 패스', '볼 컨트롤', '골 결정력')}
_UNKNOWN_SEASON = re.compile(r'(?<!\d)\d{2}\s*(?:노미니|TOTY\s*[-_]?N|TY\s*[-_]?N)', re.I)
_MAX_ALTERNATIVES = 5
_MAX_SHORTLIST = 16
_DATA = {'title': '넥슨 데이터센터 선수 검색', 'url': 'https://fconline.nexon.com/datacenter'}


@dataclass(frozen=True)
class Candidate:
    name: str
    ids: tuple[int, ...]
    grade: int | None
    explicit: bool
    position: str = ''


@dataclass(frozen=True)
class Option:
    ref: tuple[int, int]
    price: int | None
    salary: int
    ovr: int
    eligible: bool
    registered: bool = True


def _names(part: str, catalog: dict[int, str], seasons: dict) -> list[Candidate]:
    if _UNKNOWN_SEASON.search(part):
        return []
    season, season_ids = _season_at(part, seasons)
    text = re.sub(re.escape(season), ' ', part, count=1, flags=re.I) if season else part
    by_name: dict[str, list[int]] = {}
    surname = bool(season or re.fullmatch(r'\s*[가-힣]{2,8}\s*', text))
    for card in _find_ids(text, catalog, allow_surname=surname):
        if card >= 100_000_000 and (not season_ids or card // 1_000_000 in season_ids):
            by_name.setdefault(catalog[card], []).append(card)
    grade = _card_grade(part) or (11 if '백금' in part else None)
    position = ''
    if slot := _POSITION.search(text):
        position = _POSITION_ALIAS.get(slot[0], slot[0].upper())
    candidates = []
    for name, cards in by_name.items():
        identities = Counter(card % 1_000_000 for card in cards).most_common(2)
        if len(identities) == 2 and identities[0][1] == identities[1][1]:
            continue
        ids = tuple(card for card in cards if card % 1_000_000 == identities[0][0])
        if season == 'FSL' and (selected := preferred_fsl(list(ids), seasons)):
            ids = (selected,)
        candidates.append(Candidate(name, ids, grade, bool(season_ids), position))
    return candidates


def _parts(part: str, catalog: dict[int, str], seasons: dict) -> list[Candidate]:
    return list(dict.fromkeys(candidate for piece in _PAIR_JOIN.split(part)
                             for candidate in _names(piece, catalog, seasons)))


def _listed_candidates(text: str, catalog: dict[int, str], seasons: dict) -> list[Candidate]:
    candidates = []
    for part in _LIST.split(text):
        starts = [match.start() for match in _season_pattern(tuple(seasons)).finditer(part)] if seasons else []
        edges = [0, *starts[1:], len(part)]
        for left, right in zip(edges, edges[1:]):
            candidates.extend(_parts(part[left:right], catalog, seasons))
    return list(dict.fromkeys(candidates))


def _remember(candidate: Candidate, cards: list[Candidate]) -> Candidate:
    matches = {card for card in cards if card.name == candidate.name
               and (not candidate.explicit or set(candidate.ids) & set(card.ids))}
    if len(matches) == 1:
        remembered = next(iter(matches))
        return replace(remembered, grade=candidate.grade or remembered.grade,
                       position=candidate.position or remembered.position)
    return candidate


def remember_groups(groups: list[list[Candidate]], previous: list[list[Candidate]]) -> list[list[Candidate]]:
    cards = list(dict.fromkeys(card for group in previous for card in group))
    return [[_remember(card, cards) for card in group] for group in groups]


def comparison_edit(message: str, previous: list[list[Candidate]], *, fixed_partner: bool = False) -> list[list[Candidate]] | None:
    text = normalized(message)
    if not previous or _FOLLOWUP_EXCLUSION.search(message) or not re.search(r'누가|둘|앞에서|그럼|다시|기준', text):
        return None
    grade, role = _card_grade(message), _POSITION.search(message)
    if not (grade or role) or _listed_candidates(message, player_name_catalog.get(), _season_codes()):
        return None
    position = _POSITION_ALIAS.get(role[0], role[0].upper()) if role else ''
    return [[replace(card, grade=(grade or card.grade) if not fixed_partner or index or re.search(r'둘다|모두|전원', text) else card.grade,
                     position=(position or card.position) if not fixed_partner or index else card.position)
             for index, card in enumerate(group)]
            for group in previous]


def comparison_conditions(message: str, previous: str) -> str:
    carried = []
    if parse_budget(message) is None and not re.search(r'예산.*(?:무관|상관없|제한없)', message):
        if budget := parse_budget(previous):
            carried.append(f'예산 {budget_clause(budget)}')
    if not _SALARY.search(message) and not re.search(r'급여.*(?:무관|상관없|제한없)', message):
        if salary := _SALARY.search(previous):
            carried.append(salary[0])
    if not mentions_common_team(message) and not re.search(r'팀컬러.*(?:무관|상관없|제한없)', message):
        if team := _match_affiliation(previous, affiliation_colors()):
            carried.append(team['name'])
    if _PLATINUM.search(previous) and not re.search(r'백금.*(?:해제|아니|말고)|강|카', message):
        carried.append('백금 팀')
    return '\n'.join((message, *carried))


def current_pair_request(message: str) -> tuple[Candidate, str, Candidate | None] | None:
    if not (match := _CURRENT_PAIR.search(message)) or match['fixed_role'].upper() == match['partner_role'].upper():
        return None
    catalog, seasons = player_name_catalog.get(), _season_codes()
    fixed = _listed_candidates(match['fixed'], catalog, seasons)
    if len(fixed) != 1:
        return None
    role = match['partner_role'].upper()
    current = _listed_candidates(match['current'], catalog, seasons) if match['current'] else []
    return replace(fixed[0], position=match['fixed_role'].upper()), role, replace(current[0], position=role) if len(current) == 1 else None


def fixed_pair_request(message: str, previous: list[list[Candidate]]) -> tuple[list[list[Candidate]], str | None] | None:
    if _FOLLOWUP_EXCLUSION.search(message) or not ('고정' in message or '투톱' in normalized(message)
                                                  or _FIXED_MARKER.search(message)):
        return None
    after_choices = _FIXED_AFTER_CHOICES.search(message)
    if match := after_choices:
        fixed_text, choices_text = match['fixed'], match['choices']
        if mentions_common_team(fixed_text) and not _card_grade(fixed_text):
            return None
    elif marker := _FIXED_MARKER.search(message):
        fixed_text, choices_text = message[:marker.start()], message[marker.end():]
        if not previous and not (_POSITION.search(message) or re.search(r'투\s*톱|짝|파트너|후보', message)):
            return None
    elif previous and (match := _FIXED_PARTNER.search(message)):
        fixed_text, choices_text = match['fixed'], ''
    else:
        return None
    catalog, seasons = player_name_catalog.get(), _season_codes()
    candidates = list(dict.fromkeys(candidate for group in previous for candidate in group))
    fixed_text = re.sub(r'(?:은|는|을|를|이랑|랑|와|과|하고)(?=\s|$)', ' ', fixed_text).strip()
    if (ordinal := re.search(r'(?<!\d)([1-6])\s*번', fixed_text)) and int(ordinal[1]) <= len(previous):
        anchors = previous[int(ordinal[1]) - 1]
    else:
        anchors = _listed_candidates(fixed_text, catalog, seasons)
    if len(anchors) != 1:
        if after_choices and not anchors and not re.search(r'(?:카|강|와|랑)\s*투\s*톱|투\s*톱(?:할|으로\s*사용)', message):
            return None
        return [], '어느 선수를 두 조합에 공통으로 넣을까요? 고정할 선수 이름이나 이전 후보 번호만 알려주세요.'
    fixed = _remember(anchors[0], candidates)
    choices = _listed_candidates(choices_text, catalog, seasons) if choices_text.strip() else []
    if not choices and (not choices_text.strip() or not _CHOICE.search(choices_text)):
        choices = candidates
    if not choices:
        return [], f'{fixed.name} 옆에서 비교할 선수 이름만 알려주세요. 시즌과 강화가 정해졌다면 같이 적어주세요.'
    target = _POSITION.search(choices_text)
    if target:
        position = _POSITION_ALIAS.get(target[0], target[0].upper())
        choices = [replace(choice, position=choice.position or position) for choice in choices]
    partners = list(dict.fromkeys(_remember(choice, candidates) for choice in choices if choice.name != fixed.name))
    if not partners:
        return [], f'{fixed.name}과 함께 쓸 다른 선수 이름을 알려주세요.'
    if len(partners) > _MAX_ALTERNATIVES + 1:
        return [], f'{fixed.name}의 짝으로 비교할 후보를 여섯 명까지 골라주세요.'
    return [[fixed, partner] for partner in partners], None


def request_groups(message: str) -> tuple[list[list[Candidate]], str | None] | None:
    versus = _VERSUS.split(message)
    if len(versus) > 1:
        tail = _SETUP.split(versus[0])[-1]
        if _season_at(tail, _season_codes())[1] or _PAIR_JOIN.search(tail):
            versus[0] = tail
    if _UNKNOWN_SEASON.search(message) and (_CHOICE.search(message) or len(versus) > 1):
        return [], '노미니 카드의 공식 시즌명과 출시가 확인되면 비교할 수 있어요. 선수 검색에서 표시된 시즌명을 알려주세요.'
    pieces = _LIST.split(message)
    duo = '투톱' in normalized(message)
    group_signal = (len(versus) > 2 or len(versus) == 2 and any(_PAIR_JOIN.search(side) for side in versus))
    two_with_limits = len(versus) == 2 and (parse_budget(message) is not None or _SALARY.search(message) or '백금' in message)
    list_signal = (sum(bool(piece.strip()) for piece in pieces) >= 3 or re.search(r'중\s*(?:에\s*)?(?:누가|누굴|누구|어느)', message)) and (
        _CHOICE.search(message) or role_for_question(message))
    two_choices = (parse_budget(message) is not None or _SALARY.search(message)) and comparison_question(message)
    casual_pair = len(versus) == 2 and not re.search(r'랭커|전술|포메이션|패치', message)
    if not (group_signal or duo or two_with_limits or list_signal or two_choices or casual_pair):
        return None
    seasons = _season_codes()
    missing_season = casual_pair and not all(_season_at(side, seasons)[1] for side in versus)
    if len(versus) == 2 and not (group_signal or two_with_limits or missing_season):
        return None
    catalog = player_name_catalog.get()
    if len(versus) >= 2:
        groups = [_parts(side, catalog, seasons) for side in versus]
        expected = [len(_PAIR_JOIN.split(side)) for side in versus]
        if any(len(group) != count for group, count in zip(groups, expected)) or len(set(expected)) > 1:
            if not (group_signal or two_with_limits):
                return None
            missing = [f'{index}번 조합' for index, (group, count) in enumerate(zip(groups, expected), 1) if len(group) < count]
            if missing:
                return [], f'{"·".join(missing)}에서 카드 하나를 특정하지 못했어요. 그쪽 선수 이름과 시즌만 다시 알려주세요.'
            return [], '비교할 양쪽의 선수 구성을 확인하지 못했어요. 투톱은 “선수 A + 선수 B vs 선수 C + 선수 D”로 적어주세요.'
        if not (group_signal or two_with_limits) and groups[0][0].name == groups[1][0].name:
            return None
        if _PLATINUM.search(message):
            groups = [[replace(candidate, grade=candidate.grade or 11) for candidate in group] for group in groups]
    else:
        candidates = _listed_candidates(message, catalog, seasons)
        if duo and len(candidates) in (2, 3, 4) and _CHOICE.search(message):
            groups = [list(pair) for pair in combinations(candidates, 2)]
        elif duo and len(candidates) == 2 and re.search(r'어때|어떤|조합|괜찮', message):
            groups = [candidates]
        elif len(candidates) >= 3 and list_signal:
            groups = [[candidate] for candidate in candidates]
        elif len(candidates) == 2 and two_choices:
            groups = [[candidate] for candidate in candidates]
        else:
            return None
    if len(groups) > (_MAX_ALTERNATIVES + 1 if duo or any(len(group) == 2 for group in groups) else _MAX_ALTERNATIVES) or any(len(group) not in (1, 2) for group in groups):
        return [], '선수는 한 번에 다섯 명, 투톱은 최대 여섯 조합까지 비교할 수 있어요.'
    return groups, None


def followup_style(message: str, names: list[str]) -> bool:
    if not (style := _STYLE.search(message)) or _FOLLOWUP_EXCLUSION.search(message) or _VERSUS.search(message):
        return False
    if normalized(message) != normalized(style[0]) and not re.search(r'그럼|그러면|위주|중시|우선|에도|여도|때는|뭐가|낫|나아|나을|어때|어떤|기준', message):
        return False
    catalog = {card: name for card, name in player_name_catalog.get().items() if card < 1_000_000}
    return not ({catalog[card] for card in _find_ids(message, catalog, allow_surname=False)} - set(names))


def extra_candidate(message: str) -> list[Candidate]:
    match = _ADD.search(message)
    return _parts(match[1], player_name_catalog.get(), _season_codes()) if match else []


def saved_groups(saved: list) -> list[list[Candidate]]:
    return [[Candidate(name, (card,), grade, True, pos[0] if pos else '') for card, grade, name, *pos in group]
            for group in saved]


def _slots(candidate: Candidate, fallback: tuple) -> tuple:
    return _POSITION_SLOTS.get(candidate.position, (candidate.position,)) if candidate.position else fallback


def _options(candidate: Candidate, rows: dict, slots: tuple, wanted: set[int], budget: int | None,
             salary: int | None) -> list[Option]:
    if candidate.explicit and len(candidate.ids) == 1:
        card = candidate.ids[0]
        return [Option((card, candidate.grade or 8), None, 0, 0, False)]
    options = []
    for card in candidate.ids:
        if card not in rows or not is_recruitable_card(card):
            continue
        _, _, _, pay, _, positions, prices, colors, _, _ = rows[card]
        ovr = max((positions[slot] for slot in slots if slot in positions), default=0)
        registered = bool(ovr)
        if not ovr and candidate.position == 'CF':
            ovr = max((positions[slot] for slot in CF_NEARBY_POSITIONS if slot in positions), default=0)
        for level in (candidate.grade,) if candidate.grade else (8, 9, 10, 11):
            if ovr and (price := prices.get(str(level))):
                options.append(Option((card, level), int(price), pay, ovr + GRADE_OVR[level] - GRADE_OVR[8],
                                      wanted.issubset(colors), registered))
    if not options:
        return []
    options.sort(key=lambda option: (option.eligible, (not budget or option.price <= budget)
                                    and (not salary or option.salary <= salary), option.registered, option.ovr, -option.price), reverse=True)
    cheaper = sorted(options, key=lambda option: (not option.eligible, option.price, option.salary))[:4]
    return list(dict.fromkeys([*options[:_MAX_SHORTLIST - len(cheaper)], *cheaper]))


def _stat_mean(card: dict, keys: tuple[str, ...]) -> float:
    values = [card['attributes'][key] for key in keys if key in card['attributes']]
    return sum(values) / len(values) if values else 0


def _duo_roles(cards: list[dict]) -> tuple[float, str]:
    finishing, support = FOCUS_STATS['finish'][1], ('짧은 패스', '시야', '볼 컨트롤', '가속력')
    assignments = [(_stat_mean(cards[i], finishing) + _stat_mean(cards[1 - i], support), i)
                   for i in range(2) if set(cards[i]['positions']) & set(ROLE_SLOTS['striker'])]
    if not assignments:
        return 0, ''
    score, i = max(assignments)
    return score / 2, (f"  • {cards[i]['name']}는 박스 마무리, {cards[1 - i]['name']}는 연계에 두는 조합이에요.")


def compare_groups(message: str, groups: list[list[Candidate]], feed: dict | None, *, style: str | None = None,
                   role: str | None = None, fixed_partner: bool = False) -> tuple[dict, list[list[list]]]:
    role = role or role_for_question(message) or 'striker'
    duo = any(len(group) == 2 for group in groups)
    positional = duo and any(candidate.position for group in groups for candidate in group)
    slots = (*ROLE_SLOTS[role], 'CAM') if duo and role == 'striker' else ROLE_SLOTS[role]
    focus, _ = _focus(style or message, role, None)
    if focus == 'cross' and role == 'striker':
        focus = 'headers'
    focus_label, stats = FOCUS_STATS.get(focus, FOCUS_STATS['striker_overview'])
    focus_label = {'value': '구매 비용', 'salary': '급여'}.get(focus, focus_label)
    if positional and not style and not _STYLE.search(message):
        focus_label = '포지션별 역할'
    platinum = bool(_PLATINUM.search(message))
    budget = parse_budget(message)
    salary = int(match[1]) if (match := _SALARY.search(message)) else None
    partner_budget = fixed_partner and not re.search(r'(?:합산|총)\s*예산|두\s*선수\s*합', message)
    partner_salary = fixed_partner and not re.search(r'(?:합산|총)\s*급여|급여\s*합|두\s*선수\s*합', message)
    affiliations = affiliation_colors()
    team = _match_affiliation(message, affiliations)
    feed_colors = (feed or {}).get('team_colors', [])
    if not team and re.search(r'(?:내|우리|현재)\s*(?:팀|스쿼드|피드)', message):
        team = max((color for color in feed_colors if color.get('category') == 'affiliation'),
                   key=lambda color: color.get('players', 0), default=None)
    features = [color for color in feature_colors() if normalized(color['name']) in normalized(message)] if _FEATURE.search(message) else []
    if not features and _FEATURE.search(message) and re.search(r'(?:내|우리|현재)\s*(?:팀|스쿼드|피드)', message):
        features = [color for color in feed_colors if color.get('category') == 'feature']
    targets = ([team] if team else []) + (features if len(features) == 1 else [])
    wanted = {color['id'] for color in targets}
    candidates = set(candidate for group in groups for candidate in group)
    rows = {row[0]: row for row in indexed_cards({card for candidate in candidates if not candidate.explicit or len(candidate.ids) > 1
                                                 for card in candidate.ids})}
    fixed = groups[0][0] if fixed_partner else None
    options = {candidate: _options(candidate, rows, _slots(candidate, slots), wanted,
                                   None if candidate == fixed and partner_budget else budget,
                                   None if candidate == fixed and partner_salary else salary) for candidate in candidates}
    if fixed:
        options[fixed] = options[fixed][:1]

    def load(ref):
        try:
            return _card(*ref)
        except DatacenterError:
            return None

    exact = sorted({option.ref for items in options.values() for option in items if option.price is None})
    checked = dict(zip(exact, _POOL.map(load, exact)))
    for candidate, items in options.items():
        if items and items[0].ref in checked:
            selected = checked[items[0].ref]
            options[candidate] = [Option(items[0].ref, int(selected['bp']) if selected['bp'] else None, selected['salary'],
                                         max((selected['positions'].get(slot, 0) for slot in _slots(candidate, slots)), default=0),
                                         wanted.issubset(selected['color_ids']),
                                         any(slot in selected['positions'] for slot in _slots(candidate, slots)))] if selected else []

    def select_rank(lineup):
        prices = [option.price for option in lineup]
        price = sum(value or 0 for value in prices)
        pay = sum(option.salary for option in lineup)
        costs = prices[-1:] if partner_budget else prices
        fits_budget = budget is None or (all(value is not None for value in costs) and sum(costs) <= budget)
        fits_salary = salary is None or (lineup[-1].salary if partner_salary else pay) <= salary
        return (sum(option.eligible for option in lineup), fits_budget and fits_salary, sum(option.registered for option in lineup),
                sum(option.ovr for option in lineup), -pay, -price)

    selected = [max((pair for pair in product(*(options[candidate] for candidate in group))
                     if len({item.ref[0] % 1_000_000 for item in pair}) == len(pair)),
                    key=select_rank, default=()) for group in groups]
    pending = sorted({item.ref for lineup in selected for item in lineup} - checked.keys())
    checked.update(zip(pending, _POOL.map(load, pending)))
    heading = '포지션 조합 비교' if positional else '투톱 조합 비교' if duo else '선수 후보 비교'
    scope = list(filter(None, (f'{"교체 후보 " if partner_budget else ""}예산 {format_bp(budget)} 이하' if budget is not None else '',
                 f'{"교체 후보 " if partner_salary else "합산 " if duo else ""}급여 {salary} 이하' if salary is not None else '',
                 *(color['name'] for color in targets), f'{groups[0][0].name} 고정' if fixed_partner else '',
                 '백금 11강 이상' if platinum else '')))
    title = f'{heading} · {focus_label} 기준'
    if scope:
        title += '\n' + ' · '.join(scope)
    lines, saved, viable, cf_alternatives, sources = [], [], [], [], {}
    display = []
    platinum_only, registered_only = [], []
    color_names = {color['id']: color['name'] for color in affiliations}
    for index, (group, lineup) in enumerate(zip(groups, selected), 1):
        cards = [checked[item.ref] for item in lineup]
        if not cards or not all(cards):
            name = ' + '.join(candidate.name for candidate in group)
            unavailable = '시즌에 맞는 카드나 시세 자료를 확인하지 못했어요.'
            display.append({'index': index, 'label': name, 'cards': [], 'bp': None, 'salary': None,
                            'conditions': [], 'issues': [unavailable], 'notes': []})
            lines.append(f'{index}. {name} · {unavailable}')
            continue
        saved.append([[card['sp_id'], card['grade'], card['name'], *([candidate.position] if candidate.position else [])]
                      for candidate, card in zip(group, cards)])
        labels = [(f'{candidate.position} ' if candidate.position else '') + f"{card['season_code']} {card['name']} {card['grade']}강"
                  for candidate, card in zip(group, cards)]
        name = ' + '.join(labels)
        prices = [int(card['bp']) if card['bp'] else None for card in cards]
        price = sum(prices) if None not in prices else None
        pay = sum(card['salary'] for card in cards)
        matching = [sum(color['id'] in card['color_ids'] for card in cards) for color in targets]
        role_ok = all(any(slot in card['positions'] for slot in _slots(candidate, slots))
                      for candidate, card in zip(group, cards)) and (
            positional or not duo or role != 'striker' or any(any(slot in card['positions'] for slot in ROLE_SLOTS['striker']) for card in cards))
        metrics = [_POSITION_FOCUS.get(candidate.position, stats) if focus_label == '포지션별 역할' else stats
                   for candidate in group]
        price_info = format_bp(price) if price is not None else '기준가 미확인'
        summary = [price_info, f'급여 {pay}']
        if platinum:
            platinum_count = sum(card['grade'] >= 11 for card in cards)
            summary.append(f'백금 {platinum_count}/{len(cards)}명')
            if positional and all(count == len(cards) for count in matching):
                if not role_ok and platinum_count == len(cards):
                    platinum_only.append(index)
                if role_ok and platinum_count < len(cards):
                    registered_only.append(index)
        if targets:
            summary.extend(f"{color['name']} 자격 {count}/{len(cards)}" for color, count in zip(targets, matching))
        elif len(cards) == 2:
            shared = set(cards[0]['color_ids']).intersection(cards[1]['color_ids'], color_names)
            summary.append('공통 소속 ' + ('·'.join(color_names[color] for color in sorted(shared)[:3]) or '미확인'))
        cost = prices[-1] if partner_budget else price
        checked_salary = cards[-1]['salary'] if partner_salary else pay
        issues = [label for label, failed in (
            ('예산 초과' if cost is not None else '예산 확인 불가', budget is not None and (cost is None or cost > budget)),
            ('급여 초과', salary is not None and checked_salary > salary), ('지정 팀컬러 미충족', any(count != len(cards) for count in matching)),
            ('11강 미만 카드 포함', platinum and any(card['grade'] < 11 for card in cards)),
            ('등록 포지션 확인 필요', not role_ok),
        ) if failed]
        role_note = ''
        cf_alternative = (fixed_partner and issues == ['등록 포지션 확인 필요'] and group[-1].position == 'CF'
                          and any(slot in cards[0]['positions'] for slot in _slots(group[0], slots))
                          and any(slot in cards[-1]['positions'] for slot in CF_NEARBY_POSITIONS))
        if not issues or cf_alternative:
            if duo and not positional and focus == 'striker_overview':
                ability, role_note = _duo_roles(cards)
            else:
                ability = sum(_stat_mean(card, keys) for card, keys in zip(cards, metrics)) / len(cards)
            priority = {'value': -(price if price is not None else float('inf')), 'salary': -pay}.get(focus, ability)
            ranked = cf_alternatives if cf_alternative else viable
            ranked.append(((priority, ability, -pay, -(price if price is not None else float('inf'))), name, index))
        display_cards = [{**{key: card[key] for key in ('sp_id', 'season_code', 'name', 'grade')},
                          'position': candidate.position,
                          'metrics': [{'label': key, 'value': card['attributes'][key]} for key in keys[:4] if key in card['attributes']]}
                         for candidate, card, keys in zip(group, cards, metrics)]
        details = [f"  • {label} · " + ' · '.join(f"{row['label']} {row['value']}" for row in card['metrics'])
                   for label, card in zip(labels, display_cards) if card['metrics']]
        option_notes = []
        for candidate, card in zip(group, cards):
            if candidate.position and not set(_slots(candidate, slots)).intersection(card['positions']):
                registered = '·'.join(card['positions']) or '미확인'
                option_notes.append(f"{card['name']}의 등록 포지션은 {registered}예요. {candidate.position} 등록 OVR은 확인되지 않았어요.")
        if role_note:
            option_notes.append(role_note.removeprefix('  • '))
        if duo and not positional and role == 'striker' and role_ok:
            for label, card in zip(labels, cards):
                if 'CAM' in card['positions'] and not any(slot in card['positions'] for slot in ROLE_SLOTS['striker']):
                    option_notes.append(f'{label}의 등록 포지션은 CAM이에요. 내려와 연계하는 역할에 가깝고 ST OVR은 확인되지 않았어요.')
        details.extend(f'  • {note}' for note in option_notes)
        display.append({'index': index, 'label': name, 'cards': display_cards,
                        'bp': str(price) if price is not None else None, 'salary': pay, 'conditions': summary[2:],
                        'issues': issues, 'notes': option_notes})
        lines.append(f"{index}. {name}\n{' · '.join([*summary, *issues])}" + ('\n' + '\n'.join(details) if details else ''))
        for label, card in zip(labels, cards):
            key = card['sp_id'], card['grade']
            sources[key] = card_source(*key, '넥슨 데이터센터 · ' + label)
    preferred, recommendation, notice = None, '', ''
    if len(viable) > 1 and (winner := max(viable))[0] != min(viable)[0]:
        recommendation, preferred = '추천', winner[2]
        title += f'\n{recommendation} · {winner[1]}'
    elif len(viable) == 1:
        recommendation, preferred = ('비교한 후보 중 조건 충족' if len(groups) > 1 else '검토한 조합'), viable[0][2]
        title += f'\n{recommendation} · {viable[0][1]}'
    elif cf_alternatives:
        _, name, preferred = max(cf_alternatives)
        recommendation = 'CF에 기용할 대안'
        notice = 'CF로 등록된 카드 중에는 조건에 맞는 후보를 찾지 못했어요. 아래 후보는 급여와 팀컬러를 충족하며 ST 또는 CAM에 등록된 카드예요.'
        title += f'\n{recommendation} · {name}\n{notice}'
    elif not viable:
        notice = '확인한 후보 중 요청한 조건을 모두 충족한 조합은 없어요.'
        if len(platinum_only) == len(registered_only) == 1:
            notice += (f' 백금을 우선하면 {platinum_only[0]}번, 등록 포지션을 우선하면 {registered_only[0]}번이 맞아요. '
                      f'{registered_only[0]}번을 백금으로 맞추려면 11강 미만 카드를 올려야 해요.')
        title += f'\n{notice}'
    notes = ['기준가는 데이터센터 조회값이에요. 매물과 체결 여부는 이적시장에서 확인할 수 있어요.']
    if any(not candidate.explicit for candidate in candidates):
        notes.append('시즌을 생략한 선수는 저장된 8~11강 시세와 등록 포지션을 기준으로 대표 카드 한 장을 골랐어요.')
    if _FEATURE.search(message):
        notes.append('현역 특성 팀컬러 발동은 나머지 선발 구성과 해당 팀컬러 조건을 함께 확인해야 해요.')
    if platinum:
        notes.append('백금 팀 조건에서 강화를 생략한 카드는 11강으로 봤어요. 팀컬러 발동은 나머지 선발 구성도 확인해야 해요.')
    return {'answer': '\n\n'.join([title, *lines, ' '.join(notes)]), 'sources': list(sources.values()) or [_DATA],
            'group_comparison': {'heading': heading, 'focus': focus_label, 'scope': scope, 'options': display,
                                 'is_lineup': duo, 'preferred': preferred, 'recommendation': recommendation,
                                 'notice': notice, 'notes': notes}}, saved
