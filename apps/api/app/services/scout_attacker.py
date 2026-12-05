"""Find a single attacker using the player's recorded style and current card data."""

from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from itertools import chain, zip_longest
import re

from app.services.attack_scout import GRADE_OVR, SLOTS, comparison_colors
from app.services.attack_timing import submit_profiled
from app.services.player_datacenter import BASE, DatacenterError, attack_card_batch, attack_cards, card_ability, is_recruitable_card, popular_team_colors
from app.services.scout_attack_chat import attack_followup, parse_budget, read_grades, team_filters
from app.services.scout_notices import normalized


_POSITIONS = {
    'ST': ('ST', 'CF'), 'CF': ('CF', 'ST'), 'LS': ('LS', 'ST', 'CF', 'LF'), 'RS': ('RS', 'ST', 'CF', 'RF'),
    'LW': ('LW', 'LM'), 'RW': ('RW', 'RM'), 'LM': ('LM', 'LW'), 'RM': ('RM', 'RW'),
    'WING': ('LW', 'RW', 'LM', 'RM'), 'CAM': ('CAM', 'LAM', 'RAM'),
}
_POSITION = re.compile(r'(?<![a-z0-9])(' + '|'.join(p for p in _POSITIONS if p != 'WING') + r')(?![a-z0-9])', re.I)
_PERSONAL = re.compile(r'플레이스타일|내(?:경기|플레이|기록|지표)|(?:지표|경기기록)(?:에|를|기준)')
_SUGGESTION = re.compile(r'추천|골라|누구|최고(?!가)|뭐(?:쓸|씀|쓸까)|어울리|(?:에)?맞(?:는|춰|을)')
_ATTACKER = re.compile(r'(?:중앙|측면)?\s*공격수|스트라이커|원톱|격수|톱|윙어|윙\s*포워드|(?:왼쪽|오른쪽)?\s*윙|공미')
_FINISH_REQUEST = re.compile(r'(?:마무리|골결(?:정력)?|결정력)(?:이|가|을|를)?(?:좋|높|우선|위주|강|뛰어|중심|(?:으)?로$)'
                             r'|골(?:을)?잘넣')
_OTHER_TOPIC = re.compile(r'훈련코치|전술|패치|시세|가격|팀컬러추천|공격진|교체|보강|업글')
_GENERAL = re.compile(r'일반(?:추천|기준|으로)|기록없이|스타일빼고|지표빼고')
_TEAM_SCOPE = r'팀(?:컬러|[캐케]미)'
_HOME_TEAM = re.compile(rf'(?:내|우리){_TEAM_SCOPE}(?:안)?(?:에서만|내에서|안에서|만|로만|유지|에서)')
_OPEN_TEAM = re.compile(rf'{_TEAM_SCOPE}(?:는|를|도)?(?:상관없|아무거나|전체)|(?:전체|모든){_TEAM_SCOPE}')
_BASE_ROLES = tuple(dict.fromkeys(chain.from_iterable(SLOTS.values())))
_POOL = ThreadPoolExecutor(max_workers=8)
_SHORTLIST = 16
_MIN_OVR = 120
_MAX_COLORS = 6
_HOME_PRIORITY = 2

_FINISH = (('골 결정력', 4), ('위치 선정', 3), ('침착성', 2), ('슛 파워', 1), ('볼 컨트롤', 1))
_LINK = (('짧은 패스', 3), ('볼 컨트롤', 3), ('시야', 2), ('골 결정력', 2), ('침착성', 1))
_WIDE = (('가속력', 3), ('드리블', 3), ('볼 컨트롤', 2), ('민첩성', 2), ('짧은 패스', 1))
_STYLE_FOCUS = {
    'tiki': ('짧은 패스 비중', '짧은 패스 연계', _LINK, {59, 65}),
    'control': ('중앙 미드필더 패스 비중', '중앙에서 받아주는 연계', _LINK, {59, 55}),
    'second': ('2선 선수 슈팅 비중', '2선에 공을 연결하는 움직임', _LINK, {59, 55}),
    'left': ('좌측면 선수 패스 비중', '받자마자 돌아서거나 연결하는 능력', _WIDE, {63, 65}),
    'right': ('우측면 선수 패스 비중', '받자마자 돌아서거나 연결하는 능력', _WIDE, {63, 65}),
}


