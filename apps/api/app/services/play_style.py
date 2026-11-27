from collections import Counter

from app.services.analysis_models import MatchStats
from app.services.comparison_evidence import MIN_MATCHES


_LEFT = {'LM', 'LW', 'LAM', 'LF', 'LS', 'LB', 'LWB'}
_RIGHT = {'RM', 'RW', 'RAM', 'RF', 'RS', 'RB', 'RWB'}
_SECOND = {'CAM', 'LAM', 'RAM', 'CM', 'LCM', 'RCM'}
_CENTRAL = {'CDM', 'LDM', 'RDM', 'CM', 'LCM', 'RCM', 'CAM'}


def _share(label: str, count: float, total: float) -> dict:
    return {'label': label, 'value': round(count / total, 4), 'count': int(count), 'total': int(total)}


def diagnose_play_style(rows: list[MatchStats], position_names: dict[int, str]) -> dict:
    eligible = [row for row in rows if row.match_end_type == 0 and row.match_type in (50, 60)]
    scope = {'official': sum(row.match_type == 50 for row in eligible),
             'friendly': sum(row.match_type == 60 for row in eligible)}
    if len(eligible) < MIN_MATCHES:
        return {'status': 'insufficient', **scope}

    passes, shots, possession = Counter(), Counter(), []
    short = short_total = short_matches = side_matches = player_pass_matches = shot_matches = 0
    for row in eligible:
        if 0 < row.possession <= 100:
            possession.append(row.possession / 100)
        breakdown = row.pass_breakdown
        if 'short' in breakdown and 'overall' in breakdown:
            count, total = breakdown['short']['trials'], breakdown['overall']['trials']
            if 0 <= count <= total and total > 0:
                short += count
                short_total += total
                short_matches += 1
        pass_positions, shot_positions = Counter(), Counter()
        for player in row.player_stats:
            role = position_names.get(player['sp_position'])
            if not role:
                continue
            pass_positions[role] += player.get('pass_try', 0)
            shot_positions[role] += player.get('shots', 0)
        side_matches += any(pass_positions[role] > 0 for role in _LEFT) and any(pass_positions[role] > 0 for role in _RIGHT)
        player_pass_matches += pass_positions.total() > 0
        shot_matches += shot_positions.total() > 0
        passes.update(pass_positions)
        shots.update(shot_positions)

    center = sum(passes[role] for role in _CENTRAL)
    left = sum(passes[role] for role in _LEFT)
    right = sum(passes[role] for role in _RIGHT)
    sides = left + right
    second = sum(shots[role] for role in _SECOND)
    poss = sum(possession) / len(possession) if len(possession) >= MIN_MATCHES else None
    selected = None
    if side_matches >= MIN_MATCHES and sides >= 60 and max(left, right) / sides >= .62:
        label, count, style = ('좌측', left, 'left') if left > right else ('우측', right, 'right')
        selected = (style, f'{label}면 선호', [_share(f'{label}면 선수 패스 비중', count, sides)])
    elif shot_matches >= MIN_MATCHES and shots.total() >= 25 and second / shots.total() >= .45:
        selected = ('second', '2선 활용', [_share('2선 선수 슈팅 비중', second, shots.total())])
    elif poss is not None and poss >= .5:
        possession_evidence = {'label': '평균 점유율', 'value': round(poss, 4)}
        if player_pass_matches >= MIN_MATCHES and passes.total() >= 100 and center / passes.total() >= .45:
            selected = ('control', '중앙 관제탑', [_share('중앙 미드필더 패스 비중', center, passes.total()), possession_evidence])
        elif short_matches >= MIN_MATCHES and short_total >= 150 and short / short_total >= .65:
            selected = ('tiki', '티키타카', [_share('짧은 패스 비중', short, short_total), possession_evidence])
    if not selected:
        signals = []
        if short_matches >= MIN_MATCHES and short_total >= 150:
            signals.append(_share('짧은 패스 비중', short, short_total))
        if poss is not None:
            signals.append({'label': '평균 점유율', 'value': round(poss, 4)})
        return {'status': 'undetermined', 'evidence': signals, **scope}
    style, title, evidence = selected
    return {'status': 'available', 'id': style, 'title': title, 'evidence': evidence, **scope}
