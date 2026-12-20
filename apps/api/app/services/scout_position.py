"""Recommend one defensive or central midfield card from the market index."""

from heapq import nsmallest
from concurrent.futures import ThreadPoolExecutor
import re

from app.services.card_catalog import GRADE_OVR, published_attributes
from app.services.feed_features import GOLD_TRAIT_CODES
from app.services.full_card_market import lineup_catalog, lineup_evidence
from app.services.player_datacenter import BASE, DatacenterError, affiliation_colors, attack_cards, card_ability, is_recruitable_card
from app.services.scout_attack_chat import field_traits, parse_budget, read_grades, team_color_question, team_filters
from app.services.scout_card_compare import CF_NEARBY_POSITIONS
from app.services.scout_notices import normalized, trait_name
from app.services.scout_price import budget_clause, format_bp
from app.services.scout_squad import SALARY_LIMIT, _trait_setup


_ROLE = re.compile(r'센터백|센백|중앙\s*수비수|수비(?:수)?\s*(?=\s*조합)|풀백|윙백|수비형\s*미드필더|수미|중미|볼란치|'
                   r'(?<![A-Z])(?:LCB|RCB|CB|LWB|RWB|LB|RB|CDM|CM)(?![A-Z])', re.I)
_GROUPS = {
    'CB': ('CB', 'LCB', 'RCB'), 'LB': ('LB', 'LWB'), 'RB': ('RB', 'RWB'),
    'FB': ('LB', 'RB', 'LWB', 'RWB'), 'CDM': ('CDM', 'LDM', 'RDM'), 'CM': ('CM', 'LCM', 'RCM'),
    'ST': ('ST', 'LS', 'RS', 'CF', 'LF', 'RF'), 'CF': ('CF', 'LF', 'RF'),
}
_ALIAS = {
    '센터백': 'CB', '센백': 'CB', '중앙수비수': 'CB', '수비수': 'CB', '수비': 'CB', 'LCB': 'CB', 'RCB': 'CB',
    '풀백': 'FB', '윙백': 'FB', 'LWB': 'LB', 'RWB': 'RB',
    '수비형미드필더': 'CDM', '수미': 'CDM', '볼란치': 'CDM', '중미': 'CM',
}
_SALARY = re.compile(
    r'급여\s*(?:가|는|를)?\s*(\d{1,3})(?!\d)(?:\s*(?:[~～–—-]|에서|부터)\s*(\d{1,3})(?!\d))?'
    r'(?:\s*(이하|이상|미만|초과))?'
)
_SUGGEST = re.compile(r'추천|골라|찾아|누구|누가|쓸만|괜찮|선택장애')
_PAIR = re.compile(r'두명|2명|조합|듀오|짝꿍|짝추천')
_DUO = re.compile(r'투\s*톱')
_USAGE = re.compile(r'픽률|사용률|채용률')
_COMBINED_SALARY = re.compile(r'(?:합산급여|총급여|급여합계?|급여합)\s*(\d{1,3})(?!\d)')
_FULL = re.compile(r'선발\s*11|팀갈|풀\s*스쿼드|스쿼드.{0,7}(?:짜|맞[춰추])|\bvs\b|비교|훈련코치|전술', re.I)
_SPEED = re.compile(r'속도|속력|가속|스피드|빠른|빠르|잘따라')
_TURN = re.compile(r'둔하|둔해|역동작|기동력|턴이|방향전환')
_PASSES = re.compile(r'패스|빌드업|연계')
_POWER = re.compile(r'몸싸움|피지컬|경합')
_SOURCE = {'title': '넥슨 데이터센터 선수 능력치·시세', 'url': BASE + '/datacenter'}
_DETAILS = ThreadPoolExecutor(max_workers=6)


def _base_attributes(sp_id: int) -> tuple[int, dict]:
    try:
        return sp_id, card_ability(sp_id, 1)['attributes']
    except DatacenterError:
        return sp_id, {}


def _live_position(color_id: int, positions: tuple[str, ...]) -> list:
    try:
        page = attack_cards(color_id, 8, positions, None)
    except DatacenterError:
        return []
    return [(card['sp_id'], card['name'], card['season_code'], card['salary'], card.get('feet'), card['positions'],
             card.get('grade_prices') or {'8': card.get('bp') or 0}, [color_id], [], page.get('price_checked_at', 0))
            for card in page['cards']]


