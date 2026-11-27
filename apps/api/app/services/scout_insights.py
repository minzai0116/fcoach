from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from app.services.ranker_coaching import PLANS, family
from app.services.scout_notices import normalized
from app.services.scout_review import format_metric


_SEOUL = ZoneInfo('Asia/Seoul')
_CORE = ('overview:win_rate', 'overview:goals_for', 'overview:goals_against')
_ALIASES = {'실점': 'overview:goals_against', '경기당득점': 'overview:goals_for',
            '패스성공률': 'passing:overall', '득점전환율': 'shooting:conversion', '골결': 'shooting:conversion'}


def _selection(groups: list[dict], message: str) -> tuple[dict | None, list[str]]:
    text = normalized(message)
    group = next((group for group in groups if f"‘{group['label']}’" in message), None)
    exact = [metric for source in ([group] if group else groups) for metric in source['metrics']
             if f"‘{metric['label']}’" in message]
    if exact:
        return group, [metric['id'] for metric in exact[:3]]
    group = group or next((group for group in groups if normalized(group['label']) in text or (
        group['id'] == 'shooting' and '슛' in text) or (group['id'] == 'carrying' and '드리블' in text)), None)
    labels = {normalized(metric['label']): metric['id'] for source in reversed(groups) for metric in source['metrics']}
    labels.update({key: value for key, value in _ALIASES.items() if key not in labels})
    selected = []
    for label, metric_id in sorted(labels.items(), key=lambda item: -len(item[0])):
        if label in text and metric_id not in selected:
            selected.append(metric_id)
            text = text.replace(label, ' ')
    return group, selected[:3]


def _paired(metric: dict, *, value: float, matches: int, success=None, trials=None) -> dict:
    return {**{key: metric[key] for key in ('id', 'label', 'unit', 'direction')},
            'value': value, 'matches': matches, 'success': success, 'trials': trials}


def _sample(metric: dict, start: int, end: int | None = None) -> dict | None:
    history = metric['history']
    rate = metric['unit'] == 'rate'
    if end is None:
        if start >= len(history):
            return None
        point = history[start]
        matches = point['observed_matches']
        success, trials = point.get('success'), point.get('trials')
        value = success / trials if rate and success is not None and trials else point['value'] if not rate else None
    else:
        rows = [p['match'] for p in history[start:end] if p.get('match') and p['match']['observed'] > 0]
        matches = sum(row['observed'] for row in rows)
        success, trials = (sum(row[field] for row in rows) for field in ('success', 'trials'))
        value = success / trials if rate and trials else sum(row['total'] for row in rows) / matches if not rate and matches else None
    if not matches or value is None:
        return None
    return _paired(metric, value=value, matches=matches, success=success if rate else None, trials=trials if rate else None)


def _date(value: str | None) -> str:
    if not value:
        return ''
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(_SEOUL)
    return f'{parsed.month}월 {parsed.day}일'


def _date_range(start: str | None, end: str) -> str:
    first, last = _date(start), _date(end)
    return f'{first}~{last}' if first and first != last else last


def trend_insight(profile: dict, message: str) -> tuple[str, dict | None]:
    data = profile.get('trends') or {}
    points, groups = data.get('points', []), data.get('groups', [])
    last = len(points) - 1
    if last < 1:
        return '경기 분석을 실행하면 두 시점의 수치를 비교할 수 있어요.', None
    group, ids = _selection(groups, message)
    chosen = re.search(r'기준\s*경기\s*(\d{1,2})\s*번째|(\d{1,2})\s*번째\s*경기', message)
    baseline = int(chosen[1] or chosen[2]) - 1 if chosen else None
    if baseline is not None and not 0 < baseline <= last:
        return f'기준 경기는 2번째부터 {last + 1}번째 경기 사이에서 골라주세요.', None
    if baseline is None:
        window = points[last]['window_matches']
        first = next((i for i, point in enumerate(points[:last]) if point['window_matches'] == window), None)
        if first is None:
            first = next((i for i, point in enumerate(points[:last]) if point['window_matches'] >= 5), 0)
        before_label, after_label = '이전 집계', '최근 집계'
        periods = [_date_range(points[i].get('window_start_date'), points[i]['date']) for i in (first, last)]
    else:
        before_label, after_label = '기준 경기 이전', '기준 경기부터'
        periods = [_date_range(points[0]['date'], points[baseline - 1]['date']),
                   _date_range(points[baseline]['date'], points[last]['date'])]
    metrics = [metric for source in (groups if ids or not group else [group]) for metric in source['metrics']]
    by_id = {metric['id']: metric for metric in metrics}
    pool = [by_id[i] for i in (ids or _CORE) if i in by_id] if ids or not group else metrics
    pairs = []
    for metric in pool:
        before = _sample(metric, first) if baseline is None else _sample(metric, 0, baseline)
        after = _sample(metric, last) if baseline is None else _sample(metric, baseline, last + 1)
        if before is not None and after is not None:
            pairs.append({'mine': after, 'reference': before})
        if len(pairs) == 3:
            break
    if not pairs:
        return '선택한 지표의 두 구간에 비교할 기록이 충분하지 않아요.', None
    scope = f'{before_label} {periods[0]} · {after_label} {periods[1]}'
    return '', {'kind': 'trend', 'title': '기준 경기 전후' if baseline is not None else '최근 경기 변화',
                'scope': scope, 'mine_label': after_label, 'reference_label': before_label, 'pairs': pairs}


