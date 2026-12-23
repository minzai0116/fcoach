"""Currency and transfer-fee coupon answers backed by official FC Online guides."""

import re
from datetime import datetime, timedelta

from app.services.scout_coupon_events import EVENT_LIST, EVENTS, cached_routes
from app.services.scout_notices import normalized
from app.services.scout_shop_sources import KST, SHOP


NEXON = 'https://fconline.nexon.com'
FEE_GUIDE = f'{NEXON}/news/guide/view?n4articlesn=95'
PERIOD_GUIDE = f'{NEXON}/news/notice/view?n4ArticleSN=6083'
MILEAGE_GUIDE = f'{NEXON}/news/notice/view?n4ArticleSN=6073'
COACH_GUIDE = f'{NEXON}/news/guide/view?n4articlesn=156'
COIN_GUIDE = f'{EVENTS}/agent/reward/261029CSTU'
TOKEN_GUIDE = f'{EVENTS}/261029/s/EVOClassRewards'
EVO_SCHEDULE = f'{NEXON}/news/notice/view?n4ArticleSN=6385'
_EVO_WAVE_TWO = ('넥슨 2차 EVO 운영 변경 공지', f'{NEXON}/news/notice/view?n4ArticleSN=6421')
_EVO_RETURN_RESUMED = ('넥슨 EVO 반환 에이전트 재추가 안내', f'{NEXON}/news/notice/view?n4ArticleSN=6429')
_EVO_NEW_CLASSES = ('넥슨 신규 EVO 클래스 안내', f'{NEXON}/news/notice/view?n4ArticleSN=6418')
_EVO_ROSTER = ('넥슨 EVO 교환 가능 선수와 신규 특성', 'https://fco.vod.nexoncdn.co.kr/list/2026/12/EVO_vDE6lEjp.html')
_EVO_INSTANT_BUY = ('넥슨 12월 10일 즉시 구매 운영 안내', f'{NEXON}/news/notice/view?n4ArticleSN=6427')
_EVO_TOKEN_TWO = ('넥슨 2차 EVO 토큰·반환 기한', f'{EVENTS}/261210/s/illitRewards')
_BOOST_START = ('넥슨 BOOST START 신규·복귀 보상 안내', f'{NEXON}/news/notice/view?n4ArticleSN=6417')
CURRENCY_ALIASES = {
    'fc': 'FC', '에프씨': 'FC', '에프시': 'FC', 'mc': 'MC', '엠씨': 'MC', '엠시': 'MC',
    'mp': 'MP', '마일리지': 'MP', 'bp': 'BP', '비피': 'BP', 'cp': 'CP', '씨피': 'CP',
    'tc': 'TC', '티씨': 'TC', 'sc': 'SC', '에스씨': 'SC', 'gp': 'GP', 'gc': 'GC',
    '넥슨캐시': 'CASH', '넥슨 캐시': 'CASH',
}
_CURRENCY = re.compile(r'(?<![a-z])(' + '|'.join(CURRENCY_ALIASES) + r')(?![a-z])', re.I)

# Each tuple records verified participation, claim and item-use deadlines, in KST.
_COUPON_ROUTES = (
    ('한 칸 더!', 50, '포인트 교환소에서 400P 사용 · 1회', '2026-11-26T12:00', '2026-12-24', '2026-12-31', '2027-01-01', '/261126/s/OneMoreReward'),
    ('한 칸 더!', 100, '포인트 교환소에서 600P 사용 · 1회', '2026-11-26T12:00', '2026-12-24', '2026-12-31', '2027-01-01', '/261126/s/OneMoreReward'),
    ('선수 키우기', 30, '반복·특별 미션으로 500P 달성', '2026-11-12T11:45', '2026-12-10', '2026-12-17', '2026-12-17', '/261112/PlayerRaising'),
    ('Road to the Final', 100, '인게임 이벤트 상점에서 우승 보너스 토큰 2개 교환 · 계정당 1회', '2026-11-26T12:00', '2026-12-24T09:00', '2026-12-24T09:00', '2027-01-01', '/261126/s/RTTFRewards'),
    ('프리미엄 PC방 누적 접속', 30, '프리미엄 PC방에서 10시간 누적 접속', '2026-10-29', '2026-12-10', '2026-12-17', '2027-01-07', '/261029/s/JoinReward'),
    ('프리미엄 PC방 누적 접속', 40, '프리미엄 PC방에서 30시간 누적 접속', '2026-10-29', '2026-12-10', '2026-12-17', '2027-01-07', '/261029/s/JoinReward'),
    ('프리미엄 PC방 누적 접속', 50, '프리미엄 PC방에서 60시간 누적 접속', '2026-10-29', '2026-12-10', '2026-12-17', '2027-01-07', '/261029/s/JoinReward'),
)


