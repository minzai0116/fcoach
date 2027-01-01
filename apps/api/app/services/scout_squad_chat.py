"""Read squad constraints and keep card choices across COACH Talk turns."""

import re
from dataclasses import replace
from heapq import nsmallest

from app.models import ScoutSquadEditRequest
from app.services.feed_features import labels
from app.services.full_card_market import lineup_catalog, lineup_evidence
from app.services.player_datacenter import DatacenterError, affiliation_colors, feature_colors, is_bound_moment
from app.services.player_names import player_name_catalog
from app.services.scout_attack_chat import field_traits, parse_budget, position_trait_rules, team_color_question
from app.services.scout_card_compare import _PLAYER_ALIASES, _card_grade, _season_codes
from app.services.scout_group_compare import _names
from app.services.scout_notices import normalized
from app.services.scout_squad import (FORMATIONS, SALARY_LIMIT, SALARY_NOTICE, Option, _style_evidence,
                                     build_squad, lineup_player, recommend_team_squad, registered_roles, squad_slot_options, squad_trait_summary)
from app.services.scout_team_names import is_common_team_name, mentions_common_team, team_mentions
from app.services.scout_squad_history import historical_roster, historical_pins
from app.services.scout_squad_selections import player_selections, selection_request
from app.services.squad_evidence import LINEUP_SOURCE, MARKET_SOURCE, MOMENT_SOURCE, RANKER_SOURCE, TRAIT_SOURCE


_FORMATION = re.compile(r'(?<!\d)([1-5](?:[ -]?[1-5]){1,4})(?!\d|\s*(?:조|억|만|원|bp|강|카))', re.I)
_SQUAD = re.compile(r'팀갈|선발\s*11|11\s*명|풀\s*스쿼드|전체\s*(?:팀|스쿼드)|'
                    r'(?:스쿼드|팀)(?:을|를)?\s*(?:새로\s*)?(?:짜(?:줘|주|줄|달)|맞춰(?:줘|주|줄)|추천|구성(?:해|해줘))|'
                    r'(?:감독모드|슈챔|슈퍼챔피언스).{0,10}스쿼드')
_STYLES = {
    'runs': r'침투|역습|뒷공간', 'cross': r'크로스|뚝배기|헤딩', 'possession': r'짧은패스|티키타카|점유|지공|연계(?:위주|좋|중심|가좋)',
    'press': r'압박|수비위주|수비우선', 'balanced': r'밸런스|균형',
}
_SALARY = re.compile(r'(?:총\s*)?급여\s*(?:합계?|한도|상한)?\s*([1-9]\d{0,2})(?!\d)', re.I)
_SLOT_LOCK = re.compile(r'\s*([A-Z]{2,3})\s+고정\s*(해제)?[.!]?\s*', re.I)
_NO_COLOR = re.compile(r'팀컬러(?:는|도)?(?:상관없|자유|무관)|소속상관없')
_AUTO_COLOR = re.compile(r'팀컬러(?:는|를)?(?:너가|네가|알아서)?추천|(?:추천|아무)팀(?:으로)?')
_NARROW = re.compile(r'공격진|전방|공격수\s*추천|전술|걸리는|훈련코치|보강|업글|시세|패치|비교|\bvs\b', re.I)
_EDIT = re.compile(r'같은조건|다시|바꿔|변경|고정|포메이션|(?:이하|까지)(?:로)?|(?:위주|우선|중심)(?:로)?')
_PERSONAL = re.compile(r'내(?:경기|플레이|스타일)|내기록')
_GRADE_RANGE = re.compile(r'(?<!\d)(\d{1,2})\s*(?:강|카)?\s*[~～∼–-]\s*(\d{1,2})\s*(?:강|카)(?!드)')
_ALL_GRADE = re.compile(r'(?:전원|모두|전체|선발)\s*(\d{1,2}\s*(?:강|카)|백금|금카)|'
                        r'(?<!\d)(\d{1,2}\s*(?:강|카)|백금|금카)\s*(?:팀|스쿼드|으로만|로만|통일)')
_MATCH_STYLE = {'tiki': 'possession', 'control': 'possession', 'second': 'possession', 'left': 'cross', 'right': 'cross'}


