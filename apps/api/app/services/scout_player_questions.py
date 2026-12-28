from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import re
from zoneinfo import ZoneInfo

from app.services.attack_scout import GRADE_OVR
from app.services.player_datacenter import BASE, DatacenterError, attack_cards, card_ability, card_price, is_recruitable_card
from app.services.player_names import player_name_catalog
from app.services.scout_attack_chat import parse_budget, read_grades
from app.services.scout_card_compare import (FOCUS_STATS, ROLE_SLOTS, _card, _card_grade, _find_ids, card_class, card_source,
                                            comparison_question, named_affiliation, role_for_question, single_card_ref)
from app.services.scout_notices import normalized
from app.services.scout_price import format_bp
from app.services.scout_team_names import mentions_common_team
from app.services.squad_scout import _setup


_POOL = ThreadPoolExecutor(max_workers=6)
_DATA = {'title': '넥슨 데이터센터 선수 능력치·시세', 'url': BASE + '/datacenter'}
_OVR = re.compile(r'(?:ovr|오버롤)\s*([1-9]\d{2})\s*(?:이상|넘|부터)?', re.I)
_COUNT = re.compile(r'(?<!\d)([1-5]|한|두|세|네|다섯)\s*명')
_MARKET_TERMS = re.compile(r'우상향|떡상|시세(?:가)?(?:오를|오르는|상승)|매물.{0,6}(?:사놓|오를)|코인.{0,12}(?:사[놓둘]|투자)|'
                           r'(?:사[놓둘]|투자).{0,10}코인|(?:시세|가격).{0,6}(?:오를만|오를것같)|투자용|'
                           r'묵히면.{0,6}(?:오를|떡상)|투자물건|장기보유')
_TEAM_CHANGE_TIMING = re.compile(r'팀갈(?:이)?(?:시기|타이밍|언제)')
_RELEASE_MARKET = re.compile(r'출시|나오면|나오고|풀리면|공급|패키지')
_POSITION_ONLY = re.compile(r'(?:그럼|그러면)?(?:공격수|스트라이커|수비수|센터백|풀백|골키퍼|미드필더|윙)(?:중에|로|만)?')
_BARE = re.compile(r'기본(?:ovr|오버롤)|팀(?:컬러|[캐케]미)(?:없이|제외)|보너스없이')
_FEED = re.compile(r'내(?:팀|스쿼드|공개피드|피드)|연결한(?:팀|스쿼드|피드)')
_ALL_COLORS = re.compile(r'(?:전체|모든)팀(?:컬러|[캐케]미)|팀(?:컬러|[캐케]미)(?:전부|전체|다적용)')
_BONUS = re.compile(r'(?:ovr|오버롤|보너스|합산)\s*\+\s*(\d{1,2})(?!\d)|^\s*\+\s*(\d{1,2})\s*$', re.I)


def card_market_answer(message: str, *, previous: str | None = None) -> dict | None:
    if previous and re.fullmatch(r'[a-zA-Z0-9가-힣\s.+-]{1,25}', message) and (
            _card_grade(message) or card_class(message)[1]):
        message = f'{previous} {message}'
    if not re.search(r'적정\s*(?:가|가격)|기준가|시세|얼마', message) or re.search(r'비교|vs|확률|현질', message, re.I):
        return None
    if not (ref := single_card_ref(message)):
        text = re.sub(r'(?<=[A-Za-z0-9])(?=시즌|클래스)', ' ', message)
        season, season_ids = card_class(text)
        names = player_name_catalog.get()
        base = {card: name for card, name in names.items() if card < 1_000_000}
        if season:
            text = re.sub(re.escape(season), ' ', text, count=1, flags=re.I)
        players = list(dict.fromkeys(base[card] for card in _find_ids(text, base)))
        label = '·'.join(players[:3])
        if players and not season_ids:
            answer = (f'{label}의 시즌 코드와 강화 단계를 알려주세요. “DR 11강”처럼 적으면 돼요.' if not _card_grade(message) else
                      f'{label} {_card_grade(message)}강의 어느 시즌을 볼까요? 카드에 표시된 클래스 코드만 알려주세요.')
        elif players and season_ids and not _card_grade(message):
            answer = f'{season} {label}의 몇 강 기준가를 볼까요? “10강”처럼 강화만 알려주세요.'
        elif season_ids and _card_grade(message):
            answer = (f'{season} {label or "선수"} {_card_grade(message)}강 카드를 하나로 특정하지 못했어요. '
                      '데이터센터에 표시된 선수 전체 이름과 시즌 코드를 확인해주세요.')
        else:
            return None
        return {'answer': answer, 'sources': [_DATA], '_market_question': message[:600]}
    card, grade = ref
    quote = card_price(card, grade)
    name = player_name_catalog.get()[card]
    source = card_source(card, grade, f'넥슨 데이터센터 · {name} {grade}강')
    if not quote.get('bp'):
        return {'answer': f'{name} {grade}강의 기준가를 확인하지 못했어요. 거래 제한과 매물 상태는 데이터센터에서 확인할 수 있어요.',
                'sources': [source]}
    checked = datetime.fromisoformat(quote['checked_at']).astimezone(ZoneInfo('Asia/Seoul')) if quote.get('checked_at') else None
    time_label = f" · {checked.month}월 {checked.day}일 {checked:%H:%M} 확인" if checked else ''
    return {'answer': f"{name} {grade}강 · 기준가 {format_bp(int(quote['bp']))}{time_label}\n\n"
                      '기준가는 비교 출발점이에요. 구매할 때는 같은 시즌·강화의 최근 체결가와 매도 호가를 함께 보세요. '
                      '지금 확인한 기준가만으로 적정 매수가를 단정하기는 어려워요.', 'sources': [source]}


