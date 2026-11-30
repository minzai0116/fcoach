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
_SETTING_REASONS = {
    ('offwidth', 8): '공식 가이드의 넓은 공격 폭은 8~10이에요. 측면에 크로스 공간을 만들되 중앙 간격이 너무 벌어지지 않도록 8부터 써보세요.',
    ('offplayerinbox', 7): '공식 가이드는 크로스 지원과 역습 대비를 함께 볼 때 4~7을 제시해요. 받는 선수를 충분히 두기 위해 이 범위의 상단인 7부터 써보세요.',
    ('offplayerinbox', 4): '공식 가이드의 균형 범위인 4~7 중 낮은 값이에요. 박스 밖에 연결과 수비 전환을 맡을 선수를 남겨두는 출발점이에요.',
    ('defdepth', 4): '공식 가이드에서 보통 깊이는 4~7이에요. 수비 뒤 공간을 줄이도록 이 범위의 하단인 4로 시작해 보세요.',
    ('defdepth', 6): '공식 가이드의 보통 깊이인 4~7 안에서, 앞쪽 압박에 합류하기 쉽도록 6부터 시작해 보세요.',
    ('defensivestyle', '볼 터치 실수 시 압박'): '상대가 공격 방향을 등지거나 루즈볼이 생기는 등 가이드에서 설명하는 특정 상황에 압박을 걸어요.',
    ('offensive_style_buildup', '긴 패스'): '공식 가이드에 따르면 상대 라인이 높을 때 뒷공간으로 곧바로 연결하기 좋아요. 상대 라인이 내려앉으면 가까운 동료부터 연결해 보세요.',
    ('offensive_style_chancecreation', '긴 패스'): '최전방에서 뒷공간으로 먼저 움직일 선수를 두는 데 초점을 맞춘 설정이에요.',
    ('offwidth', 4): '공식 가이드의 균형 범위인 4~7 중 좁은 쪽이에요. 가까운 패스 선택지를 확보하면서 반대 측면으로 전환할 여지를 남겨요.',
}
_VERIFICATION = {
    '측면 크로스·헤딩': '한 번에 설정 하나를 바꾸고 경기당 헤딩 슈팅과 상대에게 허용한 슈팅을 비교해 보세요. 크로스 시도는 경기 중 직접 세어볼 수 있어요.',
    '역습 전개': '한 번에 설정 하나를 바꾸고 경기당 스루 패스 성공과 유효 슈팅을 함께 보세요. 경기 기록에는 역습 상황만 따로 집계되지 않아요.',
    '침투 전개': '전술 적용 전후 스루 패스 성공과 오프사이드 횟수를 함께 보세요.',
    '수비 안정': '전술 적용 전후 경기당 상대 슈팅과 실점을 함께 보세요.',
    '전방 압박': '전술 적용 전후 경기당 가로채기와 상대 슈팅을 함께 보세요.',
    '패스 연결': '전술 적용 전후 짧은 패스 성공률과 점유율을 함께 보세요.',
    '볼 운반': '전술 적용 전후 드리블 성공률과 볼 소유 성공률을 함께 보세요.',
    '중거리 슈팅': '전술 적용 전후 박스 밖 슈팅 수와 득점 전환율을 함께 보세요.',
    '슈팅 기회': '전술 적용 전후 박스 안 슈팅 수와 득점을 함께 보세요.',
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
        if formation == '4-4-2':
            flank = 'LM·RM 측면 미드필더'
        personal = [
            (forward, '타겟맨 · 중앙에 위치', '몸싸움과 헤딩이 좋은 선수를 두고 박스 중앙에서 크로스를 받으세요.'),
            (flank, '측면에 위치' if wide_forwards or wide_midfield else '오버랩',
             '터치라인 쪽에서 공을 받고, 중앙 공격수가 수비를 벗어나는 쪽으로 올려보세요.'),
        ]
        if centre_pair:
            personal.insert(1, ('다른 중앙 공격수', '중앙에 위치', '타겟맨이 가까운 쪽에 있으면 크로스 순간 먼 포스트 쪽으로 직접 움직여 경합을 나누세요.'))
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
    team = []
    for key, value in settings.items():
        row = {'label': _LABELS[key], 'value': value}
        if key in overrides and (setting_reason := _SETTING_REASONS.get((key, value))):
            row['reason'] = setting_reason
        team.append(row)
    verification = _VERIFICATION.get(style, '한 번에 설정 하나를 바꾸고 경기당 유효 슈팅과 상대 슈팅을 함께 비교해 보세요.')
    intro = f'{unavailable} 공식 가이드의 설정 효과와 {formation}의 포지션 배치를 바탕으로 고른 시작값이에요. {reason}'
    answer = '\n\n'.join((
        f'{formation} 코치 제안', intro,
        '팀 전술\n' + '\n'.join(f"{row['label']} · {row['value']}" + (f" · {row['reason']}" if 'reason' in row else '') for row in team),
        '개인 전술\n' + '\n'.join(f'{role} · {setting} · {play}' for role, setting, play in personal),
        verification,
    ))
    return answer, {'kind': 'coach_plan', 'formation': formation, 'selection_reason': intro, 'settings': team,
                    'personal': [{'label': role, 'setting': setting, 'play': play} for role, setting, play in personal],
                    'verification': verification}
