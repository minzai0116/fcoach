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


ALIASES = {'두심': 55, '두개의심장': 55, '스스': 63, '크포': 51}
TRAIT_NAMES = {**{normalized(trait_name(code)): code for code in GOLD_TRAIT_CODES}, **ALIASES}


def mentioned_traits(message: str) -> set[int]:
    text = normalized(message)
    return {code for alias, code in TRAIT_NAMES.items() if alias in text}


SEPTEMBER = ('26년 9월 게임 플레이 밸런스 조정', '2026-09-30', 6286)
JULY = ('26년 7월 게임 플레이 밸런스 조정', '2026-07-09', 6110)
JUNE = ('26년 6월 게임 플레이 밸런스 조정', '2026-06-11', 6056)
PASSAGES = {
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
_cache = CacheClient()
_ANALYSIS_ROOM_SUMMARIES = {
    6393: '닥공 축구, 측면 공략, 측면 활용이 다시 등장했고 빈틈 공략, 중앙 공략, 중앙 집중이 제외됐어요.',
    6372: '전력분석실에서 중앙 집중 등 플레이 스타일 4종이 돌아왔고, 속전속결 등 4종이 제외됐어요.',
}
_MAINTENANCE_SUMMARIES = {
    6387: (
        '신규 클래스 2종과 해당 클래스의 소속 팀컬러가 나왔어요.',
        'PC PvP 세트피스의 키커 변경이 3회로 제한됐고, PC에서 왼발 ZDD에 커브가 적용되지 않던 문제가 수정됐어요.',
        '게임 내 스쿼드 메이커가 추가됐고, 포메이션·개인 전술을 복사할 때 슬롯별 전술명을 볼 수 있어요.',
        'PC 공식경기 1대1 최상위 구간의 최대 매칭 대기 시간이 변경됐어요.',
    ),
}
_MAINTENANCE_DATE = re.compile(r'(\d{1,2})/(\d{1,2})\s*\([^)]*\)\s*정기\s*점검')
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
                                        'url': f'{_BASE}/news/notice/view?n4ArticleSN={article_id}'})
    return list(notices.values())


def _maintenance_date(title: str, today: date) -> date | None:
    match = _MAINTENANCE_DATE.search(title)
    if not match or re.search(r'지연 안내|사전 안내|취소', title):
        return None
    month, day = map(int, match.groups())
    try:
        scheduled = date(today.year, month, day)
        if scheduled > today + timedelta(days=180):
            scheduled = scheduled.replace(year=today.year - 1)
        if scheduled < today or (scheduled == today and re.search(r'완료|조기\s*오픈', title)):
            return scheduled
    except ValueError:
        pass
    return None


def _maintenance_content(notice: dict) -> dict | None:
    page = _official_page(notice['url'])
    body = page.select_one('.content_body') if page is not None else None
    if body is None:
        return None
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
                    topics.append(topic)
        break
    if not topics:
        return None
    summary = _MAINTENANCE_SUMMARIES.get(notice['article_id'])
    if summary is None:
        summary = [f'{topic} 변경 사항이 안내됐어요.' for topic in dict.fromkeys(topics[:4])]
    return {**notice, 'topics': topics, 'summary': summary}


def _recent_updates() -> list[dict]:
    key = 'scout:maintenance-updates:v1'
    if (cached := _cache.get_json(key)) is not None:
        return cached
    today = datetime.now(ZoneInfo('Asia/Seoul')).date()
    scheduled = [
        {**notice, 'date': applied.isoformat()}
        for notice in _notice_list('정기점검')
        if (applied := _maintenance_date(notice['title'], today))
    ]
    candidates = sorted(scheduled, key=lambda notice: notice['date'], reverse=True)[:4]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = [notice for notice in pool.map(_maintenance_content, candidates) if notice]
    if results:
        _cache.set_json(key, results, ttl_sec=900)
    return results


def gameplay_announcement(message: str, *, today: date | None = None) -> dict | None:
    text = normalized(message)
    period = _PERIOD.search(message)
    year = int(period[1]) if period and period[1] else None
    if period and (int(period[2]) != 12 or year not in (None, 26, 2026)):
        return None
    receiver_question = (_PASS_RECEIVER.search(text) and _PATCH_ACTION.search(text)
                         and not re.search(r'내(?:경기|패스)|경기기록', text))
    december_patch = _GAMEPLAY.search(message) and ('12월' in text or re.search(r'12\s*/\s*10', message))
    if not (receiver_question or december_patch):
        return None
    if year is None and not date(2026, 11, 30) <= (today or datetime.now(ZoneInfo('Asia/Seoul')).date()) < date(2027, 1, 1):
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
    updates = _recent_updates()
    if period:
        year, month = period.groups()
        year = f'{int(year) + 2000 if len(year) == 2 else int(year):04d}' if year else None
        updates = [notice for notice in updates if notice['date'][5:7] == f'{int(month):02d}'
                   and (year is None or notice['date'][:4] == year)]
    gameplay = _GAMEPLAY.search(message)
    if gameplay:
        updates = [notice for notice in updates if any(_GAMEPLAY.search(topic) for topic in notice['topics'])]
    if not updates:
        return {'answer': '확인한 최신 정기점검 공지에서 요청하신 게임 변경 내용을 찾지 못했어요.',
                'sources': [{'title': 'FC온라인 공식 공지', 'url': _LIST_URL}]}
    notice = updates[0]
    summary = _MAINTENANCE_SUMMARIES.get(notice.get('article_id'), notice['summary'])
    if gameplay:
        summary = [line for line in summary if _GAMEPLAY.search(line) or 'ZDD' in line] or summary
    applied = date.fromisoformat(notice['date'])
    answer = '\n'.join([f'{applied.month}월 {applied.day}일 정기점검 주요 변경 사항',
                        *(f'• {line}' for line in summary)])
    return {'answer': answer, 'sources': [notice]}


def patch_notices(message: str, codes: set[int]) -> list[dict]:
    period = _PERIOD.search(message)
    if period:
        year, month = period.groups()
        year = f'{int(year) + 2000 if len(year) == 2 else int(year):04d}' if year else None
        return [notice for notice in retrieve_notices(codes or set(PASSAGES))
                if notice['date'][5:7] == f'{int(month):02d}' and (year is None or notice['date'][:4] == year)]
    return retrieve_notices(codes)


def retrieve_notices(codes: set[int]) -> list[dict]:
    return [{'code': code, 'title': title, 'date': date, 'trait': trait_name(code), 'summary': summary,
             'url': f'https://fconline.nexon.com/news/notice/view?n4ArticleSN={article}'}
            for code, ((title, date, article), summary) in sorted(PASSAGES.items(), key=lambda row: row[1][0][1], reverse=True)
            if code in codes]
