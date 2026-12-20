from __future__ import annotations

import re
from decimal import Decimal

from app.services.attack_scout import (
    ATTACK_TRAITS, DEFAULT_FORMATION, DEFENCE_SLOTS, FORMATIONS, HEARTS, SEARCH_SLOTS, SPEED, WING_PAIR_SCOPE, comparison_colors,
)
from app.services.feed_features import labels
from app.services.scout_lineup import parse_formation
from app.services.scout_notices import TRAIT_NAMES, normalized
from app.services.scout_price import format_bp
from app.services.scout_team_names import team_mentions, team_name_matches


_AMOUNT_WORD = re.compile(r'(?:예산|BP)|\d[\d,.]*\s*(?:조|억)', re.I)
_GRADE = re.compile(r'(?<!\d)(\d{1,2})\s*(?:강|카)(?!드)')
_RANGE = re.compile(r'(?<!\d)(\d{1,2})\s*(?:강|카)?\s*(?:[~～–-]|부터|에서)\s*(\d{1,2})\s*(?:강|카)')
_TRAIT_NAMES = {**{normalized(name): int(code) for code, name in labels()['traits'].items()},
                **TRAIT_NAMES, '크로스포처': 51, '아크로바틱': 50, '라브': 52, '트릭': 65, '파헤': 22, '예감': 13}
_TRAIT_MENTION = re.compile('|'.join(map(re.escape, sorted(_TRAIT_NAMES, key=len, reverse=True))))
_DROP_TRAIT = re.compile(r'(?:은|는|을|를)?(?:말고|빼고|제외|없이)')
_PRIORITY_AFTER = re.compile(r'(?:은|는|을|를)?우선')
_PRIORITY_BEFORE = re.compile(r'우선(?:은|으로)?$')
_ALL_COLORS = re.compile(r'비주류|(?:전부|전체|모든)(?:소속)?(?:팀컬러|팀캐미|팀)|(?:팀컬러|팀캐미)(?:전체|전부)')
_AUTO_COLORS = re.compile(r'자동팀컬러|(?:팀컬러|팀캐미)(?:는|를|도)?(?:상관없|알아서|자동)')
_TEAM_CONDITION = re.compile(r'\s*(?:(?:팀\s*(?:컬러|캐미|케미)|[캐케]미)\s*)?(?:(?:를|을|은|는)\s*)?'
                             r'(?:(?P<exclude>빼고|제외|말고)|(?P<benchmark>보다|대비|[과와]\s*비교))')
_WING_PAIR = re.compile(r'(?:양쪽|양측|좌우|양)윙|윙(?:둘|두명)|(?:lm|lw)(?:과|와|랑)?(?:rm|rw)')
_TEAM_CHOICE = re.compile(r'(?:팀(?:컬러|[캐케]미)?)(?:으로|이랑|은|이|을)?(?:어디|뭐|추천|찾|있)|어떤팀')
_TRAIT_TEAM = re.compile(r'(?:쓸수있(?:는|을)|쓸만한|가능한|되는|달수있(?:는|을)|달리는)팀'
                         r'|(?:팀|팀컬러|팀캐미|팀케미)(?:을|를|이|은|는)?(?:알려|어디|뭐|추천|찾|있)|어떤팀')