def new_squad_request(message: str) -> bool:
    text = normalized(message)
    if re.search(r'같은조건|그대로|유지|앞에서|이어서|고정한|기존|이팀|그팀', text):
        return False
    if re.search(r'(?:새로운?스쿼드|새스쿼드|스쿼드새로|새팀).*(?:짜|맞춰|추천|구성|시작)', text):
        return True
    if (not re.search(r'스쿼드.{0,8}(?:짜|맞춰|추천|구성)|(?:짜|맞춰).{0,5}(?:줘|주|달)', message)
            or parse_budget(message) is None or '다시' in text):
        return False
    if mentions_common_team(message):
        return True
    try:
        return bool(team_mentions(message, affiliation_colors()))
    except DatacenterError:
        return False


def _formation(message: str) -> str | None:
    for match in _FORMATION.finditer(message):
        digits = re.sub(r'\D', '', match[1])
        if sum(map(int, digits)) == 10:
            return '-'.join(digits)
    return None


def _pinned_lineup_option(player: dict, by_slot: bool) -> dict:
    return {'name': player['name'], 'player': player['sp_id'] % 1_000_000, 'sp_id': player['sp_id'],
            'grade': player['grade'], **({'slot': player['position']} if by_slot else {})}


def _toggle_slot(previous: dict, slot: str, unlock: bool) -> tuple[dict, dict | None, str]:
    settings = {**previous['settings']}
    board = previous.get('board')
    player = next((card for row in (board or {}).get('rows', []) for card in row if card['position'] == slot), None)
    if not player or not player.get('sp_id'):
        return settings, None, f'{slot}에 배치된 선수를 확인하지 못했어요.'
    exact = _pinned_lineup_option(player, True)
    pins = [pin for pin in settings['pins'] if pin['player'] != exact['player']]
    settings['pins'] = pins if unlock else [*pins, exact]
    rows = [[{**card, 'locked': not unlock} if card['position'] == slot else card for card in row] for row in board['rows']]
    return settings, {**board, 'rows': rows}, ''


def edit_squad(previous: dict, request: ScoutSquadEditRequest) -> tuple[dict, dict | None]:
    settings, board = previous['settings'], previous['board']
    slot = request.slot
    occupied = [card for row in board['rows'] for card in row if card.get('sp_id')]
    current = next((card for row in board['rows'] for card in row if card['position'] == slot), None)
    if current is None:
        raise ValueError('이 포메이션에 없는 자리예요.')
    others = [card for card in occupied if card['position'] != slot]
    used_bp = sum(int(card['bp']) for card in others)
    used_salary = sum(card['salary'] for card in others)
    replacement = {'position': slot}
    if request.action != 'remove':
        if not (catalog := lineup_catalog()):
            raise DatacenterError('시세 데이터가 갱신 중이에요. 잠시 뒤 다시 시도해 주세요.')
        active, market = catalog
        if request.feature_color_id:
            if not active.get('feature_memberships'):
                raise ValueError('특성 팀컬러 자격 자료가 아직 갱신되지 않았어요. 소속 팀컬러로 먼저 찾아주세요.')
            market = [card for card in market if request.feature_color_id in card[7]]
        if request.color_id:
            market = [card for card in market if request.color_id in card[7]]
        if request.sp_id:
            market = [card for card in market if card[0] == request.sp_id]
        elif terms := tuple(filter(None, (normalized(_PLAYER_ALIASES.get(word.casefold(), word))
                                           for word in request.query.split()))):
            market = [card for card in market if all(term in normalized(f'{card[1]} {card[2]}') for term in terms)]
        existing = {card['sp_id'] % 1_000_000 for card in others}
        options = squad_slot_options(settings, slot, request.grade, market, lineup_evidence(active), existing)
        traits = labels()['traits']
        if request.dual_traits:
            options = [option for option in options if len(option.intrinsic_new_traits) + bool(option.extra_new_trait) >= 2]

        def limit_error(option: Option) -> str:
            if used_bp + option.bp > settings['budget']:
                return '남은 예산 초과'
            if used_salary + option.salary > settings['salary']:
                return '남은 급여 초과'
            return ''

        if request.action == 'search':
            ranked = nsmallest(request.offset + 18, options, key=lambda card: (bool(limit_error(card)), not card.requested_traits_met, -card.fit, card.bp))[request.offset:]
            filters = {}
            if request.include_filters:
                try:
                    colors = affiliation_colors()
                except DatacenterError:
                    colors = [{'id': settings['color_id'], 'name': settings['team']}] if settings['color_id'] else []
                try:
                    features = [color for color in feature_colors() if not settings['color_id'] or normalized(settings['team']) in normalized(color['name'])] if active.get('feature_memberships') else []
                except DatacenterError:
                    features = []
                filters = {'filters': {'colors': colors, 'features': features, 'selected_color_id': settings['color_id'],
                                       'feature_available': bool(active.get('feature_memberships') and features)}}
            return {'candidates': [{**lineup_player(option, traits), 'disabled_reason': limit_error(option)}
                                   for option in ranked], 'total': len(options),
                    'has_more': request.offset + len(ranked) < len(options), **filters}, None
        if not options:
            raise ValueError('팀컬러·포지션·2신특 조건을 충족하고 시세가 있는 카드만 넣을 수 있어요.')
        option = options[0]
        if error := limit_error(option):
            raise ValueError(f'{error}로 선수를 넣지 못했어요.')
        option = _style_evidence({slot: [option]}, settings['style'], {}, settings.get('styles', ()))[slot][0]
        replacement = lineup_player(replace(option, pin=1), traits)

    current_player = current.get('sp_id', 0) % 1_000_000
    pins = [pin for pin in settings['pins'] if pin.get('slot') != slot and pin['player'] != current_player]
    settings = {**settings, 'pins': pins}
    players = others[:]
    if replacement.get('sp_id'):
        pins.append(_pinned_lineup_option(replacement, True))
        settings.update(min_grade=min(settings['min_grade'], request.grade),
                        max_grade=max(settings['max_grade'], request.grade))
        players.append(replacement)
    total = sum(int(card['bp']) for card in players)
    rows = [[replacement if card['position'] == slot else card for card in row] for row in board['rows']]
    board = {**board, 'rows': rows, 'trait_request': squad_trait_summary(settings, rows),
             'total_bp': str(total), 'remaining_bp': str(settings['budget'] - total),
             'budget_utilization': round(100 * total / settings['budget'], 1),
             'total_salary': sum(card['salary'] for card in players), 'budget_note': '',
             'average_ovr': round(sum(card['ovr'] for card in players) / len(players), 1) if players else 0,
             'checked_at': min((card.get('checked_at', board['checked_at']) for card in players), default=board['checked_at']),
             'min_grade': settings['min_grade'], 'max_grade': settings['max_grade']}
    return {'squad': board, 'answer': ''}, {'settings': settings, 'board': board}


