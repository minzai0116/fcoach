from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache
from logging import getLogger
from typing import Any

from app.services.attack_timing import measure

_MISSING = object()


def _redis_failure(error: Exception) -> str:
    message = str(error).lower()
    if any(text in message for text in ('max requests limit', 'monthly command', 'monthly limit', 'quota exceeded')):
        return 'quota_exceeded'
    if any(text in message for text in ('wrongpass', 'authentication', 'invalid password', 'noauth')):
        return 'authentication'
    if isinstance(error, (ConnectionError, TimeoutError)) or any(
            text in type(error).__name__.lower() for text in ('connection', 'timeout')):
        return 'connection'
    return 'unavailable'


def shared_coach_state_required() -> bool:
    default = '1' if os.getenv('VERCEL_ENV') == 'production' else '0'
    return os.getenv('HABIT_LAB_REQUIRE_SHARED_COACH_STATE', default) == '1'


@dataclass
class _MemoryValue:
    value: str
    expire_at: float


@lru_cache(maxsize=4)
def _connection(url: str):
    import redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    return redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=0.6,
                                socket_timeout=0.8, retry=Retry(NoBackoff(), 0))


_RATE_WINDOW = """
local now = redis.call('TIME')
local ms = now[1] * 1000 + math.floor(now[2] / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ms - tonumber(ARGV[1]))
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then
    local first = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
    return math.max(1, math.ceil((tonumber(first[2]) + tonumber(ARGV[1]) - ms) / 1000))
end
redis.call('ZADD', KEYS[1], ms, ARGV[3])
redis.call('PEXPIRE', KEYS[1], ARGV[1])
return 0
"""

_MODEL_SLOT = """
if redis.call('EXISTS', KEYS[2]) == 1 then return -1 end
local now = tonumber(redis.call('TIME')[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[1]) then return 0 end
redis.call('ZADD', KEYS[1], now + tonumber(ARGV[2]), ARGV[3])
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[2]) + 1)
return 1
"""


class RedisConnection:
    def __init__(self) -> None:
        self._redis = None
        self._redis_retry_at = 0.0
        self.last_failure: str | None = None
        self._redis_url = os.getenv('REDIS_URL', '').strip()
        if self._redis_url:
            self._connect_redis()

    def _connect_redis(self) -> None:
        try:
            self._redis = _connection(self._redis_url)
        except Exception as error:
            self._defer_redis(error)

    @property
    def redis_enabled(self) -> bool:
        if time.monotonic() < self._redis_retry_at:
            return False
        if self._redis is None and self._redis_url:
            self._connect_redis()
        return self._redis is not None

    def _defer_redis(self, error: Exception) -> None:
        self.last_failure = _redis_failure(error)
        self._redis_retry_at = time.monotonic() + (300 if self.last_failure == 'quota_exceeded' else 2)
        getLogger(__name__).warning('Redis unavailable: %s', self.last_failure)


