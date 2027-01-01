from __future__ import annotations

import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from app.services.metadata_catalog import season_meta_map as _season_meta_map
from app.services.player_datacenter import (
    DatacenterError, affiliation_colors, card_ability, card_price, card_ranker_appearances, feature_colors,
)
from app.services.player_names import player_name_catalog
from app.services.scout_notices import normalized
from app.services.scout_price import format_bp
from app.services.scout_team_names import mentions_common_team, team_mentions


_POOL = ThreadPoolExecutor(max_workers=4)
_PRICE_POOL = ThreadPoolExecutor(max_workers=4)
_VERSUS = re.compile(r'\s*(?:(?<![a-z])(?:versus|vs)(?![a-z])|(?<=[강카])vs)\.?\s*', re.I)
_SEPARATOR = re.compile(r'(?<=[가-힣a-z0-9])(?:이랑|랑|하고|와|과)\s+|(?<=[강카])(?:이랑|랑)\s*|\s+(?:대|와|과)\s+', re.I)
_BUDGET_PHRASE = re.compile(r'(?<!\d)\d[\d,.]*\s*(?:조(?:\s*\d[\d,.]*\s*억)?|억)\s*(?:BP|비피)?\s*'
                            r'(?:이하|이상|미만|초과|정도|내외|까지)?', re.I)
_GRADE = re.compile(r'(?<!\d)(1[0-3]|[1-9])\s*(?:강|카)(?!드)|\+\s*(1[0-3]|[1-9])(?!\d)|(?<!백)([금은])카')
_CHOOSE = re.compile(r'비교|차이|(?:뭐|머)\s*(?:가|씀|쓰|쓸)|나은|나을|낫나|어떤|어느|좋(?:을까|지|아|나|음)|추천|누구|고민|골라|택\s*1|쓸래|쓸까|쓰겠')
_OR = re.compile(r'\s*(?:아니면|혹은)\s*')
_BETTER_THAN = re.compile(r'(?<=[강카])\s*보다\s*')
_LINEUP_SETUP = re.compile(r'\s+(?=[A-Za-z][A-Za-z0-9_-]{1,15}\s*시즌(?:은|이면|이라면)\s+)')
_CLASS_REFINEMENT = re.compile(r'(?<![A-Za-z0-9])(?:\d{2}\s*(?:FSL|TOTS|TS|토츠)|'
                               r'EVO[-_ ]?(?:CU|EP)|ECU|EEP|에보(?:씨유|이피))(?![A-Za-z0-9])', re.I)
_SEASON_LABELS = {'UCL': ('챔스', '챔'), 'TS': ('토츠',), 'TOTS': ('토츠',), 'TOTY': ('토티',)}
_NUMERIC_GRADE = r'(?:1[0-3]|[1-9])\s*(?:강|카)(?!드)'
_SHORT_GRADE = re.compile(r'(?:1[0-3]|[1-9])(?=$|[\s/+,.?!)~～]|vs\b)(?!\s*(?:억|조|만|천|bp|원|시|등|명|번|장|회|시즌))', re.I)
_SEASON_END = rf'(?=$|[^a-z0-9]|{_NUMERIC_GRADE}|{_SHORT_GRADE.pattern})'
_SEASON_TOKEN = r'(?:\d{2}(?:토츠|토티|챔스|챔)|[a-z0-9_-]{2,12}?)'
_LISTED_SEASONS = re.compile(
    rf'(?<![a-z0-9])({_SEASON_TOKEN})(?:\s*(?:{_NUMERIC_GRADE}|[금은]카))?'
    rf'\s*([,/])\s*({_SEASON_TOKEN}){_SEASON_END}', re.I
)
_PLAYER_ALIASES = {
    '메시': '리오넬 메시',
    '카세미루': '카제미루', '다니 카르바할': '카르바할',
    '반바': '마르코 반바스텐', '반바스텐': '마르코 반바스텐', '호돈': '호나우두', '호돈신': '호나우두',
    '이삭': '알렉산데르 이사크', '이사크': '알렉산데르 이사크',
    '토레스': '페르난도 토레스', '살라': '모하메드 살라', '음바페': '킬리안 음바페',
    '반니': '뤼트 반니스텔로이', '사카': '부카요 사카', '수아레스': '루이스 수아레스',
    '셰우': '안드리 셰우첸코', '리제': '리스 제임스', '바페': '킬리안 음바페',
    '트릭두': '크리스티아누 호날두', '브페': '브루누 페르난데스', '제비': '에우제비우',
    '메냥': '마이크 메냥', '흐비차': '크바라츠헬리아', '쥐디거': '안토니오 뤼디거',
    '쇨로트': 'A. 쇨로트', '베켄': '베켄바워', '요랜테': '마르코스 요렌테',
    '앙리': '티에리 앙리', '러시': '이언 러시', '고스트': '이언 러시', '오펜다': '로이스 오펜다',
    '크레스포': '에르난 크레스포', '에토': '사뮈엘 에토', '즐라탄': '즐라탄 이브라히모비치', '라우타로': '라우타로 마르티네스',
    '벤제마': '카림 벤제마', '홀란': '엘링 홀란', '홀란드': '엘링 홀란',
    '호날두': '크리스티아누 호날두', '모드리치': '루카 모드리치', '베컴': '데이비드 베컴',
    '쿠르투아': '티보 쿠르투아', '발베르데': '페데리코 발베르데',
    '비니': '비니시우스', '벨링엄': '주드 벨링엄',
    '에밀신': '에미 마르티네스', '에밀마': '에미 마르티네스', '편케파': '케파 아리사발라가',
    '게히': '마크 게히', '캠벨': '솔 캠벨', '엔소': '엔소 페르난데스', '쿨리발리': '칼리두 쿨리발리',
}
ROLE_SLOTS = {
    'striker': ('ST', 'LS', 'RS', 'CF', 'LF', 'RF'),
    'wide': ('LW', 'RW', 'LM', 'RM', 'LAM', 'RAM'),
    'middle': ('CAM', 'CM', 'LCM', 'RCM', 'CDM', 'LDM', 'RDM'),
    'defence': ('CB', 'LCB', 'RCB', 'LB', 'RB', 'SW', 'LWB', 'RWB'),
    'keeper': ('GK',),
}
CF_NEARBY_POSITIONS = ('ST', 'LS', 'RS', 'CAM')
_CROSS_FINISH_STATS = ('골 결정력', '위치 선정', '발리슛', '헤더')
_RUN_SPEED_STATS = ('속력', '가속력')
_LINK_STATS = ('짧은 패스', '시야', '볼 컨트롤')
_FINISH_STATS = ('골 결정력', '위치 선정')
_STRIKER_GROUPS = (
    ('박스 마무리', (*_FINISH_STATS, '침착성')),
    ('침투', _RUN_SPEED_STATS),
    ('연계', _LINK_STATS),
)
_PARTNER_MARK = re.compile(r'(?<![가-힣])(?:짝(?:으로|은|을|이랑)?|짝꿍|파트너(?:로|는)?|옆에)(?![가-힣])')
FOCUS_STATS = {
    'striker_overview': ('공격수 종합', tuple(stat for _, stats in _STRIKER_GROUPS for stat in stats)),
    'duo': ('투톱 역할', (*_LINK_STATS, *_FINISH_STATS)),
    'headers': ('헤딩 마무리', ('헤더', '점프', '위치 선정', '몸싸움')),
    'pace': ('침투', ('속력', '가속력', '위치 선정', '골 결정력')),
    'finish': ('마무리', ('골 결정력', '위치 선정', '슛 파워', '침착성')),
    'control': ('볼 운반', ('드리블', '볼 컨트롤', '민첩성', '밸런스')),
    'cross': ('측면 연결', ('크로스', '커브', '짧은 패스', '가속력')),
    'cross_and_runs': ('크로스 마무리·침투', (*_CROSS_FINISH_STATS, *_RUN_SPEED_STATS)),
    'pass': ('패스', ('짧은 패스', '긴 패스', '시야', '침착성')),
    'defence': ('수비', ('대인 수비', '가로채기', '태클', '몸싸움')),
    'keeper': ('선방', ('GK 다이빙', 'GK 반응속도', 'GK 위치 선정', 'GK 핸들링')),
}
_DEFAULT_FOCUS = {'striker': 'striker_overview', 'wide': 'control', 'middle': 'pass', 'defence': 'defence', 'keeper': 'keeper'}
_COST_FOCUS = {'value': '구매 비용', 'salary': '급여'}