def _ranked_pair(cards: list[dict], budget: int | None, salary: int | None, color_ids: set[int]) -> list[dict]:
    for index, left in enumerate(cards):
        match = next((right for right in cards[index + 1:]
                      if left['sp_id'] % 1_000_000 != right['sp_id'] % 1_000_000
                      and (budget is None or int(left['bp']) + int(right['bp']) <= budget)
                      and (salary is None or left['salary'] + right['salary'] <= salary)
                      and (not color_ids or set(left['colors']).intersection(right['colors']))), None)
        if match:
            return [left, match]
    return []


def position_followup(message: str, previous: dict | None) -> str:
    matched, duo = _ROLE.search(message), bool(_DUO.search(message))
    if not previous or _FULL.search(message):
        return message
    if not (matched or duo):
        adjustment = (parse_budget(message) is not None or _SALARY.search(message) or
                      any(pattern.search(normalized(message)) for pattern in (_SPEED, _TURN, _PASSES, _POWER)))
        if not adjustment or not (re.search(r'그럼|다시|같은조건', message) or re.fullmatch(r'\s*\d+(?:억|조)\s*이하(?:로)?\s*', message)):
            return message
        message = f"{'풀백' if previous['position'] == 'FB' else previous['position']} 추천 {message}"
        matched, duo = _ROLE.search(message), previous['position'] == 'ST'
    role = 'ST' if duo else normalized(matched[0]).upper()
    role = _ALIAS.get(role, role)
    if role != previous['position']:
        return message
    carried = []
    named, excluded = team_filters(message, affiliation_colors())
    if not (named or excluded) and not re.search(r'팀컬러.*(?:무관|상관없|전체)', message):
        carried.extend(previous.get('colors', []))
    if parse_budget(message) is None and previous.get('budget_bp') and not re.search(r'예산.*(?:무관|상관없)', message):
        carried.append(f"예산 {budget_clause(int(previous['budget_bp']))}")
    if not _SALARY.search(message) and previous.get('salary_range') and not re.search(r'급여.*(?:무관|상관없|제한없)', message):
        low, high = previous['salary_range']
        carried.append(f'급여 {low}~{high}')
    if not re.search(r'\d+\s*(?:강|카)|백금', message):
        carried.append(f"{previous['grade']}~{previous['max_grade']}강")
    if previous.get('focus') == '랭커 포지션별 사용률' and not re.search(r'능력치|일반|가성비', message) and not any(
            pattern.search(normalized(message)) for pattern in (_SPEED, _TURN, _PASSES, _POWER)):
        carried.append('랭커 픽률 기준')
    return '\n'.join((message, *carried))


