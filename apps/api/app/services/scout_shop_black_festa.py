"""Calculate the 2026 Black Festa's separate, time-limited FC rewards."""

from datetime import datetime
import re

from app.services.scout_shop_sources import KST, SHOP, item_key


URL = SHOP + 'Events/261126/BlackFesta'
TITLE = '넥슨 블랙 페스타'
_START = datetime(2026, 11, 26, 8, tzinfo=KST)
_END = datetime(2026, 12, 31, tzinfo=KST)
_FC_EXPIRY = datetime(2027, 1, 1, tzinfo=KST)
_BP_EXCHANGE_END_DAY = datetime(2027, 1, 7, tzinfo=KST).date()
_COIN_KEY = item_key('[블랙페스타] 쓸돌 코인')
_BP_PER_COIN = 1_700_000
_BONUSES = (
    (10, 900), (25, 2_000), (40, 2_000), (55, 2_000), (80, 3_000), (110, 3_500),
    (150, 4_000), (200, 5_000), (350, 27_000), (600, 35_000), (950, 40_000), (1_400, 60_000),
)
_QUESTION = re.compile(r'블랙\s*페스타|쓸돌')
_ENTRIES = r'(?<![\d,.])([0-9,]+)\s*(?:회|번)'
_PROGRESS = re.compile(
    rf'누적\s*(?:(?:참여|진행)\s*)?(?:횟수[가는은]?\s*)?{_ENTRIES}(?!\s*(?:하면|할|부터|보상|참여하면))'
    rf'|{_ENTRIES}\s*(?:까지\s*)?(?:는\s*)?(?:이미\s*)?'
    r'(?:(?:참여|진행|완료)\s*)?(?:했|했음|함|돌렸|깠|채웠|완료|이야|예요|이에요)'
    rf'|이미\s*{_ENTRIES}\s*(?:까지\s*)?(?:참여|진행)(?!\s*(?:하면|할|하[면려]))'
)
_QUANTITY = re.compile(r'(?:쓸돌\s*(?:코인)?|블랙\s*페스타\s*코인)\s*(?:이|을|은|는)?\s*([0-9,]+)\s*개|'
                       r'([0-9,]+)\s*개(?:의)?\s*(?:쓸돌\s*(?:코인)?|블랙\s*페스타\s*코인)')


def active(now: datetime) -> bool:
    return _START <= now < _END


def mentioned(text: str) -> bool:
    return bool(_QUESTION.search(text))


def _count(pattern: re.Pattern, text: str) -> int | None:
    if match := pattern.search(text):
        digits = next(group for group in match.groups() if group is not None).replace(',', '')
        if digits.isdecimal() and len(digits) <= 7:
            return int(digits)
    return None


def reported_progress(text: str) -> int | None:
    return _count(_PROGRESS, text)


def held_coins(text: str) -> int | None:
    return _count(_QUANTITY, text)


def is_coin(name: str) -> bool:
    return item_key(name) == _COIN_KEY


def product_coins(product: dict) -> int:
    return sum(count for name, count in product['components'] if is_coin(name))


def minimum_fc(coins: int, progress: int) -> int:
    return coins * 10 + sum(fc for entries, fc in _BONUSES if progress < entries <= progress + coins)


def estimate(coins: int, progress: int) -> dict:
    total = progress + coins
    milestones = [{'entries': entries, 'fc': fc} for entries, fc in _BONUSES if progress < entries <= total]
    bonus = sum(row['fc'] for row in milestones)
    next_bonus = next(({'entries': entries, 'fc': fc, 'remaining': entries - total}
                       for entries, fc in _BONUSES if entries > total), None)
    return {'coins': coins, 'prior_entries': progress, 'entries': total, 'bonus_fc': bonus,
            'minimum_fc': bonus + coins * 10, 'expected_fc': round(bonus + coins * (2 * 100 + 12 * 10) / 14, 2),
            'milestones': milestones, 'next_bonus': next_bonus, 'url': URL,
            'exchange_until': _END.isoformat(), 'fc_until': _FC_EXPIRY.isoformat()}


def answer(text: str, now: datetime, progress: int, *, record_progress: bool = False) -> str:
    coins = held_coins(text)
    if now >= _END:
        intro = '이번 블랙 페스타의 기간제 FC 교환은 12월 30일에 종료됐어요.'
        if now.astimezone(KST).date() <= _BP_EXCHANGE_END_DAY:
            amount = f' {coins:,}개라면 {coins * _BP_PER_COIN:,} BP예요.' if coins is not None else ''
            return intro + ' 1월 7일 점검 전까지 잔여 코인을 1개당 170만 BP로 교환할 수 있어요.' + amount
        return intro + ' 잔여 코인 BP 교환 기한은 1월 7일 점검 전이었어요.'
    if now < _START:
        return '이번 블랙 페스타 쓸돌 코인 상점은 11월 26일 점검 후에 열려요.'
    deadline = '코인으로 FC를 받는 기한은 12월 30일, 받은 기간제 FC 사용 기한은 12월 31일이에요.'
    if coins is None:
        if record_progress:
            reply = f'쓸돌 누적 {progress:,}회를 반영했어요. 같은 대화에서 다음 구매나 목표 BP를 계산할 때 이 횟수부터 이어갈게요.'
            if upcoming := estimate(0, progress)['next_bonus']:
                reply += f" 다음 확정 보너스는 {upcoming['remaining']:,}회 더 참여하면 받는 {upcoming['fc']:,} FC예요."
            return reply
        return ('쓸돌 코인이 들어 있는 대상 상품을 구매하면 코인을 받아요. 게임 내 쓸돌 코인 상점에서 '
                '1개를 쓰면 같은 확률의 14칸 중 1칸에서 10 FC(12칸) 또는 100 FC(2칸)를 받아요. '
                '누적 구간별 확정 보너스도 받을 수 있어요. MC 구매는 이벤트 대상에서 제외돼요.\n\n'
                + '\n'.join(' · '.join(f'{entries:,}회 {fc:,} FC' for entries, fc in _BONUSES[first:first + 4])
                            for first in range(0, len(_BONUSES), 4))
                + '\n\n“쓸돌 코인 30개 있고 누적 참여 20회야. 몇 FC 받아?”처럼 물으면 다음 보상까지 계산해요. ' + deadline)
    quote = estimate(coins, progress)
    if quote['milestones']:
        reached = ' · '.join(f"{row['entries']:,}회 {row['fc']:,} FC" for row in quote['milestones'])
        bonus = f"새로 받는 누적 보너스는 {quote['bonus_fc']:,} FC예요. ({reached})"
    else:
        bonus = '이번 참여에서 새로 받는 누적 보너스는 없어요.'
    upcoming = ''
    if following := quote['next_bonus']:
        upcoming = f" 다음 보너스는 {following['entries']:,}회 {following['fc']:,} FC로, {following['remaining']:,}개가 더 필요해요."
    return (f"기존 {progress:,}회에서 코인 {coins:,}개를 쓰면 누적 {quote['entries']:,}회예요. "
            f"기간제 FC는 최소 {quote['minimum_fc']:,} FC, 기댓값은 약 {quote['expected_fc']:,.0f} FC예요.\n\n"
            f'{bonus}{upcoming} {deadline}')