def _reply(content: str, *sources: tuple[str, str]) -> dict:
    return {'answer': content, 'game_guide': True,
            'sources': [{'title': title, 'url': url} for title, url in dict.fromkeys(sources)]}


def _date(deadline: str) -> datetime:
    moment = datetime.fromisoformat(deadline)
    return moment.replace(tzinfo=KST) if moment.tzinfo is None else moment.astimezone(KST)


def _until(deadline: str) -> str:
    moment = _date(deadline)
    if not moment.hour and not moment.minute:
        moment -= timedelta(minutes=1)
    return f'{moment.month}/{moment.day} {moment:%H:%M}'


def coupon_answer(message: str, *, now: datetime | None = None) -> dict | None:
    text = normalized(message)
    if not re.search(r'수수료(?:할인)?(?:쿠폰|받|얻)|수쿠|(?:이적시장|수수료).{0,10}쿠폰|(?:판매|팔때).{0,8}쿠폰', text):
        return None
    if re.search(r'적용|어디서써|언제써|사용법|쓰는법|계산|실수령|어떻게써|쓰면', text) and not re.search(r'받|얻|획득|구해', text):
        return _reply('판매가 완료되면 이적시장 거래 목록에서 대금을 받을 때 쿠폰을 선택하세요. 적용 가능한 쿠폰과 할인 후 실수령 BP를 수령 화면에서 확인할 수 있어요.',
                      ('이적시장 수수료 할인 쿠폰 사용 안내', FEE_GUIDE))
    now = now or datetime.now(KST)
    rate = re.search(r'(?<!\d)(100|[1-9]\d?)\s*(?:%|퍼(?:센트)?|프로|(?=수쿠))', message)
    sources = []
    grouped = {}
    wants_pc = 'pc방' in text or '피시방' in text
    home_only = bool(re.search(r'집에서|pc방(?:말고|없이)|피시방(?:말고|없이)', text))
    current = cached_routes()
    refreshed = {(row[7], row[1]) for row in current}
    defaults = [row for row in _COUPON_ROUTES if (row[7], row[1]) not in refreshed]
    for name, percent, action, start, participate, claim, use, path in [*defaults, *current]:
        pc = 'PC방' in (name + action)
        if (not _date(start) <= now < min(_date(claim), _date(use))
                or rate and percent != int(rate[1]) or (home_only and pc) or (wants_pc and not home_only and not pc)):
            continue
        grouped.setdefault((name, participate, claim, use), []).append(f'{percent}% · {action}')
        sources.append((name + ' 공식 보상 안내', EVENTS + path))
    if not grouped:
        prefix = f'{rate[1]}% ' if rate else ''
        return _reply(f'현재 공식 일정에서 확인한 {prefix}쿠폰 중 요청 조건에 맞는 경로가 없어요. 최신 이벤트의 접속·플레이 보상에서 전체 수수료 할인 쿠폰을 확인해 보세요.',
                      ('넥슨 공식 이벤트 목록', EVENT_LIST))
    lines = ['이적시장 수수료 쿠폰 획득 경로']
    for (name, participate, claim, use), actions in grouped.items():
        timing = (f'참여 {_until(participate)}까지' if now < _date(participate)
                  else '참여 종료 · 조건을 이미 달성했다면 수령 가능')
        claim_text = f' · 수령 {_until(claim)}까지' if participate != claim else ''
        lines.append(f'{name}\n' + '\n'.join(f'• {action}' for action in actions)
                     + f'\n{timing}{claim_text} · 쿠폰 사용 {_until(use)}까지')
    return _reply('\n\n'.join(lines), *sources)


