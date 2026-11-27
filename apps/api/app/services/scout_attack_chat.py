from __future__ import annotations

import re

from app.services.attack_scout import ATTACK_TRAITS, DEFAULT_FORMATION, FORMATIONS, HEARTS, SPEED, comparison_colors
from app.services.feed_features import labels
from app.services.scout_lineup import parse_formation
from app.services.scout_notices import TRAIT_NAMES, normalized


_ALIASES = {
    '레알': '레알 마드리드', '바르사': 'FC 바르셀로나', '바르셀로나': 'FC 바르셀로나',
    '맨유': '맨체스터 유나이티드', '맨시티': '맨체스터 시티', '뮌헨': '바이에른 뮌헨',
    '아스날': '아스널', '한국': '대한민국', 'PSG': '파리 생제르맹',
}
_AMOUNT_WORD = re.compile(r'(?:예산|BP)|\d[\d,.]*\s*(?:조|억)', re.I)
_GRADE = re.compile(r'(?<!\d)(\d{1,2})\s*(?:강|카)(?!드)')
_RANGE = re.compile(r'(?<!\d)(\d{1,2})\s*(?:강|카)?\s*(?:[~～–-]|부터|에서)\s*(\d{1,2})\s*(?:강|카)')
_TRAIT_NAMES = {**{normalized(name): int(code) for code, name in labels()['traits'].items()},
                **TRAIT_NAMES, '크로스포처': 51, '크포': 51, '파헤': 22, '예감': 13}
_TRAIT_MENTION = re.compile('|'.join(map(re.escape, sorted(_TRAIT_NAMES, key=len, reverse=True))))
_DROP_TRAIT = re.compile(r'(?:은|는|을|를)?(?:말고|빼고|제외|없이)')
_PRIORITY_AFTER = re.compile(r'(?:은|는|을|를)?우선')
_PRIORITY_BEFORE = re.compile(r'우선(?:은|으로)?$')
_ALL_COLORS = re.compile(r'비주류|(?:전부|전체|모든)(?:소속)?(?:팀컬러|팀캐미|팀)|(?:팀컬러|팀캐미)(?:전체|전부)')
_AUTO_COLORS = re.compile(r'자동팀컬러|(?:팀컬러|팀캐미)(?:는|를|도)?(?:상관없|알아서|자동)')

def prefers_gold_grades(message: str) -> bool:
    return '금카' in normalized(message) and not (_GRADE.search(message) or _RANGE.search(message))


def parse_budget(text: str) -> int | None:
    amounts = list(re.finditer(r'(?<![\d.,])(\d{1,12}(?:\.\d{1,4})?)\s*(조|억)', text.replace(',', '')))
    if not amounts or [m[2] for m in amounts] not in (['억'], ['조'], ['조', '억']):
        return None
    eok = 0
    for match in amounts:
        number, _, fraction = match[1].partition('.')
        if fraction and match[2] == '억':
            return None
        eok += (int(number) * 10_000 + int(fraction.ljust(4, '0') or '0')) if match[2] == '조' else int(number)
    return eok * 100_000_000 if 0 < eok < 10**12 else None


def _team_tokens(catalog: dict) -> dict[str, int]:
    names = {color['name']: color['id'] for color in catalog['colors']}
    tokens = {normalized(name): color_id for name, color_id in names.items()}
    tokens.update({normalized(alias): names[name] for alias, name in _ALIASES.items() if name in names})
    return tokens


def _team_selection(message: str, catalog: dict, prior: list[int] | None) -> tuple[list[int] | None, str | None]:
    text = normalized(message)
    # Prefer the longest matching name so an alias within that name is counted only once.
    matches, excluded = set(), set()
    for name, color_id in sorted(_team_tokens(catalog).items(), key=lambda item: -len(item[0])):
        hit = re.search(re.escape(name) + r'(?:팀컬러|팀캐미|를|은|는)?(?:(?P<exclude>빼고|제외)|(?P<benchmark>보다|대비|과비교|와비교))?', text)
        if hit:
            if not hit['benchmark']:
                (excluded if hit['exclude'] else matches).add(color_id)
            text = text[:hit.start()] + ' ' + text[hit.end():]
    selected = sorted(matches) if matches else prior
    if (_ALL_COLORS.search(text) or _AUTO_COLORS.search(text) or '기본팀컬러' in text) and not matches and not excluded:
        return None, None
    if excluded:
        selected = [color_id for color_id in (selected or catalog['defaults']) if color_id not in excluded]
    if selected is not None and not 1 <= len(selected) <= 6:
        return prior, '비교할 소속 팀컬러를 한 곳에서 여섯 곳 사이로 골라주세요.'
    return selected, None


