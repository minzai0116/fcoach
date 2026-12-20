"""Choose role-appropriate alternatives without inventing usage statistics."""

import re

from app.services.feed_features import labels
from app.services.scout_game_guide import training_guide_topics
from app.services.scout_notices import mentioned_traits, normalized, trait_name
from app.services.scout_traits import _TRAITS, _trait_sources


_DECISION = re.compile(r'필수|꼭|빼|제외|말고|대신|없어도|안쓰|안써|안달|안끼|안껴|유지|넣|고정|조합|추천|어떤데|어때')
_DROP = re.compile(r'빼|제외|말고|대신|없어도|안쓰|안써|안달|안끼|안껴')
_KEEP = re.compile(r'유지|넣|고정|다시쓰|다시써')
_FALLBACKS = {
    'DM': (12, 13, 44, 49, 34, 35, 38), 'CM': (12, 35, 38, 30, 2, 44),
    'CAM': (30, 41, 2, 38, 6, 12), 'CB': (12, 13, 44, 34, 15, 36),
    'FB': (12, 13, 44, 34, 19, 36), 'WING': (30, 28, 42, 19, 12, 33),
    'ST': (28, 30, 42, 12, 0, 41, 46), 'GK': (1, 3, 7, 5, 9, 26),
}
_FOCUS = {'defence': (13, 44, 49, 34, 12), 'pass': (38, 35, 23, 21, 12),
          'shoot': (2, 6, 0, 42, 41), 'cross': (19, 17, 18), 'run': (28, 29, 30, 33)}
_GK = {1, 3, 5, 7, 9, 26}
_DF_ONLY = {36, 50, 51}
_MF_DF_ONLY = {35}


def role_group(position: str) -> str:
    if position in ('CDM', 'LDM', 'RDM', 'DM'):
        return 'DM'
    if position in ('CB', 'LCB', 'RCB', 'CENTER_BACK', 'SW'):
        return 'CB'
    if position in ('LB', 'RB', 'LWB', 'RWB', 'FB'):
        return 'FB'
    if position in ('ST', 'LS', 'RS', 'CF', 'LF', 'RF', 'STRIKER'):
        return 'ST'
    if position in ('LW', 'RW', 'LM', 'RM', 'WING'):
        return 'WING'
    if position in ('CAM', 'LAM', 'RAM'):
        return 'CAM'
    return 'GK' if position == 'GK' else 'CM'


def choice_request(message: str) -> dict | None:
    text = normalized(message)
    names = {normalized(name): int(code) for code, name in labels()['training'].items()}
    codes = list(dict.fromkeys(names[normalized(name)] for name in training_guide_topics(message)
                               if normalized(name) in names))
    kind = 'training'
    if not codes:
        codes = sorted(mentioned_traits(message).intersection(_TRAITS))
        kind = 'traits'
    if not codes or not _DECISION.search(text):
        return None
    action = 'exclude' if _DROP.search(text) else 'include' if _KEEP.search(text) else 'essential'
    return {'codes': codes, 'action': action, 'kind': kind}


def legal_training(code: int, position: str) -> bool:
    role = role_group(position)
    return ((code in _GK) if role == 'GK' else
            code not in _GK and (code not in _DF_ONLY or role in ('CB', 'FB'))
            and (code not in _MF_DF_ONLY or role in ('DM', 'CM', 'CAM', 'CB', 'FB')))


def alternative(position: str, focus: str | None, request: dict, usage: dict | None) -> tuple[list[int], dict | None]:
    role = role_group(position)
    excluded = set(request.get('excluded', ())) | set(request.get('questioned', ()))
    included = set(request.get('included', ()))
    preferred = list(dict.fromkeys((*_FOCUS.get(focus, ()), *_FALLBACKS[role])))
    preferred = [code for code in preferred if legal_training(code, position) and code not in excluded]
    official = [row for row in (usage or {}).get('combinations', ())
                if not excluded.intersection(row['codes']) and included.issubset(row['codes'])
                and all(legal_training(code, position) for code in row['codes'])]
    best = max(official, key=lambda row: (sum(code in preferred[:4] for code in row['codes']), -row['rank']), default=None)
    if best and sum(code in preferred[:4] for code in best['codes']) >= 2:
        return best['codes'], best
    codes = list(dict.fromkeys((*sorted(included), *preferred)))[:3]
    return codes, None


