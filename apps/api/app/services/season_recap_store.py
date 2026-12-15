"""Shared queue and read-only season reports for the hosted API."""
import json
import os
import re
import time
from datetime import datetime

from app.services.cache import CacheClient

_CACHE = CacheClient()
_LEGACY_QUEUE = 'season-recap:v1:queue'
_QUEUE = 'season-recap:v2:queue'
_LEASES = 'season-recap:v1:leases'
_ROLLOVER = 'season-recap:v1:rollover'
_INTERVAL = 14 * 86400
_RETENTION = 180 * 86400
MAX_PUBLICATION_BYTES = 256 * 1024
_SEASON = re.compile(r'20\d{2}(?:0[1-9]|1\d)')
_OUID = re.compile(r'[a-zA-Z0-9_-]{8,128}')

_CLAIM = """
local now = tonumber(ARGV[1])
local interval = tonumber(ARGV[2])
local season = ARGV[3]
local active = redis.call('HGET', KEYS[3], 'active')
local previous = redis.call('HGET', KEYS[3], 'previous') or ''
local rollover = tonumber(redis.call('HGET', KEYS[3], 'started')) or 0
if not active then
  redis.call('HSET', KEYS[3], 'active', season)
elseif season > active then
  previous = active
  rollover = now
  redis.call('HSET', KEYS[3], 'active', season, 'previous', previous, 'started', rollover)
elseif season < active then
  return {'', {}}
end
local due = math.max(now - interval, rollover - 1)
local existing = redis.call('ZPOPMIN', KEYS[4], 12)
for i = 1, #existing, 2 do
  redis.call('ZADD', KEYS[1], 'NX', 0, existing[i])
end
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', now)
local accounts = redis.call('ZRANGEBYSCORE', KEYS[1], '-inf', due, 'LIMIT', 0, 24)
local claimed = {}
for _, id in ipairs(accounts) do
  if not redis.call('ZSCORE', KEYS[2], id) then
    redis.call('ZADD', KEYS[2], now + 1800, id)
    table.insert(claimed, id)
    if #claimed == 12 then break end
  end
end
if rollover <= now - interval then previous = '' end
return {previous, claimed}
"""

_PUBLISH = """
if redis.call('HGET', KEYS[4], 'active') ~= ARGV[2] or not redis.call('ZSCORE', KEYS[1], ARGV[1]) then
  return 0
end
local ttl = tonumber(ARGV[4])
if ttl > 0 then
  redis.call('SET', KEYS[2], ARGV[5], 'EX', ttl)
end
redis.call('ZADD', KEYS[1], ARGV[3], ARGV[1])
redis.call('ZREM', KEYS[3], ARGV[1])
return 1
"""


def preview_enabled() -> bool:
    return not os.getenv('VERCEL') and os.getenv('HABIT_LAB_SEASON_RECAP_PREVIEW') == '1'


def enabled() -> bool:
    return os.getenv('HABIT_LAB_ENABLE_SEASON_RECAP', '1' if os.getenv('VERCEL_ENV') == 'production' else '0') == '1'


def _report_key(ouid: str) -> str:
    return f'season-recap:v1:reports:{ouid}'


def register(ouid: str) -> None:
    if _OUID.fullmatch(ouid):
        _CACHE.run_script("return redis.call('ZADD', KEYS[1], 'NX', 0, ARGV[1])", [_QUEUE], ouid)


def claim(active: str) -> dict:
    if not _SEASON.fullmatch(active):
        raise ValueError('Invalid active season')
    # Queue scores record the last successful collection; new clubs are due immediately.
    result = _CACHE.run_script(_CLAIM, [_QUEUE, _LEASES, _ROLLOVER, _LEGACY_QUEUE], int(time.time()), _INTERVAL, active)
    if result is None:
        raise RuntimeError('Season recap queue unavailable')
    previous, accounts = result
    return {'previous': previous or None, 'accounts': accounts}


def available(ouid: str) -> bool:
    return _OUID.fullmatch(ouid) is not None and _CACHE.run_script(
        "return redis.call('EXISTS', KEYS[1])", [_report_key(ouid)],
    ) == 1


def reports(ouid: str) -> list[dict]:
    if not _OUID.fullmatch(ouid):
        return []
    return _CACHE.get_json(_report_key(ouid)) or []


def publish(payload: dict) -> None:
    if not isinstance(payload, dict):
        raise ValueError('Invalid recap publication')
    ouid, active, summary = (payload.get(key) for key in ('ouid', 'active', 'reports'))
    if (not isinstance(ouid, str) or not _OUID.fullmatch(ouid) or
            not isinstance(active, str) or not _SEASON.fullmatch(active) or
            not isinstance(summary, list) or len(summary) > 3):
        raise ValueError('Invalid recap publication')
    now = int(time.time())
    expires = now
    visible = []
    for report in summary:
        if (not isinstance(report, dict) or report.get('finished') is not True or report.get('current') is not False or
                not isinstance(report.get('season'), str) or not _SEASON.fullmatch(report['season']) or
                report['season'] >= active or type(report.get('matches')) is not int or report['matches'] <= 0):
            raise ValueError('Report is not from a completed season')
        checked = report.get('checked')
        if not isinstance(checked, str):
            raise ValueError('Invalid report timestamp')
        expiry = min(now, int(datetime.fromisoformat(checked).timestamp())) + _RETENTION
        if expiry > now:
            visible.append(report)
            expires = max(expires, expiry)
    value = json.dumps(visible, ensure_ascii=False, separators=(',', ':'))
    answer = _CACHE.run_script(_PUBLISH, [_QUEUE, _report_key(ouid), _LEASES, _ROLLOVER],
                               ouid, active, now, expires - now, value)
    if answer != 1:
        raise RuntimeError('Season recap publication unavailable')
