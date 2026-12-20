from __future__ import annotations

import re

from app.services.scout_attack_chat import parse_budget, prefers_gold_grades
from app.services.scout_card_compare import ROLE_SLOTS, mentioned_player_aliases, named_affiliation, role_for_question
from app.services.scout_notices import mentioned_traits, normalized
from app.services.squad_scout import DEFAULT_MAX_REPLACEMENT_GRADE, MAX_REPLACEMENT_GRADE, METRIC_PRIORITIES


_ROLE_PRIORITIES = {'wide': 'dribble', 'striker': 'shot', 'middle': 'pass', 'defence': 'defence', 'keeper': 'keeper'}
_PREFERENCE = {'드리블': 'dribble', '패스': 'pass', '슈팅': 'shot', '마무리': 'shot',
               '태클': 'defence', '수비': 'defence', '경합': 'defence', '선방': 'keeper'}


def upgrade_question(message: str) -> bool:
    text = normalized(message)
    return bool(re.search(r'보강|업글|업그레이드|바꿀(?:선수|자리|부분)|(?:누구|어느자리|윙|톱|수미|센터백|풀백|키퍼).{0,12}(?:교체|바꿔)', text)
                or re.search(r'(?:빼고(?:싶|나면)?|대신).{0,16}(?:누(구|가)(?:를)?쓸|뭐쓸|추천)', text)
                or re.search(r'(?:^|내팀|내스쿼드)내?(?:수미|볼란치|공미|중미|톱|윙|센터백|풀백|키퍼).{0,6}(?:뭐씀|뭐쓸|누구씀|누구쓸)', text)
                and (text.startswith('내') or parse_budget(message)))


def grade_policy(message: str) -> bool | None:
    text = normalized(message)
    if re.search(r'(?:같은|동일|현재)강화|강화(?:단계)?(?:는|를)?(?:유지|그대로)', text):
        return False
    if re.search(r'(?:상위|더높은|높은)강화|강화(?:단계)?(?:도|를)?(?:높여|올려)', text):
        return True
    return None


def _target(message: str, starters: list[dict], records: list[dict], previous: dict) -> dict | None:
    text = normalized(message)
    exact = re.search(r'(?<![A-Za-z0-9])(?:' + '|'.join(position for slots in ROLE_SLOTS.values() for position in slots) +
                      r')(?![A-Za-z0-9])', message, re.I)
    chosen = [p for p in starters if exact and p['position'] == exact[0].upper()]
    aliases = mentioned_player_aliases(message)
    by_name = [p for p in starters if p['name'] in aliases or normalized(p['name']) in text or
               (len(tail := p['name'].split()[-1]) >= 3 and normalized(tail) in text)]
    if len(by_name) == 1:
        return by_name[0]
    if len(chosen) == 1:
        return chosen[0]
    if not exact and (role := role_for_question(message)):
        slots = ROLE_SLOTS[role]
        if role == 'middle' and re.search(r'수미|볼란치', text):
            slots = ('CDM', 'LDM', 'RDM')
        elif role == 'middle' and '공미' in text:
            slots = ('CAM',)
        elif role == 'middle' and '중미' in text:
            slots = ('CM', 'LCM', 'RCM')
        elif role == 'wide' and '왼쪽' in text:
            slots = ('LM', 'LW', 'LAM')
        elif role == 'wide' and '오른쪽' in text:
            slots = ('RM', 'RW', 'RAM')
        candidates = [p for p in starters if p['position'] in slots]
        if len(candidates) == 1:
            return candidates[0]
        return None
    chosen = [p for p in starters if (p['sp_id'], p['position']) == (previous.get('sp_id'), previous.get('position'))]
    if len(chosen) == 1:
        return chosen[0]
    if not re.search(r'어디|어느자리|우선|어디부터|바꿀(?:선수|자리|부분)', text):
        return None
    by_id = {(p['sp_id'], p['grade'], p['position']): p for p in starters}
    for player in records:
        saved = by_id.get((player['sp_id'], player['grade'], player['position']))
        if saved and any(m.get('trend') == 'lower' for m in player['metrics'].values()):
            return saved
    return None


