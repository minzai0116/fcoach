"""Collect dated transfer-fee coupon rewards from public Nexon event pages."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from app.services.cache import CacheClient
from app.services.scout_shop_sources import KST


EVENTS = 'https://events.fconline.nexon.com'
EVENT_LIST = 'https://fconline.nexon.com/news/events/list'
CACHE_KEY = 'scout-coupons:official-events:v1'
TTL = 48 * 60 * 60
_CACHE = CacheClient()
_EVENT_PATH = re.compile(r'/(?:\d{6}|[A-Za-z]+[0-9]{6})/(?:s/)?[A-Za-z0-9_-]{1,70}', re.I)
_REWARD_LINK = re.compile(r'[\x22\x27\x60]((?:https://events\.fconline\.nexon\.com)?(?:/\d{6}/(?:s/)?|(?:\./)?s/)[A-Za-z0-9_-]*(?:reward|allitem)[A-Za-z0-9_-]*)[\x22\x27\x60]', re.I)
_CDN_SCRIPT = re.compile(r'https://ssl\.nexon\.com/s1/fc/online/event/(?:20\d{2}/)?\d{6}[_a-zA-Z0-9-]+/app\.js(?:\?[a-zA-Z0-9=-]+)?')
_BUNDLE = re.compile(r'["\x27](app\.[\w-]+\.js)["\x27]')
_DAY = re.compile(r'(?:(20\d{2})\s*[-.]\s*)?(\d{1,2})\s*[-.]\s*(\d{1,2})(?:\s*\([^)]{1,8}\))?(?:\s+(\d{1,2}):(\d{2}))?')
_DATED_RANGE = re.compile(r'~\s*(' + _DAY.pattern + r')')
_COUPON = re.compile(r'전체\s*수수료\s*(100|[1-9]\d?)\s*%\s*할인\s*쿠폰')
_OFFICIAL_DATE = re.compile(r'유효기간\s*[:：]\s*(' + _DAY.pattern + r')')
_CONDITION = re.compile(r'\d[\d,]*\s*P\b|토큰|누적|달성|교환|접속|미션|등록|완료')
_MAX_ROUTES = 120


def _get(url: str, limit: int = 1_500_000) -> str:
    try:
        with requests.get(url, timeout=(2, 4), allow_redirects=False, stream=True) as response:
            if response.status_code != 200:
                return ''
            chunks = bytearray()
            for chunk in response.iter_content(16_384):
                chunks.extend(chunk)
                if len(chunks) > limit:
                    return ''
            return chunks.decode('utf-8-sig', errors='replace')
    except requests.RequestException:
        return ''


def _event_path(url: str) -> str | None:
    parsed = urlsplit(url)
    if parsed.netloc == 'events.fconline.nexon.com' and parsed.scheme in ('https', 'http') and _EVENT_PATH.fullmatch(parsed.path):
        return parsed.path
    return None


def _list_events(page: str, now: datetime) -> dict[str, str]:
    soup = BeautifulSoup(page, 'lxml')
    events = {}
    for link in soup.select('a[href]:has(.date)'):
        path = _event_path(link['href'])
        if path is None:
            continue
        dates = re.findall(r'20\d{2}-\d{2}-\d{2}', link.select_one('.date').get_text(' ', strip=True))
        if len(dates) == 2 and dates[0] <= now.date().isoformat() <= dates[1]:
            events[path] = dates[0]
    return events


def _deadline(value: str, start: datetime) -> datetime | None:
    match = _DAY.match(value)
    if not match or match[4] is None:
        return None
    year, month, day, hour, minute = match.groups()
    try:
        date = datetime(int(year or start.year), int(month), int(day), int(hour), int(minute), tzinfo=KST)
        if not year and date < start:
            date = date.replace(year=date.year + 1)
        return date + timedelta(minutes=1) if date.hour == 23 and date.minute == 59 else date
    except ValueError:
        return None


def _reward_rows(soup: BeautifulSoup, path: str, started: str) -> list[list]:
    title = soup.select_one('section.header h1')
    dates = soup.select_one('section.header .date')
    if not title or not dates:
        return []
    name = re.sub(r'\s+보상\s*안내\s*$', '', title.get_text(' ', strip=True))
    start = datetime.fromisoformat(started).replace(tzinfo=KST)
    date_text = dates.get_text(' ', strip=True)
    deadlines = [_deadline(m[1], start) for m in _DATED_RANGE.finditer(date_text)]
    # Mixed sub-events or a maintenance deadline need an explicitly verified schedule.
    if (not name or not 1 <= len(deadlines) <= 2 or any(date is None for date in deadlines)
            or re.search(r'이벤트\s*별|각각|상이', date_text)):
        return []
    participate, claim = deadlines[0], deadlines[-1]
    rows = []
    for section in soup.select('section.content'):
        heading = section.select_one(':scope > .title')
        if not heading:
            continue
        condition = heading.get_text(' ', strip=True)
        if not _CONDITION.search(condition) or re.search(r'확률|중\s*택|중\s*1종', condition):
            continue
        action = re.split(r'\s*[-/·]\s*아래|\s*[-/·]\s*모두', condition, maxsplit=1)[0].strip()
        category = section.find_previous('p', class_='sub')
        label = category.get_text(' ', strip=True) if category else ''
        if label and ('교환소' in label or 'PC방' in label):
            action = f'{label} · {action}'
        for item in section.select(':scope > .item > dl'):
            description = item.select_one('dt')
            reward = item.select_one('dd')
            if not description or not reward or not (coupon := _COUPON.search(reward.get_text(' ', strip=True))):
                continue
            date = _OFFICIAL_DATE.search(description.get_text(' ', strip=True))
            use = _deadline(date[1], start) if date else None
            if use and start < participate <= claim and start < use:
                rows.append([name, int(coupon[1]), action, *(d.isoformat(timespec='minutes') for d in (start, participate, claim, use)), path])
    return rows


def _discover_event(path: str, started: str) -> list[list]:
    url = EVENTS + path
    page = _get(url)
    if not page:
        return []
    soup = BeautifulSoup(page, 'lxml')
    candidates = dict.fromkeys(candidate for link in soup.select('a[href]')
                               if ('reward' in link['href'].lower() or 'allitem' in link['href'].lower())
                               and (candidate := _event_path(urljoin(url, link['href']))) and candidate != path)
    if (script := next((s['src'] for s in soup.select('script[src]') if _CDN_SCRIPT.fullmatch(s['src'])), None)):
        # Read the official page's static link literals. The bundle is never executed.
        loader = _get(script, 20_000)
        bundle = _BUNDLE.search(loader)
        contents = _get(urljoin(script, bundle[1])) if bundle else loader
        base = EVENTS + '/' + path.split('/')[1] + '/'
        candidates.update(dict.fromkeys(candidate for link in _REWARD_LINK.findall(contents)
                                        if (candidate := _event_path(urljoin(base, link))) and candidate != path))
    rows = _reward_rows(soup, path, started)
    for candidate in list(candidates)[:3]:
        rows.extend(_reward_rows(BeautifulSoup(_get(EVENTS + candidate), 'lxml'), candidate, started))
    return rows


def valid_routes(rows) -> bool:
    if not isinstance(rows, list) or len(rows) > _MAX_ROUTES:
        return False
    for row in rows:
        if not isinstance(row, list) or len(row) != 8:
            return False
        name, rate, action, start, participate, claim, use, path = row
        if (not all(isinstance(value, str) for value in (name, action, start, participate, claim, use, path))
                or not 1 <= len(name) <= 120 or not 1 <= len(action) <= 180
                or type(rate) is not int or not 1 <= rate <= 100 or not _EVENT_PATH.fullmatch(path)):
            return False
        try:
            dates = [datetime.fromisoformat(value) for value in (start, participate, claim, use)]
            if not all(date.tzinfo is not None for date in dates) or not dates[0] < dates[1] <= dates[2] or dates[3] < dates[0]:
                return False
        except ValueError:
            return False
    return True


def cached_routes() -> list[list]:
    record = _CACHE.get_json(CACHE_KEY) or {}
    return record.get('routes', [])


def refresh_coupon_events(cache: CacheClient, now: datetime) -> dict | None:
    previous = cache.get_json(CACHE_KEY)
    if previous and now.timestamp() - previous.get('checked_epoch', 0) < 3600:
        return previous
    with ThreadPoolExecutor(max_workers=6) as pool:
        listings = pool.map(_get, [f'{EVENT_LIST}?n4PageNo={page}' for page in (1, 2, 3)])
        events = {path: started for html in listings for path, started in _list_events(html, now).items()}
        if not events:
            return previous
        pending = [pool.submit(_discover_event, path, started) for path, started in list(events.items())[:24]]
        unique = dict.fromkeys(tuple(row) for future in pending for row in future.result())
    current = [list(row) for row in unique if datetime.fromisoformat(row[5]) > now and valid_routes([list(row)])]
    if not current:
        return previous
    refreshed = {row[7] for row in current}
    prior = (previous or {}).get('routes', [])
    retained = [row for row in prior if row[7] not in refreshed and datetime.fromisoformat(row[5]) > now]
    rows = (current + retained)[:_MAX_ROUTES]
    if not rows or not valid_routes(rows):
        return previous
    record = {'checked_epoch': now.timestamp(), 'routes': rows}
    cache.set_json(CACHE_KEY, record, ttl_sec=TTL)
    return record