_CURRENCY_GUIDE = {
    'FC': ('FC는 PC·웹 상점 상품 구매에 쓰는 재화예요. 기간제 FC는 게임의 재화 버튼이나 웹 상점 마이페이지에서 만료일을 확인할 수 있어요.', ('기간제 FC·MC 안내', PERIOD_GUIDE)),
    'MC': ('MC는 FC 온라인 M에서 쓰는 재화예요. 게임 내 상점에서 MC 가격을 확인하고, 기간제 MC의 만료일은 모바일 재화 상세에서 확인하세요.', ('기간제 FC·MC 안내', PERIOD_GUIDE)),
    'MP': ('MP는 상품 구매 시 적립되는 마일리지예요. 공식 웹 상점의 마일리지 상품 탭에서 사용하고, 초기화 일정은 넥슨 공지에서 확인하세요.', ('마일리지 적립·사용 안내', MILEAGE_GUIDE)),
    'BP': ('BP는 선수 영입에 쓰는 이적시장 재화예요. 선수 판매 대금, 경기·이벤트 보상이나 BP 카드로 얻을 수 있어요.', ('넥슨 신규·복귀 구단주 가이드', f'{NEXON}/news/guide/view?n4articlesn=245')),
    'CP': ('CP는 훈련코치 즉시 모집 등에 쓰는 코칭 포인트예요. CP 카드가 들어 있는 보상은 이벤트 보상 안내에서 확인할 수 있어요.', ('훈련코치 튜토리얼', COACH_GUIDE)),
    'TC': ('TC는 클럽하우스 집중훈련과 전술훈련에 쓰는 트레이닝 코인이에요. 스폰서 미션과 이벤트에서 얻을 수 있어요.', ('넥슨 TC 공식 설명', COIN_GUIDE)),
    'SC': ('SC는 스페셜 코치 성장에 쓰는 재화예요. 이벤트 보상이나 해당 기간의 에이전트 교환 의뢰에서 얻을 수 있어요.', ('넥슨 에이전트 SC 교환 안내', COIN_GUIDE)),
    'GP': ('GP는 FC 온라인 M 선수 키우기 재화예요. 선수 육성에 쓰이며 해당 선수의 여정이 끝나면 소멸해요.', ('선수 키우기 업데이트', f'{NEXON}/news/notice/view?n4ArticleSN=6367')),
    'GC': ('GC는 FC 온라인 M 선수 키우기 재화예요. 시즌 성적표·은퇴 보상 등으로 얻고, 훈련장 강화에 사용할 수 있어요.', ('선수 키우기 업데이트', f'{NEXON}/news/notice/view?n4ArticleSN=6367')),
    'CASH': ('넥슨캐시는 공식 웹 상점에서 FC 충전 등 지원 상품의 결제에 쓰여요. 보유 FC는 “5,500 FC로 뭐 사?”처럼 따로 적어 비교할 수 있어요.', ('넥슨 공식 웹 상점', SHOP)),
}