def position_scout(message: str, *, requested_position: str | None = None, excluded_players: set[int] | None = None) -> dict | None:
    text = normalized(message)
    duo = bool(_DUO.search(message))
    match = None if duo else _ROLE.search(message)
    if (not (duo or match or requested_position) or not (_SUGGEST.search(message) or _PAIR.search(text)) or _FULL.search(message)
            or team_color_question(message) or re.search(r'공격진|전방', message)):
        return None
    role = requested_position or ('ST' if duo else re.sub(r'\s+', '', match[0]).upper())
    role = _ALIAS.get(role, role)
    salary = _SALARY.search(message)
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
        return {'answer': '급여 범위의 시작과 끝을 확인해주세요. “선수당 28~30”처럼 낮은 값부터 알려주면 돼요.',
                'sources': [], '_needs_details': True}
    grades = {'grade': 8, 'max_grade': 11}
    if not requested_position and (error := read_grades(message, grades)):
        return {'answer': error, 'sources': [], '_needs_details': True}
    low_grade, high_grade = grades['grade'], grades.get('max_grade', grades['grade'])
    budget = parse_budget(message)
    pair = duo or position in ('CB', 'CDM', 'CM') and bool(_PAIR.search(text))
    combined = _COMBINED_SALARY.search(text) if pair else None
    total_salary = int(combined[1]) if combined else None
    if total_salary is not None and total_salary < 2:
        return {'answer': '두 선수 급여 합산 상한을 알려주세요. 예를 들어 “두 자리 합산 급여 64 이하”로 적어주세요.',
                'sources': [], '_needs_details': True}
    if combined and not re.search(r'개별급여|선수당급여|한명당급여', text):
        low, high = 1, SALARY_LIMIT
    catalog = affiliation_colors()
    team_ids, excluded = team_filters(message, catalog)
    names = {row['id']: row['name'] for row in catalog}
    wanted = field_traits(message)
    if len(wanted) > 2:
        return {'answer': '이 자리에 쓸 특성은 두 개까지 골라주세요.', 'sources': [_SOURCE]}
    live = False
    usage, usage_date, usage_scope = {}, None, '집계 범위 확인 안 됨'
    if cached := lineup_catalog():
        snapshot, market = cached
        evidence = lineup_evidence(snapshot)
        trades = set(evidence.get('trades', {}).get('cards', ()))
        if _USAGE.search(text):
            usage = evidence.get('ranker', {}).get('positions', {})
            usage_date = evidence.get('ranker', {}).get('date')
            if upper := evidence.get('ranker', {}).get('rank_to'):
                usage_scope = f'상위 {upper:,}위 포지션별 카드·강화 표본'
    elif team_ids and len(team_ids) <= 4 and not wanted:
        market = [row for page in _DETAILS.map(lambda color: _live_position(color, _GROUPS[position]), sorted(team_ids))
                  for row in page]
        trades, live = set(), True
    else:
        return {'answer': '선수 시세를 갱신하고 있어요. 팀컬러 하나를 알려주면 확인 가능한 후보부터 찾아볼게요.', 'sources': [_SOURCE]}
    rule = {'codes': wanted, 'match': 'all'} if wanted else {}
    options = []
    for sp_id, name, season, pay, feet, positions, prices, memberships, traits, _ in market:
        if (not low <= pay <= high or not is_recruitable_card(sp_id) or
                (excluded_players and sp_id % 1_000_000 in excluded_players) or
                (team_ids and not team_ids.intersection(memberships)) or
                (excluded and not set(memberships) - excluded)):
            continue
        registered = max((slot for slot in _GROUPS[position] if slot in positions), key=positions.get, default=None)
        if registered is None and requested_position == 'CF':
            registered = max((slot for slot in CF_NEARBY_POSITIONS if slot in positions), key=positions.get, default=None)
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
            if not pair:
                break
    if not options:
        return {'answer': '지정한 팀컬러·포지션·급여·강화·예산을 만족하는 시세 확인 카드를 찾지 못했어요.', 'sources': [_SOURCE]}
    focus, metrics = ('방향 전환과 기동력', ('민첩성', '가속력', '가로채기')) if _TURN.search(text) else (
        ('스피드', ('속력', '가속력', '가로채기')) if _SPEED.search(text) else
        ('패스와 연계', ('짧은 패스', '긴 패스', '시야')) if _PASSES.search(text) else
        ('수미 종합', ('가로채기', '태클', '짧은 패스', '몸싸움', '스태미너')) if position == 'CDM' else
        ('중원 종합', ('짧은 패스', '볼 컨트롤', '시야', '가로채기', '스태미너')) if position == 'CM' else
        ('공격수 종합', ('골 결정력', '위치 선정', '가속력')) if position in ('ST', 'CF') else
        ('몸싸움과 수비', ('몸싸움', '대인 수비', '태클')) if _POWER.search(text) else
        ('수비 능력', ('가로채기', '태클', '속력')))
    shares = {}
    for slot in _GROUPS[position]:
        for key, share in usage.get(slot, {}).items():
            shares[key] = max(shares.get(key, 0), share)
    if shares:
        focus = '랭커 포지션별 사용률'
    short = nsmallest(140, options, key=lambda card: (not card[12], card[7] not in _GROUPS[position], -card[8], card[4]))
    if shares:
        popular = nsmallest(35, (card for card in options if f'{card[0]}:{card[1]}' in shares),
                            key=lambda card: -shares[f'{card[0]}:{card[1]}'])
        shortlisted = {(card[0], card[1]) for card in short}
        short.extend(card for card in popular if (card[0], card[1]) not in shortlisted)
    if pair and budget:
        cheap = nsmallest(35, (card for card in options if card[4] * 2 <= budget),
                          key=lambda card: (not card[12], -card[8], card[4]))
        known_options = {(card[0], card[1], tuple(card[9])) for card in short}
        short.extend(card for card in cheap if (card[0], card[1], tuple(card[9])) not in known_options)
    elif pair:
        seen = {(card[0], card[1]) for card in short}
        for limit in (1_000_000_000, 10_000_000_000):
            for card in nsmallest(24, (card for card in options if card[4] * 2 <= limit), key=lambda card: (-card[8], card[4])):
                if (card[0], card[1]) not in seen:
                    short.append(card)
                    seen.add((card[0], card[1]))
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
        rank = (not matched, registered not in _GROUPS[position], -shares.get(f'{sp_id}:{grade}', 0), len(stats) < len(metrics),
                -sum(stat['value'] * (3 if index < 2 else 1) for index, stat in enumerate(stats)),
                -ovr, bp, pay)
        ranked.append((rank, {
            'sp_id': sp_id, 'grade': grade, 'name': name, 'season_code': season, 'bp': str(bp), 'salary': pay,
            'feet': feet, 'position': registered, 'overall': ovr,
            'colors': [names[color_id] for color_id in memberships if color_id in names and (not team_ids or color_id in team_ids)][:3],
            'traits': [{'code': code, 'label': trait_name(code)} for code in sorted(known & GOLD_TRAIT_CODES)],
            'additional_trait': trait_name(extra) if wanted and extra else None, 'metrics': stats,
            **({'ranker_usage': {'percent': shares.get(f'{sp_id}:{grade}'), 'date': usage_date,
                                'scope': usage_scope}} if _USAGE.search(text) else {}),
        }))
    cards = {}
    ordered = [card for _, card in sorted(ranked, key=lambda item: item[0])]
    for card in ordered:
        cards.setdefault(card['sp_id'] % 1_000_000, card)
        if len(cards) == 4:
            break
    if not shares and not any(card['metrics'] for card in cards.values()):
        focus = '등록 OVR'
    scope = '지정한 팀컬러' if team_ids else '등록 포지션 전체'
    answer = ''
    selected = list(cards.values())
    paired = False
    if pair:
        # Keep cheaper and lower-salary versions alongside each player's highest-ranked card.
        candidates = {}
        for card in ordered:
            player = card['sp_id'] % 1_000_000
            best, cheapest, lowest_pay = candidates.get(player, (card, card, card))
            candidates[player] = (best, min(cheapest, card, key=lambda item: (int(item['bp']), item['salary'])),
                                  min(lowest_pay, card, key=lambda item: (item['salary'], int(item['bp']))))
        eligible = {(card['sp_id'], card['grade']) for group in list(candidates.values())[:12] for card in group}
        options = {}
        for card in ordered:
            if (key := (card['sp_id'], card['grade'])) in eligible:
                options.setdefault(key, card)
        if selection := _ranked_pair(list(options.values()), budget, total_salary, team_ids):
            selected = selection
            paired = True
            pair_bp = sum(int(card['bp']) for card in selected)
            pair_salary = sum(card['salary'] for card in selected)
            role = {'CB': '센터백 두 자리', 'CDM': '수비형 미드필더 두 자리', 'CM': '중앙 미드필더 두 자리', 'ST': '투톱'}[position]
            answer = f'{role} 추천 · 합산 {format_bp(pair_bp)} · 급여 {pair_salary}'
            if budget:
                answer += f' · 두 자리 예산 {format_bp(budget)} 이하'
            if total_salary:
                answer += f' · 합산 급여 {total_salary} 이하'
            elif duo and salary:
                answer += f' · 선수당 급여 {high} 이하' if low == 1 else f' · 선수당 급여 {low}~{high}'
        else:
            answer = '조회한 후보에서 두 자리의 합산 조건을 충족하는 조합을 찾지 못했어요. 아래는 개별 후보예요.'
    basis = '카드에 등록된 포지션과 급여를 적용하고 요청한 능력치를 비교했어요.'
    if _USAGE.search(text):
        basis = ('상위 랭커의 포지션별 카드 사용 표본을 우선했어요.' if shares else
                 '이 포지션의 사용률 표본을 확인하지 못해 능력치로 비교했어요.')
        if any(card.get('ranker_usage', {}).get('percent') is None for card in selected):
            basis += ' 사용 표본이 없는 후보는 능력치로 보완한 대안이며 인기 조합으로 단정하지 않아요.'
    if pair and budget is None:
        values = []
        for limit in (1_000_000_000, 10_000_000_000):
            if cheaper := _ranked_pair(ordered, limit, total_salary, team_ids):
                label = ' + '.join(f"{card['season_code']} {card['name']} {card['grade']}강" for card in cheaper)
                values.append(f"• {format_bp(limit)} 이내 · {label} · 합산 {format_bp(sum(int(card['bp']) for card in cheaper))}")
        answer += f'\n\n예산을 지정하지 않아 {"사용 표본" if shares else "능력치"} 우선 조합을 먼저 보여드렸어요.'
        if values:
            answer += '\n가격대별 대안\n' + '\n'.join(values)
        answer += '\n원하는 합산 예산을 알려주면 그 안에서 다시 고를게요.'
    if live:
        basis += ' 전체 시세 갱신 중이라 데이터센터에서 확인한 후보를 보여줘요.'
    return {
        'answer': answer, 'sources': [_SOURCE],
        'attacker_recommendation': {
            'position': position, 'scope': scope, 'colors': [names[color] for color in sorted(team_ids)],
            'budget_bp': str(budget) if budget else None, 'grade': low_grade, 'max_grade': high_grade,
            'salary_range': [low, high] if salary and not combined else None, 'focus': focus, 'pair': paired,
            'basis': basis,
            'cards': selected, 'partial': any(not card['metrics'] for card in selected),
        },
    }
