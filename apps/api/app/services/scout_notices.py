from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from app.services.cache import CacheClient

from app.services.feed_features import GOLD_TRAIT_CODES, labels


def normalized(text: str) -> str:
    return re.sub(r'[^가-힣a-z0-9]', '', text.lower())


def trait_name(code: int) -> str:
    return labels()['traits'][str(code)]


ALIASES = {'두심': 55, '두개의심장': 55, '스스': 63, '크포': 51, '공중볼장악': 60}
TRAIT_NAMES = {**{normalized(trait_name(code)): code for code in GOLD_TRAIT_CODES}, **ALIASES}


def mentioned_traits(message: str) -> set[int]:
    text = normalized(message)
    return {code for alias, code in TRAIT_NAMES.items() if alias in text}


DECEMBER = ('26년 12월 게임 플레이 밸런스 조정', '2026-12-10', 6412)
_DECEMBER_MAINTENANCE = 6419
_DECEMBER_DAY = date.fromisoformat(DECEMBER[1])
_DECEMBER_TRAITS = (60, 54, 67)
_PASS_UPDATE = (
    '일반 땅볼 패스(S)와 드리븐 땅볼 패스(Z+S)에 입력 방향을 더 크게 반영해요. '
    '일반 패스는 낮은 게이지에서 먼 선수가 선택되는 경우를 줄이고, 같은 게이지에서는 Z+S가 조금 더 먼 선수를 선택해요. '
    '패스 리시버 결정 옵션 7~9에서는 패스 동작이 시작된 뒤 받는 선수를 정해요.'
)
SEPTEMBER = ('26년 9월 게임 플레이 밸런스 조정', '2026-09-30', 6286)
JULY = ('26년 7월 게임 플레이 밸런스 조정', '2026-07-09', 6110)
JUNE = ('26년 6월 게임 플레이 밸런스 조정', '2026-06-11', 6056)
PASSAGES = {
    60: (DECEMBER, 'PC에서 상대가 크로스 게이지를 채울 때 GK가 더 일찍 움직이고, GK 포지셔닝에 따른 가속 효과도 커졌어요.'),
    54: (DECEMBER, 'PC에서 체이서 발동 시 가속 효과가 상향됐어요. 공지에는 수치가 공개되지 않았어요.'),
    67: (DECEMBER, 'PC에서 패스트 자키 중 방향을 바꿀 때 밀림이 줄었어요. 패스트 자키 이동 속도는 유지됐고, 슬로우 자키 직후 전력 질주의 가속 효과가 커졌어요.'),
    55: (SEPTEMBER, '스태미너 소모에 따른 능력치 페널티를 제거하고 단기·장기 스태미너 페널티를 줄였습니다.'),
    63: (SEPTEMBER, '컨트롤드 스프린트(Z 드리블)도 발동 터치로 인정됩니다. 3회 터치 조건은 유지되고 발동 후 가속 효과가 강화됐습니다.'),
    50: (SEPTEMBER, '아크로바틱 피니셔의 발동 조건을 완화했습니다. 수비수 근접 상황에서 제한 없이 발동하던 수준까지는 완화하지 않았습니다.'),
    51: (SEPTEMBER, '크로스나 컷백에서 특성이 발동할 때의 가속 효과를 높였습니다.'),
    65: (JULY, '트릭스터 킥 페인트의 연속 사용을 제한하도록 조정했습니다.'),
    52: (JUNE, '최종 수비 라인 뒤로 들어가는 스루패스를 쫓을 때 순간 가속 효과를 추가했습니다.'),
    56: (JUNE, '밀고 당기기 경합 중 상대 속도가 지나치게 감소하던 효과를 완화했습니다. 상대 킥 정확도를 낮추는 효과는 유지했습니다.'),
}