def _evo_market_answer(text: str, now: datetime) -> dict | None:
    if re.search(r'1차evo|1차에보|evocu|evoep|evo24ep|에보씨유|에보이피|에보cu|에보ep', text):
        return None
    evo = re.search(r'evo|에보|진화', text)
    wave_two = re.search(r'2차|25hr|25fsl|fsl.*진화|진화.*fsl', text)
    instant_buy = re.search(r'즉구|즉시구매', text)
    if instant_buy and (evo or '고정' in text or re.search(r'8시|20시|0배|재고|100개|200개|(?:25)?(?:hr|fsl).{0,12}11(?:강|카)', text)):
        if not (_date('2026-12-10T13:00') <= now < _date('2026-12-17') or '12월10일' in text):
            return None
        return _reply(
            '이번 즉시 구매는 2차 EVO 재료인 25HR·25FSL 11강 대상이에요. '
            '12월 10일 점검 후 처음 적용된 가격으로 12월 16일 오후 11시 59분까지 운영한다고 안내됐어요.\n\n'
            '• 매일 오후 8시는 즉시 구매 수량이 초기화되는 시간이에요. 남은 수량이 있으면 그 전에도 살 수 있어요. '
            '기본 서버 공용 수량은 매물당 100개이며, 일부 선수는 200개로 확대됐어요. 대상 선수와 잔여 수량은 인게임에서 확인하세요.\n'
            '• 같은 매물은 운영 기간 중 1회만 살 수 있고, 구매 후 3일 동안 재판매가 제한돼요. '
            '화면의 기준가 0배는 고정가 운영에 따른 표시이며, 결제할 BP는 확인 화면에 표시돼요.',
            _EVO_INSTANT_BUY,
        )
    trading = re.search(r'거래|판매|귀속|교불|교가|워크퍼밋|반환|진화|교환|특성', text)
    if not evo or not (_date('2026-12-10T13:00') <= now < _date('2027-02-18') or '2026년' in text):
        return None
    if '반환' in text and _date('2026-12-23T12:00') <= now < _date('2027-02-18'):
        return _reply('12월 23일 정기점검 후 2차 EVO 반환 에이전트가 다시 추가됐어요. '
                      '거래불가 EVO 11강 선수를 진화 전 재료 선수와 토큰으로 돌려받는 의뢰예요. '
                      '이용을 제한했던 해당 의뢰의 재개 안내이며, 워크 퍼밋으로 거래 가능 카드로 바꾸는 기능은 아니에요. '
                      '반환 가능 조건과 대상 카드는 에이전트 의뢰에서 확인하세요.',
                      _EVO_RETURN_RESUMED, ('넥슨 12월 23일 정기점검', f'{NEXON}/news/notice/view?n4ArticleSN=6438'))
    if wave_two and re.search(r'복구|강화.{0,6}되돌|강화.{0,6}원복', text):
        return _reply('2차 EVO 재료 카드의 강화 복구는 12월 8일 오후 6시부터 12월 9일 오후 11시까지 '
                      '명단 대상 선수를 강화한 기록이 있는 경우에 신청할 수 있어요. '
                      '12월 9일자 후속 공지에는 고객센터 1:1 문의 창구가 안내돼 있고, '
                      '신청 마감과 처리 일정은 확정 후 별도 공지한다고 적혀 있어요.',
                      _EVO_WAVE_TWO)
    excluded = re.search(r'아자르|마이콘|굴리트', text) and re.search(r'출시|제외|진화|왜|나오|교환|가능|되나|되냐|안되', text)
    if excluded:
        return _reply('에덴 아자르·마이콘(25HR)과 루드 굴리트(25FSL)는 12월 10일 2차 EVO 출시와 진화 대상에서 제외됐어요. '
                      '명단 공개 후 해당 재료를 구매하거나 강화했다면 넥슨 후속 공지에서 BP 보상 등 적용 조건을 확인할 수 있어요.',
                      _EVO_WAVE_TWO)
    if wave_two and re.search(r'신규특성|신특|특성(?:도|이)?붙', text):
        return _reply('대상 25FSL·25HR 8강 이상 카드를 DNA 토큰과 함께 에이전트에서 교환하면, '
                      '선수별 신규 특성이 부여된 EVO 카드가 나와요. 25FSL 카드를 사는 단계에선 EVO 특성이 생기지 않아요. '
                      '예를 들어 25FSL 토레스와 에우제비우의 EVO 신규 특성은 수정 공지 기준으로 스피드스터예요. '
                      '직접 진화한 카드는 거래 제한 상태로 지급돼요.',
                      _EVO_NEW_CLASSES, _EVO_WAVE_TWO)
    if trading and (wave_two or re.search(r'교불|교가|거래가능|반환|워크퍼밋', text)):
        return _reply('2차 EVO는 대상 25HR·25FSL 8강 이상과 DNA 토큰으로 진화할 수 있어요. '
                      '직접 진화한 카드는 거래 제한 상태로 이용하고, 재료 선수와 DNA 토큰으로 반환할 수 있어요. '
                      '워크 퍼밋으로 거래 가능 상태로 바꾸는 방식은 2차 EVO에서 제외됐어요. '
                      '거래 가능한 EVO는 별도 공급분이에요. 이적시장 구매 주문은 그 거래 가능 카드에 적용돼요. '
                      '직접 진화한 카드의 원재료·토큰 반환 교환은 공식 안내 기준 2027년 2월 18일 점검 전까지예요.',
                      _EVO_WAVE_TWO, _EVO_TOKEN_TWO)
    return None


