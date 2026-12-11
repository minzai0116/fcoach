from __future__ import annotations

import re

from app.services.player_datacenter import COACH_HELPER_URL, acquired_trait_usage, card_ability
from app.services.scout_card_compare import ROLE_SLOTS, role_for_question, single_card_ref
from app.services.scout_notices import TRAIT_NAMES, normalized, retrieve_notices, trait_name


# 각 특성의 발동·효과와 활용 상황을 공식 공지 기준으로 관리한다.
_TRAITS = {
    50: ('발리 마무리', '뜬 공을 바로 차는 상황에서 발리슛 동작이 더 잘 나와요. 수비가 붙으면 발동이 제한될 수 있어요.', 5511),
    51: ('크로스·컷백 받기', '측면의 크로스나 컷백이 자신을 향하면 순간 가속해 공을 받아 마무리하기 좋아요.', 5440),
    52: ('뒷공간 침투', '최종 수비 라인 근처에서 온사이드를 유지하려는 움직임을 보이고, 라인 뒤 스루패스를 쫓을 때 순간 가속해요.', 6056),
    53: ('측후방 스탠딩 태클', '상대 옆이나 뒤에서 스탠딩 태클을 시도할 때 태클 범위가 넓어져요.', 5440),
    54: ('공을 잃은 뒤 복귀', '공을 잃은 뒤 10초 안에 자기 골문 쪽으로 전력 질주하면 가속해 수비 복귀를 도와요.', 5440),
    55: ('후반 체력 유지', '상시 적용돼요. 체력 감소에 따른 능력치 페널티를 없애고 단기·장기 스태미너 페널티를 줄여요. 적용 중인 내 선수의 체력 게이지는 민트색이에요. GK에게는 적용되지 않아요.', 6286),
    56: ('밀착 몸싸움', '밀고 당기는 경합 때 상대의 속도를 낮추고 킥 정확도에 영향을 줘요.', 6056),
    57: ('GK 돌진', '골키퍼가 돌진할 때 가속해 상대에게 빨리 접근하고 슛 각도를 좁히는 데 도움이 돼요.', 5511),
    59: ('로빙 스루패스 전개', '동료가 공격 방향으로 침투할 때 낮고 빠른 백스핀 로빙 스루패스를 보내는 데 유리해요.', 5769),
    60: ('GK 크로스 대응', '상대가 크로스나 프리킥 로빙 패스를 시도할 때 골키퍼가 먼저 위치를 잡도록 도와요.', 5769),
    62: ('슈팅 차단', '상대 슈팅 순간에 궤적을 읽고 적극적으로 블록해요. 가로채기 능력치가 효과에 영향을 줘요.', 5769),
    63: ('공을 몰고 직접 돌파', '걷기·느린 드리블·컨트롤드 스프린트에서 세 번 터치한 뒤 전력 질주나 녹온으로 바꾸면 순간 가속해요.', 6286),
    64: ('공중볼 경합', '공중볼을 두고 몸싸움을 벌일 때 유리하고, 경합 헤더슛의 정확도를 높여요. 상대도 타이탄이면 효과가 상쇄돼요.', 6056),
    65: ('개인기로 탈압박', '전용 스텝 오버 계열 개인기를 열어 주고, 기존 일부 개인기 동작도 강화해요.', 6080),
    66: ('박스 근처 낮은 논스톱 슛', '박스 라인 근처에서 정면이나 측면으로 굴러오는 공을 바로 슈팅하면 낮고 빠른 궤적이 나와요.', 6080),
    67: ('자키로 간격 조절', '공을 가진 상대 가까이에서 패스트 자키 동작이 안정되고, 슬로우 자키 뒤 전력 질주로 바꿀 때 가속해요.', 6080),
    68: ('GK 박스 밖 슈팅 대응', '상대가 박스 밖에서 슛을 하면 GK가 궤적을 예측해 유리한 위치로 움직여요. GK 위치 선정 능력치에 따라 효과가 달라요.', 6080),
}
_TRAIT_SOURCES = {
    5440: '넥슨 2025 여름 신규 특성 안내',
    5511: '넥슨 2025 8월 신규 특성·장착 안내',
    5769: '넥슨 2026 1월 신규 특성 안내',
    6056: '넥슨 2026 6월 신규 특성 조정',
    6080: '넥슨 6월 25일 신규 특성 안내',
    6286: '넥슨 9월 신규 특성 조정',
}
_TRAIT_TERMS = {
    **{term: (code,) for term, code in TRAIT_NAMES.items()},
    '트릭': (65,), '라브': (52,), '와태': (53,), '아크로': (50,), '빠반': (57,),
    '키퍼빠른반응': (57,), '키퍼공중볼장악': (60,), '데드아이': (68,), '키퍼데드아이': (68,),
    '프레': (67,), '체이': (54,), '프파': (67, 56), '프와': (67, 53),
}
_TRAIT_TOKEN = re.compile('|'.join(map(re.escape, sorted(_TRAIT_TERMS, key=len, reverse=True))))
_TRAIT_PAIR = re.compile(r'(?<=@)(?:이랑|랑|versus|vs|하고|대비|대|와|과|보다|아니면|또는)(?=@)')
_TRAIT_FIXED = re.compile(r'@(?:은|는)?(?:고정|공통|달고|끼고)')
_TRAIT_WORDS = re.compile(
    r'@|두조합|신규특성|특성조합|발동조건|비교했을때|비교하면|비교해줘|비교해주|차이점|어떤게|'
    r'뭐가|뭐를|뭘|뭐야|왜|언제|어떻게|얼마나|발동|적용|효과|설명|각각|정리|비교|차이|추천|알려|'
    r'나을까|나은가|나아|낫지|낫나요|낫나|낫다|나을|좋나요|좋을까|좋아|어때|'
    r'쓸만해|쓸거야|써볼만해|쓸까|쓰면|쓰는게|쓰는|쓰기|쓸때|쓰려면|장착하면|장착|붙이면|'
    r'후반|체력|스태미너|게이지|왼쪽윙|오른쪽윙|공격수|수비수|골키퍼|센터백|풀백|윙백|'
    r'공미|중미|수미|원톱|투톱|키퍼|윙|cdm|cam|gk|st|cf|cb|lb|rb|lw|rw|cm|'
    r'처음|오늘|요즘|지금|그럼|그러면|이번엔|나는|내가|이거|둘다|하나|같이|그냥|'
    r'크로스|컷백|스프린트|돌파|개인기|침투|수비복귀|복귀|경합|수비|기준|조합|고정|공통|둘|대해서|모두|'
    r'좋|쓸|달고|끼고|달아|해주|해줘|줘|더|요|좀|가|는|은|이랑|랑|하고|와|과|대|보다|'
    r'versus|vs|아니면|또는|부터|까지|중에|중|으로|로|에서|에|를|을|이|도|만|특성|시'
)
_TRAIT_CATALOG = re.compile(
    r'^(?:fc온라인)?(?:신규|금색)?특성(?:17개|17종|전부|모두|전체|종류|목록|정리|효과|설명|해줘|알려줘|좀|요)+$'
)