_BASE = 'https://fconline.nexon.com'
_LIST_URL = _BASE + '/news/notice/list'
_PERIOD = re.compile(r'(?:(\d{4}|\d{2})\s*년\s*)?(\d{1,2})\s*월')
_PATCH_DAY = re.compile(r'(?<!\d)(\d{1,2})\s*(?:월\s*(\d{1,2})\s*일|/\s*(\d{1,2})(?!\d))')
_PUBLISHED_KEY = 'scout:maintenance-published:v1'
_FALLBACK_KEY = 'scout:maintenance-updates:v2'
_RECENT_LIMIT = 4
MAX_PUBLICATION_BYTES = 128 * 1024
_cache = CacheClient()
_ANALYSIS_ROOM_SUMMARIES = {
    6393: '닥공 축구, 측면 공략, 측면 활용이 다시 등장했고 빈틈 공략, 중앙 공략, 중앙 집중이 제외됐어요.',
    6372: '전력분석실에서 중앙 집중 등 플레이 스타일 4종이 돌아왔고, 속전속결 등 4종이 제외됐어요.',
}
_MAINTENANCE_SUMMARIES = {
    6438: (
        '해피 홀리데이 더블 버닝은 크리스마스 12/25~12/27, 새해 1/1~1/3에 진행하고 보상은 1/6까지 받을 수 있어요.',
        '공식경기 1vs1·2vs2 20판 이벤트 1주차는 12/24 오전 9시에 시작해요. 2주차는 12/31, 3주차는 1/7에 시작해요.',
        '유망주 원석 발굴은 12/24 오전 9시부터 1/28 점검 전까지, 매주 오겠어 3차는 12/24~12/30에 진행해요.',
        '거래불가 EVO 11강 선수를 진화 전 재료 선수와 토큰으로 돌려받는 반환 에이전트가 다시 추가됐어요.',
    ),
    _DECEMBER_MAINTENANCE: (
        'PC의 땅볼 패스(S·Z+S)에서 입력 방향이 더 크게 반영되고, 패스 리시버 결정 옵션 7~9의 동작이 수정됐어요.',
        'PC의 GK 공중볼 장악·체이서·프레데터가 조정됐고, 프리롬에서 신규 특성 발동 아이콘을 볼 수 있어요.',
        'EVO-25HR·EVO-25FSL이 추가됐어요. 2차 EVO의 진화·거래 조건은 후속 공지에서 변경됐어요.',
        'FC 온라인 M 출석 체크가 추가됐고, 선수 키우기 시즌 3가 시작됐어요. 기존 킥오프 모드의 이름은 빠른 경기로 바뀌었어요.',
    ),
    6407: (
        '스쿼드 메이커 챌린지에 크리에이터 스쿼드 쓱싹이 추가됐어요.',
        '스페셜 접속 6차 보상 지급이 시작됐어요.',
        'FSL 승패예상 포인트와 사용 내역이 초기화됐어요.',
        'DR 티에리 앙리의 액션샷 미니 페이스온이 추가됐어요.',
    ),
    6387: (
        '신규 클래스 2종과 해당 클래스의 소속 팀컬러가 나왔어요.',
        'PC PvP 세트피스의 키커 변경이 3회로 제한됐고, PC에서 왼발 ZDD에 커브가 적용되지 않던 문제가 수정됐어요.',
        '게임 내 스쿼드 메이커가 추가됐고, 포메이션·개인 전술을 복사할 때 슬롯별 전술명을 볼 수 있어요.',
        'PC 공식경기 1대1 최상위 구간의 최대 매칭 대기 시간이 변경됐어요.',
    ),
}
_MAINTENANCE_DATE = re.compile(r'(\d{1,2})/(\d{1,2})\s*\([^)]*\)\s*정기\s*점검')
_NUMBERED_ITEM = re.compile(r'^\d{1,2}[.)]\s*(.+)$')
_ROUTINE = re.compile(r'^(?:넥슨\s*전체\s*서비스\s*점검|서버\s*재시작|서버\s*안정화)')
_LIST_HEADING = re.compile(r'^아래\s*내용(?:들)?(?:이|을)\s*(?:업데이트|수정)')
_GAMEPLAY = re.compile(r'게임\s*플레이|밸런스', re.I)
_PASS_RECEIVER = re.compile(r'패스리시버|패스미스|패스삑|패스방향이상')
_PATCH_ACTION = re.compile(r'패치|업데이트|언제|개선|수정|고쳐|고치|오류')


def _official_page(url: str, params: dict | None = None) -> BeautifulSoup | None:
    try:
        response = requests.get(url, params=params, timeout=(2, 4), allow_redirects=False)
        if response.status_code == 200:
            return BeautifulSoup(response.content, 'html.parser')
    except requests.RequestException:
        pass
    return None


