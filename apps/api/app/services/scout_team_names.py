"""Match community team names against the official affiliation catalog."""

import re
from functools import lru_cache

from app.services.scout_notices import normalized


_TEAM_ALIASES = {
    '맨체스터 유나이티드': ('맨유', '맨 utd', '맨유나이티드', '맹구', 'man utd'),
    '맨체스터 시티': ('맨시티', '맨체스터시티', '맹시티', 'man city', '시티'),
    'FC 바르셀로나': ('바르셀로나', '바르샤', '바르사', 'barça', 'barca'),
    '레알 마드리드': ('레알', 'real madrid'),
    '아틀레티코 마드리드': ('아틀레티코', '알레띠', '꼬마', 'ATM', 'AT 마드리드'),
    '레알 소시에다드': ('소시에다드',),
    '레알 베티스': ('베티스',),
    '비야레알 CF': ('비야레알',),
    '아스널': ('아스날', '아스날 FC'),
    '바이에른 뮌헨': ('뮌헨', '바이에른', '뮨헨'),
    '보루시아 도르트문트': ('도르트문트', '돌문', 'BVB'),
    '토트넘 홋스퍼': ('토트넘', '토트넘 핫스퍼'),
    '파리 생제르맹': ('PSG', '파리', '파리 생제르망'),
    '유벤투스': ('유베', '유벤'),
    '밀라노 FC': ('AC 밀란', 'AC밀란', '밀란'),
    '롬바르디아 FC': ('롬바르디아', '룸바르디아', '롬바', '룸바', '인테르', '인터 밀란', '인터밀란'),
    '대한민국': ('한국', '대한민국 국대', '한국 국대'),
    '네덜란드': ('네덜',),
    '포르투갈': ('포르투칼', '포국'),
    'SL 벤피카': ('벤피카',),
    'AS 모나코': ('모나코',),
    'SSC 나폴리': ('나폴리',),
    '뉴캐슬 유나이티드': ('뉴캐슬',),
    '바이엘 04 레버쿠젠': ('레버쿠젠',),
}
_LEFT = r'(?:(?<![가-힣a-z0-9])|(?<=[억조랑와과])|(?<=그럼)|(?<=이번엔)|(?<=그러면))'
_RIGHT = (r'(?=$|[^가-힣a-z0-9]|(?:팀|케미|캐미|스쿼드|공격진|'
          r'선수|현역|국대|소속|보강|원톱|투톱|쓰리톱|쓰다가|쓰다|비교|추천|제외|빼고|말고|보다|대비)|'
          r'(?:이라고|라고|잖아|자나|할까|할가)|'
          r'(?:이랑|랑|에서|에선|에서는|으로는|로는|으로|로|은|는|이|가|을|를|도|만|와|과|이면|면)'
          r'(?=$|[^가-힣a-z0-9]|(?:공격진|팀|스쿼드|비교|추천|짜|바꿔|다시|보강|제외|빼고|말고|보다|대비)|'
          r'(?<=[랑와과])))')


@lru_cache(maxsize=8)
def _name_pattern(names: tuple[str, ...]) -> re.Pattern:
    ordered = sorted(names, key=lambda name: -len(normalized(name)))
    alternatives = (r'\s*'.join(map(re.escape, name.split())) for name in ordered)
    return re.compile(_LEFT + '(' + '|'.join(alternatives) + ')' + _RIGHT, re.I)


_COMMON_TEAM_PATTERN = _name_pattern(tuple(name for official, aliases in _TEAM_ALIASES.items() for name in (official, *aliases)))


def mentions_common_team(message: str) -> bool:
    return bool(_COMMON_TEAM_PATTERN.search(message))


def is_common_team_name(message: str) -> bool:
    return bool(_COMMON_TEAM_PATTERN.fullmatch(message.strip()))


@lru_cache(maxsize=8)
def _catalog_names(names: tuple[str, ...]) -> tuple[re.Pattern, dict[str, str]]:
    aliases = {alias: name for name in names for alias in _TEAM_ALIASES.get(name, ())}
    return _name_pattern((*names, *aliases)), {
        **{normalized(alias): name for alias, name in aliases.items()}, **{normalized(name): name for name in names},
    }


def team_mentions(message: str, colors: list[dict]):
    if colors:
        by_name = {color['name']: color for color in colors}
        pattern, names = _catalog_names(tuple(by_name))
        for match in pattern.finditer(message):
            yield by_name[names[normalized(match[1])]], match


def team_name_matches(name: str, colors: list[dict]) -> bool:
    return bool(colors and name in _catalog_names(tuple(color['name'] for color in colors))[1])
