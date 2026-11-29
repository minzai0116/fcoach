"""Recognize common FC Online chat spelling before choosing an answer."""

import re


_SPELLING = re.compile(r'훈\s*코(?!치)|집\s*훈|팀\s*[캐케]미|모멘트|어케')
_CANONICAL = {'훈코': '훈련코치', '집훈': '집중 훈련', '팀캐미': '팀컬러', '팀케미': '팀컬러',
              '모멘트': '모먼트', '어케': '어떻게'}
_SHORT_TRAIT = re.compile(
    r'(?:(?<![가-힣a-z])|(?<=두심)|(?<=스스))(트릭|라브)'
    r'(?=두심|스스|(?:(?:이랑|은|는|이|가|을|를|로만|로|만|도))?(?![가-힣a-z]))', re.I
)
_TRAITS = {'트릭': '트릭스터', '라브': '라인 브레이커'}


def normalize_question(message: str) -> str:
    message = _SPELLING.sub(lambda match: _CANONICAL[re.sub(r'\s+', '', match[0])], message)
    return _SHORT_TRAIT.sub(lambda match: _TRAITS[match[1]], message)