def card_role_answer(message: str) -> dict | None:
    text = normalized(message)
    existence = re.search(r'시즌(?:이|은|도)?(?:있|나왔|추가)|클래스(?:가|도)?(?:있|나왔)', text)
    if (not (existence or re.search(r'어때|좋나|좋음|쓸만|괜찮|실사용|추천|투톱.{0,5}한자리', text))
            or re.search(r'보강|갈아타|집중훈련|훈련코치|특성추천|전술|패치|조합|빠칭코', text)
            or comparison_question(message) or re.search(r'중.{0,25}(?:추천|누구|골라|선택|어느|나아)', text)):
        return None
    base = {pid: name for pid, name in player_name_catalog.get().items() if pid < 1_000_000}
    if len(_find_ids(message, base)) > 1:
        return None
    if not (ref := single_card_ref(message, default_grade=8)):
        return None
    sp_id, grade = ref
    if existence:
        name = player_name_catalog.get()[sp_id]
        season = card_class(message)[0]
        source = card_source(sp_id, grade, f'넥슨 데이터센터 · {name}')
        return {'answer': f'공식 선수 목록에서 {season} {name} 카드를 확인했어요. 등록 포지션과 강화별 기준가는 선수 카드에서 볼 수 있어요.',
                'sources': [source]}
    card = _card(sp_id, grade)
    name = f"{card['season_code']} {card['name']} {grade}강"
    registered = card['positions']
    source = card_source(sp_id, grade, f'넥슨 데이터센터 · {name}')
    if not registered:
        return {'answer': f'{name}의 등록 포지션을 확인하지 못했어요.', 'sources': [source]}
    position = max(registered, key=registered.get)
    role = role_for_question(message) or next((role for role, slots in ROLE_SLOTS.items() if position in slots), 'middle')
    focus = {'keeper': 'keeper', 'striker': 'finish', 'middle': 'pass', 'wide': 'control', 'defence': 'defence'}[role]
    stats = card['attributes']
    evidence = ' · '.join(f'{stat} {stats[stat]}' for stat in FOCUS_STATS[focus][1] if stat in stats)
    price = format_bp(int(card['bp'])) if card['bp'] else '기준가 미확인'
    parts = [f"{name} · {'·'.join(registered)} 등록 · 급여 {card['salary']} · {price}"]
    if not _card_grade(message):
        parts.append('강화가 생략돼 8강 기준으로 확인했어요.')
    if not set(registered).intersection(ROLE_SLOTS[role]):
        parts.append('요청한 역할의 등록 OVR은 선수 카드에서 확인되지 않았어요.')
    if evidence:
        parts.append(f'{FOCUS_STATS[focus][0]} 능력치 · {evidence}')
    if traits := [item['label'] for item in card.get('gold_traits', [])]:
        parts.append('고유 신규 특성 · ' + ' · '.join(traits))
    if role == 'keeper':
        parts.append('선방이 우선이면 반응속도와 다이빙을, 수비 라인을 높게 써서 키퍼를 자주 내보내면 속력·가속력도 같이 보세요.')
    return {'answer': '\n\n'.join(parts), 'sources': [source]}


