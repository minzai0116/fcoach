from collections import Counter
import json
import re
from functools import lru_cache
from pathlib import Path

from app.services.scout_lineup import parse_formation
from app.services.scout_notices import normalized
from app.services.scout_tactic_presets import formation_preset
from app.services.squad_feed import get_public_feed
from app.services.squad_feed_data import TEAM_FIELDS


# Compare only settings confirmed in the player's tournament image and the user's feed.
_DEFENCE = (
    ('defdepth', 'lower', '수비 라인을 낮춰 뒷공간을 줄이는 안이에요.'),
)
_LINK = (
    ('offensive_style_buildup', ('짧은 패스', '밸런스'), '공을 받은 선수 가까이에 짧게 연결할 선택지를 만드는 안이에요.'),
    ('offensive_style_chancecreation', ('짧은 패스', '밸런스'), '볼을 가진 선수 주변에 연결할 동료를 두는 안이에요.'),
)
_CHANCE = (
    ('offplayerinbox', 'higher', '박스 안에서 패스를 받아 슈팅할 수 있는 공격 지원을 늘리는 안이에요.'),
)
_FORWARD = ('긴 패스', '빠른 빌드업')
_THROUGH = (
    ('offensive_style_chancecreation', _FORWARD, '침투할 동료가 뒷공간에 먼저 자리를 잡도록 기회 만들기를 바꿔보세요.'),
)
_COUNTER = (
    ('offensive_style_buildup', _FORWARD, '공을 되찾은 직후 전방에 패스할 선택지를 만드는 설정이에요.'),
)
_PRESS = (
    ('defensivestyle', ('볼 터치 실수 시 압박', '공 뺏긴 직후 압박', '지속적인 압박'), '압박을 시작하는 조건을 바꿔보세요.'),
    ('defdepth', 'higher', '앞선에서 상대에게 접근하기 쉽도록 수비 라인을 높여보세요.'),
)
_RULES = {
    'defense': _DEFENCE, 'block': _DEFENCE,
    'passing': _LINK, 'through': _LINK, 'retention': _LINK,
    'creation': _CHANCE, 'accuracy': _LINK, 'finishing': _LINK,
}

_FOCUSES = (
    (r'실점|역습(?:을)?(?:막|대응)|뒷공간(?:을)?(?:막|줄)|수비(?:라인)?(?:전술|세팅|안정|보완|강화)|크로스(?:를)?막|크로스수비', '수비 안정', _DEFENCE,
     ('defending:shots_against', 'defending:goals_against', 'defending:team_block'),
     '풀백 한쪽은 후방에 남기고 수비형 미드필더로 중앙 패스 길을 막아보세요. 상대 슈팅과 실점을 함께 비교하세요.'),
    (r'전방압박|압박전술|압박강도|게겐프레싱', '전방 압박', _PRESS,
     ('defending:intercept', 'defending:shots_against', 'defending:goals_against'),
     '인터셉트와 상대 슈팅을 함께 보세요. 압박 시도와 성공은 경기 기록에서 따로 확인되지 않아요.'),
    (r'역습|카운터', '역습 전개', _COUNTER,
     ('passing:through:success', 'passing:lobbed_through:success', 'shooting:on_target'),
     '공을 되찾고 전방으로 연결될 때 쓰는 패스와 슈팅을 점검하세요. 아래 수치는 경기 전체 합계예요.'),
    (r'침투|뒷공간|(?:스|쓰)루패스', '침투 전개', _THROUGH,
     ('passing:through:success', 'passing:lobbed_through:success', 'discipline:offside'),
     '공격수 한 명이 수비수 옆으로 출발할 때 스루 패스를 넣어보세요. 패스 성공과 오프사이드 변화를 같이 보세요.'),
    (r'티키타카|점유|지공|압박탈출|빌드업|패스', '패스 연결', _LINK,
     ('passing:short:success', 'passing:overall', 'overview:possession'),
     '짧은 패스 성공률과 점유율을 같이 보며 가까운 패스 선택지가 늘었는지 확인하세요.'),
    (r'드리블|볼운반|볼소유', '볼 운반', _LINK,
     ('carrying:dribble', 'carrying:ball_possession'),
     '가까운 지원을 확보한 뒤 드리블 성공률과 볼 소유 성공률을 함께 비교하세요.'),
    (r'중거리', '중거리 슈팅', _LINK, ('shooting:box_outside', 'shooting:on_target'),
     '짧게 연결하며 박스 바깥의 슈팅 각도를 만들고, 박스 밖 득점 전환율을 비교하세요.'),
    (r'컷백|슈팅|득점|마무리', '슈팅 기회', _CHANCE,
     ('shooting:box_inside', 'shooting:conversion', 'shooting:display_goals'),
     '박스 안에서 슈팅 기회가 늘었는지 시도와 득점을 함께 확인하세요.'),
)