_ATTACK_COUNT = re.compile(r'(?:공격진|전방)([34])명')
_NO_BUDGET = re.compile(r'(?:예산|가격|시세)(?:은|는|을|를)?(?:상관없|없이|제한없이|안넣고|안정하고)')
_WING_MENTION = re.compile(r'윙|양쪽측면|좌우측면|(?:lw|rw|lm|rm)')
_MIN_WING_FOOT = re.compile(r'약발(?:이|은)?(?:최소)?([1-5])(?!\d|이하|미만)')
_TOTAL_BUDGET = re.compile(
    r'(?:총\s*구단\s*가치|구단\s*가치|(?:전체|총)\s*(?:팀\s*가치|(?:스쿼드\s*)?예산))\s*(?:는|가|를|은|:)?\s*'
    r'(\d[\d,.]*\s*(?:조(?:\s*\d[\d,.]*\s*억)?|억))'
)
_PER_ATTACK_SLOT_PERCENT = 10
_ROLE_ALIASES = {'양쪽 윙': ('LM', 'RM'), '좌우 윙': ('LM', 'RM'), '왼쪽 윙': ('LM',), '오른쪽 윙': ('RM',),
                 '원톱': ('ST',), '공미': ('CAM',), '센터백': ('CB',), '센백': ('CB',),
                 '왼쪽 풀백': ('LB',), '오른쪽 풀백': ('RB',), '풀백': ('LB', 'RB'),
                 'LWB': ('LB',), 'RWB': ('RB',), 'CB': ('LCB', 'RCB')}
_ROLE = r'(?:' + '|'.join(re.escape(role) for role in (*_ROLE_ALIASES, 'LCB', 'RCB', 'LWB', 'RWB', 'LAM', 'RAM',
                                                       'CAM', 'LM', 'RM', 'LW', 'RW', 'LS', 'RS', 'ST', 'CF', 'LB', 'RB')) + r')'
_POSITION_GROUP = re.compile(rf'(?<![A-Za-z])({_ROLE}(?:(?:\s*[,·+와과/]|\s+(?:및|랑))?\s*{_ROLE})*)(?![A-Za-z])', re.I)
_POSITION_TOKEN = re.compile(_ROLE, re.I)
_ALTERNATIVE = re.compile(r'(?<![a-z])or(?![a-z])|또는|혹은|중\s*(?:하나|한\s*개)|둘\s*중|하나만', re.I)
_SPACED_TRAIT = '|'.join(r'\s*'.join(map(re.escape, name)) for name in sorted(_TRAIT_NAMES, key=len, reverse=True))
_COUNTED_FRONT = re.compile(rf'(?P<traits>(?:(?:{_SPACED_TRAIT})[\s+·]*)+)'
                            r'(?:격수|공격수|스트라이커|톱)\s*(?:1|한)\s*명', re.I)


def _wing_team_question(text: str) -> bool:
    return bool(_WING_MENTION.search(text) and _TEAM_CHOICE.search(text))


def trait_team_question(message: str) -> bool:
    text = normalized(message)
    return bool(_TRAIT_MENTION.search(text) and _TRAIT_TEAM.search(text) and
                (parse_formation(message) or _ATTACK_COUNT.search(text) or '공격진' in text
                 or _wing_team_question(text) or _POSITION_GROUP.search(message)))


def field_traits(message: str) -> list[int]:
    text = normalized(message)
    return list(dict.fromkeys(_TRAIT_NAMES[match[0]] for match in _TRAIT_MENTION.finditer(text)
                              if not _DROP_TRAIT.match(text, match.end())))


def _bare_trait_budget(message: str) -> bool:
    if not parse_budget(message) or not field_traits(message):
        return False
    remaining = _TRAIT_MENTION.sub('', normalized(message))
    return bool(re.fullmatch(r'(?:구단가치|총예산|예산)?\d+(?:조(?:\d+억)?|억)(?:bp)?(?:정도|이하|추천(?:해줘)?)?', remaining))


def team_color_question(message: str) -> bool:
    text = normalized(message)
    team = re.search(r'(?:팀컬러|팀캐미|팀케미).{0,14}(?:추천|골라|어디|뭐가좋|어디가좋|괜찮)', text)
    positional = _TEAM_CHOICE.search(text) and _POSITION_GROUP.search(message) and _TRAIT_MENTION.search(text)
    budget_traits = (_TOTAL_BUDGET.search(message) and _TRAIT_MENTION.search(text)
                     and re.search(r'어디|어떤팀|팀추천|팀으로|맞[춰쳐]줘', text))
    return bool((team or _wing_team_question(text) or positional or budget_traits or _bare_trait_budget(message) or trait_team_question(message))
                and not re.search(r'내(?:팀|스쿼드)|우리(?:팀|스쿼드)|특성팀컬러|강화팀컬러|훈련코치|유지|변경허용|적용조건', text))