class CacheClient(RedisConnection):
    def __init__(self) -> None:
        super().__init__()
        self._memory: dict[str, _MemoryValue] = {}
        self._memory_lock = threading.Lock()
        namespace = os.getenv('HABIT_LAB_CACHE_NAMESPACE', '').strip()
        self._prefix = f'{namespace}:' if namespace else ''

    def run_script(self, script: str, keys: list[str], *args) -> Any | None:
        if self.redis_enabled:
            try:
                return self._redis.eval(script, len(keys), *(self._prefix + key for key in keys), *args)
            except Exception as error:
                self._defer_redis(error)
        return None

    def rate_retry_after(self, key: str, limit: int, window_sec: int) -> int | None:
        if self.redis_enabled:
            try:
                return int(self._redis.eval(_RATE_WINDOW, 1, self._prefix + key,
                                            window_sec * 1000, limit, uuid.uuid4().hex))
            except Exception as error:
                self._defer_redis(error)
        return None

    def acquire_model_slot(self, token: str, limit: int, ttl_sec: int) -> int | None:
        if self.redis_enabled:
            try:
                return int(self._redis.eval(_MODEL_SLOT, 2, self._prefix + 'scout-model:active',
                                            self._prefix + 'scout-model:disabled', limit, ttl_sec, token))
            except Exception as error:
                self._defer_redis(error)
        return None

    def release_model_slot(self, token: str) -> None:
        if self.redis_enabled:
            try:
                self._redis.zrem(self._prefix + 'scout-model:active', token)
            except Exception as error:
                self._defer_redis(error)

    def get_json(self, key: str, *, local_ttl_sec: int = 0) -> Any | None:
        key = self._prefix + key
        if local_ttl_sec and (cached := self._get_memory_json(key, default=_MISSING)) is not _MISSING:
            return cached
        if self.redis_enabled:
            try:
                with measure('redis_read'):
                    payload = self._redis.get(key)
                if payload:
                    value = json.loads(payload)
                    if local_ttl_sec:
                        self._set_memory_json(key, payload, local_ttl_sec)
                    return value
                if local_ttl_sec:
                    self._set_memory_json(key, 'null', local_ttl_sec)
                    return None
            except Exception as error:
                self._defer_redis(error)
        return self._get_memory_json(key)

    def _get_memory_json(self, key: str, *, default=None) -> Any:
        with self._memory_lock:
            cached = self._memory.get(key)
            if cached is None or cached.expire_at < time.time():
                self._memory.pop(key, None)
                return default
            return json.loads(cached.value)

    def get_many_json(self, keys: list[str], *, local_ttl_sec: int = 0) -> dict[str, Any]:
        if not keys:
            return {}
        values, missing = {}, []
        for key in keys:
            cached = self._get_memory_json(self._prefix + key, default=_MISSING) if local_ttl_sec else _MISSING
            if cached is _MISSING:
                missing.append(key)
            elif cached is not None:
                values[key] = cached
        if missing and self.redis_enabled:
            try:
                with measure('redis_read'):
                    payloads = self._redis.mget([self._prefix + key for key in missing])
                for key, payload in zip(missing, payloads):
                    if payload is not None:
                        values[key] = json.loads(payload)
                    if local_ttl_sec:
                        self._set_memory_json(self._prefix + key, payload or 'null', local_ttl_sec)
            except Exception as error:
                self._defer_redis(error)
        for key in missing:
            if key not in values and (cached := self._get_memory_json(self._prefix + key)) is not None:
                values[key] = cached
        return values

    def invalidate_json(self, *keys: str) -> None:
        with self._memory_lock:
            for key in keys:
                self._memory.pop(self._prefix + key, None)

    def set_json(self, key: str, value: Any, ttl_sec: int = 120) -> None:
        key = self._prefix + key
        payload = json.dumps(value, ensure_ascii=True)
        if self.redis_enabled:
            try:
                with measure('redis_write'):
                    self._redis.setex(key, ttl_sec, payload)
                with self._memory_lock:
                    self._memory.pop(key, None)
                return
            except Exception as error:
                self._defer_redis(error)
        self._set_memory_json(key, payload, ttl_sec)

    def set_many_json(self, entries: dict[str, tuple[Any, int]]) -> None:
        if not entries:
            return
        values = [(self._prefix + key, json.dumps(value, ensure_ascii=True), ttl)
                  for key, (value, ttl) in entries.items()]
        if self.redis_enabled:
            try:
                with self._redis.pipeline(transaction=False) as pipe:
                    for key, payload, ttl in values:
                        pipe.setex(key, ttl, payload)
                    with measure('redis_write'):
                        pipe.execute()
                with self._memory_lock:
                    for key, _, _ in values:
                        self._memory.pop(key, None)
                return
            except Exception as error:
                self._defer_redis(error)
        for key, payload, ttl in values:
            self._set_memory_json(key, payload, ttl)

    def _set_memory_json(self, key: str, payload: str, ttl_sec: int) -> None:
        with self._memory_lock:
            if len(self._memory) >= 4096:
                now = time.time()
                for stale in [key for key, item in self._memory.items() if item.expire_at <= now]:
                    self._memory.pop(stale)
                if len(self._memory) >= 4096:
                    self._memory.pop(next(iter(self._memory)))
            self._memory[key] = _MemoryValue(value=payload, expire_at=time.time() + ttl_sec)

    def acquire_lock(self, key: str, ttl_sec: int = 30, *, shared_only: bool = False) -> str | None:
        key = self._prefix + key
        token = uuid.uuid4().hex
        ttl_sec = max(1, ttl_sec)
        if self.redis_enabled:
            try:
                ok = self._redis.set(key, token, nx=True, ex=ttl_sec)
                return token if ok else None
            except Exception as error:
                self._defer_redis(error)
        if shared_only:
            return None

        now = time.time()
        with self._memory_lock:
            cached = self._memory.get(key)
            if cached and cached.expire_at >= now:
                return None
            self._memory[key] = _MemoryValue(value=token, expire_at=now + ttl_sec)
            return token

    def release_lock(self, key: str, token: str | None) -> None:
        if not token:
            return
        key = self._prefix + key
        if self.redis_enabled:
            try:
                deleted = self._redis.eval(
                    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end",
                    1,
                    key,
                    token,
                )
                if deleted:
                    return
            except Exception as error:
                self._defer_redis(error)
        with self._memory_lock:
            cached = self._memory.get(key)
            if cached and cached.value == token:
                self._memory.pop(key, None)