def uses_versus(message: str) -> bool:
    return bool(_VERSUS.search(message))


def comparison_question(message: str) -> bool:
    if uses_versus(message):
        return True
    if not _CHOOSE.search(message):
        return False
    if (_BETTER_THAN.search(message) or _OR.search(message) or implicit_card_separator(message) is not None
            or _listed_season_separator(message) is not None):
        return True
    parts = _SEPARATOR.split(message, maxsplit=1)
    if len(parts) != 2:
        return False
    if len(_GRADE.findall(message)) >= 2:
        return True
    catalog = player_name_catalog.get()
    return all(_find_ids(part, catalog) for part in parts)


def role_for_question(message: str) -> str | None:
    patterns = {'keeper': r'골키퍼|키퍼', 'striker': r'원톱|투톱|공격수|스트라이커|\b(?:ST|LS|RS|CF|LF|RF)\b',
                'wide': r'윙|측면|\b(?:LM|RM|LW|RW)\b', 'middle': r'수미|미드필더|공미|중미|볼란치|\b(?:CDM|CM|CAM)\b',
                'defence': r'센터백|풀백|수비수|\b(?:CB|LB|RB|LCB|RCB)\b'}
    return next((role for role, pattern in patterns.items() if re.search(pattern, message, re.I)), None)


def _season_codes() -> dict[str, tuple[int, ...]]:
    codes = {}
    names = {}
    for season, item in _season_meta_map().items():
        code = item['image'].rsplit('/', 1)[-1].split('.', 1)[0].upper()
        if re.fullmatch(r'[A-Z0-9_-]*[A-Z][A-Z0-9_-]*', code):
            codes[code] = (*codes.get(code, ()), season)
            if title := re.fullmatch(r'[^()]+\(([^()]+)\)', item.get('name', '').strip()):
                name = title[1].upper()
                if len(name) >= 5:
                    names[name] = (*names.get(name, ()), season)
    extras = {'아이콘': codes.get('ICON', ()), 'DP': codes.get('25DP', ()),
              '모먼트': codes.get('ICONTM', ()), '귀속모먼트': codes.get('ICONTM_B', ()),
              '교불모먼트': codes.get('ICONTM_B', ()), 'ICON TM': codes.get('ICONTM', ()),
              'FSL': (*codes.get('25FSL', ()), *codes.get('26FSL', ())),
              'UP': codes.get('26UP', ()), '구UP': codes.get('UP', ()), '구 UP': codes.get('UP', ()),
              'KB': codes.get('26KB', ()), '더비라이벌': codes.get('DR', ()),
              '더비 라이벌': codes.get('DR', ()), 'ECU': codes.get('EVO_CU', ()),
              '에보씨유': codes.get('EVO_CU', ()), '에보 CU': codes.get('EVO_CU', ()),
              '에보CU': codes.get('EVO_CU', ()), 'EEP': codes.get('EVO_EP', ()),
              '에보이피': codes.get('EVO_EP', ()), '에보 EP': codes.get('EVO_EP', ()),
              '에보EP': codes.get('EVO_EP', ()),
              '에보': (*codes.get('EVO_CU', ()), *codes.get('EVO_EP', ())),
              '토츠': tuple(season for code, ids in codes.items() if re.fullmatch(r'\d{2}(?:TS|TOTS)', code) for season in ids)}
    for code, ids in codes.items():
        if '_' in code:
            extras[code.replace('_', '-')] = ids
            extras[code.replace('_', ' ')] = ids
            extras[code.replace('_', '')] = ids
        if match := re.fullmatch(r'(\d{2})(UCL|TS|TOTS|TOTY)', code):
            for alias in _SEASON_LABELS[match[2]]:
                key = match[1] + alias
                extras[key] = (*extras.get(key, ()), *ids)
        if re.fullmatch(r'\d{2}UP', code):
            extras[code[:2] + '업'] = ids
    return {**names, **codes, **{key: value for key, value in extras.items() if value}}