def prefers_gold_grades(message: str) -> bool:
    return bool(re.search(r'(?<!백)금카', normalized(message)) and not (_GRADE.search(message) or _RANGE.search(message)))


def parse_budget(text: str) -> int | None:
    text = text.replace(',', '')
    amounts = list(re.finditer(r'(?<![\d.,])(\d{1,12}(?:\.\d{1,8})?)\s*(조|억)', text))
    if not amounts or [m[2] for m in amounts] not in (['억'], ['조'], ['조', '억']):
        return None
    bp = sum(Decimal(match[1]) * (10**12 if match[2] == '조' else 10**8) for match in amounts)
    exclusive = bool(re.match(r'\s*(?:bp\s*)?미만', text[amounts[-1].end():], re.I))
    return int(bp) - int(exclusive) if 0 < bp < 10**20 else None


def team_filters(message: str, colors: list[dict]) -> tuple[set[int], set[int]]:
    matches, excluded = set(), set()
    for color, mention in team_mentions(message, colors):
        condition = _TEAM_CONDITION.match(message, mention.end())
        if condition and condition['exclude']:
            excluded.add(color['id'])
        elif not condition:
            matches.add(color['id'])
    return matches, excluded


def attack_followup(message: str) -> bool:
    text = normalized(message)
    if re.search(r'시세|얼마|효과|발동|패치|훈련코치|확률|장단점|추천이유|어때|적용돼', text):
        return False
    if _TRAIT_MENTION.search(text) and (_POSITION_GROUP.search(message) or re.search(r'넣|바꿔|(?:으)?로만|같이|말고|우선', text)):
        return True
    if _MIN_WING_FOOT.search(text) and re.fullmatch(r'(?:그럼|그러면|이번엔)?(?:양쪽윙|윙)?약발(?:이|은|최소)?[1-5](?:이상|부터)?(?:으로|로|만|다시|추천해줘|은|는)?', text):
        return True
    if _ALL_COLORS.search(text) or _AUTO_COLORS.search(text) or re.fullmatch(
            r'(?:그럼|이번엔)?(?:인기|기본)(?:팀컬러|팀캐미|팀)(?:로|으로)?(?:다시)?', text):
        return True
    if re.search(r'빼고|제외|말고', text) and team_filters(message, comparison_colors()['colors'])[1]:
        return True

    # An amount or grade can be part of an unrelated question about an individual card.
    residual = normalized(_GRADE.sub('', _RANGE.sub('', message)))
    if formation := parse_formation(message):
        residual = residual.replace(formation.replace('-', ''), '', 1)
    residual = re.sub(r'(?:\d+(?:\.\d+)?조(?:\d+(?:\.\d+)?억)?|\d+(?:\.\d+)?억)(?:bp)?|금카|백금', '', residual)
    residual = re.sub(r'^(?:그럼|그러면|이번엔)|(?:구매)?예산(?:은|을|도|만)?|공격진|같은(?:조건|기준|예산)|그대로', '', residual)
    residual = re.sub(r'(?:으로|로)?(?:다시)?(?:짜줘|찾아줘|추천해줘|바꿔줘|늘려줘|낮춰줘|해줘)$', '', residual)
    residual = re.sub(r'(?:팀컬러|(?:팀)?[캐케]미|스쿼드)?(?:이하|미만|까지)?(?:으로|로)?(?:은|는|도|만|이면|면)?(?:다시)?$', '', residual)
    residual = re.sub(r'(?:이라고|라고|잖아|자나)[.!?]*$', '', residual)
    if not residual:
        return bool(parse_formation(message) or _AMOUNT_WORD.search(message) or _GRADE.search(message)
                    or _RANGE.search(message) or re.search(r'금카|백금', text))
    if residual in _TRAIT_NAMES:
        return True
    return bool(len(residual) <= 14 and not re.search(r'뭐|어떤|언제|왜|고마|감사', residual)
                and team_name_matches(residual, comparison_colors()['colors']))