def personal_request(message: str) -> bool:
    text = normalized(message)
    return bool(_PERSONAL.search(text) and _SUGGESTION.search(text) and not _OTHER_TOPIC.search(text))


def attacker_request(message: str) -> bool:
    text = normalized(message)
    return bool(not _OTHER_TOPIC.search(text) and (_ATTACKER.search(text) or _POSITION.search(message))
                and _SUGGESTION.search(text) and '투톱' not in text)


def attacker_followup(message: str) -> bool:
    text = normalized(message)
    if personal_request(message) or _GENERAL.search(text) or _OPEN_TEAM.search(text) or _HOME_TEAM.search(text):
        return True
    if _OTHER_TOPIC.search(text):
        return False
    if _FINISH_REQUEST.search(text):
        return True
    remaining = _ATTACKER.sub('', _POSITION.sub('', message))
    return bool(remaining != message and not normalized(remaining) or attack_followup(remaining))


def _position(message: str) -> str | None:
    if matched := _POSITION.search(message):
        return matched[1].upper()
    text = normalized(message)
    if '왼쪽윙' in text:
        return 'LW'
    if '오른쪽윙' in text:
        return 'RW'
    if re.search(r'윙|측면공격수', text):
        return 'WING'
    if '공미' in text:
        return 'CAM'
    if re.search(r'원톱|스트라이커|중앙공격수', text):
        return 'ST'
    return None


def _focus(profile: dict, position: str, personal: bool, priority: str | None):
    if priority == 'finish':
        return ('박스 안 마무리', _FINISH, {51, 52, 66},
                '골 결정력과 위치 선정을 가장 중요하게 보고, 침착성과 슛 파워도 함께 비교했어요.')
    if personal:
        style = profile.get('play_style') or {}
        focus = _STYLE_FOCUS.get(style.get('id')) if style.get('status') == 'available' else None
        evidence = {row['label']: row['value'] for row in style.get('evidence', []) if row.get('value') is not None}
        if not focus and style.get('status') == 'undetermined' and evidence.get('짧은 패스 비중', 0) >= .65:
            focus = _STYLE_FOCUS['tiki']
        if not focus or focus[0] not in evidence:
            shooting = ((profile.get('ranker') or {}).get('by_group') or {}).get('shooting', {}).get('weaknesses', [])
            finishing = next((item for item in shooting if item['id'] in {'shooting:conversion', 'shooting:box_inside'}
                              and (item.get('mine') or {}).get('value') is not None), None)
            if finishing and position in {'ST', 'LS', 'RS', 'CF'}:
                mine = finishing['mine']
                return ('박스 안 마무리', _FINISH, {51, 52, 66},
                        f"최근 경기에서 {finishing['label']} {mine['value']:.1%}가 보완 지표로 나와 골 결정력과 위치 선정을 우선했어요.")
            return None
        metric, label, stats, traits = focus
        matches = (style.get('official') or 0) + (style.get('friendly') or 0)
        sample = f'정상 종료 {matches}경기 · ' if matches else ''
        return label, stats, traits, f'{sample}{metric} {evidence[metric]:.1%}를 바탕으로 {label}에 필요한 능력치를 먼저 봤어요.'
    if position in {'WING', 'LW', 'RW', 'LM', 'RM'}:
        return '측면 돌파', _WIDE, {63, 65}, ''
    if position == 'CAM':
        return '연계와 볼 컨트롤', _LINK, {59, 65}, ''
    return '박스 안 마무리', _FINISH, {51, 52, 66}, ''


