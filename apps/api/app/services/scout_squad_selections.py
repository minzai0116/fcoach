"""Apply named-player inclusion, exclusion, and exact-card locks in message order."""

import re

from app.services.scout_group_compare import _names


_CHOICE = re.compile(
    r'(?P<release>고정\s*(?:해제|취소))|'
    r'(?P<exclude>안\s*(?:쓰(?:고|는|면서)?|써(?:줘|서|도)?|쓸|넣(?:고|는|을|어)?|(?:사용|기용)(?:하고|하는|할|해)?)|'
    r'(?:쓰|넣)지\s*(?:말(?:고|아줘|아)?|않(?:고|는|아)?|마)|'
    r'(?:사용|기용)하지\s*(?:말(?:고|아줘|아)?|않(?:고|는|아)?|마)|제외(?:해줘|해서|하고|해|한|할)?|'
    r'빼(?:고|줘|서|는|줄)|말고|대신|없이)|'
    r'(?P<pin>고정|그대로\s*(?:써|두|유지)|꼭\s*(?:써|넣))|'
    r'(?P<include>쓰(?:는|고|면서)|써(?:줘|서|도)?|쓸|사용(?:중|하는|할|하고|해)|'
    r'기용(?:하는|할|하고)|포함(?:해서|해줘|하고|해|한|할)?|넣(?:어(?:줘|서)?|고|는|을)|중심으로)'
)
_POSITION = re.compile(r'(?<![a-z])([a-z]{2,3})(?:자리)?(?:에|로)\s*(?![a-z])', re.I)
_PARTS = re.compile(r'[,+·;]|(?:이랑|랑|하고|와|과)\s+')


def selection_request(message: str) -> bool:
    return bool(_CHOICE.search(message))


def player_selections(message: str, pins: list[dict], excluded: list[dict], board: dict | None,
                      catalog: dict[int, str], seasons: dict) -> tuple[list[dict], list[dict], str | None]:
    active = {pin['player']: dict(pin) for pin in pins}
    omitted = {item['player']: item for item in excluded}
    start, last = 0, None

    def apply(clause: str, action: str) -> str | None:
        specs = []
        for piece in _PARTS.split(clause):
            # Split clauses first so particles inside names such as 과르디올라 stay intact.
            piece = re.sub(r'(이랑|랑|하고|와|과)(?=[가-힣])', r'\1 ', piece)
            slot = pos[1].upper() if (pos := _POSITION.search(piece)) else None
            specs.extend((spec, slot) for spec in _names(piece, catalog, seasons))
        if not specs and action in ('pin', 'release'):
            names = ', '.join(pin['name'] for pin in active.values())
            return f'어느 선수의 고정을 바꿀까요? 현재 고정 선수는 {names}예요.' if names else '고정할 선수 이름을 알려주세요.'
        for spec, slot in specs:
            player = spec.ids[0] % 1_000_000
            if action in ('release', 'exclude'):
                active.pop(player, None)
                if action == 'exclude':
                    omitted[player] = {'player': player, 'name': spec.name}
                continue
            if spec.grade is not None and not 8 <= spec.grade <= 11:
                return '현재 스쿼드 시세는 8~11강을 지원해요. 이 범위에서 사용할 강화를 알려주세요.'
            classes = sorted({sp_id // 1_000_000 for sp_id in spec.ids}) if spec.explicit else []
            on_board = next((card for row in (board or {}).get('rows', []) for card in row
                             if card.get('sp_id') and card['sp_id'] % 1_000_000 == player
                             and (not classes or card['sp_id'] // 1_000_000 in classes)
                             and (not spec.grade or spec.grade == card['grade'])), None) if action == 'pin' else None
            active[player] = ({'name': on_board['name'], 'player': player, 'sp_id': on_board['sp_id'], 'grade': on_board['grade']}
                              if on_board else {'name': spec.name, 'player': player,
                                                'sp_id': spec.ids[0] if spec.explicit and len(spec.ids) == 1 else None,
                                                'grade': spec.grade, 'classes': classes})
            if action == 'include':
                active[player]['flexible_card'] = True
            if slot:
                active[player]['slot'] = slot
            omitted.pop(player, None)
        return None

    for match in _CHOICE.finditer(message):
        clause = re.split(r'[.!?]|(?:해줘|하고는|한\s*뒤)\s+', message[start:match.start()])[-1]
        if error := apply(clause, match.lastgroup):
            return pins, excluded, error
        start, last = match.end(), match
    if last and last.lastgroup == 'exclude' and re.search(r'말고|대신|빼고|없이|안.*고|않고', last[0]):
        if error := apply(message[start:], 'include'):
            return pins, excluded, error
    if len(active) > 11:
        return pins, excluded, '선발 11명 안에 포함할 선수는 최대 11명까지 지정할 수 있어요.'
    return list(active.values()), list(omitted.values()), None