def read_grades(message: str, settings: dict) -> str | None:
    grades = {int(match) for match in _GRADE.findall(message)}
    if grade_range := _RANGE.search(message):
        low, high = (int(value) for value in grade_range.groups())
        if not 8 <= low <= high <= 11:
            return '8강부터 11강 사이에서 강화 범위를 골라주세요.'
        settings.update(grade=low, max_grade=high)
        settings.pop('allow_11_fallback', None)
    elif grades:
        if len(grades) != 1 or not 8 <= (grade := next(iter(grades))) <= 11:
            return '8강부터 11강 사이에서 한 단계나 범위를 골라주세요.'
        settings['grade'] = grade
        settings.pop('max_grade', None)
        settings.pop('allow_11_fallback', None)
    elif prefers_gold_grades(message):
        settings.update(grade=8, max_grade=10, allow_11_fallback=True)
    return None


def _attack_budget(message: str, text: str, settings: dict, count: int) -> str | None:
    if _NO_BUDGET.search(text) and parse_budget(message) is None:
        for field in ('budget', 'squad_budget', 'estimated_attack_budget'):
            settings.pop(field, None)
        return None
    scope = ('양쪽 윙' if settings['formation'] == WING_PAIR_SCOPE else
             f'요청 포지션 {count}명' if settings.get('slot_traits') else f'공격진 {count}명')
    if _bare_trait_budget(message):
        squad_budget = parse_budget(message)
        settings.update(squad_budget=squad_budget, budget=squad_budget * count * _PER_ATTACK_SLOT_PERCENT // 100,
                        estimated_attack_budget=True)
        return None
    if total := _TOTAL_BUDGET.search(message):
        if squad_budget := parse_budget(total[1]):
            settings['squad_budget'] = squad_budget
            settings['budget'] = squad_budget * count * _PER_ATTACK_SLOT_PERCENT // 100
            settings['estimated_attack_budget'] = True
        message = message[:total.start()] + ' ' + message[total.end():]
        text = normalized(message)
    if _AMOUNT_WORD.search(message):
        budget = parse_budget(message)
        if budget is None or re.search(r'\d+(?:조|억)(?:이상|부터|미만|에서|대)', text):
            return f'{scope}의 최대 예산을 “1,000억 이하” 또는 “1조 500억”처럼 적어주세요.'
        if settings.get('squad_budget') and budget > settings['squad_budget']:
            return f"전체 구단가치 {format_bp(settings['squad_budget'])} 안에서 {scope} 예산을 알려주세요."
        settings['budget'] = budget
        settings.pop('estimated_attack_budget', None)
    return None


