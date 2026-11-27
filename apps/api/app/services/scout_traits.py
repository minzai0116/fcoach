from __future__ import annotations

import re

from app.services.player_datacenter import COACH_HELPER_URL, acquired_trait_usage, card_ability
from app.services.scout_card_compare import ROLE_SLOTS, role_for_question, single_card_ref
from app.services.scout_notices import normalized, retrieve_notices, trait_name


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


def trait_addition_question(message: str, traits: set[int]) -> bool:
    text = normalized(message)
    return bool((traits or '특성' in text) and re.search(r'추가|장착|달아|달면|붙여|붙일', text)
                and re.search(r'추천|어떤|뭘|뭐|좋을|좋아|나을', text) and not re.search(r'\bvs\b', message, re.I))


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