_CROSSING = r'크로스|무한크|헤딩|헤더|뚝배기'
_STYLE_REQUEST = re.compile(
    rf'(?:그럼|그러면|그렇다면|이어서|이번엔|이번에는|같은포메이션에서)?(?P<formation>[1-5]{{3,5}})?'
    rf'(?P<style>{_CROSSING}|측면크로스|역습|카운터|전방압박|수비안정|침투|(?:스|쓰)루패스|티키타카|점유|짧은패스|패스연결|중거리|볼운반|컷백)'
    r'(?:위주|중심|우선|몰빵)?(?:으로|로)?(?:는|은|도)?(?:전술|세팅)?(?:다시)?(?:추천(?:해줘)?|바꿔줘|해줘|어때|어떻게)?(?:요)?'
)
_TARGET = r'타(?:깃|겟|게)(?:맨|터)?'
_TWO_TARGETS = re.compile(
    rf'투톱|쌍{_TARGET}|(?:톱|공격수|{_TARGET})(?:에|을|는|으로)?(?:2|두)(?:명|자리)|(?:2|두)명(?:을|은)?{_TARGET}'
)
_CROSSING_TEAM_FIELDS = {'offwidth': '공격 폭', 'offplayerinbox': '박스 안 선수'}
_SOURCE_FIELDS = ('name', 'url', 'image_url', 'date', 'league', 'round', 'opponent')
_FORMATION_SIDE = r'[1-5](?:[ \t-]*[1-5]){2,4}'
_FORMATION_PAIR = re.compile(
    rf'(?<!\d)({_FORMATION_SIDE})\s*(?:vs\.?|대|이랑|랑|하고|와|과)\s*({_FORMATION_SIDE})(?!\d)', re.I
)


def crossing_feed_settings(snapshot: dict) -> dict:
    return {row['key']: row['value'] for row in snapshot.get('team_tactics', [])
            if row['key'] in _CROSSING_TEAM_FIELDS and row['status'] == 'present'}


def tactic_style_request(message: str) -> tuple[str | None, str] | None:
    match = _STYLE_REQUEST.fullmatch(normalized(message))
    if not match:
        return None
    digits = match['formation']
    formation = parse_formation(digits) if digits else None
    return (formation, match['style']) if formation or not digits else None


def compare_formations(message: str) -> str | None:
    match = _FORMATION_PAIR.search(message)
    if not match or re.search(r'강|금카|은카|공격진|\d\s*(?:억|조)\s*(?:BP|원)?', message, re.I):
        return None
    first, second = map(parse_formation, match.groups())
    if not first or not second or first == second:
        return None
    shape = []
    for formation in (first, second):
        back, *middle, front = map(int, formation.split('-'))
        midfield = ' + '.join(map(str, middle))
        shape.append(f'{formation} · 수비 {back}명 / 미드필드 {midfield}명 / 최전방 {front}명')
    if first[0] == second[0] and first[-1] != second[-1]:
        wide, narrow = sorted((first, second), key=lambda formation: formation[-1], reverse=True)
        shape.append(f'전방에 공격수를 더 두고 빠르게 연결하고 싶으면 {wide}, 최전방 아래에 선수들을 두고 빌드업하고 싶으면 {narrow}부터 비교해 보세요.')
    shape.append('공격 폭과 개인 전술을 바꾸면 같은 포메이션에서도 움직임이 달라져요.')
    return '\n\n'.join(shape)


