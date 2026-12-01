"""Position-specific training-coach recommendations from the official usage chart."""

import re

from app.services.feed_features import labels
from app.services.player_datacenter import COACH_HELPER_URL, POSITIONS, training_coach_usages
from app.services.scout_lineup import parse_formation
from app.services.scout_notices import normalized


_ROLES = {
    'DM': ('CDM', 'LDM', 'RDM'), 'STRIKER': ('ST', 'LS', 'RS', 'CF', 'LF', 'RF'),
    'CENTER_BACK': ('CB', 'LCB', 'RCB'), 'WING': ('LW', 'RW', 'LM', 'RM'),
}
_POSITION = re.compile(r'(?<![A-Za-z0-9])(?:' + '|'.join(POSITIONS) + r')(?![A-Za-z0-9])', re.I)
_POSITION_NAMES = (
    (r'수미|수비형미드필더|볼란치', 'DM'), (r'공미|공격형미드필더', 'CAM'),
    (r'중미|중앙미드필더', 'CM'), (r'센터백|중앙수비수', 'CENTER_BACK'), (r'골키퍼|키퍼', 'GK'),
    (r'우측풀백|오른쪽풀백', 'RB'), (r'좌측풀백|왼쪽풀백', 'LB'),
    (r'원톱|투톱|톱|스트라이커|공격수', 'STRIKER'), (r'윙어|윙포워드|측면공격수', 'WING'),
)
_TRAINING = re.compile(r'훈련(?:코치|특성)|코치(?:조합|추천|픽률)')
_POPULAR = re.compile(r'랭커|상위권|인기|픽률|요즘|최근|많이(?:들)?쓰')
_RECOMMEND = re.compile(r'추천|조합|어떤|뭐|어떻|맞추|써|쓰|달면')
_PERSONAL = re.compile(r'(?:내|제)(?:현재|가쓰는|가하는)?(?:포메이션|전술|스쿼드|피드|플레이|팀|기록)')
_NO_TOPIC = re.compile(
    r'(?:그럼|그러면|그렇다면)?(?:내|제)(?:포메이션(?:이랑|과|및|하고)(?:내|제)?)?전술'
    r'(?:에서는|에서|에선|에맞춰|로|기준으로)(?:어떤조합|뭐가좋아|추천(?:해줘|해주세요)?|어떻게해)?'
)
_UNRELATED = re.compile(r'패치|업데이트|정기점검|(?:카드|선수)(?:끼리|비교|추천|교체|보강)|선수교체|보강|팀컬러|(?:\d|금)(?:강|카)|예산|웹샵')
_FOCUS = (
    ('defence', r'수비(?:위주|우선|중심|복귀|안정|보완|강화)|후방대기|역습(?:을)?막|태클|가로채기|몸싸움|경합'),
    ('pass', r'빌드업|짧은패스|전개|패스(?:위주|우선)|압박탈출|티키타카'),
    ('shoot', r'중거리|감아차기|감차|슈팅|공격가담|마무리'),
    ('cross', r'크로스'),
    ('run', r'침투'),
)
_FOCUS_DETAILS = {
    'defence': ((44, 12, 13, 49, 34, 50, 51), '공을 잃은 뒤 복귀와 수비 경합'),
    'pass': ((30, 35, 38, 37, 23, 21, 22, 20), '첫 터치와 패스 연결'),
    'shoot': ((2, 6, 0, 4, 42, 41), '슈팅 기회 마무리'),
    'cross': ((19, 17, 18), '측면 크로스'),
    'run': ((28, 29, 30), '침투 움직임'),
}
_TRAIT_REASON = {
    12: '몸싸움 경합', 13: '스탠딩 태클', 30: '첫 터치 후 이동',
    38: '세 번째 터치 전 짧은 패스', 44: '공을 잃은 뒤 수비 복귀', 49: '적극적 차단 시 가로채기',
}
_SCOPE = '공식 1대1 슈퍼챔피언스~월드클래스 3 집계'
_OFFICIAL = {'title': '넥슨 훈련코치·특성 도우미', 'url': COACH_HELPER_URL}