def _notice_list(keyword: str) -> list[dict]:
    page = _official_page(_LIST_URL, {'emsearchtype': 'title', 'strsearch': keyword})
    if page is None:
        return []
    notices = {}
    for link in page.select('a[href^="/news/notice/view?"]'):
        article = re.search(r'[?&]n4ArticleSN=([0-9]+)(?:&|$)', link['href'], re.I)
        subject = link.select_one('.td.subject')
        if not (article and subject):
            continue
        article_id = int(article[1])
        notices.setdefault(article_id, {'article_id': article_id, 'title': subject.get_text(' ', strip=True),
                                        'url': _notice_url(article_id)})
    return list(notices.values())


def _notice_url(article_id: int) -> str:
    return f'{_BASE}/news/notice/view?n4ArticleSN={article_id}'


def _maintenance_date(title: str, today: date, *, article_id: int | None = None) -> date | None:
    match = _MAINTENANCE_DATE.search(title)
    if not match or re.search(r'지연 안내|사전 안내|취소|미진행', title):
        return None
    month, day = map(int, match.groups())
    try:
        scheduled = date(today.year, month, day)
        if scheduled > today + timedelta(days=180):
            scheduled = scheduled.replace(year=today.year - 1)
        # 6419는 제목과 별도로 넥슨의 12/10 수정 완료 공지(2729)에서 반영을 확인했다.
        confirmed = (article_id == _DECEMBER_MAINTENANCE and scheduled == _DECEMBER_DAY)
        if scheduled < today or (scheduled == today and (confirmed or re.search(r'완료|조기\s*오픈', title))):
            return scheduled
    except ValueError:
        pass
    return None


def _table_topics(body) -> list[str]:
    topics = []
    for table in body.find_all('table'):
        rows = (row for row in table.find_all('tr') if row.find_parent('table') is table)
        header = next(rows, None)
        if header is None or '업데이트콘텐츠' not in normalized(header.get_text(' ', strip=True)):
            continue
        for row in rows:
            cells = row.find_all(['td', 'th'], recursive=False)
            if len(cells) >= 4:
                topic = cells[0].get_text(' ', strip=True).split('*', 1)[0].strip()
                if topic and not re.search(r'이벤트|정기점검', topic):
                    topics.append(topic if len(topic) <= 220 else topic[:219].rstrip() + '…')
        break
    return topics


def _numbered_topics(body) -> tuple[list[str], bool]:
    topics = []
    routine = False
    for block in body.find_all(['p', 'li']):
        if block.find_parent('table') or (block.name == 'p' and block.find_parent('li')):
            continue
        line = ' '.join(block.get_text(' ', strip=True).split())
        if item := _NUMBERED_ITEM.match(line):
            line = item[1]
        elif block.name != 'li' or not block.find_parent('ol'):
            continue
        if _ROUTINE.match(line):
            routine = True
            continue
        if _LIST_HEADING.match(line):
            continue
        line = re.sub(r'\s*\[\d{1,2}/[^\]]+\]\s*$', '', line)
        line = re.sub(r'\s+([,.])', r'\1', line)
        if line:
            topics.append(line if len(line) <= 220 else line[:219].rstrip() + '…')
    return topics, routine


def _maintenance_content(notice: dict) -> dict | None:
    page = _official_page(notice['url'])
    body = page.select_one('.content_body') if page is not None else None
    if body is None:
        return None
    for removed in body.select('del, s, strike, [style*="line-through"]'):
        removed.decompose()
    table_topics = _table_topics(body)
    numbered, routine = _numbered_topics(body)
    topics = list(dict.fromkeys([*table_topics, *numbered]))[:32]
    summary = _MAINTENANCE_SUMMARIES.get(notice['article_id'])
    if not topics and not summary and not routine:
        return None
    if summary is None:
        summary = [f'{topic} 변경 사항이 안내됐어요.' if topic in table_topics else topic for topic in topics[:4]]
    return {**notice, 'topics': topics, 'summary': summary}