def crossing_tactic_question(message: str) -> bool:
    text = normalized(message)
    if not re.search(_CROSSING, text):
        return False
    if re.search(rf'상대(?:의)?(?:윙|측면|{_CROSSING})|(?:{_CROSSING})(?:를|을)?(?:막|수비|대처|안쓰|말고|없이|빼)', text):
        return False
    if re.search(r'패치|업데이트', text) and not re.search(r'추천|짜줘|세팅', text):
        return False
    if re.search(r'크로스시도|헤딩(?:슈팅|슛)?비중', text) and re.search(r'내|알려|보여|봐줘', text):
        if not re.search(r'경기추이|랭커비교|전후비교|기준경기', text):
            return True
    return bool('전술' in text or re.search(r'(?:세팅|설정)(?:추천|알려|뭐|어떻게|어때|좀)', text) or
                re.search(r'어떻게(?:써|설정|짜)|(?:세팅|설정)(?:해줘|추천|알려)', text) and re.search(_TARGET, text))


def _play_focus(message: str):
    text = normalized(message)
    return next((entry[1:] for entry in _FOCUSES if re.search(entry[0], text)), None)


def tactic_question(message: str) -> bool:
    text = normalized(message)
    return bool(re.search(
        r'전술(?:을|이|은|로)?(?:좀더|좀|하나|다시)?(?:추천|보완|바꿀|바꿔|찾아|비교)|(?:비슷한|같은|어떤)전술|랭커전술.*(?:보완|바꿀설정)', text
    ) or re.search(r'(?:전술|세팅|설정).{0,8}(?:추천|알려|어떻게|뭐|짜줘|좀$)', text)
                and (parse_formation(message) or _play_focus(message)))


def crossing_tactics(profile: dict, message: str) -> dict:
    text = normalized(message)
    one_target = re.search(rf'{_TARGET}(?:은|는|을)?(?:1|한)명|(?:1|한)명(?:만|을|은)?{_TARGET}', text)
    wants_two = bool(_TWO_TARGETS.search(text) and not one_target)
    known_formation = parse_formation(message) or profile.get('formation')
    formation = known_formation or ('4-2-2-2' if wants_two else '4-2-3-1')
    single_central_slot = wants_two and formation.rsplit('-', 1)[-1] in ('1', '3')
    if wants_two and not single_central_slot:
        setup = '두 공격수 모두 타겟맨 · 중앙에 위치'
        striker_play = '한 명은 니어 포스트, 다른 한 명은 파 포스트로 들어가게 움직여 보세요. 둘이 동시에 공 쪽으로 내려오면 한 명을 먼저 수동으로 침투시키세요.'
    else:
        setup = '중앙 타겟맨 · 중앙에 위치'
        striker_play = '크로스를 올리기 전에 타겟맨이 센터백 앞이나 반대쪽 포스트로 움직이는지 확인하세요.'

    if single_central_slot:
        intro = f'{formation}을 유지하면 중앙 톱 한 명을 기준으로 시작하세요. 중앙 타겟맨 둘을 쓰고 싶다면 4-2-2-2 같은 투톱 포메이션이 맞아요.'
    else:
        intro = '공격수는 박스 중앙에, 크로스를 올리는 선수는 터치라인 쪽에 두고 두 역할을 분리해 보세요.'
    if not known_formation:
        intro = f'{formation} 예시예요. {intro}'
    current = (profile.get('crossing_settings') or {}) if formation == profile.get('formation') else {}
    fsl_reference = _crossing_reference(formation, message, current)
    steps = [
        {'label': '중앙 공격수 개인 전술', 'setting': setup, 'play': striker_play},
        {'label': '측면 선수 개인 전술', 'setting': 'LM·RM 또는 LW·RW · 측면에 위치',
         'play': '올리는 쪽 윙어로 폭을 확보한 뒤, 가까운 포스트와 먼 포스트 중 공격수가 수비를 벗어난 쪽으로 올려보세요.'},
    ]
    coach_settings = None
    check = 'FSL 설정을 출발점으로 삼고, 한 번에 한 항목만 바꿔 얼마나 자주 헤딩 기회를 만드는지 비교해보세요.'
    if not fsl_reference:
        _, preset = formation_preset(formation, '측면 크로스·헤딩',
                                    unavailable=f'현재 보유한 FSL 자료에서 {formation}의 크로스 설정을 확인하지 못했어요.')
        coach_settings = preset['settings']
        if wants_two and not single_central_slot:
            steps = [steps[0], *(step for step in preset['personal'][1:] if step['label'] != '다른 중앙 공격수')]
        else:
            steps = preset['personal']
        check = preset['verification']
    heading = next((metric for group in profile.get('own_groups') or [] for metric in group['metrics']
                    if metric['id'] == 'shooting:heading'), {})
    usage = heading.get('usage_sample')
    heading_share = {
        'shots': usage['success'], 'total_shots': usage['trials'], 'matches': usage['observed_matches'],
        'value': heading['usage_share'],
    } if usage and usage['trials'] and heading.get('usage_share') is not None else None
    return {
        'kind': 'crossing_plan', 'formation': formation, 'title': '측면 크로스 · 헤딩 전술', 'intro': intro,
        'steps': steps, 'coach_settings': coach_settings,
        'check': check,
        'metric': heading if heading.get('value') is not None else None,
        'heading_share': heading_share, 'fsl_reference': fsl_reference,
    }