def training_request(message: str, previous: dict | None) -> dict | None:
    text = normalized(message)
    if (_UNRELATED.search(text) or re.search(r'\bvs\b', message, re.I)
            or re.search(r'발동|효과|설명|조건|뜻|장착하는(?:법|방법)|장착(?:위치|메뉴)|레벨업|모집', text)):
        return None
    match = _POSITION.search(message)
    position = match[0].upper() if match else next((role for pattern, role in _POSITION_NAMES if re.search(pattern, text)), None)
    focus = next((key for key, pattern in _FOCUS if re.search(pattern, text)), None)
    personal, popular = bool(_PERSONAL.search(text)), bool(_POPULAR.search(text))
    explicit = (_TRAINING.search(text) or position and '코치' in text and 'ai코치' not in text) and _RECOMMEND.search(text)
    if explicit and (position or popular or personal):
        return {'position': position or ((previous or {}).get('position') if personal else None),
                'focus': focus, 'personal': personal}
    position_only = position and (text == position.lower() or any(re.fullmatch(pattern, text) for pattern, _ in _POSITION_NAMES))
    no_topic = _NO_TOPIC.fullmatch(text)
    followup = (no_topic or position_only or (position or focus or personal)
                and (re.match(r'그럼|그러면|그렇다면|이어서', text) or _RECOMMEND.search(text)
                     or re.search(r'(?:은|는|도|에서는|에선|위주로|우선으로)$', text)))
    if previous and followup and not re.search(r'전술(?:설정|자체|을추천)|포메이션(?:을|을좀)?(?:바꿔|추천)|공격진', text):
        return {'position': position or previous.get('position'), 'focus': focus or previous.get('focus'),
                'personal': bool(no_topic or personal or (previous.get('personal', False) and not popular))}
    if no_topic:
        return {'position': None, 'focus': None, 'personal': True, 'clarify_topic': True}
    return None


def _names(codes: list[int]) -> str:
    names = labels()['training']
    return ' + '.join(names[str(code)] for code in codes)


def _coaching_focus(player: dict, team: dict) -> str | None:
    tactics = {row['code']: row['label'] for row in (player.get('personal_tactics') or {}).get('value') or [] if row.get('known')}
    if tactics.get('AS') in ('공격 시 후방 대기', '수비수 사이에 위치') or tactics.get('DB') in ('패스 차단', '대인 수비'):
        return 'defence'
    if tactics.get('AR') == '뒤에서 침투':
        return 'run'
    if team.get('offensive_style_buildup') == '짧은 패스' and player['position'] in (*_ROLES['DM'], 'CM', 'CAM', 'RCM', 'LCM'):
        return 'pass'
    if tactics.get('CC') == '측면에 위치':
        return 'cross'
    return None


