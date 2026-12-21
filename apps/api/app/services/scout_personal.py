"""Turn personal-analysis requests into recommendations with explicit evidence."""

import re

from app.services.scout_lineup import parse_formation
from app.services.scout_notices import normalized
from app.services.scout_review import format_metric
from app.services.scout_tactic_presets import GUIDE, formation_preset


_ASK = re.compile(r'추천|알려|짜줘|맞는|맞춰|어울리|바꿀')
_STYLES = (
    (r'크로스|헤딩|뚝배기', '측면 크로스·헤딩', ('4-2-3-1', '4-3-3', '4-4-2')),
    (r'역습|카운터', '역습 전개', ('4-2-2-2', '4-4-2', '4-2-3-1')),
    (r'침투|뒷공간', '침투 전개', ('4-2-2-2', '4-2-3-1', '4-1-2-3')),
    (r'짧은패스|티키타카|지공|점유|패스연결', '패스 연결', ('4-2-3-1', '4-3-3', '4-2-2-2')),
    (r'전방압박|게겐프레싱', '전방 압박', ('4-3-3', '4-2-3-1', '4-4-2')),
    (r'수비안정|실점|수비위주', '수비 안정', ('4-2-3-1', '4-4-2', '4-2-2-2')),
)
_REASONS = {
    '4-2-3-1': '두 수미가 중앙을 지키고 공미가 원톱과 연결해, 패스 선택지와 수비 복귀를 나누기 좋아요.',
    '4-3-3': '윙으로 폭을 확보하고 세 미드필더가 삼각형 패스 경로를 만드는 출발점이에요.',
    '4-2-2-2': '투톱을 침투와 지원으로 나누고 두 수미를 남겨 빠르게 전방으로 연결하기 좋아요.',
    '4-4-2': '두 공격수와 LM·RM을 분리해 크로스 수신과 측면 전개 역할을 나누기 좋아요.',
    '4-1-2-3': '윙과 중앙 공격수가 뒷공간을 나눠 쓰기 좋아요. 한 수미만 남으므로 풀백 동시 전진은 주의하세요.',
}


def personal_topic(message: str) -> str | None:
    text = normalized(message)
    if not _ASK.search(text) or re.search(r'몇억|\d+(?:억|조)|선발11|스쿼드짜|공격진', text):
        return None
    if re.search(r'바꿀선수|내팀에서바꿀부분|선수분석을통', text):
        return 'overview'
    if re.search(r'포메이션(?:을|이|좀|도|만)?(?:추천|알려)|(?:내|플레이)스타일.*포메이션', text) and not re.search(r'vs|비교', text):
        return 'formation'
    if re.search(r'팀전술|개인전술', text) and not re.search(r'발동|차이|뜻|정의|무슨|뭐야', text):
        return 'tactics'
    return None


def style_context(profile: dict, message: str) -> tuple[str | None, tuple[str, ...], str]:
    for pattern, style, formations in _STYLES:
        if re.search(pattern, normalized(message)):
            return style, formations, f'요청한 {style}에 맞춰 골랐어요.'
    recorded = profile.get('play_style') or {}
    style_id = recorded.get('id') if recorded.get('status') == 'available' else None
    if style_id in ('tiki', 'control', 'second'):
        return '패스 연결', ('4-2-3-1', '4-3-3', '4-2-2-2'), '경기 분석의 패스·중원 연결 성향을 참고했어요.'
    if style_id in ('left', 'right'):
        return None, ('4-2-3-1', '4-3-3', '4-4-2'), '측면 선수의 패스 활용 비중을 참고했어요. 측면 활용만으로 크로스 취향을 단정하지는 않아요.'
    short = next((item for item in recorded.get('evidence', []) if item.get('label') == '짧은 패스 비중'), {})
    if short.get('value', 0) >= .65:
        return '패스 연결', ('4-2-3-1', '4-3-3', '4-2-2-2'), (
            f"플레이스타일 분류는 아직 확정되지 않았어요. 기록의 짧은 패스 비중 {short['value']:.1%}를 참고한 출발점이에요.")
    if profile:
        return None, ('4-2-3-1', '4-2-2-2', '4-3-3'), '기록만으로 선호 스타일을 확정하기 어려워 중앙 안정과 지원 역할을 나누는 기본안이에요.'
    return None, (), ''