@lru_cache(maxsize=1)
def _archive() -> list[dict]:
    path = Path(__file__).with_name('data') / 'fsl_match_tactics.json'
    return json.loads(path.read_text(encoding='utf-8'))


def _references(formation: str, message: str) -> tuple[list[dict], str | None]:
    archive = _archive()
    names = {entry['name'] for entry in archive if len(entry['name']) >= 2}
    requested = next((name for name in sorted(names, key=len, reverse=True)
                      if re.search(rf'(?<![a-zA-Z0-9]){re.escape(name)}(?![a-zA-Z0-9])', message, re.I)), None)
    refs = []
    for entry in archive:
        if entry['formation'] != formation or requested and requested != entry['name']:
            continue
        refs.append({'name': entry['name'], 'date': entry['date'], 'league': entry['league'],
                     'round': entry['round'], 'opponent': entry['opponent'],
                     'url': f"https://esports.fconline.nexon.com/FSL/Player?n4PlayerIndex={entry['player_id']}&tab=3",
                     'image_url': entry['image_url'],
                     'settings': entry['team']})
    return refs, requested


def _formation_tactics(formation: str, message: str) -> tuple[str, dict | None]:
    references, requested = _references(formation, message)
    labels = {key: label for key, label, *_ in TEAM_FIELDS}
    choices = [(ref, tuple((key, ref['settings'][key]) for key in labels if ref['settings'].get(key) is not None))
               for ref in references]
    choices = [(ref, settings) for ref, settings in choices if settings]
    focus = _play_focus(message)
    if not choices:
        scope = f'{requested} 선수의 ' if requested else ''
        return formation_preset(formation, focus[0] if focus else None,
                                unavailable=f'현재 보유한 FSL 자료에서 {scope}{formation} 팀 전술을 확인하지 못했어요.')

    support = Counter(settings for _, settings in choices)

    def rank(choice):
        ref, settings = choice
        fit, direction_score = 0, 0
        for key, direction, _ in focus[1] if focus else ():
            value = ref['settings'].get(key)
            if isinstance(direction, tuple) and value in direction:
                fit += 1
            elif direction in ('lower', 'higher') and type(value) is int:
                fit += 1
                direction_score += value if direction == 'higher' else -value
        return fit, direction_score, len(settings), support[settings], ref['date']

    ref, settings = max(choices, key=rank)
    count = support[settings]
    fit = rank((ref, settings))[0]
    selection = f'이 설정 조합은 확인한 {formation} 전술 {len(choices)}건 중 {count}건에서 나왔어요.'
    if focus and fit:
        selection = f'{focus[0]}에 맞는 항목을 먼저 봤어요. {selection}'
    selection += ' 조건이 같으면 더 최근 경기의 설정을 골랐어요.'
    values = '\n'.join(f'{labels[key]} · {value}' for key, value in settings)
    answer = f'{formation} FSL 팀 전술\n\n{values}\n\n{selection}'
    return answer, {
        'kind': 'formation_plan', 'formation': formation, 'selection_reason': selection,
        'source': {key: ref[key] for key in _SOURCE_FIELDS},
        'settings': [{'label': labels[key], 'value': value} for key, value in settings],
    }