_ROLE_OPTIONS = {
    'wide': (63, 55, 51), 'striker': (52, 50, 55), 'middle': (55,), 'defence': (56, 55), 'keeper': (60,),
}


def trait_addition_question(message: str, traits: set[int]) -> bool:
    text = normalized(message)
    return bool((traits or '특성' in text) and re.search(r'추가|장착|달아|달면|붙여|붙일', text)
                and re.search(r'추천|어떤|뭘|뭐|좋을|좋아|나을', text) and not re.search(r'\bvs\b', message, re.I))


def trait_question_answer(message: str) -> dict | None:
    text = normalized(re.sub(r'[/↔]', ' vs ', message))
    if _TRAIT_CATALOG.fullmatch(text):
        lines = [f'• {trait_name(code)} · {effect}' for code, (_, effect, _) in _TRAITS.items()]
        return {'answer': f'신규 특성 {len(_TRAITS)}종\n' + '\n'.join(lines), 'sources': _trait_sources(_TRAITS)}
    if re.search(r'패치|업데이트|버프|너프|상향|하향|조정', text):
        return None

    groups = []

    def mask(match: re.Match[str]) -> str:
        group = _TRAIT_TERMS[match[0]]
        groups.extend(group)
        return '@' * len(group)

    # 특성명을 가린 뒤 남은 표현을 확인해 선수·시즌이 들어간 질문은 카드 비교에 맡긴다.
    masked = _TRAIT_TOKEN.sub(mask, text)
    if not groups or _TRAIT_WORDS.sub('', masked):
        return None
    codes = list(dict.fromkeys(groups))
    notices = retrieve_notices(set(codes))
    lines = []
    patch_codes = set(codes) if len(codes) == 1 else set()
    if separator := _TRAIT_PAIR.search(masked):
        prefix = masked[:separator.start()]
        boundary = prefix.count('@')
        left, right = groups[:boundary], groups[boundary:]
        if fixed := _TRAIT_FIXED.search(prefix):
            right.insert(0, groups[prefix[:fixed.start()].count('@')])
        for group in (left, right):
            unique = dict.fromkeys(group)
            title = ' + '.join(trait_name(code) for code in unique)
            use = ' · '.join(_TRAITS[code][0] for code in unique)
            lines.append(f'{title} · {use}')
        lines.append('')
        patch_codes.update(set(left) & set(right))
    lines.extend(f'• {trait_name(code)} · {_TRAITS[code][1]}' for code in codes)
    if notice := next((item for item in notices if item['code'] in patch_codes), None):
        lines.extend(('', f"{notice['date']} 적용 · {notice['summary']}"))
    if len(codes) > 1:
        lines.extend(('', '같은 선수에게 두 특성을 쓰려면 카드의 고유 특성과 추가 슬롯을 확인하세요.'))
    return {'answer': '\n'.join(lines), 'sources': _trait_sources(codes, notices)}


