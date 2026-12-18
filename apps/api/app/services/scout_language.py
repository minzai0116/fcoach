"""Recognize common FC Online chat spelling before choosing an answer."""

import re


_SPELLING = re.compile(
    r'훈\s*코(?!치)|집\s*훈|팀\s*[캐케]미|모멘트|어케|센\s*백|윙포(?!워드)|신특|'
    r'피방|빠찡코|빠징코|파칭코|빠칭(?!코)|열쇠샵|추천점|맴버[십쉽]|'
    r'즉구|즉판|와태|좌\s*윙(?!백)|우\s*윙(?!백)|(?<![가-힣])아크로(?!바틱)|(?<![가-힣])직강|'
    r'포메(?=$|\W|(?:는|로|를|도|좀|추천)(?!이션))'
)
_CANONICAL = {'훈코': '훈련코치', '집훈': '집중 훈련', '팀캐미': '팀컬러', '팀케미': '팀컬러',
              '모멘트': '모먼트', '어케': '어떻게', '센백': '센터백', '윙포': '윙 포워드',
              '신특': '신규 특성', '피방': 'PC방', '빠찡코': '빠칭코', '빠징코': '빠칭코', '파칭코': '빠칭코',
              '맴버십': '멤버십', '맴버쉽': '멤버십',
              '빠칭': '빠칭코', '열쇠샵': '열쇠 상점', '추천점': '추천 좀', '포메': '포메이션',
              '즉구': '즉시 구매', '즉판': '즉시 판매', '와태': '와일드 태클러',
              '좌윙': '왼쪽 윙', '우윙': '오른쪽 윙', '아크로': '아크로바틱 피니셔 ', '직강': '직접 강화'}
_SHORT_TRAIT = re.compile(
    r'(?:(?<![가-힣a-z])|(?<=두심)|(?<=스스)|(?<=크포))(트릭|라브)'
    r'(?=두심|스스|크포|(?:(?:이랑|은|는|이|가|을|를|로만|로|만|도))?(?![가-힣a-z]))', re.I
)
_TRAITS = {'트릭': '트릭스터', '라브': '라인 브레이커'}
_PREDATOR_COMBO = re.compile(r'(?<![가-힣])(프파|프와)(?=(?:이랑|랑|중|은|는|이|가|를|도|로)?(?![가-힣]))')
_PREDATOR_TRAITS = {'프파': '프레데터 파이터', '프와': '프레데터 와일드 태클러'}
_COUPON_RATE = re.compile(r'(?<![\d.,])(100|[1-9]\d?)\s*(?=수쿠)')
_CARD_NICKNAME = re.compile(r'(?<![가-힣a-z0-9])(?:넘세두|no7두|bcd두|dcb두)(?=$|[^a-z0-9가-힣]|(?:은|는|랑|이랑|와|과|보다)(?![가-힣]))', re.I)
_FSL_TYPO = re.compile(r'(?<![a-z])((?:25|26)?)fls(?=$|[^a-z0-9]|(?:1[0-3]|[1-9])\s*(?:강|카))', re.I)


def normalize_question(message: str) -> str:
    message = re.sub(r'연계\s*지리는', '연계 좋은', message)
    message = re.sub(r'(?<=억)\s*(?:내로|내)(?=$|\s|[.!?]|로|추천)', ' 이하로', message)
    message = _FSL_TYPO.sub(r'\1FSL', message)
    message = _SPELLING.sub(lambda match: _CANONICAL[re.sub(r'\s+', '', match[0])], message)
    message = _PREDATOR_COMBO.sub(lambda match: _PREDATOR_TRAITS[match[0]], message)
    message = _COUPON_RATE.sub(r'\1% ', message)
    message = _CARD_NICKNAME.sub(
        lambda match: ('NO7' if match[0].lower() in ('넘세두', 'no7두') else 'DCB') + ' 크리스티아누 호날두', message,
    )
    return _SHORT_TRAIT.sub(lambda match: _TRAITS[match[1]], message)