def market_watch(message: str, previous: dict | None) -> dict | None:
    text = normalized(message)
    role = role_for_question(message)
    if _TEAM_CHANGE_TIMING.search(text):
        return {'team_change': True}
    release_question = '시세' in text and _RELEASE_MARKET.search(text) and re.search(r'토티|토츠|클래스|시즌', text)
    if not _MARKET_TERMS.search(text) and not release_question and not (previous and not previous.get('team_change') and _POSITION_ONLY.fullmatch(text)):
        return None
    if re.search(r'현질|빠칭코|패키지|프리미엄코인', text):
        return None
    return {'question': message, 'budget': parse_budget(message) or (previous or {}).get('budget'),
            'role': role or (previous or {}).get('role')}


def market_watch_answer(settings: dict) -> dict:
    if comparison_question(settings.get('question', '')) or re.search(r'(?:와|과)\s+.{1,60}중', settings.get('question', '')):
        from app.services.scout_card_compare import compare_cards
        comparison = compare_cards(settings['question'], {}, None)
        comparison['answer'] = ('장기 보유 후의 가격 상승은 현재 기준가·능력치만으로 예측할 수 없어요. '
                                '같은 강화의 공급 일정·최근 체결량·판매 수수료를 따로 확인해야 해요.\n\n'
                                + (comparison.get('answer') or ''))
        return comparison
    if settings.get('team_change'):
        return {'answer': '팀갈 시점을 고를 때는 지금 팀의 판매 수수료 차감 후 수령액과 새 스쿼드 구매액을 같은 날 비교해 보세요. '
                          '구매할 카드의 매물과 거래량을 먼저 확인하면 팔고 나서 원하는 카드를 못 사는 상황을 줄일 수 있어요. '
                          '패키지나 이벤트 일정은 가격에 영향을 줄 수 있지만, 지금 자료로 가장 싼 날을 예측하기는 어려워요.',
                'sources': [_DATA]}
    budget = settings.get('budget')
    role = {'striker': '공격수', 'wide': '윙', 'middle': '미드필더', 'defence': '수비수',
            'keeper': '골키퍼'}.get(settings.get('role'))
    scope = ' '.join(filter(None, (f'{format_bp(budget)} 이하' if budget else '', role)))
    return {'answer': (
        f'{scope + " 중 " if scope else ""}나중에 수요가 늘어 가격이 오를 카드를 찾는 질문으로 이해했어요. '
        '현재 확인할 수 있는 기준가와 사용 기록만으로는 가격 상승을 예측하기 어려워요. 커뮤니티 언급 증가도 실제 거래 증가와는 차이가 있어요.\n\n'
        '후보가 있다면 같은 시즌·강화의 최근 체결가와 거래량을 함께 보세요. 체결가와 거래량이 같이 늘었는지, '
        '패키지·이벤트에서 물량이 더 풀릴 일정이 있는지 확인하고 판매 수수료까지 넣어 손익을 계산하는 게 좋아요. '
        '비교할 카드 이름을 알려주면 현재 기준가와 게임에서 쓸 때의 장단점을 비교해드릴게요.'
    ), 'sources': [_DATA]}