def _crossing_reference(formation: str, message: str, current: dict) -> dict | None:
    references, _ = _references(formation, message)
    candidates = []
    for ref in references:
        width, box = (ref['settings'].get(key) for key in _CROSSING_TEAM_FIELDS)
        if type(width) is int and type(box) is int:
            candidates.append((width, box, ref))
    if not candidates:
        return None
    # Keep both settings from one match and favor width and box support together.
    width, box, ref = max(candidates, key=lambda row: (min(row[:2]), row[0], row[1], row[2]['date']))
    same_settings = sum((w, b) == (width, box) for w, b, _ in candidates)
    selection_reason = (
        f'측면 공간과 박스 안 지원을 함께 확보할 수 있게, 두 값이 모두 높은 조합을 우선했어요. '
        f'공격 폭 {width}·박스 안 선수 {box} 조합은 같은 포메이션 {len(candidates)}건 중 {same_settings}건에서 확인됐어요.'
        if len(candidates) > 1 else '같은 포메이션에서 공격 폭과 박스 안 선수 값이 모두 확인된 경기예요.'
    )
    application_reason = '측면에서 공을 올릴 공간과 박스 안에서 크로스를 받을 선수를 함께 확보하려는 설정이에요.'
    if current.get('offwidth') == width and type(current.get('offplayerinbox')) is int:
        if current['offplayerinbox'] < box:
            application_reason = '내 공격 폭은 유지하고 박스 안 선수를 늘려 크로스를 받을 선택지를 확보하는 안이에요.'
        elif current['offplayerinbox'] == box:
            application_reason = '두 값이 내 피드와 같아요. 팀 전술을 유지하고 아래 개인 전술부터 적용해 보세요.'
    return {'source_count': len(candidates), 'source': {key: ref[key] for key in _SOURCE_FIELDS},
            'selection_reason': selection_reason, 'application_reason': application_reason,
            'settings': [{'label': label, 'value': ref['settings'][key], 'current': current.get(key)}
                         for key, label in _CROSSING_TEAM_FIELDS.items()]}


def _improvement(before, after, direction) -> bool:
    if before == after:
        return False
    if direction in ('higher', 'lower'):
        return type(before) is int and type(after) is int and (after > before if direction == 'higher' else after < before)
    return after in direction and before not in direction


def _setting_options(rules, mine: dict, refs: list[dict], used: set):
    for key, direction, reason in rules:
        if key in used or key not in mine:
            continue
        label, before = mine[key]
        eligible = [(ref['settings'][key], ref) for ref in refs
                    if key in ref['settings'] and _improvement(before, ref['settings'][key], direction)]
        if not eligible:
            continue
        numeric = direction in ('higher', 'lower')
        target, ref = max(eligible, key=lambda item: (-abs(item[0] - before) if numeric else 0, item[1]['date']))
        if len(eligible) == 1:
            selection = '같은 포메이션에서 현재 설정을 원하는 방향으로 바꾼 값을 확인한 경기예요.'
        elif numeric:
            selection = f'조건에 맞는 {len(eligible)}건 중 현재 값에서 조정 폭이 가장 작았어요. 조정 폭이 같으면 최신 경기 값을 골랐어요.'
        else:
            selection = f'현재 설정에서 원하는 방향으로 바뀌는 {len(eligible)}건 중 가장 최근 경기의 설정이에요.'
        yield key, {'label': label, 'before': before, 'after': target, 'reason': reason, 'selection_reason': selection,
                    'source': {k: ref[k] for k in _SOURCE_FIELDS}}