def attacker_answer(message: str, profile: dict, previous: dict | None, feed_colors) -> tuple[dict, dict]:
    settings = {'grade': 8, 'max_grade': 10, **(previous or {})}
    text = normalized(message)
    if position := _position(message):
        settings['position'] = position
    if _GENERAL.search(text):
        settings['personal'] = False
    elif personal_request(message):
        settings['personal'] = True
        settings.pop('priority', None)
    if _FINISH_REQUEST.search(text):
        settings['priority'] = 'finish'
    if budget := parse_budget(message):
        settings['budget'] = budget
    if '백금' in text:
        settings.update(grade=11, max_grade=11)
    if error := read_grades(message, settings):
        return settings, {'answer': error}
    settings.pop('allow_11_fallback', None)
    if _OPEN_TEAM.search(text):
        settings.update(team_scope='open', color_ids=[], team_query='')
    elif _HOME_TEAM.search(text):
        settings.update(team_scope='home', color_ids=[], team_query='')
    position = settings.get('position', 'ST')
    focus = _focus(profile, position, settings.get('personal', False), settings.get('priority'))
    if not focus or not settings.get('budget'):
        settings['team_query'] = ' '.join((settings.get('team_query', ''), message))[-600:]
        if not focus:
            style = profile.get('play_style') or {}
            answer = ('최근 경기에서 공격수 추천에 쓸 플레이스타일 근거가 아직 부족해요.' if style else
                      '경기 검색에서 감독명으로 분석을 시작하면 플레이스타일에 맞춰 공격수를 골라드릴 수 있어요.')
            return settings, {'answer': answer + ' 지금은 “일반 추천으로”라고 말하면 포지션과 예산 기준으로 찾을 수 있어요.'}
        basis = focus[-1]
        return settings, {'answer': (basis + '\n\n' if basis else '') +
                            '공격수 한 명에 쓸 최대 예산을 알려주세요. “ST 20억 이하”, “왼쪽 윙 50억, 바르샤”처럼 적을 수 있어요.'}
    catalog = comparison_colors()
    teams = {color['id']: color['name'] for color in catalog['colors']}
    named, removed = team_filters(message, catalog['colors'])
    if not (named or removed):
        named, removed = team_filters(settings.pop('team_query', ''), catalog['colors'])
    else:
        settings.pop('team_query', None)
    excluded = (set(settings.get('excluded_colors', ())) - named) | removed
    selected = (named or set(settings.get('color_ids', ()))) - excluded
    if len(selected) > _MAX_COLORS:
        return settings, {'answer': '비교할 소속 팀컬러를 여섯 곳 이내로 골라주세요.'}
    settings.update(color_ids=sorted(selected), excluded_colors=sorted(excluded))
    if selected:
        colors, scope = sorted(selected), '요청한 팀컬러'
    else:
        team_scope = settings.get('team_scope', 'open' if settings.get('open_team') else 'mixed')
        home = [] if team_scope == 'open' else list(dict.fromkeys(key for key in feed_colors() if key in teams and key not in excluded))
        if team_scope == 'home':
            if not home:
                return settings, {'answer': '내 스쿼드를 연결하거나, 추천받을 팀 이름을 알려주세요. “레알 공격수”처럼 적을 수 있어요.'}
            colors, scope = home[:_MAX_COLORS], '내 스쿼드 소속 팀컬러'
        else:
            outside = (key for key in (*popular_team_colors(), *catalog['defaults'], *teams) if key in teams and key not in excluded and key not in home)
            colors = list(dict.fromkeys((*home[:_HOME_PRIORITY], *outside)))[:_MAX_COLORS]
            scope = ('내 팀과 다른 팀컬러' if home and any(key not in home for key in colors)
                     else '내 스쿼드 소속 팀컬러' if home else '인기 팀컬러')
    if not colors:
        return settings, {'answer': '조건에 맞는 소속 팀컬러를 확인하지 못했어요. 팀 이름을 하나 적어주세요.', '_no_result': True}
    label, stats, traits, basis = focus
    cards, partial = _recommend(colors, teams, position, stats, traits, settings)
    if not cards:
        message = ('지금 확인한 카드 정보에서 추천 후보를 확정하지 못했어요. 잠시 뒤 다시 시도하거나 조건을 조정해 주세요.' if partial else
                   '이 팀컬러와 예산·강화 범위에서는 추천할 카드를 찾지 못했어요. 예산을 늘리거나 팀컬러 범위를 넓혀보세요.')
        return settings, {'answer': message, '_no_result': True}
    return settings, {'answer': '', 'attacker_recommendation': {
        'focus': label, 'basis': basis, 'scope': scope, 'position': position, 'colors': [teams[key] for key in colors],
        'budget_bp': str(settings['budget']), 'grade': settings['grade'], 'max_grade': settings.get('max_grade', settings['grade']),
        'cards': cards, 'partial': partial,
    }, 'sources': [{'title': '넥슨 데이터센터 선수 능력치·시세', 'url': BASE + '/datacenter'}]}