def evo_exchange_advice(message: str, *, followup: bool = False, now: datetime | None = None) -> dict | None:
    text = normalized(message)
    now = now or datetime.now(KST)
    if not _date('2026-12-10T13:00') <= now < _date('2027-02-18'):
        return None
    role = re.search(r'센터백|풀백|수비|공격|침투|원톱|투톱|마무리|공미|연계|수미|미드필더|윙|골키퍼|gk', text)
    from app.services.scout_lineup import parse_formation

    formation = parse_formation(message)
    formation_followup = formation and re.fullmatch(
        r'(?:그럼|그러면)?(?:포메이션(?:은|는)?)?' + formation.replace('-', '')
        + r'(?:으로|로)?(?:예산(?:은|는)?(?:무관|상관없어?|상관없음|제한없음))?', text)
    request = (re.search(r'evo|에보|진화', text) and re.search(r'교환|진화', text)
               and re.search(r'추천|쓸만|누구|뭐가|할만', text))
    if not request and not (followup and (role and re.fullmatch(r'(?:그럼|그러면)?[a-z가-힣]{2,16}', text) or formation_followup)):
        return None
    if re.search(r'1차|evocu|evoep|에보씨유|에보이피', text):
        return None
    groups = {
        'attack': '침투 공격수 · 25FSL 페르난도 토레스 또는 에우제비우는 진화 시 스피드스터를 받아요.',
        'middle': '중원 · 25FSL 프랑크 레이카르트나 안드레아 피를로는 커맨더를 받아요. 전진하는 수미를 원하면 라인 브레이커가 붙는 파트리크 비에이라를 볼 수 있어요.',
        'defence': '센터백 · 25FSL 파울로 말디니는 체이서, 네마냐 비디치는 와일드 태클러, 25HR 야프 스탐은 타이탄을 받아요.',
    }
    positions = {
        '풀백': '풀백 · 25FSL 카푸는 2개의 심장, 호베르투 카를루스는 스피드스터를 받아요.',
        '윙': '윙 · 25FSL 조지 베스트는 트릭스터, 루이스 피구는 스피드스터를 받아요.',
        '공미': '공격형 미드필더 · 25FSL 카카는 스피드스터, 요한 크루이프는 트릭스터를 받아요.',
        '골키퍼': '골키퍼 · 25HR 팀 하워드는 GK 빠른반응을 받아요.',
    }
    key = ('defence' if re.search(r'센터백|수비수|수비', text) else
           'middle' if re.search(r'연계|수미|미드필더', text) else 'attack')
    position = '골키퍼' if role and role[0] == 'gk' else role[0] if role else ''
    recommendations = [positions.get(position, groups[key])] if role else list(groups.values())
    return _reply('2차 EVO 교환 후보\n\n' + '\n'.join(f'• {item}' for item in recommendations)
                  + '\n\n대상 25FSL·25HR 8강 이상과 DNA 토큰이 필요해요.'
                  + (f' {formation} 기준으로는 먼저 공격수·중원·센터백 후보를 나눠 볼 수 있어요.' if formation else '')
                  + ('' if role else ' 원하는 자리가 있으면 “센터백”처럼 포지션만 알려주세요.'),
                  _EVO_WAVE_TWO, _EVO_ROSTER)