def _trait_sources(codes, notices=()) -> list[dict]:
    sources = [{'title': _TRAIT_SOURCES[article],
                'url': f'https://fconline.nexon.com/news/notice/view?n4ArticleSN={article}'}
               for article in dict.fromkeys(_TRAITS[code][2] for code in codes)]
    return list({source['url']: source for source in (*notices, *sources)}.values())


def defensive_trait_advice(message: str) -> dict | None:
    text = normalized(message)
    if not re.search(r'특성(?:추천|뭐|어떤|뭘)|(?:추천|뭐|어떤|뭘).{0,5}특성', text) or re.search(
            r'훈련|팀컬러|팀캐미|팀추천|스쿼드|\d+(?:억|조)|\d+(?:카|강)|금카|\bvs\b', message, re.I):
        return None
    fullback = re.search(r'풀백|윙백|\b(?:LB|RB|LWB|RWB)\b', message, re.I)
    centerback = re.search(r'센터백|센백|\b(?:CB|LCB|RCB)\b', message, re.I)
    if not (fullback or centerback):
        return None
    lines = []
    if fullback:
        lines.append('풀백은 오버래핑 뒤 복귀가 잦다면 2개의 심장, 측면에서 공을 가진 상대와 밀고 당기기 경합을 자주 하면 파이터를 먼저 보세요.')
    if centerback:
        lines.append('센터백은 박스 근처 몸싸움이나 밀고 당기기 경합이 많다면 파이터, 넓은 공간을 커버하면서 후반 복귀가 자주 끊기면 2개의 심장이 후보예요.')
    lines.append('어떤 카드에 장착할지 선수 이름과 시즌·강화를 알려주면 고유 특성과 추가 슬롯을 확인해 좁혀드릴게요.')
    notices = {notice['url']: {key: notice[key] for key in ('title', 'url', 'date')}
               for notice in retrieve_notices({55, 56})}
    return {'answer': '\n\n'.join(lines), 'sources': list(notices.values())}


def advise_trait(message: str, traits: set[int]) -> dict:
    refs = single_card_ref(message)
    if not refs:
        return {'answer': '어떤 카드에 장착할지 시즌·선수명·강화를 알려주세요. “SPT 비니시우스 금카에 트릭스터 외에 뭘 추가할까?”처럼 입력할 수 있어요.',
                'sources': []}
    sp_id, grade = refs
    ability = card_ability(sp_id, grade)
    label = f"{ability['season_code']} {ability['name']} {grade}강"
    if grade < 8:
        return {'answer': f'{label}은 신규 특성 추가 장착이 가능한 8강에 아직 도달하지 않았어요.', 'sources': []}
    intrinsic = {trait['code'] for trait in ability['gold_traits']}
    already_added = traits - intrinsic
    owned = ', '.join(trait_name(code) for code in sorted(intrinsic))
    if already_added:
        selected = ', '.join(trait_name(code) for code in sorted(already_added))
        return {'answer': (f'{label}의 고유 신규 특성은 {owned or "확인된 항목 없음"}이에요. '
                           f'{selected}를 추가 슬롯에 쓰면 신규 특성 슬롯 한 칸을 사용해요. 다른 신규 특성은 그 자리를 바꿔서 사용할 수 있어요.'),
                'sources': []}
    positions = ability.get('positions', {})
    main_position = max(positions, key=positions.__getitem__) if positions else None
    role = role_for_question(message) or next((role for role, slots in ROLE_SLOTS.items() if main_position in slots), None)
    if role is None:
        return {'answer': f'{label}을 어느 포지션에서 쓰는지 알려주면 역할에 맞춰 추가 특성을 비교할 수 있어요.', 'sources': []}
    if main_position == 'GK':
        role = 'keeper'
    options = list(_ROLE_OPTIONS[role])
    text = normalized(message)
    if role != 'keeper':
        for code, pattern in ((55, r'후반|체력|스태미너'), (51, r'컷백|크로스'), (52, r'침투|뒷공간')):
            if re.search(pattern, text):
                options.insert(0, code)
                break
    available = [code for code in dict.fromkeys(options) if code not in intrinsic][:2]
    if not available:
        return {'answer': f'{label}의 고유 특성이 이미 이 역할에 맞아요. 자주 쓰는 플레이를 알려주면 추가 슬롯에 쓸 특성을 좁힐 수 있어요.',
                'sources': []}
    setup = (f'{label}에는 {owned} 특성이 기본으로 붙어 있어요. 추가 슬롯 한 칸은 자주 쓰는 플레이에 맞춰 고르면 돼요.'
             if owned else f'{label}은 추가 슬롯 한 칸에 신규 특성을 달 수 있어요.')
    notices = {notice['url']: {key: notice[key] for key in ('title', 'url', 'date')}
               for notice in retrieve_notices(set(available))}
    usage = acquired_trait_usage(sp_id)
    return {'answer': '\n\n'.join([setup, *(f'{trait_name(code)} · {_TRAITS[code][1]}' for code in available)]),
            'sources': list(notices.values()),
            'trait_usage': {**usage, 'source_url': COACH_HELPER_URL,
                            'traits': [{**trait, 'label': trait_name(trait['code'])} for trait in usage['traits']]}
            if usage else None}
