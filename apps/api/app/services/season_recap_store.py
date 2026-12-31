"""Monthly recap queue and read-only reports for the hosted API."""
import json
import os
import re
import time
from datetime import datetime, timezone
from functools import lru_cache
from uuid import uuid4

from app.services.cache import CacheClient
from app.services.recap_period import month_expiry, month_finished, recap_month, recent_period

_CACHE = CacheClient()
_LEGACY_QUEUE = 'season-recap:v1:queue'
_QUEUE = 'season-recap:v2:queue'
_LEASES = 'season-recap:v1:leases'
_ROLLOVER = 'monthly-recap:v1:rollover'
_INTERVAL = 3600
MAX_PUBLICATION_BYTES = 256 * 1024
_MONTH = re.compile(r'20\d{2}-(?:0[1-9]|1[0-2])')
_OUID = re.compile(r'[a-zA-Z0-9_-]{8,128}')

_CLAIM = """
local now = tonumber(ARGV[1])
local interval = tonumber(ARGV[2])
local month = ARGV[3]
local period = redis.call('HMGET', KEYS[3], 'active', 'started')
local active = period[1]
local rollover = tonumber(period[2]) or 0
if not active or month > active then
  rollover = now
  redis.call('HSET', KEYS[3], 'active', month, 'started', rollover)
elseif month < active then
  return {}
end
local due = math.max(now - interval, rollover - 1)
local existing = redis.call('ZPOPMIN', KEYS[4], 12)
for i = 1, #existing, 2 do
  redis.call('ZADD', KEYS[1], 'NX', 0, existing[i])
end
local accounts = redis.call('ZRANGEBYSCORE', KEYS[1], '-inf', due, 'LIMIT', 0, 24)
if #accounts == 0 then return {} end
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', now)
local claimed = {}
for _, id in ipairs(accounts) do
  if not redis.call('ZSCORE', KEYS[2], id) then
    redis.call('ZADD', KEYS[2], now + 1800, id)
    table.insert(claimed, id)
    if #claimed == 12 then break end
  end
end
return claimed
"""

_PUBLISH = """
for i = 1, #ARGV, 5 do
  if redis.call('HGET', KEYS[3], 'active') ~= ARGV[i+1] or not redis.call('ZSCORE', KEYS[1], ARGV[i]) then
    return 0
  end
end
for n = 1, #ARGV / 5 do
  local i = 5 * (n-1) + 1
  local report = KEYS[2*n+2]
  local ttl = tonumber(ARGV[i+3])
  local value = ARGV[i+4]
  local prior = redis.call('GET', report)
  local incoming = cjson.decode(value)[1]
  local previous = prior and cjson.decode(prior)[1]
  if not incoming or not previous or not previous.checked or previous.checked <= incoming.checked then
    if ttl > 0 then redis.call('SET', report, value, 'EX', ttl) else redis.call('DEL', report) end
  end
  redis.call('ZADD', KEYS[1], ARGV[i+2], ARGV[i])
  redis.call('ZREM', KEYS[2], ARGV[i])
  redis.call('DEL', KEYS[2*n+3])
end
return 1
"""

_PROGRESS = """
if redis.call('HGET', KEYS[1], 'active') ~= ARGV[1] or not redis.call('ZSCORE', KEYS[2], ARGV[2]) then
  return 0
end
redis.call('SET', KEYS[3], ARGV[3], 'EX', 1800)
return 1
"""

_REQUEST = """
local active = redis.call('HGET', KEYS[3], 'active')
if not active or ARGV[2] > active then
  redis.call('HSET', KEYS[3], 'active', ARGV[2], 'started', ARGV[3])
end
if redis.call('GET', KEYS[2]) == '[]' then redis.call('DEL', KEYS[2]) end
return redis.call('ZADD', KEYS[1], 0, ARGV[1])
"""


def preview_enabled() -> bool:
    return not os.getenv('VERCEL') and os.getenv('HABIT_LAB_SEASON_RECAP_PREVIEW') == '1'


def enabled() -> bool:
    return os.getenv('HABIT_LAB_ENABLE_SEASON_RECAP', '1' if os.getenv('VERCEL_ENV') == 'production' else '0') == '1'


def _report_key(ouid: str) -> str:
    return f'monthly-recap:v1:reports:{ouid}'


def _progress_key(ouid: str) -> str:
    return f'monthly-recap:v1:progress:{ouid}'


@lru_cache(maxsize=4096)
def _register_once(cache, ouid: str, hour: int) -> None:
    if cache.run_script("return redis.call('ZADD', KEYS[1], 'NX', 0, ARGV[1])", [_QUEUE], ouid) is None:
        raise RuntimeError('Monthly recap registration unavailable')