def position_trait_rules(message: str, slots: dict) -> tuple[dict, str | None]:
    counted = list(_COUNTED_FRONT.finditer(message))
    if counted:
        front = [slot for slot in slots if slot in ('ST', 'LS', 'RS', 'CF', 'LF', 'RF')]
        if len(counted) > len(front):
            return {}, '지정한 공격수 수가 포메이션의 공격수 자리보다 많아요. 각 자리를 LS·RS처럼 적어주세요.'
        for slot, match in reversed(list(zip(front, counted))):
            message = message[:match.start()] + f" {slot} {match['traits']} " + message[match.end():]
    groups = list(_POSITION_GROUP.finditer(message))
    rules = {}
    for index, group in enumerate(groups):
        clause = message[group.end():groups[index + 1].start() if index + 1 < len(groups) else None]
        if len(groups) == 1 and normalized(group[0]) in ('양쪽윙', '좌우윙') and not _ALTERNATIVE.search(clause):
            continue
        text = normalized(clause)
        codes = list(dict.fromkeys(_TRAIT_NAMES[m[0]] for m in _TRAIT_MENTION.finditer(text)
                                   if not _DROP_TRAIT.match(text, m.end())))
        if not codes:
            continue
        if len(codes) > 2 or any(code not in ATTACK_TRAITS for code in codes):
            positions = _POSITION_TOKEN.findall(group[0])
            if len(positions) > 1 and len(codes) > 2:
                names = labels()['traits']
                combinations = [' + '.join(names.get(str(code), str(code)) for code in codes[offset:offset + 2])
                                for offset in (0, 2)]
                return {}, (f"{'·'.join(positions)}에 각각 어떤 조합을 둘까요? "
                            f"예를 들어 “{positions[0]}는 {combinations[0]}, {positions[1]}는 {combinations[1]}”처럼 자리별로 알려주세요. 기존 예산과 다른 자리 조건은 유지할게요.")
            return {}, '포지션마다 필드 선수 특성을 최대 두 개까지 적어주세요.'
        rule = {'codes': codes, 'match': 'any' if len(codes) == 1 or _ALTERNATIVE.search(clause) else 'all'}
        for name in _POSITION_TOKEN.findall(group[0]):
            aliases = _ROLE_ALIASES.get(name.upper(), (name.upper(),))
            for role in (('LCB', 'RCB') if aliases == ('CB',) else aliases):
                roles = ((role,) if role in slots or role in DEFENCE_SLOTS else
                         tuple(slot for slot, registered in slots.items() if role in registered))
                if not roles:
                    return {}, f'{name} 자리가 있는 포메이션을 알려주세요.'
                for slot in roles:
                    if slot in rules and rules[slot] != rule:
                        return {}, f'{slot}에 적용할 특성 조건을 한 번만 적어주세요.'
                    rules[slot] = rule
    return rules, None