@lru_cache(maxsize=8)
def _season_pattern(options: tuple[str, ...]) -> re.Pattern:
    return re.compile(r'(?<![a-z0-9])(' + '|'.join(map(re.escape, sorted(options, key=len, reverse=True))) + ')' + _SEASON_END, re.I)


def _season_at(text: str, seasons: dict[str, tuple[int, ...]]) -> tuple[str | None, tuple[int, ...]]:
    if not seasons:
        return None, ()
    match = _season_pattern(tuple(seasons)).search(text)
    if not match:
        return None, ()
    name = match[1].upper()
    if name in ('모먼트', 'ICONTM', 'ICON TM') and re.search(r'귀속|교불|거래\s*불가', text[:match.end()+12]):
        return name, seasons.get('ICONTM_B', ())
    return name, seasons.get(name, ())


def normalize_card_grades(message: str) -> str:
    if not re.search(r'[a-z]\d{1,2}(?=$|[\s/+,.?!)~～]|vs\b)', message, re.I):
        return message
    seasons = _season_codes()
    added = []
    for season in _season_pattern(tuple(seasons)).finditer(message) if seasons else ():
        if grade := _SHORT_GRADE.match(message, season.end()):
            added.append(grade.end())
    for offset in reversed(added):
        message = message[:offset] + '강' + message[offset:]
    return message


def card_class(message: str) -> tuple[str | None, tuple[int, ...]]:
    return _season_at(message, _season_codes())


def mentioned_player_aliases(message: str) -> set[str]:
    return {name for alias, name in _PLAYER_ALIASES.items()
            if re.search(r'(?<![가-힣])' + re.escape(alias)
                         + r'(?=$|[^가-힣]|빼고|대신|(?:은|는|이랑|랑|이|가|을|를|도)(?:$|[^가-힣]))', message)}


def _listed_season_separator(message: str, seasons: dict[str, tuple[int, ...]] | None = None) -> int | None:
    if not (pairs := list(_LISTED_SEASONS.finditer(message))):
        return None
    known = _season_codes() if seasons is None else seasons
    return next((match.start(2) for match in pairs if match[1].upper() != match[3].upper()
                 and match[1].upper() in known and match[3].upper() in known), None)


def implicit_card_separator(message: str, seasons: dict[str, tuple[int, ...]] | None = None) -> int | None:
    grade_count = len(list(_GRADE.finditer(message)))
    shared = bool(grade_count and re.search(r'둘\s*다|둘\s*모두', message))
    if grade_count < 2 and not shared:
        return None
    seasons = _season_codes() if seasons is None else seasons
    matches = list(_season_pattern(tuple(seasons)).finditer(message)) if seasons else []
    if len(matches) == 2 and (shared or _card_grade(message[matches[0].end():matches[1].start()])
                              and _card_grade(message[matches[1].end():])):
        return matches[1].start()
    return None


