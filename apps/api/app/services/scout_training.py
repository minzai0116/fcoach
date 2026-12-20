"""Position-specific training-coach recommendations from the official usage chart."""

import re

from app.services.card_catalog import published_gold_traits
from app.services.feed_features import labels
from app.services.player_datacenter import COACH_HELPER_URL, POSITIONS, training_coach_usages
from app.services.scout_lineup import parse_formation
from app.services.scout_notices import normalized
from app.services.scout_training_choices import alternative, choice_intro, choice_request, gold_advice, legal_training


_ROLES = {
    'DM': ('CDM', 'LDM', 'RDM'), 'STRIKER': ('ST', 'LS', 'RS', 'CF', 'LF', 'RF'),
    'CENTER_BACK': ('CB', 'LCB', 'RCB'), 'WING': ('LW', 'RW', 'LM', 'RM'), 'FB': ('LB', 'RB', 'LWB', 'RWB'),
    'CM': ('CM', 'LCM', 'RCM'), 'CAM': ('CAM', 'LAM', 'RAM'),
}
_POSITION = re.compile(r'(?<![A-Za-z0-9])(?:' + '|'.join(POSITIONS) + r')(?![A-Za-z0-9])', re.I)
_POSITION_NAMES = (
    (r'수미|수비형미드필더|볼란치', 'DM'), (r'공미|공격형미드필더', 'CAM'),
    (r'중미|중앙미드필더', 'CM'), (r'센터백|중앙수비수', 'CENTER_BACK'), (r'골키퍼|키퍼', 'GK'),
    (r'우측풀백|오른쪽풀백', 'RB'), (r'좌측풀백|왼쪽풀백', 'LB'),
    (r'풀백|윙백', 'FB'), (r'우측윙|오른쪽윙', 'RW'), (r'좌측윙|왼쪽윙', 'LW'),
    (r'원톱|투톱|톱|스트라이커|공격수', 'STRIKER'), (r'윙|측면공격수', 'WING'),
)
_TRAINING = re.compile(r'훈련(?:코치|특성)|코치(?:조합|추천|픽률)')
_POPULAR = re.compile(r'랭커|상위권|인기|픽률|요즘|최근|많이(?:들)?쓰')
_RECOMMEND = re.compile(r'추천|조합|어떤|뭐|어떻|맞추|써|쓰|달면|알려|골라')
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
            or re.search(r'\d[\d,.]*(?:억|조)|공격진|전방|(?:팀|팀컬러)(?:추천|어디)', text)
            or re.search(r'전술(?:설정|자체|을?추천|짜)|포메이션(?:을)?(?:바꿔|추천)', text)
            or re.search(r'발동|효과|설명|조건|뜻|에대해|장착하는(?:법|방법)|장착(?:위치|메뉴)|레벨업|모집', text)):
        return None
    match = _POSITION.search(message)
    position = match[0].upper() if match else next((role for pattern, role in _POSITION_NAMES if re.search(pattern, text)), None)
    focus = next((key for key, pattern in _FOCUS if re.search(pattern, text)), None)
    personal = bool(_PERSONAL.search(text) or re.search(r'(?:플레이)?스타일에맞|맞춤', text))
    popular = bool(_POPULAR.search(text))
    choice = choice_request(message)
    new_traits = bool(re.search(r'신규특성|신특', text) and '훈련코치' not in text)
    if choice and choice['kind'] == 'traits' and not (previous or new_traits or
            position and re.search(r'필수|고정|빼|말고|대신|없어도|조합', text)):
        choice = None

    def options(request: dict, *, inherit: bool = True) -> dict:
        saved = {key: value for key, value in (previous or {}).items()
                 if key in ('excluded', 'included', 'excluded_traits', 'included_traits', 'kind')} if inherit else {}
        if inherit and not choice:
            saved.update({key: previous[key] for key in ('questioned', 'questioned_traits') if (previous or {}).get(key)})
        result = {**saved, **request}
        if new_traits:
            result['kind'] = 'traits'
        if choice:
            suffix = '_traits' if choice['kind'] == 'traits' else ''
            excluded, included = set(result.get('excluded' + suffix, ())), set(result.get('included' + suffix, ()))
            codes = set(choice['codes'])
            if choice['action'] == 'exclude':
                excluded.update(codes)
                included.difference_update(codes)
            elif choice['action'] == 'include':
                included.update(codes)
                excluded.difference_update(codes)
            else:
                result['questioned' + suffix] = sorted(codes)
            result.update({'excluded' + suffix: sorted(excluded), 'included' + suffix: sorted(included), 'kind': choice['kind']})
        return result

    explicit = (_TRAINING.search(text) or new_traits or position and '코치' in text and 'ai코치' not in text) and _RECOMMEND.search(text)
    if explicit and (position or popular or personal):
        return options({'position': position or ((previous or {}).get('position') or 'ALL' if personal else None),
                        'focus': focus, 'personal': personal}, inherit=personal)
    if choice and (previous or position):
        return options({'position': position or (previous or {}).get('position'),
                        'focus': focus or (previous or {}).get('focus'),
                        'personal': personal or (previous or {}).get('personal', False)})
    position_only = position and (text == position.lower() or any(re.fullmatch(pattern, text) for pattern, _ in _POSITION_NAMES))
    no_topic = _NO_TOPIC.fullmatch(text)
    followup = (no_topic or position_only or new_traits or (position or focus or personal)
                and (re.match(r'그럼|그러면|그렇다면|이어서', text) or _RECOMMEND.search(text)
                     or re.search(r'(?:은|는|도|에서는|에선|위주로|우선으로)$', text)))
    if previous and followup and not re.search(r'전술(?:설정|자체|을추천)|포메이션(?:을|을좀)?(?:바꿔|추천)|공격진', text):
        return options({'position': position or previous.get('position'), 'focus': focus or previous.get('focus'),
                        'personal': bool(no_topic or personal or (previous.get('personal', False) and not popular))})
    if choice:
        return options({'position': position, 'focus': focus, 'personal': personal})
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
    if position == 'GK':
        focus = None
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
        lines.append(_alternative_lines(position, None, {'focus': focus}))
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


