"""대화 상태를 변경하지 않는 질문 판별과 조건 수정 규칙."""

import re
from app.services.scout_attack_chat import parse_budget, prefers_gold_grades, team_color_question
from app.services.scout_attacker import attacker_request, personal_request
from app.services.scout_card_compare import comparison_question, uses_versus
from app.services.scout_lineup import lineup_question, parse_formation
from app.services.scout_notices import mentioned_traits, normalized, trait_name
from app.services.scout_traits import trait_addition_question
from app.services.scout_tactics import crossing_tactic_question, tactic_question
from app.services.scout_team_names import mentions_common_team
from app.services.scout_upgrade import grade_policy, upgrade_question


def preferred_emphasis(message: str) -> str:
    text = normalized(message)
    if any(term in text for term in ('시세', '가성비', '가격', '저렴')):
        return 'price'
    if any(term in text for term in ('특성', '장착')):
        return 'traits'
    return 'stats'


def changed_settings(settings: dict, message: str, traits: set[int]) -> tuple[dict, str | None]:
    text = normalized(message)
    budget = parse_budget(message)
    if (('예산' in text or '이하' in text or '미만' in text or 'BP' in message.upper()) and budget is None
            and not re.search(r'예산(?:은|도)?(?:그대로|유지)', text)):
        return {}, '예산을 1,000억 또는 1조 500억처럼 적어주세요.'
    if '미만' in text or re.search(r'\d+\s*(?:조|억)\s*(?:이상|부터|에서)', message):
        return {}, '구매 예산의 상한을 “1,000억 이하”처럼 알려주세요.'
    higher_grade = grade_policy(message)
    gold_team = prefers_gold_grades(message)
    if re.search(r'급여|약발|주발|몸무게|포지션|키\s*(?:는|가|\d)', message) or ('강화' in text and higher_grade is None and not gold_team):
        return {}, '채팅에서 바꿀 수 있는 조건은 구매 예산, 같은 강화 또는 상위 강화, 특성 팀컬러, 필수 금색 특성입니다.'
    changes = {}
    if higher_grade is not None:
        changes['allow_higher_grade'] = higher_grade
        if settings.get('allow_11_fallback'):
            changes['allow_11_fallback'] = False
        if settings.get('max_grade') is not None:
            changes['max_grade'] = 11 if higher_grade else None
    elif gold_team:
        changes.update(max_grade=10, allow_11_fallback=True)
    if budget is not None:
        changes['budget'] = budget
    allow_feature = re.search(r'(?:팀컬러|팀캐미).{0,10}(?:허용|포기|빼|풀|깨|안돼도|안해도|상관없|없어도|유지하지않|유지하지말)', text)
    keep_feature = re.search(r'(?:팀컬러|팀캐미).{0,8}(?:유지|유지만|지켜|살려|그대로)', text)
    if allow_feature:
        if '소속' in text:
            return {}, '소속 팀컬러는 유지합니다. 특성 팀컬러의 변경만 허용할 수 있습니다.'
        changes['keep_feature'] = False
    elif keep_feature:
        changes['keep_feature'] = True
    if re.search(r'(?:필수(?:금색)?특성|특성조건).{0,6}(?:해제|취소|없애|빼|초기화|상관없)', text):
        changes['required_trait'] = None
    elif len(traits) == 1:
        code = next(iter(traits))
        names = [alias for alias in (normalized(trait_name(code)), '두심' if code == 55 else '', '스스' if code == 63 else '') if alias]
        if any(re.search(re.escape(name) + r'.{0,5}(?:없이|없는|제외|빼고|말고|빼줘|필요없)', text) for name in names):
            return {}, '특성 제외 조건은 아직 지원하지 않습니다. “필수 특성 해제”로 기존 조건을 풀 수 있습니다.'
        changes['required_trait'] = code
    elif len(traits) > 1:
        return {}, '필수 금색 특성은 한 번에 하나만 선택할 수 있습니다.'
    if not changes or all(settings.get(key, True if key == 'allow_higher_grade' else None) == value for key, value in changes.items()):
        return {}, '바꿀 조건을 알려주세요. 예를 들어 “예산 1,000억 이하, 특성 팀컬러 변경 허용”으로 입력할 수 있습니다.'
    return {**settings, **changes}, None


