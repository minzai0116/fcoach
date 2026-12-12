"""Read squad constraints and keep card choices across COACH Talk turns."""

import re

from app.services.player_datacenter import affiliation_colors
from app.services.player_names import player_name_catalog
from app.services.scout_attack_chat import parse_budget, team_color_question
from app.services.scout_card_compare import _card_grade, _season_codes
from app.services.scout_group_compare import _names
from app.services.scout_notices import normalized
from app.services.scout_squad import FORMATIONS, SALARY_LIMIT, SALARY_NOTICE, build_squad
from app.services.scout_team_names import mentions_common_team, team_mentions


_FORMATION = re.compile(r'(?<!\d)([1-5](?:[ -]?[1-5]){1,4})(?!\d|\s*(?:조|억|만|원|bp|강|카))', re.I)
_SQUAD = re.compile(r'팀갈|선발\s*11|11\s*명|풀\s*스쿼드|전체\s*(?:팀|스쿼드)|'
                    r'(?:스쿼드|팀)(?:을|를)?\s*(?:새로\s*)?(?:짜(?:줘|주|줄|달)|맞춰(?:줘|주|줄)|추천|구성(?:해|해줘))')
_STYLES = {
    'runs': r'침투|역습|뒷공간', 'cross': r'크로스|뚝배기|헤딩', 'possession': r'짧은패스|티키타카|점유|연계위주',
    'press': r'압박|수비위주|수비우선', 'balanced': r'밸런스|균형',
}
_SALARY = re.compile(r'(?:총\s*)?급여\s*(?:합계?|한도|상한)?\s*([1-9]\d{0,2})(?!\d)', re.I)
_SLOT_LOCK = re.compile(r'\s*([A-Z]{2,3})\s+고정\s*(해제)?[.!]?\s*', re.I)
_POSITION_PIN = re.compile(r'(?<![a-z])([a-z]{2,3})(?:자리)?(?:에|로)\s*(?![a-z])', re.I)
_PIN = re.compile(r'(?:고정\s*(?:해제|취소)|고정|그대로\s*(?:써|두|유지)|꼭\s*(?:써|넣))')
_PIN_LIST = re.compile(r'[,+·;]|(?:이랑|랑|하고|와|과)\s+')
_NO_COLOR = re.compile(r'팀컬러(?:는|도)?(?:상관없|자유|무관)|소속상관없')
_NARROW = re.compile(r'공격진|전방|공격수\s*추천|전술|걸리는|훈련코치|보강|업글|시세|패치|비교|\bvs\b', re.I)
_EDIT = re.compile(r'같은조건|다시|바꿔|변경|고정|포메이션|(?:이하|까지)(?:로)?|(?:위주|우선|중심)(?:로)?')
_PERSONAL = re.compile(r'내(?:경기|플레이|스타일)|내기록')
_MATCH_STYLE = {'tiki': 'possession', 'control': 'possession', 'second': 'possession', 'left': 'cross', 'right': 'cross'}
_GUIDE = '“550억 레알 4222, 총급여 310 이하, 침투 위주, 호날두 고정”처럼 적을 수 있어요.'


def _formation(message: str) -> str | None:
    for match in _FORMATION.finditer(message):
        digits = re.sub(r'\D', '', match[1])
        if sum(map(int, digits)) == 10:
            return '-'.join(digits)
    return None


def _pinned_lineup_option(player: dict, by_slot: bool) -> dict:
    return {'name': player['name'], 'player': player['sp_id'] % 1_000_000, 'sp_id': player['sp_id'],
            'grade': player['grade'], **({'slot': player['position']} if by_slot else {})}


