from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app.services.coaching_data import is_shootout, number as recorded_number
from app.services.shot_types import SHOT_TYPES
from app.services.season_recap_insights import add_insights, blank_insights, merge_insights

KST = ZoneInfo('Asia/Seoul')
OUTCOMES = ('승', '무', '패')
ROLE_LABELS = {'ATT': '공격수', 'MID': '미드필더', 'DEF': '수비수'}


def match_time(payload: dict) -> datetime:
    at = datetime.fromisoformat(payload['matchDate'].replace('Z', '+00:00'))
    return at if at.tzinfo is not None else at.replace(tzinfo=timezone.utc)


def match_participant(payload: dict, ouid: str) -> dict:
    return next((item for item in payload.get('matchInfo', []) if item.get('ouid') == ouid), {})


def match_season(participant: dict) -> str:
    return str((participant.get('matchDetail') or {}).get('seasonId') or '')


def number(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def blank_summary():
    return {'matches': 0, 'first': None, 'last': None, 'results': [0, 0, 0], 'forfeits': 0,
            'best_tier': None, 'last_tier': None, 'score_matches': 0, 'goals': [0, 0],
            'streak': [0, 0, 0], 'detail_matches': 0, 'role_matches': 0, 'roles': {},
            'goal_types': {}, 'unknown_goal_types': 0, 'goal_pairs': {}, 'pair_grades': {},
            'tier_events': [], 'last_tier_at': None, 'biggest_win': None, 'insights': blank_insights()}


def _win_order(win):
    return (win['for'] - win['against'], win['for'], win['at']) if win else (0, 0, '')


def _player_roles(summary, players, roles):
    participated = set()
    for player in players:
        status = player.get('status') or {}
        spid, grade = number(player.get('spId')), number(player.get('spGrade'))
        rating = recorded_number(status, 'spRating')
        role = roles.get(player.get('spPosition'))
        if role not in ROLE_LABELS or not spid or not grade or rating is None or not 0 < rating <= 10:
            continue
        key = f'{role}:{spid}:{grade}'
        if key in participated:
            continue
        participated.add(key)
        counts = summary['roles'].setdefault(key, [0, 0, 0, 0])
        counts[0] += 1
        counts[1] += round(rating * 100)
        counts[2] += number(status.get('goal')) or 0
        counts[3] += number(status.get('assist')) or 0
    summary['role_matches'] += bool(participated)


def _goal_highlights(summary, shots, squad_grades):
    for shot in shots:
        if shot.get('result') != 3 or is_shootout(shot.get('goalTime')):
            continue
        if (code := number(shot.get('type'))) in SHOT_TYPES:
            key = str(code)
            summary['goal_types'][key] = summary['goal_types'].get(key, 0) + 1
        else:
            summary['unknown_goal_types'] += 1
        scorer = number(shot.get('spId'))
        assistant = number(shot.get('assistSpId', shot.get('assistSpI')))
        if shot.get('assist') is not True or not scorer or not assistant or scorer == assistant:
            continue
        if scorer in squad_grades and assistant in squad_grades:
            lower, upper = sorted((scorer, assistant))
            pair = f'{lower}:{upper}'
            counts = summary['goal_pairs'].setdefault(pair, [0, 0])
            counts[int(assistant == upper)] += 1
            if squad_grades[lower] and squad_grades[upper]:
                grades = f'{squad_grades[lower]}:{squad_grades[upper]}'
                samples = summary['pair_grades'].setdefault(pair, {})
                samples[grades] = samples.get(grades, 0) + 1


def add_match(summary: dict, payload: dict, mine: dict, roles: dict[int, str]):
    at = match_time(payload).astimezone(timezone.utc).isoformat()
    detail = mine.get('matchDetail') or {}
    result, end = detail.get('matchResult'), detail.get('matchEndType')
    summary['first'] = summary['first'] or at
    summary['last'] = at
    summary['matches'] += 1
    if result in OUTCOMES:
        summary['results'][OUTCOMES.index(result)] += 1
    summary['forfeits'] += end in (1, 2)
    lead, tail, best = summary['streak']
    if result == '승':
        tail += 1
        lead += lead == summary['matches'] - 1
    else:
        tail = 0
    summary['streak'] = [lead, tail, max(best, tail)]
    if (tier := number(mine.get('division'))) and tier >= 800:
        if tier != summary['last_tier']:
            summary['tier_events'].append([at, tier])
        summary['best_tier'] = min(summary['best_tier'] or tier, tier)
        summary['last_tier'] = tier
        summary['last_tier_at'] = at

    if end != 0:
        return
    summary['detail_matches'] += 1
    opponent = next((item for item in payload.get('matchInfo', []) if item.get('ouid') != mine['ouid']), {})
    if (opponent.get('matchDetail') or {}).get('matchEndType', 0) == 0:
        add_insights(summary['insights'], mine, opponent, at)
    goals_for = number((mine.get('shoot') or {}).get('goalTotalDisplay'))
    goals_against = number((opponent.get('shoot') or {}).get('goalTotalDisplay'))
    if goals_for is not None and goals_against is not None:
        summary['score_matches'] += 1
        summary['goals'][0] += goals_for
        summary['goals'][1] += goals_against
        if result == '승' and goals_for > goals_against:
            candidate = {'at': at, 'for': goals_for, 'against': goals_against}
            summary['biggest_win'] = max(summary['biggest_win'], candidate, key=_win_order)
    players = mine.get('player') or []
    _player_roles(summary, players, roles)
    _goal_highlights(summary, mine.get('shootDetail') or [], {player.get('spId'): number(player.get('spGrade')) for player in players})


def fold_days(days: list[dict]) -> dict:
    combined = blank_summary()
    for day in days:
        merge_insights(combined['insights'], day.get('insights'))
        previous_count = combined['matches']
        lead, tail, best = combined['streak']
        next_lead, next_tail, next_best = day['streak']
        combined['streak'] = [lead + next_lead if lead == previous_count else lead,
                              tail + next_tail if next_tail == day['matches'] else next_tail,
                              max(best, next_best, tail + next_lead)]
        combined['matches'] += day['matches']
        combined['first'] = combined['first'] or day['first']
        combined['last'] = day['last']
        for field in ('forfeits', 'score_matches', 'detail_matches', 'role_matches', 'unknown_goal_types'):
            combined[field] += day.get(field, 0)
        for field in ('results', 'goals'):
            combined[field] = [left + right for left, right in zip(combined[field], day[field])]
        if day['best_tier']:
            combined['best_tier'] = min(combined['best_tier'] or day['best_tier'], day['best_tier'])
            combined['last_tier'] = day['last_tier']
        if points := day.get('tier_events'):
            combined['tier_events'].extend(points)
            combined['last_tier_at'] = day.get('last_tier_at') or points[-1][0]
        for field, width in (('roles', 4), ('goal_pairs', 2)):
            for key, values in day.get(field, {}).items():
                before = combined[field].get(key, [0] * width)
                combined[field][key] = [left + right for left, right in zip(before, values)]
        for code, count in day.get('goal_types', {}).items():
            combined['goal_types'][code] = combined['goal_types'].get(code, 0) + count
        for pair, by_grade in day.get('pair_grades', {}).items():
            samples = combined['pair_grades'].setdefault(pair, {})
            for grade, count in by_grade.items():
                samples[grade] = samples.get(grade, 0) + count
        combined['biggest_win'] = max(combined['biggest_win'], day.get('biggest_win'), key=_win_order)
    return combined