def choice_intro(request: dict) -> str:
    names = labels()['training']
    position = {'DM': '수미', 'CENTER_BACK': '센터백', 'STRIKER': '공격수', 'WING': '윙'}.get(request['position'], request['position'])
    if request.get('questioned'):
        title = ' + '.join(names[str(code)] for code in request['questioned'])
        return (f"{position}에서 {title}이 모든 플레이에 필수인 것은 아니에요. "
                '몸싸움으로 공을 지키거나 직접 경합을 많이 하면 능숙한 몸 싸움을 유지하고, '
                '태클·수비 복귀·빠른 패스 연결이 중심이면 그 역할을 보완하는 조합으로 바꿀 수 있어요.'
                if 12 in request['questioned'] else
                f"{position}에서 {title}은 자주 쓰는 조작과 역할에 맞춰 고르면 돼요. 해당 특성을 빼는 대안도 함께 볼게요.")
    if request.get('excluded'):
        title = ' + '.join(names[str(code)] for code in request['excluded'])
        detail = (' 퍼스트 터치 조작 뒤의 이동 보완 대신 수비 경합·복귀나 패스 연결에 슬롯을 쓰는 방향이에요. 해당 조작을 거의 쓰지 않는다면 대안이 될 수 있어요.'
                  if 30 in request['excluded'] and role_group(request['position']) in ('DM', 'CM', 'CB', 'FB') else '')
        return f"{position} 기준으로 {title}을 제외하고 다시 골랐어요." + detail
    return ''


def gold_advice(position: str, focus: str | None, intrinsic: list[dict] | None = None,
                grade: int | None = None, request: dict | None = None) -> tuple[str, list[dict]]:
    role = role_group(position)
    if role == 'GK':
        codes = (57, 60) if focus != 'shoot' else (68, 60)
    elif role == 'ST':
        codes = (51, 64) if focus == 'cross' else (52, 63)
    elif role == 'WING':
        codes = (55, 63)
    elif role == 'CB':
        codes = (67, 56)
    elif role == 'FB':
        codes = (55, 54)
    elif role in ('DM', 'CM'):
        codes = (55, 56) if focus == 'pass' else (55, 53)
    else:
        codes = (55, 65) if focus == 'pass' else (52, 63)
    request = request or {}
    excluded = set(request.get('excluded_traits', ())) | set(request.get('questioned_traits', ()))
    included = list(request.get('included_traits', ()))
    keeper = {57, 60, 68}
    if len(included) > 2 or any((code in keeper) != (role == 'GK') for code in included):
        return '신규 특성 · 이 포지션에 적용할 수 있는 두 특성으로 고정 조건을 좁혀주세요.', []
    pool = (57, 60, 68) if role == 'GK' else (
        (52, 63, 51, 64, 65, 66, 55) if role in ('ST', 'WING', 'CAM') else
        (55, 53, 67, 56, 54, 62, 64, 59))
    choices = [code for code in dict.fromkeys((*included, *codes, *pool)) if code not in excluded]
    codes = tuple(choices[:2])
    if len(codes) < 2:
        return '신규 특성 · 제외 조건 안에서 두 특성을 찾지 못했어요. 다시 허용할 특성을 하나 알려주세요.', []
    if intrinsic is not None:
        owned = {row['code'] for row in intrinsic}
        if grade is not None and grade < 8:
            return '신규 특성 · 이 카드는 8강 미만이어서 추가 장착을 전제로 추천하지 않아요.', []
        if not owned:
            return '신규 특성 · 고유 신규 특성이 없어 추가 슬롯 한 칸만으로 두 특성을 완성할 수는 없어요.', []
        if owned.intersection(excluded):
            title = ' + '.join(trait_name(code) for code in sorted(owned.intersection(excluded)))
            return f'신규 특성 · {title}은 이 카드의 고유 특성이어서 제거할 수 없어요. 해당 특성을 빼려면 다른 카드가 필요해요.', []
        if len(owned | set(included)) > 2:
            return '신규 특성 · 이 카드의 고유 특성과 고정한 특성 두 개를 추가 슬롯 한 칸으로 모두 맞출 수는 없어요.', []
        if len(owned) >= 2:
            codes = tuple(sorted(owned)[:2])
        else:
            preferred = next((code for code in codes if code in owned), min(owned))
            codes = (preferred, next(code for code in choices if code != preferred))
    title = ' + '.join(trait_name(code) for code in codes)
    uses = ' · '.join(_TRAITS[code][0] for code in codes)
    note = ('이미 고유 신규 특성 두 개를 가진 카드예요.' if intrinsic and len(intrinsic) >= 2 else
            '고유 특성 하나를 유지하고 추가 슬롯 한 칸을 채우는 방향이에요.' if intrinsic else
            '선수 카드의 고유 특성에 이 중 하나가 있어야 8강 이상 추가 슬롯 한 칸으로 완성할 수 있어요.')
    return f'신규 특성 방향 · {title}\n{uses}. {note}', _trait_sources(codes)
