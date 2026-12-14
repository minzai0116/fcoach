"""Recommend one defensive or central midfield card from the market index."""

from heapq import nsmallest
from concurrent.futures import ThreadPoolExecutor
import re

from app.services.card_catalog import GRADE_OVR, published_attributes
from app.services.feed_features import GOLD_TRAIT_CODES
from app.services.full_card_market import lineup_catalog, lineup_evidence
from app.services.player_datacenter import BASE, DatacenterError, affiliation_colors, card_ability, is_recruitable_card
from app.services.scout_attack_chat import field_traits, parse_budget, read_grades, team_color_question, team_filters
from app.services.scout_notices import normalized, trait_name
from app.services.scout_squad import SALARY_LIMIT, _trait_setup


_ROLE = re.compile(r'센터백|센백|중앙수비수|풀백|윙백|수비형\s*미드필더|수미|중미|'
                   r'(?<![A-Z])(?:LCB|RCB|CB|LWB|RWB|LB|RB|CDM|CM)(?![A-Z])', re.I)
_GROUPS = {
    'CB': ('CB', 'LCB', 'RCB'), 'LB': ('LB', 'LWB'), 'RB': ('RB', 'RWB'),
    'FB': ('LB', 'RB', 'LWB', 'RWB'), 'CDM': ('CDM', 'LDM', 'RDM'), 'CM': ('CM', 'LCM', 'RCM'),
}
_ALIAS = {
    '센터백': 'CB', '센백': 'CB', '중앙수비수': 'CB', 'LCB': 'CB', 'RCB': 'CB',
    '풀백': 'FB', '윙백': 'FB', 'LWB': 'LB', 'RWB': 'RB',
    '수비형미드필더': 'CDM', '수미': 'CDM', '중미': 'CM',
}
_SALARY = re.compile(
    r'급여\s*(?:가|는|를)?\s*(\d{1,3})(?!\d)(?:\s*(?:[~～–—-]|에서|부터)\s*(\d{1,3})(?!\d))?'
    r'(?:\s*(이하|이상|미만|초과))?'
)
_SUGGEST = re.compile(r'추천|골라|찾아|누구|누가|쓸만|괜찮')
_FULL = re.compile(r'선발\s*11|팀갈|풀\s*스쿼드|스쿼드.{0,7}(?:짜|맞[춰추])|\bvs\b|비교|훈련코치', re.I)
_SPEED = re.compile(r'속도|속력|가속|스피드|빠른|빠르|잘따라')
_PASSES = re.compile(r'패스|빌드업|연계')
_POWER = re.compile(r'몸싸움|피지컬|경합')
_SOURCE = {'title': '넥슨 데이터센터 선수 능력치·시세', 'url': BASE + '/datacenter'}
_DETAILS = ThreadPoolExecutor(max_workers=6)


def _base_attributes(sp_id: int) -> tuple[int, dict]:
    try:
        return sp_id, card_ability(sp_id, 1)['attributes']
    except DatacenterError:
        return sp_id, {}


