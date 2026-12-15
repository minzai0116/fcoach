from __future__ import annotations

import hashlib
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, wait
from datetime import datetime, timezone
from math import isfinite
from typing import Any

import requests

from app.env import load_local_env
from app.services.cache import CacheClient
from app.services.nexon_requests import DETAIL_POOL, REQUEST_PACER, REQUEST_SLOTS


BASE_URL = "https://open.api.nexon.com"
_COOLDOWN_CACHE = CacheClient()
_COOLDOWN_CACHE_KEY = "nexon_open_api:cooldown_until"
_COOLDOWN_REFRESH_INTERVAL_SEC = 0.5


class OpenApiRateLimitError(RuntimeError):
    def __init__(self, message: str, wait_seconds: float | None = None) -> None:
        super().__init__(message)
        self.wait_seconds = wait_seconds


class UserNotFoundError(LookupError):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()

class NexonOpenApiClient:
    _rate_limited_until: float = 0.0
    _shared_cooldown_refresh_at: float = 0.0
    _state_lock = threading.Lock()

    def __init__(self, timeout_sec: int = 20, retries: int = 3) -> None:
        load_local_env()
        api_key = os.getenv("NEXON_OPEN_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("Missing NEXON_OPEN_API_KEY")
        self._session = requests.Session()
        self._session.headers.update({"x-nxopen-api-key": api_key})
        self._session_owner = threading.get_ident()
        self._worker_local = threading.local()
        self._worker_sessions: list[requests.Session] = []
        self._sessions_lock = threading.Lock()
        self._timeout = timeout_sec
        self._retries = retries

    def _request_session(self):
        if threading.get_ident() == self._session_owner:
            return self._session
        if not hasattr(self._worker_local, 'session'):
            session = requests.Session()
            session.headers.update(self._session.headers)
            self._worker_local.session = session
            with self._sessions_lock:
                self._worker_sessions.append(session)
        return self._worker_local.session

    def _fetch_match_details(self, match_ids):
        if not match_ids:
            return []
        self._worker_local = threading.local()
        pending = {}
        indexed_ids = iter(enumerate(match_ids))
        payloads = [None] * len(match_ids)

        def submit_next():
            if (item := next(indexed_ids, None)) is not None:
                index, match_id = item
                pending[DETAIL_POOL.submit(self.fetch_match_detail, match_id)] = index

        try:
            for _ in range(min(4, len(match_ids))):
                submit_next()
            while pending:
                completed, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in completed:
                    payloads[pending.pop(future)] = future.result()
                for _ in completed:
                    submit_next()
            return payloads
        finally:
            for future in pending:
                future.cancel()
            wait(pending)
            for session in getattr(self, '_worker_sessions', []):
                session.close()
            self._worker_sessions = []

    @classmethod
    def _set_rate_limit_window(cls, wait_seconds: float) -> None:
        wait_seconds = max(1.0, wait_seconds)
        limited_until = time.time() + wait_seconds
        with cls._state_lock:
            cls._rate_limited_until = max(cls._rate_limited_until, limited_until)
        _COOLDOWN_CACHE.set_json(
            _COOLDOWN_CACHE_KEY,
            {"limited_until": limited_until},
            ttl_sec=int(wait_seconds) + 5,
        )

    @classmethod
    def cooldown_remaining_sec(cls) -> float:
        with cls._state_lock:
            remaining = cls._rate_limited_until - time.time()
            if remaining > 0 or time.monotonic() < cls._shared_cooldown_refresh_at:
                return max(0.0, remaining)

            # Parallel requests in this process share even an empty Redis result.
            cached = _COOLDOWN_CACHE.get_json(_COOLDOWN_CACHE_KEY)
            cls._shared_cooldown_refresh_at = time.monotonic() + _COOLDOWN_REFRESH_INTERVAL_SEC
            if not isinstance(cached, dict):
                return 0.0
            try:
                limited_until = float(cached.get("limited_until", 0))
            except (TypeError, ValueError, OverflowError):
                return 0.0
            if isfinite(limited_until):
                cls._rate_limited_until = max(cls._rate_limited_until, limited_until)
            return max(0.0, cls._rate_limited_until - time.time())

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        url = f"{BASE_URL}{path}"
        response: requests.Response | None = None
        for idx in range(self._retries):
            with REQUEST_SLOTS:
                REQUEST_PACER.acquire()
                cooldown = self.cooldown_remaining_sec()
                if cooldown > 0:
                    raise OpenApiRateLimitError('Nexon Open API 호출 제한 대기 중입니다.', wait_seconds=cooldown)
                response = self._request_session().get(url, params=params, timeout=self._timeout)
            if response.status_code == 200:
                return response.json()
            if response.status_code == 429:
                retry_after = 0.0
                try:
                    retry_after = float(response.headers.get("Retry-After", "0"))
                except Exception:
                    retry_after = 0.0
                wait_seconds = max(retry_after, (idx + 1) * 2.0)
                self._set_rate_limit_window(wait_seconds)
                if idx + 1 >= self._retries:
                    raise OpenApiRateLimitError(
                        "Nexon Open API 429 제한으로 요청을 완료하지 못했습니다.",
                        wait_seconds=wait_seconds,
                    )
                time.sleep(wait_seconds)
                continue
            if response.status_code in (500, 502, 503, 504):
                if idx + 1 < self._retries:
                    time.sleep((idx + 1) * 1.5)
                continue
            response.raise_for_status()
        if response is not None:
            response.raise_for_status()
        return None

    def find_user_by_nickname(self, nickname: str) -> dict[str, str]:
        try:
            data = self._get("/fconline/v1/id", {"nickname": nickname})
        except requests.HTTPError as error:
            response = error.response
            try:
                code = response.json().get('error', {}).get('name') if response is not None else None
            except (ValueError, AttributeError):
                code = None
            if response is not None and response.status_code == 400 and code in {'OPENAPI00003', 'OPENAPI00004'}:
                raise UserNotFoundError('해당 감독명의 구단주를 찾을 수 없습니다. 감독명을 다시 확인해주세요.') from error
            raise
        if isinstance(data, dict) and data.get("ouid"):
            return {"ouid": str(data["ouid"]), "nickname": nickname}
        raise RuntimeError("감독명 조회 응답을 확인할 수 없습니다. 잠시 후 다시 시도해주세요.")

    def fetch_match_ids(self, ouid: str, match_type: int, limit: int = 100) -> list[str]:
        return self._dedupe_match_ids(self.fetch_match_id_page(ouid, match_type, limit=limit))

    def fetch_match_id_page(self, ouid: str, match_type: int, *, offset: int = 0, limit: int = 100) -> list[str]:
        payload = self._get(
            "/fconline/v1/user/match",
            {"ouid": ouid, "matchtype": str(match_type), "offset": str(offset), "limit": str(limit)},
        )
        if isinstance(payload, list):
            ids: list[str] = []
            for item in payload:
                if isinstance(item, str):
                    ids.append(item)
                elif isinstance(item, dict) and isinstance(item.get("matchId"), str):
                    ids.append(str(item["matchId"]))
            return ids
        return []

    def fetch_match_details(self, match_ids: list[str]) -> list[dict[str, Any]]:
        return self._fetch_match_details(match_ids)

    @staticmethod
    def _dedupe_match_ids(match_ids: list[str]) -> list[str]:
        seen: set[str] = set()
        deduped: list[str] = []
        for match_id in match_ids:
            target = str(match_id).strip()
            if not target or target in seen:
                continue
            seen.add(target)
            deduped.append(target)
        return deduped

    def fetch_match_detail(self, match_id: str) -> dict[str, Any]:
        payload = self._get("/fconline/v1/match-detail", {"matchid": match_id})
        if not isinstance(payload, dict):
            raise RuntimeError("Unexpected match detail payload")
        return payload

    def _build_match_row(self, match_id: str, ouid: str, match_type: int, payload: dict[str, Any]) -> dict[str, Any]:
        match_date = payload.get("matchDate")
        digest = hashlib.sha256(
            f"{match_id}|{ouid}|{match_type}|{payload}".encode("utf-8")
        ).hexdigest()
        return {
            "match_id": match_id,
            "match_date": str(match_date) if match_date else _utc_now(),
            "payload_hash": digest,
            "payload": payload,
        }

    @staticmethod
    def _is_completed_match(payload: dict[str, Any], ouid: str) -> bool:
        match_info = payload.get("matchInfo")
        if not isinstance(match_info, list):
            return False
        for player in match_info:
            if not isinstance(player, dict) or str(player.get("ouid", "")) != ouid:
                continue
            detail = player.get("matchDetail")
            if not isinstance(detail, dict):
                return False
            try:
                return int(detail.get("matchEndType")) == 0
            except (TypeError, ValueError):
                return False
        return False

    def collect_match_rows(
        self,
        ouid: str,
        match_type: int,
        limit: int = 100,
        *,
        known_match_ids: set[str] | None = None,
        completed_match_target: int | None = None,
        existing_completed_count: int = 0,
        total_match_target: int | None = None,
        existing_match_count: int = 0,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        known_ids = known_match_ids or set()
        completed_count = max(0, existing_completed_count)
        match_ids = self.fetch_match_ids(ouid, match_type, limit=limit)
        if total_match_target is not None:
            pending = [key for key in match_ids if key not in known_ids][:max(0, total_match_target - existing_match_count)]
            return [self._build_match_row(key, ouid, match_type, payload)
                    for key, payload in zip(pending, self._fetch_match_details(pending))]
        for idx, match_id in enumerate(match_ids):
            if match_id in known_ids:
                continue
            payload = self.fetch_match_detail(match_id)
            rows.append(self._build_match_row(match_id=match_id, ouid=ouid, match_type=match_type, payload=payload))
            if self._is_completed_match(payload, ouid):
                completed_count += 1
            if completed_match_target is not None and completed_count >= completed_match_target:
                break
            if idx + 1 < len(match_ids):
                time.sleep(0.08)
        return rows

    def collect_incremental_match_rows(
        self,
        ouid: str,
        match_type: int,
        known_match_ids: set[str],
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        match_ids = self.fetch_match_ids(ouid, match_type, limit=limit)
        pending = []
        for match_id in match_ids:
            if match_id in known_match_ids:
                break
            pending.append(match_id)
        return [self._build_match_row(key, ouid, match_type, payload)
                for key, payload in zip(pending, self._fetch_match_details(pending))]