def preferred_fsl(ids: list[int], seasons: dict[str, tuple[int, ...]]) -> int | None:
    if len({card % 1_000_000 for card in ids}) != 1:
        return None
    recent = next((season_set for name, season_set in sorted(seasons.items(), reverse=True)
                   if re.fullmatch(r'\d{2}FSL', name) and any(card // 1_000_000 in season_set for card in ids)), ())
    return next((card for card in ids if card // 1_000_000 in recent), None)


def _find_ids(text: str, catalog: dict[int, str], *, allow_surname: bool = True) -> list[int]:
    text = _BUDGET_PHRASE.sub(' ', text)
    compact = normalized(text)
    folded = text.casefold().replace('i\u0307', 'i').replace('ı', 'i')
    known_names = set(catalog.values())
    tokens = {normalized(name): name for name in known_names}
    tokens.update({normalized(alias): full for alias, full in _PLAYER_ALIASES.items() if full in known_names})
    selected = set()
    for token, name in sorted(tokens.items(), key=lambda item: -len(item[0])):
        if len(token) < 2:
            continue
        if len(token) >= 4:
            start = compact.find(token)
            if start >= 0 and name not in selected:
                selected.add(name)
                compact = compact[:start] + ' ' + compact[start + len(token):]
        elif name not in selected and token in folded and re.search(
                r'(?<![A-Za-z가-힣])' + re.escape(token)
                + r'(?=$|[^A-Za-z가-힣]|(?:를|이|가|은|는|을|도|랑|와|과|보다|으로|로)(?:\s|$))', text, re.I):
            selected.add(name)
    if not selected and allow_surname:
        selected = {name for name in known_names
                    if ' ' in name and len(short := name.rsplit(' ', 1)[1]) >= 2 and short in text
                    and re.search(r'(?<![가-힣])' + re.escape(short)
                                  + r'(?:이랑|랑|와|과|보다|이|가|은|는|을|를|도)?(?![가-힣])', text)}
    return [sp_id for sp_id, name in catalog.items() if name in selected]


def _partner_reference(message: str) -> tuple[str | None, str]:
    marker = _PARTNER_MARK.search(message)
    if not marker:
        return None, message
    prefix = message[:marker.start()].rstrip()
    words = list(re.finditer(r'[가-힣]+', prefix))
    if not words or words[-1].end() != len(prefix):
        return None, message
    names = {normalized(name): name for name in player_name_catalog.get().values()}
    names.update(_PLAYER_ALIASES)
    for word in reversed(words[-4:]):
        mention = prefix[word.start():]
        if not re.fullmatch(r'[가-힣]+(?:\s+[가-힣]+)*', mention):
            break
        if name := names.get(normalized(mention)):
            # Prefer the whole name when the adjacent words resolve to the same player.
            start = word.start()
            for earlier in reversed([item for item in words[-4:] if item.start() < start]):
                if normalized(prefix[earlier.start():]) == normalized(name):
                    start = earlier.start()
                    break
            end = marker.end()
            return name, message[:start] + ' ' + message[end:]
    return None, message


def _card_grade(text: str) -> int | None:
    if match := _GRADE.search(text):
        return int(match[1] or match[2]) if not match[3] else {'금': 8, '은': 5}[match[3]]
    return None


def card_source(sp_id: int, grade: int, title: str) -> dict:
    return {'title': title, 'url': f'https://fconline.nexon.com/DataCenter/PlayerInfo?n1Strong={grade}&spid={sp_id}'}


def _comparison_setup(message: str) -> tuple[str, str]:
    for match in _LINEUP_SETUP.finditer(message):
        first = message[:match.start()]
        if re.search(r'비교|더\s*나을|낫나|어느\s*쪽|뭐가\s*좋', first):
            return first, message[match.end():]
    return message, ''


def _card_refs(message: str, fallback_sp_id: int | None = None) -> tuple[list[tuple[int, int]], str | None]:
    message = normalize_card_grades(message)
    message, _ = _comparison_setup(message)
    separator = (_VERSUS if uses_versus(message) else _OR if _OR.search(message) else
                 _BETTER_THAN if _BETTER_THAN.search(message) else _SEPARATOR)
    segments = separator.split(message, maxsplit=1)
    seasons = _season_codes()
    if separator is _SEPARATOR and (index := implicit_card_separator(message, seasons)) is not None:
        segments = [message[:index], message[index:]]
    if len(segments) != 2 and (index := _listed_season_separator(message, seasons)) is not None:
        segments = [message[:index], message[index + 1:]]
    if len(segments) != 2:
        return [], '두 카드의 시즌·선수명·강화 단계를 알려주세요. 예를 들어 “모먼트 반바 8강 vs 26FSL 반바 10강”처럼 적을 수 있어요.'
    catalog = player_name_catalog.get()
    if not seasons or not catalog:
        raise DatacenterError('공식 선수·시즌 목록을 잠시 불러오지 못했습니다.')
    left_end = re.split(r'[?!。]\s*|\.\s+', segments[0])[-1]
    if _season_at(left_end, seasons)[1]:
        segments[0] = left_end
    grades = [_card_grade(part) for part in segments]
    same_grade = re.search(r'둘\s*다\s*([금은]카|(?:1[0-3]|[1-9])\s*(?:강|카))', message)
    if same_grade:
        shared = _card_grade(same_grade[1])
        grades = [grade or shared for grade in grades]
    if any('백금' in part and grade is None for part, grade in zip(segments, grades)):
        return [], '백금 카드는 11~13강 중 몇 강으로 비교할까요?'
    specified = next((grade for grade in grades if grade), None)
    reference_grade = specified or 8
    refs = []
    inferred_season = False
    for i, part in enumerate(segments):
        label, season_ids = _season_at(part, seasons)
        if not season_ids:
            player_ids = _find_ids(_GRADE.sub(' ', part), {card: name for card, name in catalog.items() if card < 1_000_000})
            players = list(dict.fromkeys(catalog[card] for card in player_ids))
            who = players[0] if len(players) == 1 else f'{i + 1}번 카드'
            return [], f'{who}의 시즌 코드를 알려주세요. 카드에 적힌 모먼트, 26FSL 같은 표시를 그대로 적으면 돼요.'
        narrowed = {sp_id: name for sp_id, name in catalog.items() if sp_id // 1_000_000 in season_ids}
        names = re.sub(re.escape(label), ' ', part, count=1, flags=re.I)
        player_text = _GRADE.sub(' ', names)
        ids = _find_ids(player_text, narrowed)
        if not ids:
            explicit = {catalog[sp_id] for sp_id in _find_ids(player_text, catalog)}
            if len(explicit) == 1:
                return [], (f'공식 카드 목록에서 {label} 시즌 {next(iter(explicit))} 카드를 확인하지 못했어요. '
                            '시즌 표기를 확인하거나 비교할 다른 시즌을 알려주세요.')
        if not ids:
            ids = _find_ids(_GRADE.sub(' ', message), narrowed)
        if not ids and fallback_sp_id and not _find_ids(_GRADE.sub(' ', message), catalog):
            ids = [sp_id for sp_id in narrowed if sp_id % 1_000_000 == fallback_sp_id % 1_000_000]
        if not ids:
            return [], f'{label} 시즌에서 해당 선수를 특정하지 못했어요. 선수 이름을 한 번 더 적어주세요.'
        if len(ids) > 1 and label == 'FSL' and specified is not None and (selected := preferred_fsl(ids, seasons)):
            ids = [selected]
            inferred_season = True
        if len(ids) > 1:
            names = list(dict.fromkeys(narrowed[sp_id] for sp_id in ids))
            if len({sp_id // 1_000_000 for sp_id in ids}) > 1 and len(names) == 1:
                example = {'에보': 'EVO-CU·EVO-EP', '토츠': '25토츠·26토츠'}.get(label, '25FSL·26FSL')
                return [], f'{names[0]}의 {label} 카드가 여러 시즌에 있어요. {example}처럼 구체적인 시즌명을 적어주세요.'
            return [], f'{label} 시즌에서 후보가 여러 명이에요 ({", ".join(names[:4])}). 비교할 선수의 전체 이름을 알려주세요.'
        refs.append((ids[0], grades[i] or reference_grade))
    if refs[0] == refs[1]:
        return [], '두 항목이 같은 시즌·강화 카드예요. 비교할 다른 시즌이나 강화 단계를 알려주세요.'
    if specified is None:
        note = '강화 단계를 적지 않아 두 카드를 같은 8강 기준으로 비교했어요. “둘 다 11강”처럼 이어서 바꿀 수 있어요.'
    elif None in grades:
        note = f'한쪽만 적은 {specified}강을 두 카드에 같은 기준으로 적용했어요.'
    else:
        note = None
    if inferred_season:
        note = ' '.join(filter(None, (note, '“FSL”은 해당 선수의 확인된 최신 FSL 시즌을 적용했어요.')))
    return refs, note


def single_card_ref(message: str, *, default_grade: int | None = None) -> tuple[int, int] | None:
    seasons = _season_codes()
    # “베르바토프 DR시즌” and “DR 베르바토프” refer to the same card.
    text = re.sub(r'(?<=[A-Za-z0-9])(?=시즌|클래스)', ' ', message)
    season, season_ids = _season_at(text, seasons)
    if not season_ids:
        return None
    catalog = player_name_catalog.get()
    names = re.sub(re.escape(season), ' ', text, count=1, flags=re.I)
    ids = _find_ids(_GRADE.sub(' ', names),
                    {sp_id: name for sp_id, name in catalog.items() if sp_id // 1_000_000 in season_ids})
    grade = _card_grade(message) or default_grade
    return (ids[0], grade) if len(ids) == 1 and grade is not None else None


def refine_comparison(original: str, message: str) -> str | None:
    primary, setup = _comparison_setup(original)
    season = _CLASS_REFINEMENT.search(message)
    grade = _GRADE.search(message)
    if not season and not grade:
        return None
    remainder = _CLASS_REFINEMENT.sub('', message)
    remainder = normalized(_GRADE.sub('', remainder))
    if not re.fullmatch(r'(?:그럼|그러면)?(?:둘다)?(?:이야|야|이에요|으로|로|입니다|이요|요)?', remainder):
        return None
    if season:
        label = season[0]
        if label[0].isdigit():
            generic = 'FSL' if label.upper().endswith('FSL') else '토츠'
        else:
            generic = '에보'
        primary, count = re.subn(r'(?<![A-Za-z0-9])' + generic + _SEASON_END,
                                 label, primary, count=1, flags=re.I)
        if not count and not grade:
            return None
    if grade and _card_grade(grade[0]) in (11, 12, 13) and '백금' in primary:
        primary = re.sub(rf'백금(?:카)?(?!카|\s*{_NUMERIC_GRADE})', grade[0], primary)
    elif grade and not _GRADE.search(primary):
        primary = f'{primary} {grade[0]}'
    return f'{primary} {setup}' if setup else primary


def shared_grade_followup(message: str, *, has_comparison: bool = False) -> int | None:
    subjects = r'(?:둘다|둘모두|두카드(?:모두)?|두선수(?:모두)?)'
    grade = re.fullmatch(
        r'(?:그럼|그러면|그렇다면|이번엔)?' + subjects + ('?' if has_comparison else '')
        + r'([금은]카|(?:1[0-3]|[1-9])(?:강|카))(?:이야|야|이에요|이요|요|이면|면|이라면|일때|은|는|으로(?:올리면|(?:다시)?(?:비교|추천)해줘)?)?',
        normalized(message),
    )
    if not grade:
        return None
    return _card_grade(grade[1])


def card_grade_followup(message: str, refs: list) -> list[tuple[int, int]] | None:
    if len(refs) != 2 or not (grade := _card_grade(message)):
        return None
    season, ids = card_class(message)
    if not ids or sum(ref[0] // 1_000_000 in ids for ref in refs) != 1:
        return None
    remaining = normalized(_GRADE.sub('', re.sub(re.escape(season), '', message, count=1, flags=re.I)))
    if not re.fullmatch(r'(?:그럼|그러면)?(?:요|이야|로|으로|이면|으로비교해줘|로비교해줘)?', remaining):
        return None
    return [(card, grade if card // 1_000_000 in ids else old_grade) for card, old_grade, *_ in refs]


def _comparison_price(sp_id: int, grade: int) -> str | None:
    try:
        return card_price(sp_id, grade)['bp']
    except DatacenterError:
        return None


def _card(sp_id: int, grade: int) -> dict:
    price = _PRICE_POOL.submit(_comparison_price, sp_id, grade)
    ability = card_ability(sp_id, grade)
    return {**ability, 'sp_id': sp_id, 'grade': grade, 'bp': price.result()}


def _focus(message: str, role: str, model_focus: str | None) -> tuple[str, str]:
    text = normalized(message)
    if ('크로스' in text and '침투' in text and re.search(r'함께|둘다|병행', text)
            and not re.search(r'크로스보다|크로스보단|침투보다|침투보단', text)):
        return 'cross_and_runs', '질문에서 크로스 마무리와 침투를 함께 요청했어요.'
    explicit = (('pace', r'침투|뒷공간|속가'), ('headers', r'헤딩|헤더|공중볼'), ('cross', r'크로스'),
                ('finish', r'마무리|골결'), ('control', r'드리블|볼운반|체감'), ('pass', r'빌드업|패스|연계'),
                ('defence', r'태클|몸싸움|수비'), ('value', r'가성비|저렴|가격우선'), ('salary', r'급여우선|낮은급여'))
    for key, pattern in explicit:
        if re.search(pattern, text):
            label = _COST_FOCUS[key] if key in _COST_FOCUS else FOCUS_STATS[key][0]
            return key, f'질문에서 요청한 {label}에 초점을 맞췄어요.'
    if role == 'striker':
        return 'striker_overview', '공격수의 박스 마무리, 뒷공간 침투, 패스 연계를 함께 비교했어요.'
    return (model_focus if model_focus in FOCUS_STATS and model_focus not in ('duo', 'striker_overview')
            else _DEFAULT_FOCUS[role]), '요청한 포지션에 필요한 능력치를 비교했어요.'


def _pair_affiliation(message: str, affiliations: list[dict]) -> tuple[dict | None, list[str]]:
    pair = re.search(r'([가-힣A-Za-z0-9+·ㆍ, /]{2,48})\s*투\s*톱', message)
    if not pair:
        return None, []
    catalog = player_name_catalog.get()
    matches = _find_ids(pair[1], catalog)
    by_name = {}
    for sp_id in matches:
        by_name.setdefault(catalog[sp_id], []).append(sp_id)
    if len(by_name) != 2:
        return None, []
    representatives = []
    for ids in by_name.values():
        identities = Counter(sp_id % 1_000_000 for sp_id in ids).most_common(2)
        if len(identities) == 2 and identities[0][1] == identities[1][1]:
            return None, []
        # The catalog also includes bare player IDs. Use a playable seasonal card.
        cards = [sp_id for sp_id in ids if sp_id >= 100_000_000 and sp_id % 1_000_000 == identities[0][0]]
        if not cards:
            return None, []
        representatives.append(min(cards))
    try:
        players = list(_POOL.map(lambda sp_id: card_ability(sp_id, 1), representatives))
    except DatacenterError:
        return None, []
    nation = players[0].get('nation')
    if not nation or nation != players[1].get('nation'):
        return None, []
    shared = next((team for team in affiliations if team['name'] == nation
                   and all(team['id'] in player['color_ids'] for player in players)), None)
    return shared, list(by_name) if shared else []


def _match_affiliation(message: str, affiliations: list[dict]) -> dict | None:
    named = {}
    for color, mention in team_mentions(message, affiliations):
        name = normalized(color['name'])
        if name != normalized(mention[1]) or not name.isascii() and len(name) >= 3 or re.match(
                r'\s*(?:팀\s*(?:컬러|[캐케]미)|[캐케]미|스쿼드|투\s*톱|선수|소속|국대)', message[mention.end():]):
            named[color['id']] = color
    return next(iter(named.values())) if len(named) == 1 else None


def named_affiliation(message: str) -> dict | None:
    return _match_affiliation(message, affiliation_colors())


def _colors(message: str, feed: dict | None, card_colors: set[int]) -> tuple[str | None, list[dict], list[str]]:
    if re.search(r'팀|케미|캐미|원톱|투\s*톱|쓰리톱|스쿼드|현역|소속', message) or mentions_common_team(message):
        affiliations = affiliation_colors()
        named = _match_affiliation(message, affiliations)
        pairing = []
        if named is None:
            named, pairing = _pair_affiliation(message, affiliations)
        if named:
            team = normalized(named['name'])
            text = normalized(message)
            related = [color for color in feature_colors() if team in normalized(color['name'])]
            related.sort(key=lambda color: (normalized(color['name']) in text, color['id'] in card_colors, color['id']), reverse=True)
            return named['name'], [{**named, 'category': 'affiliation'}, *({**color, 'category': 'feature'} for color in related)], pairing
    if not re.search(r'내\s*(?:팀|스쿼드|피드)|현재\s*(?:팀|스쿼드|피드)|팀컬러|케미|캐미', message):
        return None, [], []
    colors = [c for c in (feed or {}).get('team_colors', []) if c['category'] in ('affiliation', 'feature') and c.get('id')]
    return None, sorted(colors, key=lambda c: (c['category'] != 'affiliation', -c['players']))[:3], []


def _price_names(message: str, cards: list[dict]) -> list[str]:
    if cards[0]['sp_id'] % 1_000_000 == cards[1]['sp_id'] % 1_000_000 or cards[0]['name'] == cards[1]['name']:
        return [f"{card['name']} {card['season_code']} {card['grade']}강" for card in cards]
    question = normalized(message)
    return [max((alias for alias, name in _PLAYER_ALIASES.items() if name == card['name'] and alias in question),
                key=len, default=card['name']) for card in cards]


def _situational_summary(metrics: list[dict], names: tuple[str, str]) -> str | None:
    def better(labels: tuple[str, ...]) -> int | None:
        scores = [sum(row['values'][i] for row in metrics if row['label'] in labels) for i in range(2)]
        return None if scores[0] == scores[1] else int(scores[1] > scores[0])

    finisher = better(_CROSS_FINISH_STATS)
    runner = better(_RUN_SPEED_STATS)
    if finisher is None or runner is None or finisher == runner:
        return None
    return (f'크로스를 받아 마무리할 때는 {names[finisher]} 쪽이 앞서요. '
            f'침투에 쓰는 속력·가속력은 {names[runner]} 쪽이 높아요.')


def _striker_summary(metrics: list[dict], cards: list[dict], names: tuple[str, str]) -> list[str]:
    by_label = {row['label']: row['values'] for row in metrics}
    wins = [[], []]
    for role, labels in _STRIKER_GROUPS:
        if not all(label in by_label for label in labels):
            continue
        gap = sum(by_label[label][0] - by_label[label][1] for label in labels)
        if not gap:
            continue
        index = int(gap < 0)
        label = max(labels, key=lambda key: by_label[key][index] - by_label[key][1 - index])
        values = by_label[label]
        wins[index].append((role, f'{label} {values[index]} 대 {values[1 - index]}'))
    if not any(wins):
        return ['확인된 수치에서 역할별 뚜렷한 우위를 찾지 못했어요.']
    lines = []
    for index, name in enumerate(names):
        strengths = ', '.join(f'{role}({evidence})' for role, evidence in wins[index])
        tradeoffs = ', '.join(role for role, _ in wins[1 - index])
        detail = f'{strengths}에서 앞서요.' if strengths else '비교한 역할 지표에서 우위를 확인하지 못했어요.'
        if tradeoffs:
            detail += f' {tradeoffs}에서는 {names[1 - index]} 쪽이 앞서요.'
        profile = cards[index]['profile'] or {}
        feet = [profile.get(key) for key in ('left_foot', 'right_foot')]
        if all(type(value) is int for value in feet):
            detail += f' 발 능력치는 {feet[0]}/{feet[1]}이에요.'
        lines.append(f'{name} · {detail}')
    return lines


_DEFAULT_STRIKER_WEIGHTS = (0.50, 0.27, 0.23)


def _team_striker_context(profile: dict) -> tuple[tuple[float, ...], int | None, str]:
    shooting = ((profile.get('ranker') or {}).get('by_group') or {}).get('shooting', {}).get('weaknesses', [])
    for finding in shooting:
        if finding['id'] in {'shooting:conversion', 'shooting:box_inside'}:
            return (0.74, 0.16, 0.10), 0, (
                f"팀 {finding['label']}({finding['mine']['value']:.1%})을 보완하는 데도 맞아요."
            )
    style = profile.get('play_style') or {}
    if style.get('status') == 'available':
        hints = {'tiki': ('짧은 패스 비중', '짧게 주고받는 전개'), 'second': ('2선 선수 슈팅 비중', '2선의 슈팅을 살리는 전개')}
        hint = hints.get(style.get('id'))
        if hint and any(item['label'] == hint[0] and item.get('value') is not None for item in style.get('evidence', [])):
            return (0.45, 0.24, 0.31), 2, f"{hint[1]}에도 잘 맞아요."
    return _DEFAULT_STRIKER_WEIGHTS, None, ''


def _striker_scores(metrics: list[dict], weights: tuple[float, ...]) -> list[float]:
    by_label = {row['label']: row['values'] for row in metrics}
    scores = [0.0, 0.0]
    for weight, (_, labels) in zip(weights, _STRIKER_GROUPS):
        rows = [by_label[label] for label in labels if label in by_label]
        if rows:
            for i in range(2):
                scores[i] += weight * sum(row[i] for row in rows) / len(rows)
    return scores


def _recommendation(winner: int, focus: str, cards: list[dict], gains: list[dict],
                    context: str, team: str | None, prices: list[int | None],
                    prefer_cost: bool) -> str:
    card, other = cards[winner], cards[1 - winner]
    name = f"{card['season_code']} {card['name']} {card['grade']}강"
    reasons = [f'{name}을 추천해요.']
    if team:
        reasons.append(f'{team} 팀컬러를 적용할 수 있어요.')
    if gains and focus not in _COST_FOCUS:
        metrics = [f"{row['label']} {row['values'][winner]} 대 {row['values'][1 - winner]}" for row in gains[:2]]
        reasons.append(f"{', '.join(metrics)}에서 앞서요.")
    elif prefer_cost and not team:
        reasons.append('주요 역할 능력치 차이가 작아요.')

    bp, other_bp = prices[winner], prices[1 - winner]
    has_price_gap = bp is not None and other_bp is not None and bp != other_bp
    if has_price_gap:
        difference = format_bp(abs(bp - other_bp))
        reasons.append(f'기준가가 {difference} {"낮아요" if bp < other_bp else "높아요"}.')
    salary_delta = card['salary'] - other['salary']
    if salary_delta:
        subject = "급여도" if has_price_gap else "급여는"
        reasons.append(f'{subject} {abs(salary_delta)} {"낮아요" if salary_delta < 0 else "높아요"}.')
    elif focus == 'salary':
        reasons.append(f'두 카드의 급여는 {card["salary"]}로 같아요.')
    if context:
        reasons.append(context)
    return ' '.join(reasons)


def _duo_summary(partner: str, metrics: list[dict], names: tuple[str, str], feed: dict | None,
                 eligibility: list[bool] | None) -> str:
    verified = [p for p in (feed or {}).get('players', []) if p.get('lineup_role') == 'starter'
                and normalized(p.get('name', '')) in (normalized(partner), normalized(partner.split()[-1]))]
    lines = [f'{partner} 옆에 설 선수는 맡길 역할에 따라 달라져요.']
    if len(verified) == 1:
        player = verified[0]
        card_label = ' '.join(str(part) for part in (player.get('season_code'), f"{player['grade']}강" if player.get('grade') else None) if part)
        position = player.get('position') or '포지션 미확인'
        lines.append(f"연결된 피드의 {partner} 등록 정보는 {position}{(' · ' + card_label) if card_label else ''}입니다.")
    permitted = [i for i in range(2) if eligibility is None or eligibility[i]]
    for labels, role in ((_LINK_STATS, f'{partner}의 뒷공간 침투에 맞춰 파트너가 내려와 연결할 때'),
                         (_FINISH_STATS, f'{partner}의 볼 운반 뒤 파트너가 박스에서 마무리할 때')):
        rows = [row for row in metrics if row['label'] in labels]
        if not rows or not permitted:
            continue
        sums = [sum(row['values'][i] for row in rows) for i in range(2)]
        winner = max(permitted, key=sums.__getitem__)
        if len(permitted) == 2 and sums[0] == sums[1]:
            continue
        best = max(rows, key=lambda row: row['values'][winner] - row['values'][1 - winner])
        evidence = (f"{best['label']} {best['values'][winner]} 대 {best['values'][1 - winner]}"
                    if best['values'][winner] > best['values'][1 - winner] else '팀컬러 자격')
        lines.append(f'{role}는 {names[winner]} 쪽을 먼저 볼 만해요. ({evidence})')
    return '\n'.join(lines)


def compare_cards(message: str, profile: dict, feed: dict | None, model_focus: str | None = None,
                  confirmed_cards: list[tuple[int, int]] | None = None, *, fallback_sp_id: int | None = None,
                  style_message: str | None = None) -> dict:
    partner, comparison_message = _partner_reference(message)
    refs, note = (confirmed_cards, None) if confirmed_cards else _card_refs(comparison_message, fallback_sp_id)
    if not refs:
        return {'answer': note, 'sources': [], 'needs_card_details': True}
    if refs[0] == refs[1]:
        return {'answer': '두 항목이 같은 시즌·강화 카드예요. 비교할 다른 시즌이나 강화 단계를 알려주세요.',
                'sources': [], 'needs_card_details': True}
    cards_future = [_POOL.submit(_card, *pair) for pair in refs]
    usage_future = {sp_id: _POOL.submit(card_ranker_appearances, sp_id) for sp_id in dict.fromkeys(sp_id for sp_id, _ in refs)}
    cards = [future.result() for future in cards_future]
    requested_role = role_for_question(message)
    common_role = next((role for role, slots in ROLE_SLOTS.items()
                        if all(set(slots) & card.get('positions', {}).keys() for card in cards)), None)
    different_roles = not (requested_role or common_role) and all(card.get('positions') for card in cards)
    role = requested_role or common_role or 'striker'
    focus, focus_reason = _focus(style_message or message, role, model_focus)
    if different_roles and focus == 'striker_overview':
        if any(set(card['positions']).intersection(('CDM', 'LDM', 'RDM')) for card in cards):
            focus = 'pass'
        elif any(set(card['positions']).intersection(ROLE_SLOTS['defence']) for card in cards):
            focus = 'defence'
    if partner and role == 'striker' and not re.search(r'침투|뒷공간|속가|크로스|헤딩|헤더|공중볼|마무리\s*(?:위주|우선)|시세|가성비|급여', style_message or message):
        focus = 'duo'
    focus_label, attrs = FOCUS_STATS[focus if focus in FOCUS_STATS else _DEFAULT_FOCUS[role]]
    focus_label = _COST_FOCUS.get(focus, focus_label)
    metrics = [{'label': key, 'values': [card['attributes'][key] for card in cards]} for key in attrs
               if all(key in card['attributes'] for card in cards)]

    eligibility = [set(card['color_ids']) for card in cards]
    team, colors, pairing = _colors(message, feed, eligibility[0] | eligibility[1])
    compatibility = [{'name': color['name'], 'category': color['category'],
                      'eligible': [color['id'] in card_colors for card_colors in eligibility]} for color in colors]
    same_color = compatibility[0]['eligible'] if compatibility and compatibility[0]['category'] == 'affiliation' else None
    weights, context_group, team_context = _team_striker_context(profile) if focus == 'striker_overview' else ((), None, '')
    quality = (_striker_scores(metrics, weights) if weights
               else [sum(metric['values'][i] for metric in metrics) for i in range(2)])
    prices = [int(card['bp']) if card['bp'] else None for card in cards]
    sales = all(price is not None for price in prices)
    near_equal = focus == 'striker_overview' and bool(metrics) and abs(quality[0] - quality[1]) < 2
    prefer_cost = near_equal and context_group != 0 and (
        abs(cards[0]['salary'] - cards[1]['salary']) >= 2 or (sales and min(prices) * 100 < max(prices) * 85))
    def rank(index):
        card = cards[index]
        value = -(prices[index] or 0) if sales else 0
        priority = {'value': value, 'salary': -card['salary']}.get(focus, quality[index])
        factors = (-card['salary'], value, quality[index]) if prefer_cost else (priority, quality[index], -card['salary'], value)
        return (same_color[index] if same_color else False, *factors)
    order = sorted(range(2), key=rank, reverse=True)
    winner, other = order
    picked = cards[winner]
    preferred = f"{picked['season_code']} {picked['name']} {picked['grade']}강"
    left, right = _price_names(message, cards)
    situational = (_situational_summary(metrics, (left, right)) if focus == 'cross_and_runs'
                   and (same_color is None or same_color == [True, True]) else None)
    reasons = []
    if partner and focus == 'duo':
        reasons.append(_duo_summary(partner, metrics, (left, right), feed, same_color))
    elif partner:
        reasons.append(f'{partner}와 함께 쓸 선수를 고르는 질문이에요. {focus_reason}')
    else:
        reasons.append('등록 포지션과 공통 능력치를 확인했어요.' if different_roles else focus_reason)
    if different_roles:
        listed = ['·'.join(card['positions']) for card in cards]
        reasons.append(f"{cards[0]['name']}의 등록 포지션은 {listed[0]}, {cards[1]['name']}의 등록 포지션은 {listed[1]}이에요.")
    if pairing:
        reasons.append(f"{'·'.join(pairing)}의 공통 국적인 {team} 팀컬러로 비교했어요.")
    if same_color and same_color[winner] and not same_color[other]:
        reasons.append(f"{compatibility[0]['name']} 소속 팀컬러 자격을 기준으로 {preferred} 쪽이 맞아요.")
    elif same_color == [False, False]:
        reasons.append(f"두 카드 모두 {compatibility[0]['name']} 소속 팀컬러 대상에서 확인되지 않았어요. 이 팀컬러를 유지하려면 다른 카드를 찾는 편이 맞아요.")
    elif situational:
        reasons.append(situational)
    elif focus == 'value' and not sales:
        reasons.append('두 카드의 시세가 모두 확인되면 구매 비용을 비교할 수 있어요.')
    if focus == 'striker_overview':
        reasons.extend(_striker_summary(metrics, cards, (left, right)))
    gains = [row for row in metrics if row['values'][winner] > row['values'][other]]
    if gains and not situational and focus not in ('duo', 'striker_overview'):
        reasons.append('수치에서 앞서는 항목은 ' + ', '.join(f"{row['label']} {row['values'][winner]} 대 {row['values'][other]}" for row in gains[:3]) + '입니다.')
    elif style_message and metrics and all(row['values'][0] == row['values'][1] for row in metrics):
        reasons.append(f'{focus_label}에 쓰인 {", ".join(row["label"] for row in metrics)} 수치가 모두 같아요.')
    if sales and prices[0] != prices[1]:
        difference = prices[0] - prices[1]
        reasons.append(f"{left} 기준가는 {right}보다 {format_bp(abs(difference))} {'높아요' if difference > 0 else '낮아요'}.")
    left_salary, right_salary = (card['salary'] for card in cards)
    reasons.append(f'급여는 두 카드 모두 {left_salary}입니다.' if left_salary == right_salary
                   else f'급여는 {left} {left_salary}, {right} {right_salary}입니다.')
    if re.search(r'현역\s*(?:케미|캐미|팀컬러)', message):
        reasons.append('현역 특성 팀컬러의 실제 적용은 팀컬러 이름과 나머지 선발 구성이 필요해요. 표에서 확인한 자격은 표시된 팀컬러 기준입니다.')
    if note:
        reasons.append(note)
    if _comparison_setup(comparison_message)[1]:
        reasons.append('이 표의 시세와 급여는 비교한 두 카드 기준이에요. 함께 적어준 다른 포지션의 카드는 별도로 비교할 수 있어요.')

    display_cards = [{key: card[key] for key in ('sp_id', 'name', 'salary', 'overall', 'grade', 'season_code', 'bp', 'summary', 'profile', 'gold_traits', 'attributes', 'positions')}
                     for card in cards]
    sources = [card_source(card['sp_id'], card['grade'], f"넥슨 데이터센터 · {card['season_code']} {card['name']} {card['grade']}강")
               for card in cards]
    if feed and feed.get('source_url') and (partner or (compatibility and team is None)):
        sources.append({'title': '연결한 공식 스쿼드 피드', 'url': feed['source_url']})
    preferred_index = None if (focus == 'duo' or situational or different_roles and focus not in _COST_FOCUS or same_color == [False, False]
                               or rank(winner) == rank(other) or (focus == 'value' and not sales)
                               or (not metrics and focus not in _COST_FOCUS and same_color not in ([True, False], [False, True]))) else winner
    fit = compatibility[0]['name'] if same_color in ([True, False], [False, True]) else None
    relevant_context = ''
    if weights and gains:
        group_order = sorted(range(len(weights)), key=weights.__getitem__, reverse=True)
        for group in group_order:
            labels = _STRIKER_GROUPS[group][1]
            advantage = sum(row['values'][winner] - row['values'][other] for row in metrics if row['label'] in labels)
            if advantage > 0:
                gains = [row for row in gains if row['label'] in labels]
                if group == context_group and not prefer_cost:
                    default = _striker_scores(metrics, _DEFAULT_STRIKER_WEIGHTS)
                    if group == 0 or default[winner] <= default[other]:
                        relevant_context = team_context
                break
    gains = sorted(gains, key=lambda row: row['values'][winner] - row['values'][other], reverse=True)
    personal_pick = (_recommendation(winner, focus, cards, gains, relevant_context, fit, prices, prefer_cost)
                     if preferred_index is not None else None)
    return {'answer': '\n\n'.join(reasons), 'sources': sources,
            'card_comparison': {'cards': display_cards, 'metrics': metrics, 'focus': focus_label, 'team_colors': compatibility, 'team_color_scope': team,
                                'ranker_usage': [usage_future[sp_id].result() for sp_id, _ in refs],
                                'preferred': preferred_index, 'personal_pick': personal_pick}}