def _alternative_lines(slot: str, usage: dict | None, request: dict) -> str:
    included = request.get('included', ())
    if any(not legal_training(code, slot) for code in included):
        return '고정한 훈련코치 중 이 포지션에 적용되지 않는 특성이 있어요. 포지션 전용 조건을 확인해 주세요.'
    if len(included) > 3:
        return '기본 3특성 조합에 고정할 특성은 세 개까지 골라주세요.'
    codes, official = alternative(slot, request['focus'], request, usage)
    if len(codes) < 3:
        return '제외 조건을 만족하는 기본 3특성 조합을 만들지 못했어요. 제외할 특성 중 하나를 다시 허용해주세요.'
    evidence = (f"공식 공개 인기 조합 {official['rank']}위 · {official['ratio']:.2%}" if official else
                '코치 제안 · 공개 인기 조합과 구분')
    reason = ', '.join(_TRAIT_REASON[code] for code in codes if code in _TRAIT_REASON)
    return f'추천 · {_names(codes)}\n{evidence}\n보완할 부분 · {reason or "이 자리의 역할과 자주 쓰는 조작"}'


def training_answer(request: dict, snapshot: dict | None) -> dict:
    position = request['position']
    def reply(content: str, *sources: dict) -> dict:
        return {'answer': content, 'game_guide': True, 'sources': list(sources)}

    if request.get('clarify_topic'):
        return reply('팀 전술 설정을 추천받고 싶나요, 아니면 특정 자리의 훈련코치 조합이 궁금한가요? 훈련코치라면 “내 수미 훈련코치 추천해줘”처럼 물어볼 수 있어요.')
    if not position:
        subject = _names(request.get('questioned') or request.get('excluded') or request.get('included') or [])
        return reply(f'{subject + "을 어느 자리에서 쓸지" if subject else "어느 자리의 조합이 궁금한지"} 알려주세요. '
                     '수미, RDM, 스트라이커처럼 자리를 알려주면 역할에 맞는 대체 조합을 골라드릴게요.')

    roles = tuple(POSITIONS) if position == 'ALL' else _ROLES.get(position, (position,))
    players = {player['position']: player for player in (snapshot or {}).get('players', [])
               if player.get('lineup_role') == 'starter' and player['position'] in roles}
    team = {row['key']: row['value'] for row in (snapshot or {}).get('team_tactics', []) if row['status'] == 'present'}
    slots = tuple(role for role in roles if role in players) or (('ST', 'LM', 'CDM', 'CB', 'GK') if position == 'ALL' else roles[:1])
    if position in ('DM', 'WING', 'FB') and not players:
        slots = roles if position == 'DM' else roles[:2]
    traits_only = request.get('kind') == 'traits'
    usage = training_coach_usages(slots) if not traits_only else {}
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

    choice = any(request.get(key) for key in ('excluded', 'included', 'questioned'))
    if not traits_only:
        if intro := choice_intro(request):
            paragraphs.append(intro)
        if choice:
            alternatives = {}
            for slot in slots:
                alternatives.setdefault(_alternative_lines(slot, usage.get(slot), request), []).append(slot)
            paragraphs.extend(f'{"·".join(positions)} {content}' for content, positions in alternatives.items())
        else:
            paragraphs.extend(_usage_lines(slot, usage.get(slot), players.get(slot), team, request['focus'], 1 if index else 3)
                              for index, slot in enumerate(slots))
        sources.append({'title': '넥슨 훈련코치 특성별 발동 조건표',
                        'url': 'https://fconline.nexon.com/news/notice/view?n4ArticleSN=2562'})
    known = published_gold_traits({player['sp_id'] for player in players.values() if player.get('sp_id')}) if players else {}
    gold_groups = {}
    for slot in slots:
        player = players.get(slot) or {}
        content, evidence = gold_advice(slot, request['focus'] or (_coaching_focus(player, team) if player else None),
                                        known.get(player.get('sp_id')), player.get('grade'), request)
        gold_groups.setdefault(content, []).append(slot)
        sources.extend(evidence)
    paragraphs.extend(f'{"·".join(positions)} {content}\n코치 제안 · 공식 특성의 역할을 기준으로 골랐어요.'
                      for content, positions in gold_groups.items())
    dates = {row['updated_at'][:10] for row in usage.values() if row}
    if dates:
        paragraphs.append(f"{_SCOPE} · {', '.join(sorted(dates))} 갱신")
    return reply('\n\n'.join(paragraphs), *{source['url']: source for source in sources}.values())