def _weaknesses(profile: dict) -> dict:
    ranker = profile.get('ranker', {})
    findings = (*ranker.get('weaknesses', []),
                *(item for group in ranker.get('by_group', {}).values() for item in group.get('weaknesses', [])))
    return {item['id']: item for item in findings}


def _focused_plan(focus, profile: dict, mine: dict, references: list[dict]) -> tuple[dict, list[dict]]:
    title, rules, ids, guidance = focus
    recorded = {metric['id']: metric for group in profile.get('own_groups') or [] for metric in group['metrics']
                if metric.get('value') is not None and metric.get('matches')}
    metrics = [recorded[key] for key in ids if key in recorded]
    option = next(_setting_options(rules, mine, references, set()), None) if metrics else None
    changes = [option[1]] if option else []
    weaknesses = _weaknesses(profile)
    priority = next((weaknesses[key] for key in ids if key in recorded and key in weaknesses), None)
    return {'title': title, 'guidance': guidance, 'metrics': metrics,
            'priority': {'id': priority['id'], 'benchmark': priority['reference']} if priority else None}, changes


def recommend_tactics(feed_id: str | None, profile: dict, message: str) -> tuple[str, dict | None]:
    if requested_formation := parse_formation(message):
        return _formation_tactics(requested_formation, message)
    if not feed_id:
        return '경기 검색에서 내 공개 피드를 연결한 뒤 분석을 시작해주세요.', None
    if profile.get('feed_id') != feed_id:
        return '내 경기 기록과 연결된 피드를 확인할 수 없어요. 연결한 피드로 경기 분석을 다시 시작해주세요.', None
    snapshot = get_public_feed(feed_id)
    formation = parse_formation(snapshot['formation'])
    mine = {field['key']: (field['label'], field['value']) for field in snapshot.get('team_tactics', [])
            if field['status'] == 'present'}
    if not formation or snapshot.get('mode') != 1 or not mine:
        return '연결한 피드에서 1대1 포메이션과 전술 값을 확인할 수 없어요.', None
    references, requested = _references(formation, message)
    basis = {'formation': formation, 'source_count': len(references), 'feed_url': snapshot['source_url']}
    if focus := _play_focus(message):
        context, changes = _focused_plan(focus, profile, mine, references)
        return '', {**basis, 'focus': context, 'changes': changes}
    if not references:
        scope = f'{requested}의 ' if requested else ''
        return f'{scope}확인된 FSL 경기 자료에서 {formation} 전술을 찾지 못했어요.', None

    relevant = sorted((item for item in _weaknesses(profile).values() if item.get('family') in _RULES),
                      key=lambda item: item.get('score', 0), reverse=True)
    if not relevant:
        return '분석한 경기에서 설정과 연결할 만큼 충분한 보완 지표를 찾지 못했어요.', None
    used, covered, changes = set(), set(), []
    for finding in relevant:
        if finding['family'] in covered:
            continue
        if proposal := next(_setting_options(_RULES[finding['family']], mine, references, used), None):
            setting, change = proposal
            used.add(setting)
            covered.add(finding['family'])
            changes.append({**change, 'metric': finding['mine'], 'benchmark': finding['reference']})
        if len(changes) == 2:
            break
    if not changes:
        return f'{formation}의 FSL 전술은 확인했어요. 내 보완 지표에 맞는 설정 차이는 찾지 못했어요.', None
    return '', {**basis, 'changes': changes}