def maintenance_event_answer(message: str, *, today: date | None = None) -> dict | None:
    today = today or datetime.now(ZoneInfo('Asia/Seoul')).date()
    if not date(2026, 12, 23) <= today < date(2027, 1, 29):
        return None
    text = normalized(message)
    if re.search(r'공식경기.*20판|20판.*(?:이벤트|플레이|보상)|공경20판', text) and (
            '이벤트' in text or not re.search(r'내기록|내경기|최근|분석|승률|성공률', text)):
        answer = ('공식경기 1vs1·2vs2 20판 플레이 이벤트\n\n'
                  '• 1주차: 12/24 오전 9시~12/30 23:59 · UC 11강 찬스, 11강 5% 보상\n'
                  '• 2주차: 12/31 0시~1/6 23:59 · 수수료 50% 할인 쿠폰 확정, 11강 5% 보상\n'
                  '• 3주차: 1/7 0시~1/13 23:59 · 1억+ 보상\n\n'
                  '1주차 시작은 수정된 오전 9시 기준이에요. 공식 친선은 공지에 적힌 공식경기 1vs1·2vs2와 다른 모드예요.')
    elif re.search(r'해피홀리데이|더블버닝|크리스마스버닝|새해버닝', text):
        answer = ('해피 홀리데이 더블 버닝\n\n'
                  '• 크리스마스: 12/25 0시~12/27 23:59:59\n'
                  '• 새해: 2027년 1/1 0시~1/3 23:59:59\n'
                  '• 보상 수령: 2027년 1/6 23:59:59까지\n\n'
                  '이벤트별 참여 조건과 달성 보상은 공식 이벤트 화면에서 확인하세요.')
    elif '유망주원석발굴' in text:
        answer = ('유망주 원석 발굴은 2026년 12/24 오전 9시부터 2027년 1/28 점검 전까지로 안내됐어요. '
                  '12/23 점검에서 추가됐지만 참여 시작은 다음 날 오전 9시예요.')
    else:
        return None
    return {'answer': answer, 'sources': [{'title': '넥슨 12월 23일 정기점검 안내', 'url': _notice_url(6438)}]}


def fetch_recent_updates(*, require_latest: bool = False) -> list[dict]:
    today = datetime.now(ZoneInfo('Asia/Seoul')).date()
    scheduled = [
        {**notice, 'date': applied.isoformat()}
        for notice in _notice_list('정기점검')
        if (applied := _maintenance_date(notice['title'], today, article_id=notice['article_id']))
    ]
    candidates = sorted(scheduled, key=lambda notice: notice['date'], reverse=True)[:_RECENT_LIMIT]
    with ThreadPoolExecutor(max_workers=_RECENT_LIMIT) as pool:
        results = list(pool.map(_maintenance_content, candidates))
    if require_latest and (not results or results[0] is None):
        raise RuntimeError('The latest official maintenance notice could not be read.')
    return [notice for notice in results if notice is not None]


def publish_updates(payload: object) -> None:
    if not isinstance(payload, list) or not 1 <= len(payload) <= _RECENT_LIMIT:
        raise ValueError('Invalid notice count.')
    today = datetime.now(ZoneInfo('Asia/Seoul')).date()
    notices = []
    for entry in payload:
        if not isinstance(entry, dict) or type(entry.get('article_id')) is not int or entry['article_id'] < 1:
            raise ValueError('Invalid article ID.')
        title = entry.get('title')
        if not isinstance(title, str) or len(title) > 240:
            raise ValueError('Invalid notice title.')
        applied = _maintenance_date(title, today, article_id=entry['article_id'])
        if applied is None or applied.isoformat() != entry.get('date'):
            raise ValueError('Invalid maintenance date.')
        for field, limit in (('topics', 32), ('summary', 4)):
            lines = entry.get(field)
            if (not isinstance(lines, list) or len(lines) > limit
                    or any(not isinstance(line, str) or not 1 <= len(line) <= 400 for line in lines)):
                raise ValueError('Invalid notice content.')
        notices.append({**{field: entry[field] for field in ('article_id', 'title', 'date', 'topics', 'summary')},
                        'url': _notice_url(entry['article_id'])})
    notices.sort(key=lambda notice: notice['date'], reverse=True)
    if not _cache.redis_enabled:
        raise RuntimeError('Notice storage unavailable.')
    _cache.set_json(_PUBLISHED_KEY, notices, ttl_sec=9 * 86400)
    if not _cache.redis_enabled:
        raise RuntimeError('Notice storage unavailable.')