def _usage_lines(position: str, usage: dict | None, player: dict | None, team: dict, focus: str | None, limit: int) -> str:
    title = position + (f" {player['name']}" if player else '')
    lines = [title]
    if player:
        current = player.get('training_coach') or {}
        codes = [item['code'] for item in current.get('value') or [] if item.get('known')]
        if codes:
            lines.append('현재 장착 · ' + _names(codes))
        elif current.get('status') == 'unset':
            lines.append('현재 장착 · 없음')
        else:
            lines.append('현재 장착 · 피드에서 확인 안 됨')
        settings = [row['label'] for row in (player.get('personal_tactics') or {}).get('value') or []
                    if row.get('known') and row['code'] in ('AS', 'DP', 'DB', 'AR', 'CC')]
        if settings:
            lines.append('개인 전술 · ' + ' · '.join(settings))

    if not usage:
        lines.append('공식 인기 조합을 지금 확인할 수 없어요.')
        return '\n'.join(lines)

    combos = usage['combinations']
    if not player and not focus:
        lines.extend(f"{row['rank']}위 · {_names(row['codes'])} ({row['ratio']:.2%})" for row in combos[:limit])
    else:
        criteria = _FOCUS_DETAILS.get(focus or _coaching_focus(player, team))
        if criteria:
            preferred, reason = criteria
            best = max(combos, key=lambda row: (sum(code in preferred for code in row['codes']), -row['rank']))
            matches = [code for code in preferred if code in best['codes']]
            if matches:
                lines.append(f"추천 · {_names(best['codes'])} (이 자리 {best['rank']}위 · {best['ratio']:.2%})")
                covered = ', '.join(_TRAIT_REASON[code] for code in matches if code in _TRAIT_REASON)
                lines.append(f'{covered or reason}에 도움이 되는 조합이에요.')
            else:
                lines.append(f"인기 {combos[0]['rank']}위 · {_names(combos[0]['codes'])} ({combos[0]['ratio']:.2%})")
                lines.append(f'이 자리의 공개 상위 조합에서 {reason}에 맞는 특성을 찾지 못했어요.')
        else:
            lines.append(f"시작점 · {_names(combos[0]['codes'])} (이 자리 {combos[0]['rank']}위 · {combos[0]['ratio']:.2%})")
            lines.append('확인된 전술만으로 우선할 역할을 특정하기 어려워, 해당 자리의 인기 조합을 기준으로 골랐어요.')
    return '\n'.join(lines)


def training_answer(request: dict, snapshot: dict | None) -> dict:
    position = request['position']
    def reply(content: str, *sources: dict) -> dict:
        return {'answer': content, 'game_guide': True, 'sources': list(sources)}

    if request.get('clarify_topic'):
        return reply('팀 전술 설정을 추천받고 싶나요, 아니면 특정 자리의 훈련코치 조합이 궁금한가요? 훈련코치라면 “내 수미 훈련코치 추천해줘”처럼 물어볼 수 있어요.')
    if not position:
        return reply('어느 자리의 훈련코치 조합이 궁금하세요? 수미, RDM, 스트라이커처럼 자리를 알려주면 해당 포지션의 기록을 볼 수 있어요.')

    roles = _ROLES.get(position, (position,))
    players = {player['position']: player for player in (snapshot or {}).get('players', [])
               if player.get('lineup_role') == 'starter' and player['position'] in roles}
    team = {row['key']: row['value'] for row in (snapshot or {}).get('team_tactics', []) if row['status'] == 'present'}
    slots = tuple(role for role in roles if role in players) or roles[:1]
    if position in ('DM', 'WING') and not players:
        slots = roles if position == 'DM' else roles[:2]
    usage = training_coach_usages(slots)
    paragraphs = []
    sources = [_OFFICIAL]

    if snapshot and players:
        formation = parse_formation(snapshot.get('formation') or '')
        tactics = [f"{label} {team[key]}" for key, label in (('defensivestyle', '수비'), ('offensive_style_buildup', '빌드업')) if key in team]
        paragraphs.append(' · '.join(['내 선발', formation, *tactics] if formation else ['내 선발', *tactics]))
        if url := snapshot.get('source_url'):
            sources.append({'title': '연결한 공개 스쿼드 피드', 'url': url})
    elif request['personal']:
        paragraphs.append('경기 검색에서 공개 피드를 연결하면 내 포메이션과 전술에 맞춰 추천할 수 있어요.'
                          if snapshot is None else '연결한 피드에서 요청한 선발 자리를 확인할 수 없어, 해당 포지션의 공식 집계를 보여드릴게요.')

    paragraphs.extend(_usage_lines(slot, usage[slot], players.get(slot), team, request['focus'], 1 if index else 3)
                      for index, slot in enumerate(slots))
    dates = {row['updated_at'][:10] for row in usage.values() if row}
    if dates:
        paragraphs.append(f"{_SCOPE} · {', '.join(sorted(dates))} 갱신")
    return reply('\n\n'.join(paragraphs), *sources)
