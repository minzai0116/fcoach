from __future__ import annotations

import re

from app.services.feed_features import GOLD_TRAIT_CODES
from app.services.scout_notices import normalized, trait_name


_ATTACK_LINES = (
    ('LS', 'ST', 'RS', 'LF', 'CF', 'RF'),
    ('LW', 'LAM', 'CAM', 'RAM', 'RW', 'LM', 'RM'),
)
_FORMATION = re.compile(r'(?<!\d)([1-5](?:[\s-]*[1-5]){1,4})(?!\d)')
_FRONT_COUNT = re.compile(r'(?:위쪽?|앞쪽?|전방|공격진)\s*(\d{1,2})\s*명')


def parse_formation(value: str) -> str | None:
    match = _FORMATION.search(value)
    if not match:
        return None
    digits = re.sub(r'\D', '', match[1])
    return '-'.join(digits) if sum(map(int, digits)) == 10 else None


def lineup_question(message: str) -> bool:
    text = normalized(message)
    team_color = '팀컬러' in text or '팀캐미' in text
    scope = bool(parse_formation(message) or _FRONT_COUNT.search(message) or re.search(r'공격진|전방|포메이션|스쿼드|선발', text))
    retrain = re.search(r'(?:팀컬러|팀캐미).{0,12}(?:유지|허용|해제|변경해서)', text)
    return bool((scope or team_color and re.search(r'뭔지|뭐|어떤|어느|적용|활용', text))
                and not (retrain and re.search(r'다시|교체', text)))


def _player_traits(player: dict) -> tuple[set[int], bool]:
    fields = [player.get(category) or {} for category in ('intrinsic_features', 'acquired_traits')]
    codes = {item['code'] for field in fields for item in field.get('value') or []
             if item.get('known') and item.get('code') in GOLD_TRAIT_CODES}
    complete = all(field.get('status') in ('present', 'unset') for field in fields)
    return codes, complete


def _front_players(players: list[dict], count: int | None) -> list[dict] | None:
    selected = []
    for line in _ATTACK_LINES:
        order = {position: i for i, position in enumerate(line)}
        selected.extend(sorted((p for p in players if p['position'] in order), key=lambda p: order[p['position']]))
        if count is not None and len(selected) >= count:
            # A number alone cannot distinguish two players in the same line.
            return selected if len(selected) == count else None
    return selected if count is None else None


def describe_lineup(snapshot: dict, message: str, requested_traits: set[int]) -> tuple[str, list[dict]]:
    formation = snapshot.get('formation') or '미확인'
    requested_formation = parse_formation(message)
    text = normalized(message)
    if requested_formation and requested_formation != parse_formation(formation):
        return (f'연결한 공개 피드는 {formation}입니다. {requested_formation}에서의 적용 인원은 '
                f'{requested_formation}으로 저장한 피드를 연결하면 확인할 수 있어요.'), []
    if re.search(r'(?:다른|새로운|타팀|새)(?:팀컬러|팀캐미|스쿼드|팀)', text) and not re.search(r'현재|지금|내스쿼드', text):
        return ('현재는 연결한 공개 피드에서 적용 팀컬러와 선수 특성을 확인할 수 있어요. '
                '다른 팀컬러끼리 비교하려면 각 팀컬러의 선수 구성과 적용 인원 데이터가 필요합니다.'), []

    starters = [p for p in snapshot.get('players', []) if p.get('lineup_role') == 'starter']
    count = _FRONT_COUNT.search(message)
    is_front = bool(count or re.search(r'공격진|전방|위쪽|앞쪽', text))
    selected = _front_players(starters, int(count[1]) if count else None) if is_front else starters
    if not selected:
        return (f'{formation} 피드에서 요청한 선발 자리를 특정하기 어렵습니다. '
                '공격진 전체처럼 범위를 지정하거나 확인할 포메이션으로 저장한 피드를 연결해주세요.'), []

    positions = '·'.join(p['position'] or '포지션 미확인' for p in selected)
    heading = f'연결한 {formation} 피드 · {"공격진" if is_front else "선발"} {len(selected)}명 ({positions})'
    colors = []
    for color in snapshot.get('team_colors') or []:
        if color['category'] not in ('affiliation', 'feature'):
            continue
        if color.get('member_ids') is None:
            colors.append(f"• {color['name']} {color['level']}단계 · 포지션별 적용 명단 미확인")
            continue
        members = set(color['member_ids'])
        covered = [p for p in selected if p['sp_id'] in members]
        if not covered:
            continue
        effects = ' · '.join(f"{effect['type']} +{effect['value']}" for effect in color.get('effects') or [])
        missed = [p['name'] for p in selected if p['sp_id'] not in members]
        color_line = f"• {color['name']} {color['level']}단계 · {len(covered)}/{len(selected)}명"
        if effects:
            color_line += f' · {effects}'
        if missed:
            color_line += f' · 미적용 {", ".join(missed)}'
        colors.append(color_line)

    checks = [(p, *_player_traits(p)) for p in selected]
    display_codes = requested_traits or set().union(*(codes for _, codes, _ in checks))
    traits = []
    for code in sorted(display_codes, key=trait_name):
        holders = [p['name'] for p, codes, _ in checks if code in codes]
        unknown = [p['name'] for p, codes, complete in checks if code not in codes and not complete]
        row = f'• {trait_name(code)} {len(holders)}/{len(selected)}명 확인'
        if holders:
            row += f' · {", ".join(holders)}'
        if unknown:
            row += f' · 확인 불가 {", ".join(unknown)}'
        traits.append(row)

    paragraphs = [heading, '적용 팀컬러\n' + ('\n'.join(colors) or '이 선수들에게 적용된 소속·특성 팀컬러를 확인하지 못했습니다.'),
                  '선수 특성 · 카드 기본 특성과 피드 장착 특성\n' + ('\n'.join(traits) or '확인된 금색 특성이 없습니다.')]
    if requested_traits and any(codes & requested_traits for _, codes, _ in checks) and colors:
        paragraphs.append('이 구성에서 팀컬러의 능력치 보너스와 각 선수의 특성을 함께 활용할 수 있어요.')
    source_url = snapshot.get('source_url')
    sources = [{'title': '연결된 공식 스쿼드 피드', 'url': source_url}] if source_url else []
    return '\n\n'.join(paragraphs), sources