def player_question_clarification(message: str) -> str | None:
    catalog = player_name_catalog.get()
    names = list(dict.fromkeys(catalog[pid] for pid in _find_ids(message, {pid: name for pid, name in catalog.items() if pid < 1_000_000})))
    if len(names) != 1:
        return None
    season, ids = card_class(message)
    name = names[0]
    if season and not _find_ids(message, {pid: label for pid, label in catalog.items() if pid // 1_000_000 in ids}):
        return f'공식 선수 목록에서 {season} {name} 카드를 확인하지 못했어요. 카드에 표시된 시즌 코드를 알려주세요.'
    grade = _card_grade(message)
    label = ' '.join(filter(None, (season, name, f'{grade}강' if grade else None)))
    return (f'{label}를 영입할 때 쓸 BP 예산과 포지션을 알려주세요. '
            f'“{name} ST, 30억 이하”처럼 적으면 그 선수의 시즌·강화를 예산에 맞춰 비교할 수 있어요.')


def carry_named_grade(message: str, previous: str | None) -> str:
    if not previous or _card_grade(message) or not (grade := _card_grade(previous)):
        return message
    base = {pid: name for pid, name in player_name_catalog.get().items() if pid < 1_000_000}
    if set(_find_ids(message, base)) & set(_find_ids(previous, base)):
        return f'{message} {grade}강'
    return message


def season_upgrade_request(message: str) -> bool:
    text = normalized(message)
    return bool(re.search(r'가격대별.{0,10}(?:업글|업그레이드)|(?:업글|업그레이드)순서|같은선수.{0,10}(?:시즌업글|시즌추천)', text)
                and not re.search(r'포지션별|스쿼드전체|팀전체', text))


def _priced_upgrade(card: tuple[int, int], budget: int | None):
    sp_id, grade = card
    try:
        bp = int(card_price(sp_id, grade).get('bp') or 0)
        if bp and (budget is None or bp <= budget):
            return sp_id, grade, bp, card_ability(sp_id, grade)
    except DatacenterError:
        return None
    return None


def season_upgrade_answer(message: str) -> tuple[dict, bool]:
    if not (current := single_card_ref(message, default_grade=8)):
        return {'answer': '사용 중인 선수 이름과 시즌을 알려주세요. “GRU 호날두 8강에서 가격대별로 업글”처럼 적으면 같은 선수의 카드를 비교할게요.'}, True
    sp_id, grade = current
    identity = sp_id % 1_000_000
    seasons = sorted((card for card in player_name_catalog.get() if card >= 1_000_000 and card != sp_id
                      and card % 1_000_000 == identity and is_recruitable_card(card)), reverse=True)
    baseline = _POOL.submit(_priced_upgrade, current, None)
    budget = parse_budget(message)
    checks = [(sp_id, level) for level in range(grade + 1, min(13, max(11, grade + 1)) + 1)]
    checks += [(card, grade) for card in seasons[:10]]
    priced = [found for found in _POOL.map(lambda card: _priced_upgrade(card, budget), checks) if found]
    if not (base := baseline.result()):
        return {'answer': '현재 카드의 기준가와 능력치를 확인하지 못했어요. 시즌과 강화 단계를 확인해 주세요.', 'sources': [_DATA]}, True
    _, _, base_bp, base_card = base
    options = [row for row in priced if row[3]['overall'] > base_card['overall']]
    best_by_price = []
    low, mid, high = max(100_000_000, base_bp * 2), max(1_000_000_000, base_bp * 5), max(5_000_000_000, base_bp * 10)
    for lower, upper in ((0, low), (low, mid), (mid, high), (high, float('inf'))):
        best = max((row for row in options if lower < row[2] <= upper),
                   key=lambda row: (row[3]['overall'], -row[2], -row[3]['salary']), default=None)
        if best:
            _, level, bp, card = best
            label = (f'{format_bp(upper)} 이하' if lower == 0 else f'{format_bp(lower)} 초과'
                     if upper == float('inf') else f'{format_bp(lower)} 초과~{format_bp(upper)}')
            best_by_price.append(f"• {label} · {card['season_code']} {level}강 · {format_bp(bp)} · "
                                 f"OVR {card['overall']} (+{card['overall'] - base_card['overall']}) · 급여 {card['salary']}")
    intro = (f"{base_card['name']} {base_card['season_code']} {grade}강 · {format_bp(base_bp)} · OVR {base_card['overall']}"
             " 기준으로 가격대별 업그레이드를 비교했어요.")
    if not re.search(r'\d\s*(?:강|카)|[금은]카', message):
        intro += ' 강화 단계는 8강으로 두었어요.'
    details = '\n'.join(best_by_price) if best_by_price else '조회한 시즌·강화 카드에서 예산 안에 OVR이 더 높은 대안을 확인하지 못했어요.'
    return {'answer': f'{intro}\n\n{details}\n\n최근 시즌 후보와 같은 카드의 상위 강화를 기준가·기본 OVR로 비교했어요.',
            'sources': [_DATA]}, False


def ovr_request(message: str, previous: dict | None) -> dict | None:
    text = normalized(message)
    color = None
    if (match := _OVR.search(message)) and not re.search(r'게이지|직접강화|강화확률', text) and re.search(
            r'선수|추천|알려|찾아|팀(?:컬러|[캐케]미)|공격수|수비수', text):
        role = role_for_question(message) or 'striker'
        count = _COUNT.search(message)
        quantity = {'한': 1, '두': 2, '세': 3, '네': 4, '다섯': 5}.get(count[1], 2) if count else 2
        if count and count[1].isdigit():
            quantity = int(count[1])
        settings = {'threshold': int(match[1]), 'role': role, 'count': quantity, 'grade': 8, 'max_grade': 11}
    elif previous:
        if not (_BARE.search(text) or _FEED.search(text) or _BONUS.search(message) or _ALL_COLORS.search(text)):
            if not re.fullmatch(r'[^?!.]{2,24}', message.strip()) or not (color := named_affiliation(message)):
                return None
        settings = dict(previous)
    else:
        return None
    if error := read_grades(message, settings):
        return {**settings, 'error': error}
    if _ALL_COLORS.search(text):
        settings['scope'] = 'all_bonuses'
    elif _FEED.search(text):
        settings['scope'] = 'feed'
    elif _BARE.search(text):
        settings.update(scope='base', color=0, bonus=0)
    elif color or (mentions_common_team(message) or _BONUS.search(message)) and (color := named_affiliation(message)):
        if settings.get('color') != color['id']:
            settings.pop('bonus', None)
        settings.update(scope='named', color=color['id'], color_name=color['name'])
    if (bonus := _BONUS.search(message)) and settings.get('scope') == 'named':
        settings['bonus'] = int(bonus[1] or bonus[2])
    return settings


def ovr_answer(settings: dict, feed: dict | None) -> tuple[dict, bool]:
    target, count = settings['threshold'], settings['count']
    slots = ROLE_SLOTS[settings['role']]
    if error := settings.pop('error', None):
        return {'answer': error}, True
    scope = settings.get('scope')
    if scope is None:
        return {'answer': f'OVR {target} 이상 {count}명을 찾을 때 어떤 팀컬러 기준으로 볼까요? '
                          '“내 스쿼드의 실제 팀컬러”, “레알 팀컬러에 총 보너스 +6”, “팀컬러 없이” 중 하나로 알려주세요.'}, True
    if scope == 'all_bonuses':
        return {'answer': '소속·강화·특성 팀컬러를 모두 반영하려면 실제 발동 조합이 필요해요. '
                          '연결한 스쿼드를 기준으로 보거나, 찾을 소속 팀과 합산 OVR 보너스를 알려주세요.'}, True
    if scope == 'named' and 'bonus' not in settings:
        return {'answer': f"{settings['color_name']} 소속 후보로 좁혔어요. 소속·강화·특성 팀컬러를 합쳐 "
                          '적용할 OVR 보너스를 알려주세요. “OVR +6”처럼 적으면 돼요.'}, True
    rows = []
    low, high = settings['grade'], settings.get('max_grade', settings['grade'])
    if scope == 'feed':
        if not feed:
            return {'answer': '실제 적용 OVR은 공식 공개 피드를 연결하면 확인할 수 있어요. 지금은 팀 이름과 합산 보너스 또는 “팀컬러 없이”를 알려주세요.'}, True
        for player in feed.get('players', []):
            if player.get('lineup_role') != 'starter' or player.get('position') not in slots or not player.get('grade'):
                continue
            if setup := _setup(feed, player):
                card = card_ability(player['sp_id'], player['grade'], setup)
                if (value := card['positions'].get(player['position'], 0)) >= target:
                    rows.append((value, player['sp_id'], card['name'], card['season_code'], player['grade']))
        scope_text = '공개 피드에 저장된 선발의 적용 OVR'
    else:
        listing = attack_cards(settings['color'], low, slots, None)
        for card in listing['cards']:
            base = max(card['positions'].values())
            for grade in range(high, low - 1, -1):
                if card.get('grade_prices', {}).get(str(grade)) and is_recruitable_card(card['sp_id']):
                    if (value := base + GRADE_OVR[grade] - GRADE_OVR[low] + settings['bonus']) >= target:
                        rows.append((value, card['sp_id'], card['name'], card['season_code'], grade))
                    break
        scope_text = ('팀컬러 미적용 등록 OVR' if scope == 'base' else
                      f"{settings['color_name']} 소속 카드의 등록 OVR + 입력한 {settings['bonus']} 보너스 예상치")
    seen = set()
    picks = []
    for value, sp_id, name, season, grade in sorted(rows, reverse=True):
        identity = sp_id % 1_000_000
        if identity in seen:
            continue
        seen.add(identity)
        picks.append(f'• {season} {name} {grade}강 · OVR {value}')
        if len(picks) == count:
            break
    if not picks:
        return {'answer': f'{scope_text} 기준으로 확인한 카드 중 OVR {target} 이상을 찾지 못했어요.', 'sources': [_DATA]}, False
    text = '\n'.join(picks)
    return {'answer': f'{scope_text} 기준이에요.\n\n{text}', 'sources': [_DATA]}, False
