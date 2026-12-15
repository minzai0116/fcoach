"""Shared queue and read-only season reports for the hosted API."""
import json
import os
import re
import time

from app.services.cache import CacheClient

_CACHE = CacheClient()
_QUEUE = 'season-recap:v1:queue'
_RECENT = 'season-recap:v1:recent'
_RETENTION = 180 * 86400
MAX_PUBLICATION_BYTES = 256 * 1024
_SEASON = re.compile(r'20\d{2}(?:0[1-9]|1\d)')
_OUID = re.compile(r'[a-zA-Z0-9_-]{8,128}')

_REGISTER = """
redis.call('ZADD', KEYS[2], ARGV[1], ARGV[2])
redis.call('ZADD', KEYS[1], 'NX', ARGV[1], ARGV[2])
return 1
"""

_CLAIM = """
local now = tonumber(ARGV[1])
local accounts = redis.call('ZRANGEBYSCORE', KEYS[1], '-inf', now, 'LIMIT', 0, 12)
local claimed = {}
for _, id in ipairs(accounts) do
  local seen = tonumber(redis.call('ZSCORE', KEYS[2], id)) or 0
  if seen <= now - tonumber(ARGV[2]) then
    redis.call('ZREM', KEYS[1], id)
    redis.call('ZREM', KEYS[2], id)
  else
    redis.call('ZADD', KEYS[1], now + 1800, id)
    table.insert(claimed, id)
  end
end
return claimed
"""

_PUBLISH = """
local score = redis.call('ZSCORE', KEYS[1], ARGV[1])
if not score then return 0 end
local seen = tonumber(redis.call('ZSCORE', KEYS[3], ARGV[1])) or 0
local remaining = seen + tonumber(ARGV[3]) - tonumber(ARGV[4])
if ARGV[5] ~= '[]' and remaining > 0 then
  redis.call('SET', KEYS[2], ARGV[5], 'EX', remaining)
end
redis.call('ZADD', KEYS[1], ARGV[2], ARGV[1])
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
        _CACHE.run_script(_REGISTER, [_QUEUE, _RECENT], int(time.time()), ouid)


def claim() -> list[str]:
    accounts = _CACHE.run_script(_CLAIM, [_QUEUE, _RECENT], int(time.time()), _RETENTION)
    if accounts is None:
        raise RuntimeError('Season recap queue unavailable')
    return accounts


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
    for report in summary:
        if (not isinstance(report, dict) or report.get('finished') is not True or report.get('current') is not False or
                not isinstance(report.get('season'), str) or not _SEASON.fullmatch(report['season']) or
                report['season'] >= active or type(report.get('matches')) is not int or report['matches'] <= 0):
            raise ValueError('Report is not from a completed season')
    now = int(time.time())
    value = json.dumps(summary, ensure_ascii=False, separators=(',', ':'))
    answer = _CACHE.run_script(_PUBLISH, [_QUEUE, _report_key(ouid), _RECENT], ouid, now + 7200, _RETENTION, now, value)
    if answer != 1:
        raise RuntimeError('Season recap publication unavailable')
