"""Reopen exact saved card choices using authoritative current catalog data."""

from dataclasses import replace
from datetime import datetime, timezone

from app.squad_models import ScoutSquadRestoreRequest, StoredSquadSettings
from app.services.feed_features import labels
from app.services.full_card_market import lineup_catalog, lineup_evidence
from app.services.player_datacenter import DatacenterError, affiliation_colors
from app.services.scout_squad import (FORMATIONS, SALARY_LIMIT, STYLE_LABELS, _style_evidence,
                                     lineup_player, squad_slot_options, squad_trait_summary)


def squad_draft(state: dict) -> dict:
    settings = {key: value for key, value in state['settings'].items() if key in StoredSquadSettings.model_fields}
    return ScoutSquadRestoreRequest.model_validate({
        'settings': settings,
        'slots': [{key: card[key] for key in ('position', 'sp_id', 'grade', 'locked') if key in card}
                  for row in state['board']['rows'] for card in row],
    }).model_dump(exclude_none=True)


def restore_squad(request: ScoutSquadRestoreRequest) -> dict:
    settings = request.settings.model_dump(exclude_none=True)
    settings['color_id'] = request.settings.color_id
    formation = settings['formation']
    if formation not in FORMATIONS or settings['salary'] > SALARY_LIMIT or settings['min_grade'] > settings['max_grade']:
        raise ValueError('저장된 포메이션·급여·강화 범위를 확인해주세요.')
    lines = (*FORMATIONS[formation], ('GK',))
    slots = {slot.position: slot for slot in request.slots}
    if len(slots) != 11 or set(slots) != {slot for line in lines for slot in line}:
        raise ValueError('저장된 포메이션과 선수 자리가 맞지 않아요.')
    if any(slot.sp_id and (slot.grade is None or not settings['min_grade'] <= slot.grade <= settings['max_grade'])
           for slot in slots.values()):
        raise ValueError('저장된 선수의 강화가 설정 범위와 맞지 않아요.')
    colors = {color['id']: color['name'] for color in affiliation_colors()}
    if settings['color_id'] is not None and settings['color_id'] not in colors:
        raise ValueError('저장된 소속 팀컬러를 확인하지 못했어요.')
    settings['team'] = colors.get(settings['color_id'], '팀컬러 자유')
    names = labels()['traits']
    codes = [*settings['trait_codes'], *(code for rule in settings['slot_traits'].values() for code in rule['codes'])]
    if (any(str(code) not in names for code in codes) or not set(settings['slot_traits']).issubset(slots)
            or any(pin.get('sp_id') and pin['sp_id'] % 1_000_000 != pin['player'] for pin in settings['pins'])):
        raise ValueError('저장된 특성이나 고정 선수 조건을 확인해주세요.')
    identities = [slot.sp_id % 1_000_000 for slot in slots.values() if slot.sp_id]
    if len(set(identities)) != len(identities):
        raise ValueError('같은 선수가 두 자리에 저장돼 있어요.')
    if not (catalog := lineup_catalog()):
        raise DatacenterError('시세를 확인하지 못했어요. 저장한 구성은 유지되니 잠시 뒤 다시 열어주세요.')
    active, market = catalog
    indexed = {row[0]: row for row in market}
    evidence = lineup_evidence(active)
    chosen = {}
    for position, slot in slots.items():
        if not slot.sp_id:
            continue
        if slot.grade is None:
            raise ValueError('저장된 선수의 강화가 없어요.')
        options = squad_slot_options(settings, position, slot.grade,
                                     [indexed[slot.sp_id]] if slot.sp_id in indexed else [], evidence,
                                     set(identities) - {slot.sp_id % 1_000_000})
        if not options:
            raise ValueError(f'{position} 카드의 현재 시세나 팀컬러·포지션 조건을 확인하지 못했어요. 저장된 구성은 유지했어요.')
        chosen[position] = [replace(options[0], pin=int(slot.locked))]
    enriched = _style_evidence(chosen, settings['style'], {}, settings.get('styles', ()))
    traits = labels()['traits']
    rows = [[lineup_player(enriched[position][0], traits) if position in enriched else {'position': position}
             for position in line] for line in lines]
    players = [card for line in rows for card in line if card.get('sp_id')]
    total = sum(int(card['bp']) for card in players)
    board = {
        'formation': formation, 'team': settings['team'], 'color_id': settings['color_id'],
        'style': ' · '.join(STYLE_LABELS[key] for key in settings['styles']) if settings['styles'] else STYLE_LABELS[settings['style']],
        'style_key': settings['style'], 'budget': str(settings['budget']), 'salary_cap': settings['salary'],
        'total_bp': str(total), 'remaining_bp': str(settings['budget'] - total),
        'budget_utilization': round(100 * total / settings['budget'], 1),
        'total_salary': sum(card['salary'] for card in players), 'rows': rows,
        'checked_at': min((card['checked_at'] for card in players),
                          default=datetime.fromtimestamp(active['generation'], timezone.utc).isoformat()),
        'min_grade': settings['min_grade'], 'max_grade': settings['max_grade'],
        'trait_request': squad_trait_summary(settings, rows),
    }
    return {'settings': settings, 'board': board}
