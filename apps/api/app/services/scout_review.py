from __future__ import annotations

from app.services.ranker_coaching import PLANS, family


def topic_review(profile: dict, title: str) -> tuple[str, dict | None]:
    topic = next((key for key, value in PLANS.items() if value[0] == title), None)
    if not topic or not profile:
        return (f'“{title}”의 어떤 지표를 확인할까요? 패스 성공률처럼 설명받을 항목을 알려주세요.', None) if profile else build_review(profile, None)
    ranker = profile.get('ranker') or {}
    findings = [*ranker.get('weaknesses', []), *ranker.get('strengths', []),
                *(item for group in ranker.get('by_group', {}).values() for key in ('weaknesses', 'strengths') for item in group.get(key, []))]
    matches = [item for item in findings if family(item['id']) == topic]
    title, play, tactic, *_ = PLANS[topic]
    if not matches:
        return (f'현재 분석에서 “{title}”의 충분한 랭커 비교 지표를 확인하지 못했어요. 다른 과제를 대신 제시하지 않을게요.\n\n'
                f'다음 경기에서 해볼 것 · {play}\n전술에서 확인할 것 · {tactic}', None)
    finding = max(matches, key=lambda item: item.get('score', 0))
    priority = {'title': title, 'metric_id': finding['id'], 'comparison': finding, 'play': play, 'tactic': tactic,
                'context': '현재 우선 과제와 별개로, 요청한 주제의 기록을 기준으로 정리했어요.', 'players': [],
                'setting': None, 'check': f"다음 경기들의 {finding['label']}과 시도 횟수를 함께 확인하세요."}
    patched = {**profile, 'ranker': {**ranker, 'advice': [priority, *ranker.get('advice', [])]}}
    return build_review(patched, finding['id'])

def review_choices(ranker: dict) -> list[dict]:
    return [item for item in ranker.get('advice', []) if item.get('metric_id') and item.get('play')][:3]


def format_metric(metric: dict) -> str:
    value = metric.get('value')
    if value is None:
        return '기록 없음'
    unit = metric.get('unit')
    if unit in ('rate', 'percent'):
        return f'{value:.1%}'
    digits = 4 if 0 < abs(value) < .1 else 1
    suffix = {'goals': '골', 'meters': 'm', 'rating': '점'}.get(unit, '회')
    return f'{value:.{digits}f}{suffix}'


def _anchor(finding: dict) -> str:
    return f"{finding['label']} 내 {format_metric(finding['mine'])} · 랭커 {format_metric(finding['reference'])}"


def build_review(profile: dict, selected_metric: str | None) -> tuple[str, dict | None]:
    ranker = profile.get('ranker') or {}
    if not profile:
        return '최근 경기 분석을 실행하면 랭커 대비 강점과 다음 경기에서 바꿔볼 플레이를 함께 정리할 수 있어요.', None
    strengths = ranker.get('strengths', [])[:2]
    weaknesses = ranker.get('weaknesses', [])[:2]
    choices = review_choices(ranker)
    priority = next((item for item in choices if item['metric_id'] == selected_metric), choices[0] if choices else None)
    if not strengths and not weaknesses and not priority:
        return '이 분석에서는 비교 기준을 충족한 랭커 대비 강점·보완 지표를 확인하지 못했어요. 표본이 쌓인 뒤 다시 종합할 수 있습니다.', None

    lines = []
    if strengths:
        lines.append(f'지금 잘하고 있는 부분은 {_anchor(strengths[0])}입니다.')
    if priority:
        lines.append(f"다음 경기에서는 ‘{priority['title']}’부터 점검해 보세요. 근거는 {_anchor(priority['comparison'])}입니다.")
    elif weaknesses:
        lines.append(f'먼저 볼 보완점은 {_anchor(weaknesses[0])}입니다.')
    options = [item for item in choices if item != priority]
    return ' '.join(lines), {'strengths': strengths, 'weaknesses': weaknesses, 'priority': priority,
                             'alternatives': options, 'ranker_count': ranker.get('ranker_count', 0),
                             'record_count': ranker.get('record_count', 0), 'note': ranker.get('note', '')}
