from __future__ import annotations

import re

from app.services.player_datacenter import COACH_HELPER_URL, acquired_trait_usage, card_ability
from app.services.scout_card_compare import ROLE_SLOTS, role_for_question, single_card_ref
from app.services.scout_notices import mentioned_traits, normalized, retrieve_notices, trait_name


_USE = {
    63: '개인기로 수비를 벗긴 뒤 빈 공간으로 치고 달리는 편이면 스피드스터가 잘 맞아요.',
    55: '후반에 체력이 떨어져 돌파나 수비 복귀가 자주 끊긴다면 2개의 심장을 고려해 보세요.',
    51: '크로스나 컷백을 받아 마무리하는 역할이라면 크로스 포쳐를 써 보세요.',
    52: '스루패스에 맞춰 수비 뒷공간으로 뛰는 움직임이 많다면 라인 브레이커가 잘 맞아요.',
    50: '뜬 공을 발리슛으로 마무리하는 장면이 많다면 아크로바틱 피니셔도 어울려요.',
    56: '수비에서 밀고 당기기 경합을 자주 쓴다면 파이터를 고려해 보세요.',
    60: '상대 크로스에 대응하는 게 고민이라면 GK 공중볼 장악을 고려해 보세요.',
}
_ROLE_OPTIONS = {
    'wide': (63, 55, 51), 'striker': (52, 50, 55), 'middle': (55,), 'defence': (56, 55), 'keeper': (60,),
}


def second_heart_answer(message: str) -> dict | None:
    text = normalized(message)
    if (not re.search(r'두심|2개의심장|두개의심장', text) or not re.search(r'효과|체력|스태미너|게이지', text)
            or re.search(r'패치|너프|버프|스스|스피드스터|추천|달아|장착하면좋|비교|\bvs\b', message, re.I)):
        return None
    return {'answer': '2개의 심장을 가진 선수는 스태미너 감소에 따른 능력치 페널티가 제거되고, '
                      '단기·장기 스태미너 페널티가 줄어요. 내 선수에게 적용 중이면 체력 게이지가 민트색으로 보여요. '
                      '전력 질주나 경합에서 체력 관리가 고민일 때 비교할 만한 특성이에요.',
            'sources': retrieve_notices({55})}


def trait_addition_question(message: str, traits: set[int]) -> bool:
    text = normalized(message)
    return bool((traits or '특성' in text) and re.search(r'추가|장착|달아|달면|붙여|붙일', text)
                and re.search(r'추천|어떤|뭘|뭐|좋을|좋아|나을', text) and not re.search(r'\bvs\b', message, re.I))


def defensive_trait_comparison(message: str) -> dict | None:
    if '프레데터' not in message or not re.search(r'비교|고정|vs|뭐가|나아|차이', normalized(message)):
        return None
    if not {53, 56, 67} <= mentioned_traits(message):
        return None
    return {
        'answer': '프레데터를 공통으로 두면, 두 번째 특성은 공을 뺏는 방식에 맞춰 고르면 돼요.\n\n'
                  '• 프파(프레데터 + 파이터) · 상대와 붙어 밀고 당기는 경합으로 공을 뺏는 편이면 파이터가 어울려요.\n'
                  '• 프와(프레데터 + 와일드 태클러) · 상대 옆이나 뒤에서 스탠딩 태클을 자주 시도하면 와일드 태클러가 어울려요.\n\n'
                  '12월 10일 PC 패치에서는 두 조합에 공통인 프레데터가 조정됐어요. '
                  '패스트 자키 방향 전환 때 밀림이 줄었고, 슬로우 자키 뒤 전력 질주의 가속 효과가 커졌어요. '
                  '두 특성을 같이 쓰려면 선수 카드의 고유 특성과 추가 장착 슬롯을 확인하세요.',
        'sources': [*retrieve_notices({56, 67}), {'title': '넥슨 신규 특성 안내',
                     'url': 'https://fconline.nexon.com/news/notice/view?n4ArticleSN=5440'}],
    }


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
    return {'answer': '\n\n'.join([setup, *(_USE[code] for code in available)]),
            'sources': list(notices.values()),
            'trait_usage': {**usage, 'source_url': COACH_HELPER_URL,
                            'traits': [{**trait, 'label': trait_name(trait['code'])} for trait in usage['traits']]}
            if usage else None}