def currency_answer(message: str, *, now: datetime | None = None) -> dict | None:
    text = normalized(message)
    now = now or datetime.now(KST)
    if not re.search(r'\bvs\b|비교', message, re.I) and (evo := _evo_market_answer(text, now)):
        return evo
    if (_date('2026-12-10T13:00') <= now < _date('2027-01-14')
            and (re.search(r'booststart|부스트스타트|squadboost', text)
                 or re.search(r'신규복귀|복귀유저|복귀구단주|복귀보상|복귀이벤트', text)
                 and re.search(r'보상|선수|이벤트|혜택|복귀할만', text))):
        return _reply('신규·복귀 전용 BOOST START는 2027년 1월 13일 오후 11시 59분까지예요. '
                      'SQUAD BOOST에서 직접 조작하는 모드 미션을 하면 거래 제한 선수 최대 3명을 선택할 수 있어요. '
                      '대상은 공지상 26UP 최대 8강, 25DP·24EP 최대 11강 현역 카드예요. 현역 퀵스쿼드 이용권도 따로 지급돼요.\n\n'
                      '챙길 선수를 고를 땐 로그인 후 선택 목록에서 원하는 팀컬러와 가장 오래 쓸 자리를 먼저 보세요. '
                      '선택 화면에 보이는 후보 이름을 적어주면 급여와 포지션을 비교할 수 있어요.', _BOOST_START)
    if (re.search(r'evo|에보|dna토큰', text)
            and not re.search(r'2차|25hr|25fsl', text)
            and re.search(r'교환|반환|토큰|워크퍼밋', text)
            and re.search(r'언제|기간|기한|마감|끝나|종료|며칠|까지|일정', text)
            and ('2026년' in text or _date('2026-11-24') <= now < _date('2027-01-01'))):
        return _reply(
            '1차 EVO(24EP·CU) 선수 교환·반환 마감은 2026년 12월 10일 정기점검 전으로 앞당겨졌어요. '
            'DNA 토큰 획득과 EVO 워크 퍼밋 판매도 같은 시점까지예요. '
            '이미 얻은 토큰으로 DNA 토큰 상점을 이용하는 기한은 12월 17일 정기점검 전이에요.',
            ('넥슨 EVO 선수 교환·반환 일정 변경 공지', EVO_SCHEDULE),
        )
    if not re.search(r'재화|뭐|무슨|어디|어떻게|어떻|쓰는|쓰임|용도|받|얻|획득|사용|차이|초기화|모아|모으|모을|교환|바꿀|바꾸|충전|적립|효율|살까', text):
        return None
    if re.search(r'선수추천|공격진|스쿼드|보강|전술|패치|강화단계|시즌|클래스', text) or re.search(r'\bvs\b', message, re.I):
        return None
    if re.search(r'dna토큰|에보토큰|evo토큰', text):
        return _reply('EVO DNA 토큰은 이벤트 재료예요. 에이전트에서 대상 24EP·CU 선수를 진화시키거나 인게임 DNA 토큰 상점에서 교환하는 데 써요. 획득과 사용 기한은 이벤트 공지에서 확인하세요.', ('EVO DNA 토큰 보상 안내', TOKEN_GUIDE))
    if re.search(r'아이콘로드토큰|iconroad토큰', text):
        return _reply('ICON ROAD 토큰은 이벤트 페이지에서 플레이 기록을 반영해 모으고 ICON ROAD 보상에 사용해요. 인정 경기와 소멸 일정은 이벤트 페이지에서 확인하세요.', ('공식 ICON ROAD', f'{EVENTS}/TheIconRoad'))
    parts = re.sub(r'FC\s*온라인(?:\s*M)?', '', message, flags=re.I)
    currencies = list(dict.fromkeys(CURRENCY_ALIASES[m[0].lower()] for m in _CURRENCY.finditer(parts)))
    if not currencies:
        return None
    if currencies == ['BP'] and not re.search(r'bp(?:는|란|가)?(?:뭐|무슨|어디|어떻|얻|받|모|사용|주는)|비피(?:는|란|가)?(?:뭐|어디|어떻|얻|받|모)|재화|획득', text):
        return None
    entries = [_CURRENCY_GUIDE[unit] for unit in currencies]
    return _reply('\n\n'.join(summary for summary, _ in entries), *(source for _, source in entries))
