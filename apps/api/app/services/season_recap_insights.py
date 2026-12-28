"""Aggregate shot locations, goal timing and verified comeback wins without retaining matches."""

from itertools import groupby

from app.services.coaching_data import is_shootout, number, shot_minute


def blank_insights():
    return {'matches': 0, 'shots': 0, 'goals': 0, 'shot_cells': [[0, 0] for _ in range(24)],
            'timing': [[0, 0] for _ in range(7)], 'timeline_matches': 0,
            'comeback_wins': 0, 'biggest_comeback': None}


def _comeback_order(item):
    return (item['deficit'], item['for'] - item['against'], item['at']) if item else (0, 0, '')


def add_insights(summary, mine, opponent, at):
    summary['matches'] += 1
    events, complete = [], True
    for side, player in enumerate((mine, opponent)):
        goals = 0
        for shot in player.get('shootDetail') or []:
            if not isinstance(shot, dict) or is_shootout(shot.get('goalTime')):
                continue
            result = number(shot, 'result')
            if result not in (0, 1, 2, 3):
                continue
            goal = result == 3
            if side == 0:
                summary['shots'] += 1
                summary['goals'] += goal
                x, y = number(shot, 'x'), number(shot, 'y')
                if x is not None and y is not None and x <= 1 and y <= 1:
                    cell = min(5, int(x * 6)) * 4 + min(3, int(y * 4))
                    summary['shot_cells'][cell][0] += 1
                    summary['shot_cells'][cell][1] += goal
            if not goal:
                continue
            goals += 1
            minute = shot_minute(shot.get('goalTime'))
            if minute is None or minute > 150:
                complete = False
                continue
            summary['timing'][min(6, int(minute // 15))][side] += 1
            events.append((minute, 1 if side == 0 else -1))
        total = number(player.get('shoot') or {}, 'goalTotalDisplay')
        complete = complete and total is not None and goals == total
    if not complete:
        return
    summary['timeline_matches'] += 1
    lead = deficit = 0
    # Equal timestamps do not provide an order, so only the net score is used.
    for _, group in groupby(sorted(events), key=lambda item: item[0]):
        lead += sum(event[1] for event in group)
        deficit = max(deficit, -lead)
    if mine.get('matchDetail', {}).get('matchResult') == '승' and lead > 0 and deficit:
        summary['comeback_wins'] += 1
        candidate = {'at': at, 'deficit': deficit, 'for': mine['shoot']['goalTotalDisplay'],
                     'against': opponent['shoot']['goalTotalDisplay']}
        summary['biggest_comeback'] = max(summary['biggest_comeback'], candidate, key=_comeback_order)


def merge_insights(target, source):
    if not source:
        return
    for field in ('matches', 'shots', 'goals', 'timeline_matches', 'comeback_wins'):
        target[field] += source[field]
    for field in ('shot_cells', 'timing'):
        target[field] = [[a + b for a, b in zip(left, right)] for left, right in zip(target[field], source[field])]
    target['biggest_comeback'] = max(target['biggest_comeback'], source['biggest_comeback'], key=_comeback_order)