def _pin_changes(message: str, pins: list[dict], board: dict | None) -> tuple[list[dict], str | None]:
    active = {pin['player']: pin for pin in pins}
    start = 0
    catalog, seasons = player_name_catalog.get(), _season_codes()
    for match in _PIN.finditer(message):
        clause = re.split(r'[.!?]|(?:해줘|하고|하고는|한\s*뒤)\s+', message[start:match.start()])[-1]
        removed = bool(re.search(r'해제|취소', match[0]))
        specs = [(spec, pos[1].upper() if (pos := _POSITION_PIN.search(piece)) else None)
                 for piece in _PIN_LIST.split(clause) for spec in _names(piece, catalog, seasons)]
        if not specs:
            names = ', '.join(pin['name'] for pin in active.values())
            return pins, '고정할 선수 이름을 알려주세요.' if not names else f'어느 선수의 고정을 바꿀까요? 현재 고정 선수는 {names}예요.'
        for spec, slot in specs:
            player = spec.ids[0] % 1_000_000
            if removed:
                active.pop(player, None)
                continue
            levels = spec.grade
            if levels is not None and not 8 <= levels <= 11:
                return pins, '현재 스쿼드 시세는 8~11강을 지원해요. 이 범위에서 고정할 강화를 알려주세요.'
            classes = sorted({sp_id // 1_000_000 for sp_id in spec.ids}) if spec.explicit else []
            on_board = next((card for row in (board or {}).get('rows', []) for card in row
                             if card['sp_id'] % 1_000_000 == player and (not classes or card['sp_id'] // 1_000_000 in classes)
                             and (not levels or levels == card['grade'])), None)
            exact = spec.ids[0] if spec.explicit and len(spec.ids) == 1 else None
            active[player] = (_pinned_lineup_option(on_board, False) if on_board else
                              {'name': spec.name, 'player': player, 'sp_id': exact, 'grade': levels, 'classes': classes})
            if slot:
                active[player]['slot'] = slot
        start = match.end()
    return list(active.values()), None


def _toggle_slot(previous: dict, slot: str, unlock: bool) -> tuple[dict, dict | None, str]:
    settings = {**previous['settings']}
    board = previous.get('board')
    player = next((card for row in (board or {}).get('rows', []) for card in row if card['position'] == slot), None)
    if not player:
        return settings, None, f'{slot}에 배치된 선수를 확인하지 못했어요.'
    exact = _pinned_lineup_option(player, True)
    pins = [pin for pin in settings['pins'] if pin['player'] != exact['player']]
    settings['pins'] = pins if unlock else [*pins, exact]
    rows = [[{**card, 'locked': not unlock} if card['position'] == slot else card for card in row] for row in board['rows']]
    return settings, {**board, 'rows': rows}, ''


def squad_reply(message: str, previous: dict | None, profile: dict) -> tuple[dict, dict, str] | None:
    if previous and (slot_change := _SLOT_LOCK.fullmatch(message)):
        settings, board, error = _toggle_slot(previous, slot_change[1].upper(), bool(slot_change[2]))
        state = {'settings': settings, 'board': board or previous.get('board')}
        return {'answer': error, **({'squad': board} if board else {})}, state, 'clarification' if error else 'answered'
    full = bool(_SQUAD.search(message))
    if _NARROW.search(message) or team_color_question(message) and not re.search(r'스쿼드|팀갈|선발\s*11|11\s*명', message):
        return None
    text = normalized(message)
    formation, budget = _formation(message), parse_budget(message)
    known_team = mentions_common_team(message)
    named = {}
    if formation and budget and not known_team and re.search(r'[가-힣a-z]{2}', message, re.I):
        named = {color['id']: color for color, _ in team_mentions(message, affiliation_colors())}
        known_team = bool(named)
    style = next((key for key, pattern in _STYLES.items() if re.search(pattern, text)), None)
    salary = _SALARY.search(message)
    pinned = _PIN.search(message)
    if not full and not (known_team and budget and (formation or re.search(r'짜\s*줘|맞춰\s*줘', message))) and not (
            previous and (pinned or salary or _NO_COLOR.search(text) or _PERSONAL.search(text) or
                          _EDIT.search(text) and (formation or budget or style or known_team or '같은조건' in text) or
                          not previous.get('board') and (budget or formation or known_team))):
        return None
    settings = {'salary': SALARY_LIMIT, 'style': 'balanced', 'pins': [], 'min_grade': 8, 'max_grade': 11,
                **((previous or {}).get('settings') or {})}
    old_board = (previous or {}).get('board')

    def reply(error, outcome='clarification'):
        return {'answer': error, 'sources': [SALARY_NOTICE]}, {'settings': settings, 'board': old_board}, outcome

    if formation:
        if formation not in FORMATIONS:
            return reply(f'{formation}의 선발 배치를 확인하기 어려워요. 4-2-2-2, 4-1-2-3, 4-2-3-1처럼 지원되는 포메이션을 골라주세요.')
        if formation != settings.get('formation') and settings.get('formation'):
            settings['pins'] = [{key: val for key, val in pin.items() if key != 'slot'} for pin in settings['pins']]
        settings['formation'] = formation
    if budget:
        settings['budget'] = budget
    if salary:
        cap = int(salary[1])
        if cap > SALARY_LIMIT:
            return reply(f'현재 공식 대표팀 급여 상한은 {SALARY_LIMIT}이에요. {SALARY_LIMIT} 이하로 지정할 수 있어요.')
        settings['salary'] = cap
    if _PERSONAL.search(text) and not style:
        history = profile.get('play_style') or {}
        style = _MATCH_STYLE.get(history.get('id')) if history.get('status') == 'available' else None
        if not style:
            return reply('경기 기록에서 비교할 플레이스타일을 확인하지 못했어요. 침투, 크로스, 짧은 패스, 압박 중 하나를 알려주세요.')
    if style:
        settings['style'] = style
    if _NO_COLOR.search(text):
        settings.update(team='팀컬러 자유', color_id=None)
    elif known_team or full or formation and budget:
        colors = named or {color['id']: color for color, _ in team_mentions(message, affiliation_colors())}
        if len(colors) > 1:
            return reply('어느 한 팀컬러로 선발 11명을 맞출까요? 소속 팀컬러 하나를 골라주세요.')
        if colors:
            color = next(iter(colors.values()))
            settings.update(team=color['name'], color_id=color['id'])
    if re.search(r'현역|특성팀컬러', text):
        return reply('전체 스쿼드는 클럽·국가 소속 팀컬러의 선수 자격을 기준으로 구성해요. 현역 특성 팀컬러가 중요하면 원하는 소속 팀컬러를 먼저 알려주세요.')
    if pinned:
        pins, error = _pin_changes(message, settings['pins'], old_board)
        if error:
            return reply(error)
        settings['pins'] = pins
    general_grade = re.search(r'(?:전원|모두|전체|선발)\s*(?:최소\s*)?(\d{1,2}\s*(?:강|카)|백금|금카)', message)
    if general_grade:
        level = _card_grade(general_grade[1]) or 11
        if not 8 <= level <= 11:
            return reply('전원 강화 조건은 8~11강으로 지정할 수 있어요.')
        settings.update(min_grade=level, max_grade=level)
    fields = [label for key, label in (('formation', '포메이션'), ('budget', '전체 BP 예산'), ('team', '팀컬러')) if key not in settings]
    if fields:
        return reply(f"선발 11명 구성에 필요한 항목은 {', '.join(fields)}예요. {_GUIDE}")
    supported_slots = {slot for row in FORMATIONS[settings['formation']] for slot in row} | {'GK'}
    pinned_slots = [pin['slot'] for pin in settings['pins'] if pin.get('slot')]
    invalid = [slot for slot in pinned_slots if slot not in supported_slots]
    if invalid:
        return reply(f"{settings['formation']}에는 {'·'.join(invalid)} 자리가 없어요. 배치할 자리를 다시 지정하거나 선수 이름만 적어 고정할 수 있어요.")
    if len(set(pinned_slots)) != len(pinned_slots):
        return reply('같은 자리에 두 선수가 고정돼 있어요. 각 선수의 자리를 따로 지정하거나 한 선수의 고정을 해제해 주세요.')
    if any(pin.get('grade') and not settings['min_grade'] <= pin['grade'] <= settings['max_grade'] for pin in settings['pins']):
        return reply('고정 카드의 강화가 전원 강화 조건과 달라요. 고정을 해제하거나 전원 강화 조건을 바꿔주세요.')
    board, error = build_squad(settings)
    if not board:
        return reply(error, 'no_result')
    pinned_cards = {card['sp_id'] % 1_000_000: card for row in board['rows'] for card in row if card['locked']}
    settings['pins'] = [{**pin, 'sp_id': pinned_cards[pin['player']]['sp_id'], 'grade': pinned_cards[pin['player']]['grade']}
                        for pin in settings['pins']]
    return {'answer': '', 'sources': [SALARY_NOTICE], 'squad': board}, {'settings': settings, 'board': board}, 'answered'