def squad_reply(message: str, previous: dict | None, profile: dict) -> tuple[dict, dict, str] | None:
    if previous and new_squad_request(message):
        previous = None
    if previous and previous['settings'].get('historical_season') and re.fullmatch(r'[가-힣 ]{2,20}', message):
        specs = _names(message, player_name_catalog.get(), _season_codes())
        if len(specs) == 1:
            settings = previous['settings']
            budget = f"{settings['budget'] / 100_000_000:g}억 BP" if settings.get('budget') else '미정'
            return ({'answer': f"2016-17 레알 · 예산 {budget} 조건은 기억하고 있어요. {specs[0].name}의 어떤 시즌·강화를 고정할까요?"},
                    previous, 'clarification')
    if previous and (slot_change := _SLOT_LOCK.fullmatch(message)):
        settings, board, error = _toggle_slot(previous, slot_change[1].upper(), bool(slot_change[2]))
        state = {'settings': settings, 'board': board or previous.get('board')}
        return {'answer': error, **({'squad': board} if board else {})}, state, 'clarification' if error else 'answered'
    text = normalized(message)
    historical = historical_roster(message)
    formation, budget = _formation(message), parse_budget(message)
    full = bool(historical or _SQUAD.search(message) or formation and re.search(r'짜\s*줘|맞춰\s*줘', message)
                and not re.search(r'공격진|전방', text))
    explicit_squad = re.search(r'스쿼드|팀갈|선발\s*11|11\s*명|팀(?:을)?\s*짜', message) or (
        formation and re.search(r'짜\s*줘|맞춰\s*줘', message) and not re.search(r'공격진|전방', text)) or (
        previous and (_AUTO_COLOR.search(text) or _NO_COLOR.search(text)))
    if not historical and (_NARROW.search(message) and not (full and explicit_squad and re.search(r'공격진|전방', message))
            or team_color_question(message) and not explicit_squad):
        return None
    known_team = mentions_common_team(message)
    named = {}
    if formation and budget and not known_team and re.search(r'[가-힣a-z]{2}', message, re.I):
        named = {color['id']: color for color, _ in team_mentions(message, affiliation_colors())}
        known_team = bool(named)
    bare_squad = known_team and budget and is_common_team_name(re.sub(
        r'(?:구단가치|예산)?(?:\d+(?:\.\d+)?(?:조|억)(?:bp)?)+', '', text))
    styles = [key for key, pattern in _STYLES.items() if re.search(pattern, text)]
    style = 'balanced' if len(styles) > 1 else next(iter(styles), None)
    requested = field_traits(message)
    salary = _SALARY.search(message)
    player_choice = selection_request(message)
    grade_range, all_grade = _GRADE_RANGE.search(message), _ALL_GRADE.search(message)
    team_choice = re.sub(r'^(?:그럼|그러면|음)?(?:일단)?', '', text)
    team_choice = re.sub(r'(?:이라고|라고|잖아|자나|(?:으)?로할까|할까|할가)?[.!?]*$', '', team_choice)
    team_only = known_team and is_common_team_name(team_choice)
    retry = previous and re.fullmatch(r'(?:다시|없어|추천해줘|다시추천해줘|다시한번)[.!?]*', text)
    if not full and not bare_squad and not (known_team and budget and (formation or re.search(r'짜\s*줘|맞춰\s*줘', message))) and not (
            previous and (player_choice or salary or team_only or retry or _AUTO_COLOR.search(text) or _NO_COLOR.search(text) or _PERSONAL.search(text) or
                          grade_range or all_grade or
                          re.fullmatch(r'(?:총|예산)?\d+(?:\.\d+)?(?:억|조)(?:이하|미만)?(?:으로|로)?[.!?]*', text) or
                          _EDIT.search(text) and (formation or budget or style or known_team or requested or '같은조건' in text) or
                          not previous.get('board') and (budget or formation or known_team))):
        return None
    settings = {'salary': SALARY_LIMIT, 'style': 'balanced', 'pins': [], 'min_grade': 8, 'max_grade': 11,
                **((previous or {}).get('settings') or {})}
    old_board = (previous or {}).get('board')

    def reply(error, outcome='clarification'):
        return {'answer': error, 'sources': [SALARY_NOTICE]}, {'settings': settings, 'board': old_board}, outcome

    if historical:
        settings['historical_season'] = '2016-17'
        settings['formation'] = '4-3-3'
        pins, missing = historical_pins(historical, player_name_catalog.get())
        if missing:
            return reply('2016-17 레알의 선수 중 ' + ', '.join(missing) + '의 공식 선수 이름을 확인하지 못했어요. 카드의 선수명을 알려주세요.')
        settings['pins'] = pins
    if '감독모드' in text:
        settings['mode'] = 'manager'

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
        settings['styles'] = styles if len(styles) > 1 else []
    if re.search(r'양발(?:톱|스트라이커|공격수)|(?:톱|스트라이커|공격수)(?:는|가|모두)?양발', text):
        settings['two_foot_strikers'] = True
    if _NO_COLOR.search(text):
        settings.update(team='팀컬러 자유', color_id=None)
        settings.pop('auto_team', None)
    elif _AUTO_COLOR.search(text):
        settings.update(team='추천 팀', color_id=None, auto_team=True)
    elif known_team or full or formation and budget:
        colors = named or {color['id']: color for color, _ in team_mentions(message, affiliation_colors())}
        if len(colors) > 1:
            return reply('어느 한 팀컬러로 선발 11명을 맞출까요? 소속 팀컬러 하나를 골라주세요.')
        if colors:
            color = next(iter(colors.values()))
            settings.update(team=color['name'], color_id=color['id'])
            settings.pop('auto_team', None)
    if re.search(r'현역|특성팀컬러', text):
        return reply('전체 스쿼드는 클럽·국가 소속 팀컬러의 선수 자격을 기준으로 구성해요. 현역 특성 팀컬러가 중요하면 원하는 소속 팀컬러를 먼저 알려주세요.')
    if player_choice:
        pins, excluded, error = player_selections(message, settings['pins'], settings.get('excluded_players', []), old_board,
                                                 player_name_catalog.get(), _season_codes())
        if error:
            return reply(error)
        settings['pins'] = pins
        settings['excluded_players'] = excluded
    if grade_range or all_grade:
        if grade_range:
            low, high = map(int, grade_range.groups())
        else:
            low = high = _card_grade(all_grade[1] or all_grade[2]) or 11
        if not 8 <= low <= high <= 11:
            return reply('전원 강화 조건과 범위는 8~11강에서 지정할 수 있어요.')
        settings.update(min_grade=low, max_grade=high)
    if 'budget' in settings and 'team' not in settings:
        settings.update(team='추천 팀', color_id=None, auto_team=True)
    assumed_formation = 'budget' in settings and 'team' in settings and 'formation' not in settings
    if assumed_formation:
        settings['formation'] = '4-2-2-2'
    fields = [label for key, label in (('formation', '포메이션'), ('budget', '전체 BP 예산'), ('team', '팀컬러')) if key not in settings]
    if fields:
        return reply(f"선발 11명을 구성하려면 {'과 '.join(fields) if len(fields) == 2 else ', '.join(fields)}만 알려주세요. 앞에서 정한 조건은 그대로 쓸게요.")
    supported_slots = {slot for row in FORMATIONS[settings['formation']] for slot in row} | {'GK'}
    if requested:
        roles = {slot: registered_roles(slot, settings['formation']) for slot in supported_slots if slot != 'GK'}
        rules, error = position_trait_rules(message, roles)
        if error:
            return reply(error)
        if rules:
            settings['slot_traits'] = {slot: rule for slot, rule in rules.items() if slot in supported_slots}
            settings.pop('trait_codes', None)
        elif len(requested) <= 2:
            settings['trait_codes'] = requested
            settings.pop('slot_traits', None)
        else:
            return reply('공격진 공통 특성은 두 개까지 골라주세요. 자리마다 원하는 조합을 따로 지정할 수도 있어요.')
    pinned_slots = [pin['slot'] for pin in settings['pins'] if pin.get('slot')]
    invalid = [slot for slot in pinned_slots if slot not in supported_slots]
    if invalid:
        return reply(f"{settings['formation']}에는 {'·'.join(invalid)} 자리가 없어요. 배치할 자리를 다시 지정하거나 선수 이름만 적어 고정할 수 있어요.")
    if len(set(pinned_slots)) != len(pinned_slots):
        return reply('같은 자리에 두 선수가 고정돼 있어요. 각 선수의 자리를 따로 지정하거나 한 선수의 고정을 해제해 주세요.')
    if any(pin.get('grade') and not settings['min_grade'] <= pin['grade'] <= settings['max_grade'] for pin in settings['pins']):
        return reply('고정 카드의 강화가 전원 강화 조건과 달라요. 고정을 해제하거나 전원 강화 조건을 바꿔주세요.')
    if restricted := [pin['name'] for pin in settings['pins'] if pin.get('sp_id') and is_bound_moment(pin['sp_id'])]:
        return reply(f"{', '.join(restricted)} 카드의 시즌은 거래 제한 모먼트예요. 구매 예산 스쿼드에는 거래 가능한 시즌을 지정해 주세요.")
    board, error = (recommend_team_squad(settings, affiliation_colors()) if settings.get('auto_team') else build_squad(settings))
    if not board:
        return reply(error, 'no_result')
    settings.update(team=board['team'], color_id=board['color_id'])
    settings.pop('auto_team', None)
    pinned_cards = {card['sp_id'] % 1_000_000: card for row in board['rows'] for card in row if card['locked']}
    settings['pins'] = [pin if pin.get('flexible_card') else
                        {**pin, 'sp_id': pinned_cards[pin['player']]['sp_id'], 'grade': pinned_cards[pin['player']]['grade']}
                        for pin in settings['pins']]
    sources = [SALARY_NOTICE, TRAIT_SOURCE, MARKET_SOURCE, MOMENT_SOURCE]
    if board.get('ranker_date'):
        sources.append(RANKER_SOURCE)
    if board.get('ranker_lineups') or board.get('ranker_budget_lineups'):
        sources.append(LINEUP_SOURCE)
    notes = ['포메이션은 4-2-2-2로 잡았어요. 같은 조건에서 포메이션을 바꿀 수 있어요.'] if assumed_formation else []
    if settings['pins']:
        notes.append('포함: ' + ' · '.join(pin['name'] for pin in settings['pins']))
    if settings.get('excluded_players'):
        notes.append('제외: ' + ' · '.join(item['name'] for item in settings['excluded_players']))
    return {'answer': '\n'.join(notes), 'sources': sources, 'squad': board}, {'settings': settings, 'board': board}, 'answered'