def upgrade_settings(feed: dict, message: str, profile: dict, previous: dict | None) -> tuple[dict, str | None]:
    previous = previous or {}
    text = normalized(message)
    if upgrade_question(message) and (named := named_affiliation(message)):
        affiliates = [c for c in feed.get('team_colors', []) if c['category'] == 'affiliation']
        if all(color['id'] != named['id'] for color in affiliates):
            existing = ', '.join(color['name'] for color in affiliates) or '미확인'
            return {}, f"연결된 피드의 소속 팀컬러는 {existing}입니다. {named['name']} 선발을 보강하려면 그 팀의 공개 피드를 연결해 주세요."
    budget = parse_budget(message)
    if ('예산' in text and not budget and not (previous.get('budget') and not re.search(r'\d', message))) or re.search(r'\d+(?:조|억)(?:이상|부터|대)', text):
        return previous, '해당 자리의 구매 예산 상한을 “500억 이하”처럼 알려주세요.'
    known_budget = budget or previous.get('budget')
    starters = [p for p in feed.get('players', []) if p['lineup_role'] == 'starter' and p['grade'] and p['position']]
    records = profile.get('players', [])
    player = _target(message, starters, records, previous)
    if not player:
        return {**previous, 'budget': known_budget}, '어느 한 자리를 보강할까요? “왼쪽 윙”, “LM”, 또는 현재 선발 선수의 이름과 예산을 알려주세요.'
    sp_id, position, grade = (player[field] for field in ('sp_id', 'position', 'grade'))
    role = next((name for name, positions in ROLE_SLOTS.items() if position in positions), None)
    if role is None:
        return previous, '이 자리의 비교 기준을 확인하지 못했어요. 포지션을 지정해 주세요.'
    record = next((row for row in records if (row['sp_id'], row['position'], row['grade']) == (sp_id, position, grade)), {})
    evidence = next((metric for metric, item in record.get('metrics', {}).items()
                     if item.get('trend') == 'lower' and metric in METRIC_PRIORITIES), None)
    requested = next((priority for phrase, priority in _PREFERENCE.items()
                      if re.search(phrase + r'.{0,6}(?:우선|보강|개선|안좋|낮)', text)
                      or re.search(r'(?:보강|개선).{0,4}' + phrase, text)), None)
    previous_priority = previous.get('priority') if (previous.get('sp_id'), previous.get('position')) == (sp_id, position) else None
    priority = requested or previous_priority or METRIC_PRIORITIES.get(evidence) or _ROLE_PRIORITIES[role]
    changes = re.search(r'(?:특성팀컬러|특성팀캐미).{0,10}(?:허용|상관없|포기|바뀌어도|바꿔도|변경해도)', text)
    preserve = re.search(r'(?:특성팀컬러|특성팀캐미).{0,10}(?:유지|그대로)', text)
    traits = mentioned_traits(message)
    higher_grade = grade_policy(message)
    settings = {'sp_id': sp_id, 'position': position, 'budget': known_budget, 'priority': priority,
                'keep_feature': True if preserve else False if changes else previous.get('keep_feature', True),
                'allow_higher_grade': previous.get('allow_higher_grade', True) if higher_grade is None else higher_grade,
                'required_trait': next(iter(traits)) if len(traits) == 1 else previous.get('required_trait')}
    if higher_grade is not False:
        high = MAX_REPLACEMENT_GRADE if re.search(r'11\s*(?:강|카)', message) or higher_grade else previous.get('max_grade', DEFAULT_MAX_REPLACEMENT_GRADE)
        settings['max_grade'] = high
        if high == DEFAULT_MAX_REPLACEMENT_GRADE and (prefers_gold_grades(message) or previous.get('allow_11_fallback')):
            settings['allow_11_fallback'] = True
    if len(traits) > 1:
        return settings, '한 자리 교체에서는 필수 금색 특성 하나를 기준으로 찾을 수 있어요. 우선할 특성을 골라주세요.'
    return settings, None