def attack_followup(message: str) -> bool:
    text = normalized(message)
    if re.search(r'시세|얼마|효과|발동|패치|훈련코치|확률|장단점|추천이유|어때|적용돼', text):
        return False
    if _TRAIT_MENTION.search(text) and re.search(r'넣|바꿔|(?:으)?로만|같이|말고|우선', text):
        return True
    if _ALL_COLORS.search(text) or _AUTO_COLORS.search(text) or re.fullmatch(
            r'(?:그럼|이번엔)?(?:인기|기본)(?:팀컬러|팀캐미|팀)(?:로|으로)?(?:다시)?', text):
        return True

    # An amount or grade can be part of an unrelated question about an individual card.
    residual = normalized(_GRADE.sub('', _RANGE.sub('', message)))
    if formation := parse_formation(message):
        residual = residual.replace(formation.replace('-', ''), '', 1)
    residual = re.sub(r'(?:\d+조(?:\d+억)?|\d+억)(?:bp)?|금카|백금', '', residual)
    residual = re.sub(r'^(?:그럼|그러면|이번엔)|(?:구매)?예산(?:은|을|도|만)?|공격진|같은(?:조건|기준|예산)|그대로', '', residual)
    residual = re.sub(r'(?:으로|로)?(?:다시)?(?:짜줘|찾아줘|추천해줘|바꿔줘|늘려줘|낮춰줘|해줘)$', '', residual)
    residual = re.sub(r'(?:이하|까지)?(?:으로|로|은|는|도|만|이면|면)?(?:다시)?$', '', residual)
    if not residual:
        return bool(parse_formation(message) or _AMOUNT_WORD.search(message) or _GRADE.search(message)
                    or _RANGE.search(message) or re.search(r'금카|백금', text))
    if residual in _TRAIT_NAMES:
        return True
    return bool(len(residual) <= 14 and not re.search(r'뭐|어떤|언제|왜|고마|감사', residual)
                and residual in _team_tokens(comparison_colors()))


def attack_settings(message: str, previous: dict | None) -> tuple[dict, str | None]:
    defaults = {'grade': 8, 'max_grade': 11} if not previous else {}
    settings = {**defaults, 'focus': 'both', 'formation': DEFAULT_FORMATION, **(previous or {})}
    if formation := parse_formation(message):
        if formation not in FORMATIONS:
            return settings, '지원 포메이션에서 골라주세요. ' + ' · '.join(FORMATIONS)
        settings['formation'] = formation
    count = len(FORMATIONS[settings['formation']])
    grades = {int(match) for match in _GRADE.findall(message)}
    if grade_range := _RANGE.search(message):
        low, high = (int(value) for value in grade_range.groups())
        if not 8 <= low <= high <= 11:
            return settings, '8강부터 11강 사이에서 강화 범위를 골라주세요.'
        settings.update(grade=low, max_grade=high)
        settings.pop('allow_11_fallback', None)
    elif grades:
        if len(grades) != 1 or not 8 <= (grade := next(iter(grades))) <= 11:
            return settings, '8강부터 11강 사이에서 한 단계나 범위를 골라주세요.'
        settings['grade'] = grade
        settings.pop('max_grade', None)
        settings.pop('allow_11_fallback', None)
    elif prefers_gold_grades(message):
        settings.update(grade=8, max_grade=10, allow_11_fallback=True)

    text = normalized(message)
    mentions = [(match, _TRAIT_NAMES[match[0]]) for match in _TRAIT_MENTION.finditer(text)]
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

    team_ids, error = _team_selection(message, comparison_colors(), settings.get('color_ids'))
    if error:
        return settings, error
    settings['color_ids'] = team_ids
    if team_ids:
        settings.pop('all_colors', None)
    elif _ALL_COLORS.search(text) or _AUTO_COLORS.search(text):
        settings['all_colors'] = True
    elif re.search(r'(?:인기|기본)(?:팀컬러|팀캐미|팀)|빠르게', text):
        settings.pop('all_colors', None)

    if _AMOUNT_WORD.search(message):
        budget = parse_budget(message)
        if budget is None or re.search(r'\d+(?:조|억)(?:이상|부터|미만|에서|대)', text):
            return settings, f'공격진 {count}명의 최대 예산을 “1,000억 이하” 또는 “1조 500억”처럼 적어주세요.'
        settings['budget'] = budget
    if not settings.get('budget'):
        return settings, f'공격진 {count}명의 구매 예산을 알려주세요. “10강, 두심 우선, 1,000억 이하”처럼 적으면 팀컬러는 자동으로 찾아요.'
    return settings, None
