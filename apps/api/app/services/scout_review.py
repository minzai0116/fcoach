from __future__ import annotations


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