def register(ouid: str) -> None:
    if _OUID.fullmatch(ouid):
        try:
            _register_once(_CACHE, ouid, int(time.time() // 3600))
        except RuntimeError:
            pass


def claim(active: str) -> dict:
    if not _MONTH.fullmatch(active):
        raise ValueError('Invalid recap month')
    if active != recap_month():
        return {'previous': None, 'accounts': []}
    # Queue scores record the last successful collection; new clubs are due immediately.
    result = _CACHE.run_script(_CLAIM, [_QUEUE, _LEASES, _ROLLOVER, _LEGACY_QUEUE], int(time.time()), _INTERVAL, active)
    if result is None:
        raise RuntimeError('Season recap queue unavailable')
    return {'accounts': result}


def unavailable_reason() -> str:
    return _CACHE.last_failure or 'unavailable'


def available(ouid: str) -> bool:
    return recap_month() is not None and _OUID.fullmatch(ouid) is not None


def _recent_reports(stored: list | None, month: str) -> list[dict]:
    return [report for report in stored or [] if report.get('season') == month
            and report.get('period', {}).get('kind') == 'recent_30_days']


def reports(ouid: str) -> list[dict]:
    month = recap_month()
    if month is None or not _OUID.fullmatch(ouid):
        return []
    return _recent_reports(_CACHE.get_json(_report_key(ouid), local_ttl_sec=5), month)


def request_report(ouid: str, nickname: str) -> str:
    month = recap_month()
    if month is None or not _OUID.fullmatch(ouid):
        raise ValueError('Monthly recap is closed')
    queued = _CACHE.run_script(_REQUEST, [_QUEUE, _report_key(ouid), _ROLLOVER], ouid, month, int(time.time()))
    if queued is None:
        raise RuntimeError('Monthly recap queue unavailable')
    _CACHE.invalidate_json(_report_key(ouid))
    key = uuid4().hex
    value = {'ouid': ouid, 'nickname': nickname, 'month': month, 'created': time.time()}
    _CACHE.set_json(f'monthly-recap:v1:job:{key}', value, ttl_sec=1800)
    return key


def report_job(key: str) -> dict | None:
    state = _CACHE.get_json(f'monthly-recap:v1:job:{key}', local_ttl_sec=30)
    if not state or state.get('month') != recap_month() or time.time() - state['created'] >= 1800:
        return None
    report_key, progress_key = _report_key(state['ouid']), _progress_key(state['ouid'])
    snapshot = _CACHE.get_many_json([report_key, progress_key], local_ttl_sec=5)
    stored = snapshot.get(report_key)
    visible = _recent_reports(stored, state['month'])
    if visible:
        return {'status': 'ready', 'collected': visible[0]['matches'], 'nickname': state['nickname'], 'reports': visible}
    if stored == [] and _CACHE.get_json(_report_key(state['ouid'])) == []:
        return {'status': 'failed', 'message': '최근 30일의 공식경기 1대1 기록이 없어요.'}
    if time.time() - state['created'] > 600:
        return {'status': 'failed', 'message': '결산 준비에 시간이 걸리고 있어요. 잠시 후 다시 열어주세요.'}
    progress = snapshot.get(progress_key) or {}
    if progress.get('active') != state['month']:
        progress = {}
    return {'status': 'collecting', 'collected': progress.get('collected', 0), 'stage': progress.get('stage', 'queued')}


def publish_progress(payload: dict) -> None:
    if not isinstance(payload, dict):
        raise ValueError('Invalid recap progress')
    ouid, active, stage, count = (payload.get(key) for key in ('ouid', 'active', 'stage', 'collected'))
    if (not isinstance(ouid, str) or not _OUID.fullmatch(ouid) or not isinstance(active, str) or
            not _MONTH.fullmatch(active) or active != recap_month() or
            stage not in ('collecting', 'summarizing') or type(count) is not int or not 0 <= count <= 100_000):
        raise ValueError('Invalid recap progress')
    key = _progress_key(ouid)
    value = json.dumps({'active': active, 'stage': stage, 'collected': count}, separators=(',', ':'))
    if _CACHE.run_script(_PROGRESS, [_ROLLOVER, _QUEUE, key], active, ouid, value) != 1:
        raise RuntimeError('Recap progress unavailable')
    _CACHE.invalidate_json(key)


def _publication(payload: dict) -> tuple:
    if not isinstance(payload, dict):
        raise ValueError('Invalid recap publication')
    ouid, active, summary = (payload.get(key) for key in ('ouid', 'active', 'reports'))
    if (not isinstance(ouid, str) or not _OUID.fullmatch(ouid) or
            not isinstance(active, str) or not _MONTH.fullmatch(active) or active != recap_month() or
            not isinstance(summary, list) or len(summary) > 1):
        raise ValueError('Invalid recap publication')
    now = int(time.time())
    expires = int(month_expiry(active).timestamp())
    visible = []
    for report in summary:
        if (not isinstance(report, dict) or report.get('season') != active or
                type(report.get('finished')) is not bool or report.get('current') is not (not report['finished']) or
                type(report.get('matches')) is not int or report['matches'] <= 0):
            raise ValueError('Invalid monthly report')
        checked = report.get('checked')
        if not isinstance(checked, str):
            raise ValueError('Invalid report timestamp')
        checked_at = datetime.fromisoformat(checked)
        if checked_at.tzinfo is None or checked_at.timestamp() > now + 60 or report['finished'] != month_finished(active, checked_at):
            raise ValueError('Invalid monthly report timestamp')
        if 'period' in report and report['period'] != recent_period(checked_at):
            raise ValueError('Invalid recent recap period')
        visible.append({**report, 'checked': checked_at.astimezone(timezone.utc).isoformat()})
    value = json.dumps(visible, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    if len(value.encode()) > MAX_PUBLICATION_BYTES:
        raise ValueError('Recap report too large')
    return ouid, active, now, expires - now, value


def publish_many(payloads: list[dict]) -> None:
    if not isinstance(payloads, list) or not 1 <= len(payloads) <= 12:
        raise ValueError('Invalid recap batch')
    publications = [_publication(payload) for payload in payloads]
    if len({row[0] for row in publications}) != len(publications):
        raise ValueError('Duplicate recap account')
    keys = [_QUEUE, _LEASES, _ROLLOVER]
    for ouid, *_ in publications:
        keys.extend((_report_key(ouid), _progress_key(ouid)))
    if _CACHE.run_script(_PUBLISH, keys, *(value for row in publications for value in row)) != 1:
        raise RuntimeError('Season recap publication unavailable')
    _CACHE.invalidate_json(*keys[3:])


def publish(payload: dict) -> None:
    publish_many([payload])