def _recent_updates() -> list[dict]:
    if cached := _cache.get_json(_PUBLISHED_KEY):
        return cached
    if cached := _cache.get_json(_FALLBACK_KEY):
        return cached
    results = fetch_recent_updates()
    if results:
        _cache.set_json(_FALLBACK_KEY, results, ttl_sec=900)
    return results


def _requested_day(message: str) -> tuple[int, int] | None:
    match = _PATCH_DAY.search(message)
    return (int(match[1]), int(match[2] or match[3])) if match else None


def gameplay_announcement(message: str, *, today: date | None = None) -> dict | None:
    text = normalized(message)
    period = _PERIOD.search(message)
    year = int(period[1]) if period and period[1] else None
    if period and (int(period[2]) != 12 or year not in (None, 26, 2026)):
        return None
    day = _requested_day(message)
    if day is not None and day != (12, 10):
        return None
    if ('두심' in text or '2개의심장' in text) and re.search(r'민트|게이지색|체력바', text) and '감독모드' in text and (
            today or datetime.now(ZoneInfo('Asia/Seoul')).date()) >= _DECEMBER_DAY:
        return {'answer': '12월 10일에 감독모드의 2개의 심장 게이지 색상 오류가 수정됐어요. '
                          '넥슨에 따르면 특성 효과는 정상 적용됐고, 체력 게이지의 민트색 표시에서 오류가 있었어요.',
                'sources': [{'title': '넥슨 12월 10일 수정 완료 안내', 'url': _notice_url(2729)}]}
    receiver_question = (_PASS_RECEIVER.search(text) and (day or _PATCH_ACTION.search(text)
                         or re.search(r'뭐가|어떻|어때|왜|바뀌|달라|됐|되었', text))
                         and not re.search(r'내(?:경기|패스)|경기기록', text))
    december_patch = _GAMEPLAY.search(message) and ('12월' in text or day == (12, 10))
    if not (receiver_question or december_patch):
        return None
    today = today or datetime.now(ZoneInfo('Asia/Seoul')).date()
    if today >= _DECEMBER_DAY:
        if receiver_question and (year is not None or day or (today.year, today.month) == (2026, 12)):
            return {'answer': '12월 10일 PC 패스 리시버 개선\n\n' + _PASS_UPDATE,
                    'sources': [{'title': DECEMBER[0], 'url': _notice_url(DECEMBER[2])}]}
        return None
    if year is None and today < date(2026, 11, 30):
        return None
    return {
        'answer': (
            '11월 30일 공식 공지는 PC의 패스 리시버 개선을 2026년 12월 10일 업데이트에 반영할 예정이라고 안내했어요.\n\n'
            '• 일반 땅볼 패스(S)와 드리븐 땅볼 패스(Z+S)에서 입력 방향을 더 크게 반영해요. '
            '일반 패스는 낮은 게이지에서 먼 선수가 선택되는 경우를 줄이고, 같은 게이지에서는 Z+S가 조금 더 먼 선수를 선택하도록 조정해요.\n'
            '• 패스 리시버 결정 옵션 7~9에서는 패스 동작이 시작된 뒤 받는 선수를 정하도록 수정할 예정이에요.'
        ),
        'sources': [{'title': '넥슨 12월 게임 플레이 밸런스 조정 · 패스 리시버', 'url': f'{_BASE}/news/notice/view?n4ArticleSN=6286'}],
    }