def upgrade_overview(profile: dict) -> str:
    priorities = []
    for player in profile.get('players', []):
        lower = [metric for metric in player.get('metrics', {}).values() if metric.get('trend') == 'lower']
        if lower:
            priorities.append((len(lower), player, lower[0]))
    priorities.sort(key=lambda item: item[0], reverse=True)
    context = ''
    if not priorities:
        seen = set()
        for plan in (profile.get('ranker') or {}).get('advice', []):
            for player in plan.get('players', []):
                key = player['position'], player['name']
                if key in seen or not player.get('trials'):
                    continue
                seen.add(key)
                metric = {**player, 'value': player['success'] / player['trials'], 'unit': 'rate'}
                priorities.append((1, player, metric))
        context = '선수별 과거 비교 기록이 부족해 악화됐다고 판단할 수는 없어요. 팀 보완 과제에 연결된 현재 기록부터 확인했어요.'
    if not priorities:
        return ('선수별 비교 지표가 부족해 교체 우선순위를 단정하기 어려워요. '
                '체감이 아쉬운 선수 이름이나 자리와 구매 예산을 알려주세요. '
                '예를 들어 “LM 보강, 예산 30억”이면 현재 선수와 실제 교체 후보를 비교할게요.')
    lines = [*([context] if context else []), '기록상 먼저 점검할 자리']
    for _, player, metric in priorities[:3]:
        lines.append(f"• {player['position']} {player['name']} · {metric['label']} {format_metric(metric)} "
                     f"({metric.get('success', 0):g}/{metric.get('trials', 0):g}회)")
    lines.append('이 기록만으로 선수 탓이라고 단정할 수는 없어요. 역할·전술도 함께 확인하세요.')
    player = priorities[0][1]
    lines.append(f"어느 자리를 먼저 바꿀까요? 예를 들어 “{player['position']} 보강, 예산 30억”처럼 알려주면 실제 구매 후보를 찾을게요.")
    return '\n'.join(lines)


def personal_advice(topic: str, profile: dict, message: str, formation: str | None = None,
                    previous_style: str | None = None) -> dict:
    style, formations, evidence = style_context(profile, message)
    if previous_style and not any(re.search(pattern, normalized(message)) for pattern, *_ in _STYLES):
        retained = next((item for item in _STYLES if item[1] == previous_style), None)
        if retained:
            _, style, formations = retained
            evidence = f'앞에서 선택한 {style} 조건은 유지했어요.'
    if topic == 'overview' and not re.search(r'포메이션|전술', message):
        return {'answer': upgrade_overview(profile) if profile else
                '경기 분석을 먼저 실행해 주세요. 선수별 기록이 있으면 보강을 먼저 검토할 자리와 이유부터 정리할게요.', 'sources': []}
    if not formations:
        return {'answer': '주로 침투·크로스·짧은 패스 중 어떤 플레이를 좋아하나요? '
                '하나만 알려주면 포메이션과 팀·개인 전술을 함께 추천할게요. 경기 분석을 연결해도 좋아요.', 'sources': [GUIDE]}
    shape = parse_formation(message) or (formations[0] if topic in ('formation', 'overview') else formation or profile.get('formation') or formations[0])
    options = '\n'.join(f'{index}. {value} · {_REASONS[value]}' for index, value in enumerate(formations[:3], 1))
    introduction = f'{evidence}\n\n추천 포메이션\n{options}' if topic in ('formation', 'overview') else evidence
    if topic == 'overview':
        introduction = upgrade_overview(profile) + '\n\n' + introduction
    _, preset = formation_preset(shape, style, unavailable='')
    if not any('풀백' in row['label'] for row in preset['personal']):
        preset['personal'].append({'label': '풀백·윙백 한쪽', 'setting': '공격 시 후방 대기',
                                   'play': '반대쪽이 전진할 때 한쪽은 남겨 중앙 미드필더와 역습 대비 인원을 확보하세요.'})
    preset['personal'].append({'label': '중앙 수비수·골키퍼', 'setting': '기본 설정 유지',
                               'play': '먼저 공격수와 중원 역할만 조정하고 수비수의 무리한 전진은 피하세요.'})
    preset['selection_reason'] = (f'{introduction}\n\n{shape}의 팀·개인 전술은 코치 제안이에요. '
                                  '공식 가이드의 역할 효과와 포지션 배치를 기준으로 고른 시작값이며, FSL 실전 전술로 표시하지 않아요.')
    return {'answer': '', 'coach_tactics': preset, 'sources': [GUIDE], '_tactic_style': style}