def position_scout(message: str) -> dict | None:
    if (not (match := _ROLE.search(message)) or not _SUGGEST.search(message) or _FULL.search(message)
            or team_color_question(message) or re.search(r'공격진|전방', message)):
        return None
    role = match[0].replace(' ', '').upper()
    role = _ALIAS.get(role, role)
    salary = _SALARY.search(message)
    text = normalized(message)
    position = {
        'FB': 'LB' if '왼쪽' in text or '좌측' in text else 'RB' if '오른쪽' in text or '우측' in text else 'FB',
    }.get(role, role)
    if salary:
        value, top, relation = salary.groups()
        low, high = ((int(value), int(top)) if top else
                     (1, int(value) - int(relation == '미만')) if relation in ('이하', '미만') else
                     (int(value) + int(relation == '초과'), SALARY_LIMIT) if relation in ('이상', '초과') else (int(value), int(value)))
    else:
        low, high = 1, SALARY_LIMIT
    if not 1 <= low <= high <= SALARY_LIMIT:
        return {'answer': '선수 급여 범위를 낮은 값부터 적어주세요. 예를 들어 “급여 28~30”처럼 물어볼 수 있어요.', 'sources': []}
    grades = {'grade': 8, 'max_grade': 11}
    if error := read_grades(message, grades):
        return {'answer': error, 'sources': []}
    low_grade, high_grade = grades['grade'], grades.get('max_grade', grades['grade'])
    budget = parse_budget(message)
    catalog = affiliation_colors()
    team_ids, excluded = team_filters(message, catalog)
    names = {row['id']: row['name'] for row in catalog}
    if not (cached := lineup_catalog()):
        return {'answer': '선수 시세를 갱신하고 있어요. 잠시 뒤 같은 조건으로 다시 물어보세요.', 'sources': [_SOURCE]}
    snapshot, market = cached
    trades = set(lineup_evidence(snapshot).get('trades', {}).get('cards', ()))
    wanted = field_traits(message)
    if len(wanted) > 2:
        return {'answer': '이 자리에 쓸 특성은 두 개까지 골라주세요.', 'sources': [_SOURCE]}
    rule = {'codes': wanted, 'match': 'all'} if wanted else {}
    options = []
    for sp_id, name, season, pay, feet, positions, prices, memberships, traits, _ in market:
        if (not low <= pay <= high or not is_recruitable_card(sp_id) or
                (team_ids and not team_ids.intersection(memberships)) or
                (excluded and not set(memberships) - excluded)):
            continue
        registered = max((slot for slot in _GROUPS[position] if slot in positions), key=positions.get, default=None)
        if not registered:
            continue
        known = set(traits)
        _, extra, matched = _trait_setup(known, registered, 'balanced', rule)
        for grade in range(high_grade, low_grade - 1, -1):
            bp = int(prices.get(str(grade), 0))
            if not bp or budget is not None and bp > budget or season == 'ICONTM' and grade >= 11 and f'{sp_id}:{grade}' not in trades:
                continue
            options.append((sp_id, grade, name, season, bp, pay, feet, registered,
                            positions[registered] + GRADE_OVR[grade] - GRADE_OVR[8], memberships, known, extra, matched))
            break
    if not options:
        return {'answer': '지정한 팀컬러·포지션·급여·강화·예산을 만족하는 시세 확인 카드를 찾지 못했어요.', 'sources': [_SOURCE]}
    focus, metrics = ('스피드', ('속력', '가속력', '가로채기')) if _SPEED.search(text) else (
        ('패스와 연계', ('짧은 패스', '긴 패스', '시야')) if _PASSES.search(text) or position in ('CDM', 'CM') else
        ('몸싸움과 수비', ('몸싸움', '대인 수비', '태클')) if _POWER.search(text) else
        ('수비 능력', ('가로채기', '태클', '속력')))
    short = nsmallest(140, options, key=lambda card: (not card[12], -card[8], card[4]))
    abilities = published_attributes({card[0] for card in short})
    measured = {sp_id % 1_000_000 for sp_id, values in abilities.items() if all(metric in values for metric in metrics)}
    if len(measured) < 4:
        missing = {}
        for sp_id, *_ in short:
            identity = sp_id % 1_000_000
            if identity not in measured:
                missing.setdefault(identity, sp_id)
            if len(missing) == 8:
                break
        abilities.update(_DETAILS.map(_base_attributes, missing.values()))
    ranked = []
    for sp_id, grade, name, season, bp, pay, feet, registered, ovr, memberships, known, extra, matched in short:
        values = abilities.get(sp_id, {})
        stats = [{'label': metric, 'value': values[metric] + GRADE_OVR[grade]} for metric in metrics if metric in values]
        rank = (not matched, len(stats) < len(metrics),
                -sum(stat['value'] * weight for stat, weight in zip(stats, (3, 3, 1))),
                -ovr, bp)
        ranked.append((rank, {
            'sp_id': sp_id, 'grade': grade, 'name': name, 'season_code': season, 'bp': str(bp), 'salary': pay,
            'feet': feet, 'position': registered, 'overall': ovr,
            'colors': [names[color_id] for color_id in memberships if color_id in names and (not team_ids or color_id in team_ids)][:3],
            'traits': [{'code': code, 'label': trait_name(code)} for code in sorted(known & GOLD_TRAIT_CODES)],
            'additional_trait': trait_name(extra) if wanted and extra else None, 'metrics': stats,
        }))
    cards = {}
    for _, card in sorted(ranked, key=lambda item: item[0]):
        cards.setdefault(card['sp_id'] % 1_000_000, card)
        if len(cards) == 4:
            break
    if not any(card['metrics'] for card in cards.values()):
        focus = '등록 OVR'
    scope = '지정한 팀컬러' if team_ids else '등록 포지션 전체'
    return {
        'answer': '', 'sources': [_SOURCE],
        'attacker_recommendation': {
            'position': position, 'scope': scope, 'colors': [names[color] for color in sorted(team_ids)],
            'budget_bp': str(budget) if budget else None, 'grade': low_grade, 'max_grade': high_grade,
            'salary_range': [low, high] if salary else None, 'focus': focus,
            'basis': '카드에 등록된 포지션과 급여를 적용하고 요청한 능력치를 비교했어요.',
            'cards': list(cards.values()), 'partial': any(not card['metrics'] for card in cards.values()),
        },
    }
