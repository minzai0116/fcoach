"""Starting settings for formations without an observed FSL tactic."""

from app.services.squad_feed_data import TEAM_FIELDS


GUIDE = {'title': '넥슨 팀·개인 전술 가이드',
         'url': 'https://fco.vod.nexoncdn.co.kr/list/2023/9/note_FCO_202307_sdkfjcv3423.html'}
_LABELS = {key: label for key, label, *_ in TEAM_FIELDS}
_STYLES = {
    '측면 크로스·헤딩': ({'offwidth': 8, 'offplayerinbox': 7}, '측면에서 올릴 공간과 박스 안에서 받을 선수를 확보하는 출발점이에요.'),
    '수비 안정': ({'defdepth': 4, 'offplayerinbox': 4}, '수비 뒷공간을 줄이고 공을 잃었을 때 복귀할 인원을 남겨 보세요.'),
    '전방 압박': ({'defensivestyle': '볼 터치 실수 시 압박', 'defdepth': 6}, '상대의 터치가 길어지는 순간 앞에서 공을 되찾는 데 초점을 맞췄어요.'),
    '역습 전개': ({'offensive_style_buildup': '긴 패스', 'offensive_style_chancecreation': '긴 패스', 'defdepth': 4}, '공을 되찾자마자 뒷공간으로 움직이는 공격수에게 연결해 보세요.'),
    '침투 전개': ({'offensive_style_chancecreation': '긴 패스'}, '공을 잡은 선수가 고개를 들 때 최전방에서 뒷공간으로 움직일 선수를 한 명 두세요.'),
    '패스 연결': ({'offensive_style_buildup': '짧은 패스', 'offensive_style_chancecreation': '짧은 패스', 'offwidth': 4}, '중앙에서 가까운 패스 선택지를 만들고 압박을 받으면 반대쪽으로 전환해 보세요.'),
    '볼 운반': ({'offwidth': 6, 'offplayerinbox': 4}, '공을 운반하는 선수 주위에 패스할 거리와 드리블할 공간을 남겨 보세요.'),
    '중거리 슈팅': ({'offplayerinbox': 4}, '박스 바깥의 패스 연결과 슈팅 각도를 먼저 만들어 보세요.'),
    '슈팅 기회': ({'offwidth': 6, 'offplayerinbox': 6}, '측면과 중앙에서 패스를 받은 뒤 박스 안에서 슈팅할 선택지를 늘려 보세요.'),
}


def formation_preset(formation: str, style: str | None, *, unavailable: str) -> tuple[str, dict]:
    back, *middle, front = map(int, formation.split('-'))
    wide_forwards = front >= 3
    wide_midfield = any(line >= 4 for line in middle) and not wide_forwards
    centre_pair = front == 2
    settings = {'defensivestyle': '밸런스', 'defwidth': 5, 'defdepth': 5,
                'offensive_style_buildup': '밸런스', 'offensive_style_chancecreation': '밸런스',
                'offwidth': 6 if wide_forwards or wide_midfield else 5, 'offplayerinbox': 5}
    overrides, reason = _STYLES.get(style, ({}, '공격과 수비의 간격을 고르게 두고 먼저 한두 경기에서 움직임을 확인해 보세요.'))
    settings.update(overrides)
    forward = '두 중앙 공격수 중 한 명' if centre_pair else '중앙 공격수'
    pivot = '수비형 미드필더' if middle and middle[0] == 1 else '중앙 미드필더 한 명'
    flank = '측면 공격수' if wide_forwards else '측면 미드필더' if wide_midfield else '공격 쪽 풀백·윙백'
    fullback = '반대쪽 풀백·윙백' if back in (3, 5) else '반대쪽 풀백'
    if style == '측면 크로스·헤딩':
        personal = [
            (forward, '타겟맨 · 중앙에 위치', '센터백과의 경합에서 박스 중앙을 먼저 잡으세요.'),
            (flank, '측면에 위치' if wide_forwards or wide_midfield else '오버랩',
             '올리는 쪽은 폭을 확보하고, 받는 선수는 니어·파 포스트로 움직여 보세요.'),
        ]
    elif style in ('침투 전개', '역습 전개', '슈팅 기회'):
        personal = [(forward, '뒤에서 침투', '센터백이 전진하는 순간 뒷공간으로 먼저 출발하게 하세요.')]
        if centre_pair:
            personal.append(('다른 중앙 공격수', '중앙에 위치', '공을 받아 침투하는 파트너에게 연결할 선택지를 남겨 두세요.'))
    elif style == '전방 압박':
        personal = [(forward, '적극적 차단', '상대 센터백의 첫 터치가 길어지면 앞으로 나가 공을 되찾아 보세요.')]
    elif style == '패스 연결':
        personal = [(forward, '가짜 공격수', '중원 쪽으로 내려와 가까운 패스 선택지를 만드세요.')]
        if centre_pair:
            personal.append(('다른 중앙 공격수', '중앙에 위치', '파트너가 내려올 때 중앙에서 수비 라인 뒤를 위협하세요.'))
    elif style == '수비 안정':
        personal = [(forward, '항상 수비 지원', '상대가 중앙에서 패스로 전개할 때 미드필더 앞의 패스 길을 막아 보세요.')]
    else:
        personal = [(forward, '중앙에 위치', '공을 받아줄 중앙 연결점을 유지하세요.')]
    personal.append((pivot, '공격 시 후방 대기', '공을 잃는 순간 중앙 패스 길을 먼저 막아 보세요.'))
    if back >= 4 and style in ('수비 안정', '측면 크로스·헤딩'):
        personal.append((fullback, '공격 시 후방 대기', '한쪽이 올라갈 때 반대쪽을 남겨 역습에 대비하세요.'))
    team = [{'label': _LABELS[key], 'value': value} for key, value in settings.items()]
    intro = f'{unavailable} 추천 플레이스타일은 {style or "균형형"}입니다. {reason}'
    answer = '\n\n'.join((
        f'{formation} 코치 제안', intro,
        '팀 전술\n' + '\n'.join(f"{row['label']} · {row['value']}" for row in team),
        '개인 전술\n' + '\n'.join(f'{role} · {setting} · {play}' for role, setting, play in personal),
    ))
    return answer, {'kind': 'coach_plan', 'formation': formation, 'selection_reason': intro, 'settings': team,
                    'personal': [{'label': role, 'setting': setting, 'play': play} for role, setting, play in personal]}