def attack_settings(message: str, previous: dict | None, *, preferred_formation: str | None = None) -> tuple[dict, str | None]:
    choose_color = team_color_question(message) or bool(_COUNTED_FRONT.search(message))
    text = normalized(message)
    wing_team = choose_color and _wing_team_question(text)
    defaults = {'grade': 8, 'max_grade': 11} if not previous else {}
    if choose_color:
        defaults['trait_codes'] = []
    formation = preferred_formation if choose_color and preferred_formation in FORMATIONS else DEFAULT_FORMATION
    settings = {**defaults, 'focus': 'both', 'formation': formation, **(previous or {})}
    if formation := parse_formation(message):
        if formation not in FORMATIONS:
            return settings, '지원 포메이션에서 골라주세요. ' + ' · '.join(FORMATIONS)
        settings['formation'] = formation
    elif player_count := _ATTACK_COUNT.search(text):
        if len(SEARCH_SLOTS[settings['formation']]) != int(player_count[1]):
            settings['formation'] = DEFAULT_FORMATION if player_count[1] == '4' else '4-1-2-3'
    elif wing_team and '공격진' not in text:
        settings['formation'] = WING_PAIR_SCOPE
    wing_pair_only = settings['formation'] == WING_PAIR_SCOPE
    if error := read_grades(message, settings):
        return settings, error
    slots = SEARCH_SLOTS[settings['formation']]
    rules, error = position_trait_rules(message, slots)
    if error:
        budget_error = _attack_budget(message, text, settings, len(slots))
        return settings, budget_error or error
    if rules:
        remembered = settings.get('slot_traits', {}) if not parse_formation(message) else {}
        settings.update(slot_traits={**remembered, **rules}, trait_codes=[], focus='both')
        settings.pop('preferred_trait', None)
        settings.pop('wing_dual_traits', None)
    slot_traits = settings.get('slot_traits', {})
    if any(slot not in slots and slot not in DEFENCE_SLOTS for slot in slot_traits):
        settings.pop('slot_traits')
        slot_traits = {}
    count = len(slot_traits) if slot_traits else len(slots)

    mentions = [] if rules else [(match, _TRAIT_NAMES[match[0]]) for match in _TRAIT_MENTION.finditer(text)]
    omitted = {code for match, code in mentions if _DROP_TRAIT.match(text, match.end())}
    requested = list(dict.fromkeys(code for _, code in mentions if code not in omitted))
    if omitted and not requested:
        requested = [code for code in settings.get('trait_codes', (SPEED, HEARTS)) if code not in omitted]
        if not requested:
            return settings, '공격진에서 우선할 다른 특성을 알려주세요.'
    priority = next((code for match, code in mentions if code in requested and (
        _PRIORITY_AFTER.match(text, match.end()) or _PRIORITY_BEFORE.search(text, 0, match.start()))), None)
    if len(requested) > 2 or any(code not in ATTACK_TRAITS for code in requested):
        return settings, '공격진에 적용할 필드 선수 특성을 최대 두 개까지 골라주세요.'
    if requested:
        settings.pop('slot_traits', None)
        count = len(slots)
        settings['focus'] = 'both'
        settings['trait_codes'] = requested
        settings.pop('preferred_trait', None)
        if priority is not None:
            settings['preferred_trait'] = priority
    elif re.search(r'두특성|둘다|균형', text):
        settings['focus'] = 'both'
        settings.pop('preferred_trait', None)
        if settings.get('trait_codes') in ([SPEED], [HEARTS]):
            settings.pop('trait_codes')

    wing_pair = wing_team or wing_pair_only or bool(_WING_PAIR.search(text))
    if (wing_pair or settings.get('wing_min_weak_foot') or settings.get('wing_dual_traits')) and (foot := _MIN_WING_FOOT.search(text)):
        settings['wing_min_weak_foot'] = int(foot[1])
    if wing_pair and len(requested) == 2:
        settings['wing_dual_traits'] = True
    elif len(settings.get('trait_codes') or ()) != 2:
        settings.pop('wing_dual_traits', None)
    if wing_pair and re.search(r'크로스(?!포[처쳐])|뚝배기|헤딩', text):
        settings['crossing'] = True

    catalog = comparison_colors()
    matches, excluded = team_filters(message, catalog['colors'])
    removed = (set(settings.get('excluded_color_ids', ())) - matches) | excluded
    explicit_wide = bool(_ALL_COLORS.search(text) or _AUTO_COLORS.search(text))
    popular = bool(re.search(r'(?:인기|기본)(?:팀컬러|팀캐미|팀)|빠르게', text))
    selected = (matches or (set(settings.get('color_ids') or ()) if not (explicit_wide or popular or choose_color) else set())) - removed
    if excluded and not (selected or explicit_wide or choose_color or settings.get('all_colors')):
        selected = set(catalog['defaults']) - removed
    if len(selected) > 6:
        return settings, '비교할 소속 팀컬러를 한 곳에서 여섯 곳 사이로 골라주세요.'
    settings['color_ids'] = sorted(selected) or None
    if removed:
        settings['excluded_color_ids'] = sorted(removed)
    else:
        settings.pop('excluded_color_ids', None)
    if selected or popular:
        settings.pop('all_colors', None)
    elif explicit_wide or choose_color or excluded:
        settings['all_colors'] = True

    if error := _attack_budget(message, text, settings, count):
        return settings, error
    if choose_color and settings.get('budget') is None and trait_team_question(message):
        settings['find_trait_teams'] = True
    if settings.get('budget') is None and settings.get('find_trait_teams'):
        settings['budget'] = None
        return settings, None
    if not settings.get('budget'):
        if settings.get('slot_traits'):
            return settings, f'요청한 {count}자리에 쓸 합산 예산을 알려주세요. “110억 이하”처럼 적으면 팀컬러를 비교해요.'
        if wing_pair_only:
            return settings, '양쪽 윙에 쓸 총 BP를 알려주세요. “300억 이하”처럼 답하면 팀컬러를 찾아볼게요.'
        if choose_color:
            return settings, (f"{settings['formation']} 공격진 {count}명에 쓸 총 BP를 알려주세요. "
                              '“100억 이하”처럼 답하면 지정한 조건에 맞춰 팀컬러를 비교해요.')
        return settings, f'공격진 {count}명의 구매 예산을 알려주세요. “10강, 두심 우선, 1,000억 이하”처럼 적으면 팀컬러는 자동으로 찾아요.'
    return settings, None