def candidate_number(message: str, candidates: list[dict]) -> int:
    if number := re.search(r'(?<!\d)(\d{1,2})\s*번(?!째\s*경기)', message):
        return int(number[1])
    text = normalized(message)
    for i, card in enumerate(candidates, 1):
        if normalized(card['ability']['name']) in text:
            return i
    return next((i for i, key in enumerate(('첫', '두', '세'), 1)
                 if re.search(f'{key}(?:번)?째', text)), 0)


def clear_intent(message: str, number: int) -> str | None:
    text = normalized(message)
    upgrade = upgrade_question(message)
    new_attack = (parse_formation(message) or re.search(r'공격진|전방', text)) and re.search(r'추천|짜줘|구성해|예산|\d+(?:억|조)', text)
    explicit_comparison = re.search(r'\bvs\b|비교|중\s*(?:에(?:서)?\s*)?(?:뭐|누구|어느|어떤)', message, re.I)
    ranker_versus = re.search(r'\bvs\s*랭커|랭커\s*vs\b', message, re.I)
    if re.search(r'공격진|전방', text) and (new_attack and re.search(r'짜줘|구성해|예산|\d+(?:억|조)', text)
                                         or explicit_comparison and mentions_common_team(message)):
        return 'attack_compare'
    if not upgrade and team_color_question(message) and (mentions_common_team(message) or not comparison_question(message)):
        return 'attack_compare'
    if not upgrade and not new_attack and trait_addition_question(message, mentioned_traits(message)):
        return 'trait_advice'
    if uses_versus(message) and not ranker_versus:
        return 'card_compare'
    if crossing_tactic_question(message):
        return 'crossing_tactics'
    if tactic_question(message):
        return 'tactics'
    if re.search(r'추천(?:한)?이유|왜(?:이|추천|골랐|좋은)|장단점', text) and (number or '후보' in text):
        return 'explain'
    if re.search(r'종합코칭|맞춤코칭|내경기강점|내경기보완점|플레이제안', text):
        return 'review'
    if ranker_versus or re.search(r'랭커비교|랭커평균|랭커랑|랭커와|랭커보다|랭커에비해|랭커기준', text) or (
            '랭커대비' in text and re.search(r'패스|슈팅|수비|드리블|경합|운영|승률|실점|득점', text)):
        return 'ranker_insight'
    if re.search(r'최근경기추이|경기추이|기준경기|기록전후|전후비교', text) or (
            re.search(r'최근경기|최근기록|최근에|초반보다|예전보다', text)
            and re.search(r'바뀌|좋아|떨어|변했|어때|올랐|줄었|늘었', text)):
        return 'trend_insight'
    if '랭커대비' in text:
        return 'review'
    if comparison_question(message) and (not upgrade or explicit_comparison):
        return 'card_compare'
    if not upgrade and (attacker_request(message) or personal_request(message) and '공격수' in text):
        return 'attacker'
    other_colors = re.search(r'(?:다른|새로운|타팀|새)(?:팀컬러|팀캐미|스쿼드)', text)
    attack_scope = re.search(r'공격진|전방|위[쪽에]?[34]명', text) or parse_formation(message)
    if attack_scope and (other_colors or re.search(r'비교|추천|짜줘|구성해|\d+(?:억|조)', text)):
        return 'attack_compare'
    if upgrade:
        return 'upgrade'
    if re.search(r'(?:8|9|10|11)강|금카|백금', text) and re.search(r'특성.{0,8}(?:장착|추가|몇개|슬롯)|몇개.{0,6}특성', text):
        return 'trait_slots'
    if lineup_question(message):
        return 'lineup'
    if re.search(r'(?:다시|재)(?:추천|검색|조회|찾)|(?:선수|카드|후보)(?:만)?(?:으로)?(?:추천|찾아)', text):
        return 'change'
    if re.search(r'패치|업데이트|정기점검|(?:오늘|최근|이번|금일)점검|점검(?:내용|변경|공지)|어떻게바뀌었|발동조건|무슨효과', text) or (
            re.search(r'너프|버프|상향|하향', text) and mentioned_traits(message)):
        return 'patch'
    if number or re.search(r'추천(?:한)?이유|왜(?:이|추천|골랐|좋은)|장단점', text):
        return 'explain'
    return None