def _recommend(colors, teams, position, stats, relevant_traits, settings):
    roles = _POSITIONS[position]
    positions = tuple(dict.fromkeys((*_BASE_ROLES, *roles)))
    grade = settings['grade']
    maximum = settings.get('max_grade', grade)
    budget = settings['budget']
    floor = max(1, min(budget // 200, 100_000_000))
    pools = {}
    cards = {}
    partial = False
    queries = [(color, grade, positions, None) for color in colors]
    with attack_card_batch(queries):
        pending = [(query[0], submit_profiled(_POOL, attack_cards, *query)) for query in queries]
        for color, future in pending:
            try:
                page = future.result()
            except DatacenterError:
                partial = True
                continue
            partial = partial or bool(page.get('limit_reached'))
            options = []
            for card in page['cards']:
                key = card['sp_id']
                if not is_recruitable_card(key):
                    continue
                role = next((role for role in roles if role in card['positions']), None)
                if role is None:
                    continue
                prices = card.get('grade_prices') or {str(grade): card['bp']}
                levels = range(grade, maximum + 1)
                for level in levels:
                    price = int(prices.get(str(level)) or 0)
                    overall = card['positions'][role] + GRADE_OVR[level] - GRADE_OVR[grade]
                    if not floor <= price <= budget or overall < _MIN_OVR:
                        continue
                    pair = (key, level)
                    if pair not in cards:
                        cards[pair] = {'card': card, 'role': role, 'overall': overall, 'bp': price, 'colors': []}
                    cards[pair]['colors'].append(teams[color])
                    options.append(pair)
            pools[color] = sorted(options, key=lambda pair: (-cards[pair]['overall'], cards[pair]['bp']))
    order, seen, identities = [], set(), Counter()
    for pair in chain.from_iterable(zip_longest(*pools.values())):
        if pair is None or pair in seen or identities[pair[0] % 1_000_000] >= 2:
            continue
        order.append(pair)
        seen.add(pair)
        identities[pair[0] % 1_000_000] += 1
        if len(order) == _SHORTLIST:
            break
    with_details = []
    pending = [(pair, _POOL.submit(card_ability, *pair)) for pair in order]
    for pair, future in pending:
        try:
            ability = future.result()
        except DatacenterError:
            partial = True
            continue
        entry = cards[pair]
        attributes = ability['attributes']
        if any(label not in attributes for label, _ in stats):
            partial = True
            continue
        gold_traits = [trait for trait in ability['gold_traits'] if trait['code'] in relevant_traits]
        feet = ability.get('profile') or entry['card'].get('feet')
        weak_foot = min((feet or {}).get('left_foot') or 0, (feet or {}).get('right_foot') or 0)
        score = sum(attributes[label] * weight for label, weight in stats) / sum(weight for _, weight in stats)
        with_details.append((score + 0.75 * bool(gold_traits) + 0.5 * max(0, weak_foot - 3), entry['bp'], pair, {
            'sp_id': pair[0], 'grade': pair[1], 'name': ability['name'], 'season_code': entry['card']['season_code'],
            'position': entry['role'], 'overall': entry['overall'], 'bp': str(entry['bp']), 'salary': ability['salary'],
            'colors': entry['colors'], 'traits': gold_traits, 'feet': feet,
            'metrics': [{'label': label, 'value': attributes[label]} for label, _ in stats[:3]],
        }))
    selected = {}
    for _, _, (key, _), card in sorted(with_details, key=lambda entry: (-entry[0], entry[1], entry[3]['salary'], entry[2])):
        selected.setdefault(key % 1_000_000, card)
        if len(selected) == 3:
            break
    return list(selected.values()), partial
