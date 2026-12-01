"""Read the previous purchase counts supplied by the user."""

import re

from app.services.scout_notices import normalized


_PAST_PURCHASE = re.compile(
    r'(?<![\d.,-])(\d{1,4}|한|두|세|네)\s*(?:개|회|번)\s*(?:를\s*)?(?:이미\s*)?'
    r'(?:샀[가-힣]*|구매\s*(?:했[가-힣]*|함|완료)|사\s*뒀[가-힣]*|삼(?=\W|$))'
)
_COUNTS = {'한': 1, '두': 2, '세': 3, '네': 4}
_SEPARATOR = r'[;!。\n]|\?(?!strPid=)|(?<!\d),|,(?!\d)|\b(?:그리고|근데|참고로|대신)\s+'
_CLAUSES = re.compile(r'\[[^\]\n]*\]|\([^\)\n]*\)|(?P<separator>' + _SEPARATOR + ')', re.I)
_PRODUCT_PRICE = re.compile(r'(?<!\d)([\d,]+)\s*(FC|MC|MP|CASH|(?:넥슨\s*)?캐시)(?![a-z])', re.I)
_PRODUCT_ID = re.compile(r'(?:[?&]strPid=|상품번호\s*)(\d+)\b', re.I)
_QUERY_END = re.compile(r'현질(?:하면|할건데|할 건데)|(?:추천|비교|계산)해\s*줘|(?:뭐|머)\s*살까\b|(?:원|마넌|마논|만넌|처넌)으로')
_PAST_WORDS = re.compile(r'이미|벌써|전에')
_PRODUCT_PROMPT = '“7,900 FC 더블 선수팩 상자 1개 샀어”처럼 상품과 지금까지 산 개수를 알려주세요.'


def reports_purchase(message: str) -> bool:
    return bool(_PAST_PURCHASE.search(message))


def split_purchase_reports(message: str) -> tuple[str, list[tuple[str, int]]]:
    if not reports_purchase(message):
        return message, []
    remaining, reports = [], []
    parts = []
    offset = 0
    for separator in _CLAUSES.finditer(message):
        if separator['separator']:
            parts.append(message[offset:separator.start()])
            offset = separator.end()
    parts.append(message[offset:])
    for clause in parts:
        start = 0
        for match in _PAST_PURCHASE.finditer(clause):
            label = clause[start:match.start()].strip()
            prefix = list(_QUERY_END.finditer(label))
            if prefix:
                boundary = prefix[-1].end()
                remaining.append(label[:boundary])
                label = label[boundary:]
            count = int(match[1]) if match[1].isdecimal() else _COUNTS[match[1]]
            reports.append((_PAST_WORDS.sub('', label).strip(' .'), count))
            start = match.end()
        remaining.append(clause[start:])
    return ' '.join(remaining).strip(), reports


def apply_purchase_reports(products: list[dict], counts: dict[str, int], reports: list[tuple[str, int]]) -> tuple[dict[str, int], str]:
    updated = counts.copy()
    for label, count in reports:
        if pid := _PRODUCT_ID.search(label):
            matches = [row for row in products if row['id'] == int(pid[1])]
        else:
            price = _PRODUCT_PRICE.search(label)
            pool = products
            if price:
                currency = 'CASH' if price[2].endswith('캐시') else price[2].upper()
                amount = int(price[1].replace(',', ''))
                pool = [row for row in products if row['price'] == amount and row['currency'] == currency]
            detail = normalized(_PRODUCT_PRICE.sub('', label))
            details = (detail, re.sub(r'[은는을를도]$', '', detail))
            matches = [row for row in pool if any(len(hint) >= 3 and hint in normalized(row['name']) for hint in details)]
            if not matches and price:
                matches = pool
        if len(matches) != 1:
            if not matches:
                return counts, '구매한 상품을 확인하지 못했어요. ' + _PRODUCT_PROMPT
            options = '\n'.join(f"• {row['name']}" for row in matches[:4])
            return counts, '같은 조건의 상품이 여러 개 있어요. 아래에서 구매한 상품명과 횟수를 알려주세요.\n' + options
        updated[str(matches[0]['id'])] = count
    return updated, ''