def ranker_insight(profile: dict, message: str) -> tuple[str, dict | None]:
    ranker = profile.get('ranker') or {}
    reference_groups = profile.get('ranker_groups') or []
    own_groups = profile.get('own_groups') or []
    if not reference_groups or not own_groups:
        return '경기 분석에서 내 기록과 랭커 평균이 함께 확인되면 비교할 수 있어요.', None
    group, ids = _selection(own_groups, message)
    reference = {metric['id']: metric for source in reference_groups for metric in source['metrics']}
    own = {metric['id']: metric for source in own_groups for metric in source['metrics']}
    findings = ranker.get('by_group', {}).get(group['id'], {}) if group else ranker
    weaknesses, strengths = findings.get('weaknesses', []), findings.get('strengths', [])
    priorities = [item['id'] for item in weaknesses[:1] + strengths[:1] + weaknesses[1:] + strengths[1:]]
    fallback = [metric['id'] for metric in group['metrics']] if group else _CORE
    ids = dict.fromkeys(ids or [*priorities, *fallback])
    pairs = [{'mine': own[i], 'reference': reference[i]} for i in ids
             if i in own and i in reference and own[i]['value'] is not None and reference[i]['value'] is not None][:3]
    if not pairs:
        return '선택한 지표는 내 기록과 랭커 평균이 모두 있는 경우에 비교할 수 있어요.', None
    by_id = {pair['mine']['id']: pair for pair in pairs}
    actions = {plan['metric_id']: plan['play'] for plan in ranker.get('advice', [])}
    below = [pair for pair in pairs if
             pair['mine']['direction'] == 'higher' and pair['mine']['value'] < pair['reference']['value']
             or pair['mine']['direction'] == 'lower' and pair['mine']['value'] > pair['reference']['value']]
    priority = next((by_id[item['id']] for item in weaknesses if item['id'] in by_id), None)
    priority = priority or next((pair for pair in below if family(pair['mine']['id']) in PLANS), None)
    first = priority or pairs[0]
    lead, comparison = first['mine'], first['reference']
    details = f"{lead['label']}은 내 기록 {format_metric(lead)}, 랭커 평균 {format_metric(comparison)}예요."
    second = next((by_id[item['id']] for item in strengths if item['id'] in by_id and by_id[item['id']] != first), None)
    if second:
        details += f" {second['mine']['label']}은 내 {format_metric(second['mine'])}로 랭커 평균 {format_metric(second['reference'])}보다 좋아요."
    plan = PLANS.get(family(lead['id'])) if priority else None
    if not priority and not below:
        details += ' 표시한 수치에서는 개선을 서두를 항목이 없어요.'
    advice = (actions.get(lead['id']) or plan[1]) if plan else ''
    if advice:
        advice += f" 다음 경기에서도 {lead['label']}을 확인해 보세요."
    return details, {'kind': 'ranker', 'title': f"랭커와 비교 · {group['label']}" if group else '랭커와 비교',
                'scope': f"내 경기 기록 · 랭커 {ranker['ranker_count']}명 표본" if ranker.get('ranker_count') else '',
                'mine_label': '내 기록', 'reference_label': '랭커 평균', 'pairs': pairs, 'action': advice}