def patch_answer(message: str, codes: set[int]) -> dict:
    guide = '“스피드스터 패치 알려줘”, “9월 두심 패치”처럼 특성이나 적용 월을 넣으면 상세하게 볼 수 있어요.'
    if codes or (_PERIOD.search(message) and '특성' in message):
        matches = patch_notices(message, codes)
        if matches:
            return {'answer': '\n\n'.join(f"{n['date']} 적용 · {n['trait']}\n{n['summary']}" for n in matches), 'sources': matches}
        return {'answer': '정리해 둔 특성 변경 기록에서 이 조건에 맞는 내용을 찾지 못했어요. ' + guide,
                'sources': [{'title': 'FC온라인 공식 공지', 'url': _LIST_URL}]}
    if '전력분석실' in normalized(message):
        update = next((notice for notice in _notice_list('전력분석실 업데이트') if '전력분석실' in notice['title']), None)
        if update:
            summary = _ANALYSIS_ROOM_SUMMARIES.get(update['article_id'])
            return {'answer': '\n'.join(filter(None, [update['title'], summary])), 'sources': [update]}

    period = _PERIOD.search(message)
    requested_day = _requested_day(message)
    if requested_day is None and '오늘' in message:
        today = datetime.now(ZoneInfo('Asia/Seoul')).date()
        requested_day = today.month, today.day
    updates = _recent_updates()
    if period:
        year, month = period.groups()
        year = f'{int(year) + 2000 if len(year) == 2 else int(year):04d}' if year else None
        updates = [notice for notice in updates if notice['date'][5:7] == f'{int(month):02d}'
                   and (year is None or notice['date'][:4] == year)]
    if requested_day:
        month, day = requested_day
        updates = [notice for notice in updates if notice['date'][5:] == f'{month:02d}-{day:02d}']
    gameplay = _GAMEPLAY.search(message)
    if gameplay:
        dated_notice = updates[0] if requested_day and updates else None
        updates = [notice for notice in updates if any(_GAMEPLAY.search(topic) for topic in notice['topics'])]
        if dated_notice and not updates:
            month, day = requested_day
            return {'answer': f'{month}월 {day}일 정기점검 공지에는 게임플레이·밸런스 변경이 따로 안내되지 않았어요.',
                    'sources': [dated_notice]}
    if not updates:
        return {'answer': '확인한 최신 정기점검 공지에서 요청하신 게임 변경 내용을 찾지 못했어요.',
                'sources': [{'title': 'FC온라인 공식 공지', 'url': _LIST_URL}]}
    notice = updates[0]
    summary = _MAINTENANCE_SUMMARIES.get(notice.get('article_id'), notice['summary'])
    if gameplay and notice.get('article_id') == _DECEMBER_MAINTENANCE:
        summary = [_PASS_UPDATE, *(f'{trait_name(code)} · {PASSAGES[code][1]}' for code in _DECEMBER_TRAITS)]
        notice = {**notice, 'title': DECEMBER[0], 'url': _notice_url(DECEMBER[2])}
    elif gameplay:
        summary = ([line for line in summary if _GAMEPLAY.search(line) or 'ZDD' in line]
                   or [topic for topic in notice['topics'] if _GAMEPLAY.search(topic)][:4])
    applied = date.fromisoformat(notice['date'])
    if not summary:
        return {'answer': f'{applied.month}월 {applied.day}일 정기점검 공지에는 서버 점검 안내가 있어요. '
                          '게임 내 변경 사항은 따로 안내되지 않았어요.', 'sources': [notice]}
    answer = '\n'.join([f'{applied.month}월 {applied.day}일 정기점검 주요 변경 사항',
                        *(f'• {line}' for line in summary)])
    return {'answer': answer, 'sources': [notice]}


def patch_notices(message: str, codes: set[int]) -> list[dict]:
    period = _PERIOD.search(message)
    notices = retrieve_notices(codes or (set(PASSAGES) if period else set()))
    if period:
        year, month = period.groups()
        year = f'{int(year) + 2000 if len(year) == 2 else int(year):04d}' if year else None
        notices = [notice for notice in notices
                   if notice['date'][5:7] == f'{int(month):02d}' and (year is None or notice['date'][:4] == year)]
    if requested_day := _requested_day(message):
        month, day = requested_day
        notices = [notice for notice in notices if notice['date'][5:] == f'{month:02d}-{day:02d}']
    return notices


def retrieve_notices(codes: set[int]) -> list[dict]:
    return [{'code': code, 'title': title, 'date': date, 'trait': trait_name(code), 'summary': summary,
             'url': f'https://fconline.nexon.com/news/notice/view?n4ArticleSN={article}'}
            for code, ((title, date, article), summary) in sorted(PASSAGES.items(), key=lambda row: row[1][0][1], reverse=True)
            if code in codes]
