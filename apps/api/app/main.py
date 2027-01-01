from __future__ import annotations

import os
import hashlib
import hmac
import json
import re
import sqlite3
import threading
import time
import zlib
from datetime import datetime, timedelta, timezone
from collections import defaultdict, deque
from ipaddress import ip_address
from logging import getLogger
from typing import Any
from urllib.parse import urlsplit

import requests
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Path, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.db import (
    get_user_lookup,
    init_db,
    save_user_lookup,
    upsert_matches,
)
from app.models import AnalysisRunRequest, BeforeAfterRequest, EventBatchRequest, EventTrackRequest, ExperimentCreateRequest, ScoutCoachRequest, ScoutSquadEditRequest, UserSearchResponse
from app.squad_models import ScoutSquadRestoreRequest
from app.analytics_schema import PRODUCTION_HOSTS
from app.services.analysis import (
    create_experiment,
    evaluate_latest_experiment,
    get_latest_experiment,
    get_latest_actions,
    get_latest_analysis,
    get_recent_matches,
    run_analysis,
)
from app.services.match_review import get_match_review
from app.services.before_after import run_before_after
from app.services.cache import CacheClient
from app.services.analytics_store import get_analytics_summary, record_analytics_event, record_analytics_events
from app.services.analysis_utils import normalize_nickname
from app.services.analysis_errors import AnalysisRequestError
from app.services.openapi_client import NexonOpenApiClient, OpenApiRateLimitError, UserNotFoundError
from app.services.squad_feed import SquadFeedError, search_public_feeds, get_public_feed
from app.services.player_datacenter import DatacenterError, card_ability, card_gold_traits, card_price
from app.services.squad_scout import PRIORITIES, recommend_replacements, scout_squad
from app.services import scout_coach
from app.services import scout_benchmark
from app.services.scout_inference import CoachUnavailable
from app.services.scout_feedback import Observation, feedback_destination
from app.services.recap_dispatch import notify_recap
from app.services.scout_notices import MAX_PUBLICATION_BYTES as MAX_PATCH_PUBLICATION_BYTES, publish_updates
from app.services.scout_shop import MAX_PUBLISHED_BYTES, ShopSourceError, accept_shop_publication
from app.services.attack_scout import attack_trait_catalog, comparison_colors, recommend_attack
from app.services.attack_search import AttackSearchBusy, get_search, get_tracked_search, start_search
from app.services import attack_market, card_catalog, full_card_market, season_recap_store
from app.services.ranker_source import ensure_official_rankers, fetch_official_rankers, list_official_rankers
from app.services.ranker_benchmark import MAX_RANKER_PUBLICATION_BYTES, publish_ranker_benchmark


app = FastAPI(title="FC Habit Lab API", version="0.1.0")
cache = CacheClient()
_LAST_AUTO_RANKER_SYNC_AT: datetime | None = None
_LAST_AUTO_RANKER_SYNC_ERROR: str | None = None
_RANKER_SYNC_LOCK = threading.Lock()
_RATE_LIMIT_BUCKETS: dict[str, deque[float]] = defaultdict(deque)
_RATE_LIMIT_LOCK = threading.Lock()
_USER_SEARCH_LOCKS: dict[str, threading.Lock] = {}
_USER_SEARCH_LOCKS_GUARD = threading.Lock()


def _user_lookup_cache_ttl_sec() -> int:
    raw = os.getenv("HABIT_LAB_USER_LOOKUP_CACHE_TTL_SEC", "2592000").strip()
    try:
        return max(3600, min(7776000, int(raw)))
    except Exception:
        return 2592000


def _analysis_cache_ttl_sec() -> int:
    raw = os.getenv("HABIT_LAB_ANALYSIS_RESULT_CACHE_TTL_SEC", "45").strip()
    try:
        return max(15, min(300, int(raw)))
    except Exception:
        return 45


def _user_search_lock(key: str) -> threading.Lock:
    with _USER_SEARCH_LOCKS_GUARD:
        lock = _USER_SEARCH_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _USER_SEARCH_LOCKS[key] = lock
        if len(_USER_SEARCH_LOCKS) > 5000:
            for stale_key in list(_USER_SEARCH_LOCKS)[:1000]:
                if stale_key != key:
                    _USER_SEARCH_LOCKS.pop(stale_key, None)
        return lock


def _is_truthy(value: str | None) -> bool:
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _can_auto_ranker_sync() -> bool:
    if os.getenv('HABIT_LAB_RANKER_PUBLISH_KEY', '').strip():
        return False
    enabled = _is_truthy(os.getenv("HABIT_LAB_AUTO_RANKER_SYNC", "0"))
    has_api_key = bool(os.getenv("NEXON_OPEN_API_KEY", "").strip())
    return enabled and has_api_key


def _ensure_daily_rankers(force: bool = False) -> None:
    global _LAST_AUTO_RANKER_SYNC_AT, _LAST_AUTO_RANKER_SYNC_ERROR
    if not _can_auto_ranker_sync():
        return
    now = datetime.now(timezone.utc)
    if not force and _LAST_AUTO_RANKER_SYNC_AT and now - _LAST_AUTO_RANKER_SYNC_AT < timedelta(hours=24):
        return
    from app.services.ranker_benchmark import cached_ranker_benchmark, prime_ranker_benchmark
    prime_ranker_benchmark()
    if not force and cached_ranker_benchmark(max_age_hours=24):
        return
    token = cache.acquire_lock('rankers:daily_sync', ttl_sec=600)
    if not token:
        return
    try:
        ensure_official_rankers(
            mode="1vs1",
            match_type=50,
            pages=2,
            max_rankers=20,
            per_ranker_matches=30,
            max_age_hours=24,
            force_refresh=False,
        )
        _LAST_AUTO_RANKER_SYNC_ERROR = None
    except Exception as exc:
        _LAST_AUTO_RANKER_SYNC_ERROR = str(exc)
    finally:
        _LAST_AUTO_RANKER_SYNC_AT = datetime.now(timezone.utc)
        cache.release_lock('rankers:daily_sync', token)


def _trigger_ranker_sync_async(force: bool = False) -> bool:
    if not _can_auto_ranker_sync():
        return False
    acquired = _RANKER_SYNC_LOCK.acquire(blocking=False)
    if not acquired:
        return False

    def _worker() -> None:
        try:
            _ensure_daily_rankers(force=force)
        finally:
            _RANKER_SYNC_LOCK.release()

    thread = threading.Thread(target=_worker, name="ranker-sync-worker", daemon=True)
    thread.start()
    return True


def _allowed_origins() -> list[str]:
    raw = os.getenv("HABIT_LAB_CORS_ORIGINS", "").strip()
    default_origins = [
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        "http://127.0.0.1:3010",
        "http://localhost:3010",
        "https://fcoach.fun",
        "https://www.fcoach.fun",
        "https://fcoach.com",
        "https://www.fcoach.com",
        "https://fcoach.org",
        "https://www.fcoach.org",
    ]
    if raw:
        origins = [origin.strip() for origin in raw.split(",") if origin.strip().lower() != "null"]
        if origins:
            return origins
    return default_origins


def _allowed_origin_regex() -> str | None:
    raw = os.getenv("HABIT_LAB_CORS_ORIGIN_REGEX", "").strip()
    if raw:
        return raw
    if _is_truthy(os.getenv("HABIT_LAB_ALLOW_VERCEL_PREVIEW_ORIGIN", "0")):
        return r"^https://.*\.vercel\.app$"
    return None


def _client_ip(request: Request) -> str:
    trusted = request.headers.get("x-vercel-forwarded-for") if os.getenv('VERCEL') == '1' else None
    address = trusted or (request.client.host if request.client else '')
    try:
        return str(ip_address(address.split(',')[0].strip()))
    except ValueError:
        return 'unknown'


def _enforce_rate_limit(request: Request, scope: str, max_requests: int, window_sec: int) -> None:
    client = hashlib.sha256(_client_ip(request).encode()).hexdigest()[:32]
    key = f'http-rate:v1:{scope}:{client}'
    if (retry_after := cache.rate_retry_after(key, max_requests, window_sec)) is not None:
        if retry_after:
            _rate_limited(retry_after)
        return
    now = time.time()
    with _RATE_LIMIT_LOCK:
        if key not in _RATE_LIMIT_BUCKETS and len(_RATE_LIMIT_BUCKETS) >= 5000:
            stale_keys = [name for name, entries in _RATE_LIMIT_BUCKETS.items()
                          if not entries or entries[-1] <= now - 300]
            for stale_key in stale_keys:
                _RATE_LIMIT_BUCKETS.pop(stale_key, None)
            if len(_RATE_LIMIT_BUCKETS) >= 5000:
                _rate_limited(30)
        bucket = _RATE_LIMIT_BUCKETS[key]
        cutoff = now - window_sec
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= max_requests:
            retry_after = max(1, int(window_sec - (now - bucket[0])) + 1)
            _rate_limited(retry_after)
        bucket.append(now)


def _rate_limited(retry_after: int) -> None:
    raise HTTPException(status_code=429, headers={'Retry-After': str(retry_after)},
                        detail=f'요청이 너무 많습니다. 약 {retry_after}초 후 다시 시도해주세요.')

def _is_analytics_summary_enabled() -> bool:
    return _is_truthy(os.getenv("HABIT_LAB_ENABLE_ANALYTICS_SUMMARY", "0"))


def _require_analytics_admin_key(header_value: str | None) -> None:
    expected = os.getenv("HABIT_LAB_ANALYTICS_ADMIN_KEY", "").strip()
    if not expected:
        raise HTTPException(status_code=404, detail="Not Found")
    candidate = (header_value or "").strip()
    if not candidate or candidate != expected:
        raise HTTPException(status_code=403, detail="forbidden")


def _require_sync_admin_key(header_value: str | None) -> None:
    expected = os.getenv("HABIT_LAB_SYNC_ADMIN_KEY", "").strip()
    if not expected:
        raise HTTPException(status_code=404, detail="Not Found")
    candidate = (header_value or "").strip()
    if not candidate or candidate != expected:
        raise HTTPException(status_code=403, detail="forbidden")


def _forward_event_to_posthog(payload: EventTrackRequest) -> None:
    api_key = os.getenv("POSTHOG_API_KEY", "").strip()
    if not api_key:
        return
    host = os.getenv("POSTHOG_HOST", "https://us.i.posthog.com").strip().rstrip("/")
    distinct_id = (payload.distinct_id or payload.session_id or "anonymous").strip() or "anonymous"
    properties = dict(payload.properties or {})
    if payload.path:
        properties.setdefault("$current_url", payload.path)
    if payload.referrer:
        properties.setdefault("$referrer", payload.referrer)
    if payload.screen:
        properties.setdefault("screen", payload.screen)
    try:
        requests.post(
            f"{host}/capture/",
            json={
                "api_key": api_key,
                "event": payload.event_name,
                "distinct_id": distinct_id,
                "properties": properties,
            },
            timeout=1.2,
        )
    except Exception:
        return


_cors_kwargs: dict[str, Any] = {
    "allow_origins": _allowed_origins(),
    "allow_credentials": False,
    "allow_methods": ["GET", "POST", "OPTIONS"],
    "allow_headers": ["Content-Type", "x-admin-key"],
}
_origin_regex = _allowed_origin_regex()
if _origin_regex:
    _cors_kwargs["allow_origin_regex"] = _origin_regex
app.add_middleware(CORSMiddleware, **_cors_kwargs)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    headers = response.headers
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.url.scheme == "https":
        headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains; preload")
    return response


@app.on_event("startup")
def startup() -> None:
    init_db()
    _trigger_ranker_sync_async(force=False)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/users/search", response_model=UserSearchResponse)
def users_search(request: Request, nickname: str = Query(..., min_length=2)) -> UserSearchResponse:
    user = _resolve_user(request, nickname)
    if season_recap_store.enabled() and season_recap_store.preview_enabled():
        from app.services.season_recap import remember_account
        try:
            remember_account(user.ouid, user.nickname)
        except (OSError, sqlite3.Error):
            getLogger(__name__).warning('Unable to register the resolved club for season recaps')
    elif season_recap_store.enabled():
        season_recap_store.register(user.ouid)
    return user


def _resolve_user(request: Request, nickname: str) -> UserSearchResponse:
    _enforce_rate_limit(request, scope="users_search", max_requests=12, window_sec=60)
    target_nickname = nickname.strip()
    normalized_nickname = normalize_nickname(target_nickname)
    if not normalized_nickname:
        raise HTTPException(status_code=400, detail="감독명을 입력해주세요.")
    cache_key = f"user_search:{normalized_nickname}"
    cache_ttl = _user_lookup_cache_ttl_sec()

    cached = cache.get_json(cache_key)
    if cached:
        return UserSearchResponse(**cached)

    cached_lookup = get_user_lookup(target_nickname)
    if cached_lookup and cached_lookup.get("ouid", "").strip():
        payload = {
            "ouid": str(cached_lookup["ouid"]),
            "nickname": target_nickname,
            "source": "sqlite_user_lookup_cache",
        }
        cache.set_json(cache_key, payload, ttl_sec=cache_ttl)
        return UserSearchResponse(**payload)

    lock = _user_search_lock(normalized_nickname)
    with lock:
        cached = cache.get_json(cache_key)
        if cached:
            return UserSearchResponse(**cached)

        cached_lookup = get_user_lookup(target_nickname)
        if cached_lookup and cached_lookup.get("ouid", "").strip():
            payload = {
                "ouid": str(cached_lookup["ouid"]),
                "nickname": target_nickname,
                "source": "sqlite_user_lookup_cache",
            }
            cache.set_json(cache_key, payload, ttl_sec=cache_ttl)
            return UserSearchResponse(**payload)

        cooldown = NexonOpenApiClient.cooldown_remaining_sec()
        if cooldown > 0:
            raise HTTPException(
                status_code=429,
                detail=f"감독명 조회 호출이 많아 잠시 제한되었습니다. 약 {int(round(cooldown))}초 후 다시 시도해주세요.",
            )

        distributed_lock_key = f"lock:user_search:{normalized_nickname}"
        distributed_lock_token = cache.acquire_lock(distributed_lock_key, ttl_sec=20)
        if distributed_lock_token is None:
            time.sleep(0.25)
            cached = cache.get_json(cache_key)
            if cached:
                return UserSearchResponse(**cached)
            cached_lookup = get_user_lookup(target_nickname)
            if cached_lookup and cached_lookup.get("ouid", "").strip():
                payload = {
                    "ouid": str(cached_lookup["ouid"]),
                    "nickname": target_nickname,
                    "source": "sqlite_user_lookup_cache",
                }
                cache.set_json(cache_key, payload, ttl_sec=cache_ttl)
                return UserSearchResponse(**payload)
            raise HTTPException(status_code=429, detail="같은 감독명 조회가 처리 중입니다. 잠시 후 다시 시도해주세요.")

        try:
            client = NexonOpenApiClient()
            payload = client.find_user_by_nickname(target_nickname)
        except UserNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except OpenApiRateLimitError as exc:
            if cached_lookup and cached_lookup.get("ouid", "").strip():
                payload = {
                    "ouid": str(cached_lookup["ouid"]),
                    "nickname": target_nickname,
                    "source": "sqlite_user_lookup_cache_stale",
                }
                cache.set_json(cache_key, payload, ttl_sec=cache_ttl)
                return UserSearchResponse(**payload)
            wait_seconds = int(round(exc.wait_seconds or 0))
            if wait_seconds > 0:
                raise HTTPException(
                    status_code=429,
                    detail=f"감독명 조회 호출이 많아 잠시 제한되었습니다. 약 {wait_seconds}초 후 다시 시도해주세요.",
                ) from exc
            raise HTTPException(status_code=429, detail="감독명 조회 호출이 많아 잠시 제한되었습니다. 1~2분 후 다시 시도해주세요.") from exc
        except requests.HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else 502
            if status_code == 429:
                if cached_lookup and cached_lookup.get("ouid", "").strip():
                    payload = {
                        "ouid": str(cached_lookup["ouid"]),
                        "nickname": target_nickname,
                        "source": "sqlite_user_lookup_cache_stale",
                    }
                    cache.set_json(cache_key, payload, ttl_sec=cache_ttl)
                    return UserSearchResponse(**payload)
                raise HTTPException(status_code=429, detail="감독명 조회 호출이 많아 잠시 제한되었습니다. 1~2분 후 다시 시도해주세요.") from exc
            raise HTTPException(status_code=502, detail="넥슨의 감독명 조회 서비스에 연결하지 못했습니다. 잠시 후 다시 시도해주세요.") from exc
        except requests.Timeout as exc:
            raise HTTPException(status_code=504, detail="감독명 조회 시간이 초과되었습니다. 잠시 후 다시 시도해주세요.") from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail="감독명을 조회하지 못했습니다. 잠시 후 다시 시도해주세요.") from exc
        else:
            save_user_lookup(target_nickname, str(payload.get("ouid", "")).strip(), source="nexon_open_api")
            cache.set_json(cache_key, payload, ttl_sec=cache_ttl)
            return UserSearchResponse(**payload)
        finally:
            cache.release_lock(distributed_lock_key, distributed_lock_token)


@app.get('/users/divisions')
def user_divisions(request: Request, ouid: str = Query(..., min_length=8, max_length=128)):
    from app.services.user_divisions import get_user_divisions
    _enforce_rate_limit(request, scope='user_divisions', max_requests=20, window_sec=60)
    return get_user_divisions(ouid)


@app.get('/matches/recent')
def recent_matches(request: Request, ouid: str = Query(..., min_length=8), match_type: int = Query(60),
                   limit: int | None = Query(None, ge=1, le=10)) -> dict:
    _enforce_rate_limit(request, scope='recent_matches', max_requests=12, window_sec=60)
    if match_type not in (50, 60, 52) and not (match_type == 0 and limit is not None):
        raise HTTPException(status_code=400, detail='지원하는 경기 모드를 선택해주세요.')
    return get_recent_matches(ouid, match_type, limit) if limit is not None else get_recent_matches(ouid, match_type)


@app.get('/matches/{match_id}/review')
def match_review(request: Request, match_id: str, ouid: str = Query(..., min_length=8), match_type: int = Query(60)) -> dict:
    _enforce_rate_limit(request, scope='match_review', max_requests=40, window_sec=60)
    if match_type not in (50, 60, 52) or len(match_id) > 100:
        raise HTTPException(status_code=400, detail='지원하는 경기와 모드를 선택해주세요.')
    try:
        return get_match_review(ouid, match_type, match_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post('/season-recap', include_in_schema=False)
def start_season_recap(request: Request, tasks: BackgroundTasks, nickname: str = Query(..., min_length=2, max_length=32)) -> dict:
    if not season_recap_store.enabled():
        raise HTTPException(status_code=404, detail='월말 결산을 사용할 수 없어요.')
    from app.services.recap_period import recap_month
    if not season_recap_store.preview_enabled() and recap_month() is None:
        raise HTTPException(status_code=404, detail='월말 결산은 매월 28일부터 다음 달 2일까지 볼 수 있어요.')
    user = _resolve_user(request, nickname)
    if season_recap_store.preview_enabled():
        from app.services.season_recap import start_recap

        try:
            return {'job': start_recap(user.ouid, user.nickname, True)}
        except OverflowError as error:
            raise HTTPException(status_code=429, detail=str(error)) from error
    if reports := season_recap_store.reports(user.ouid):
        return {'status': 'ready', 'collected': reports[0]['matches'], 'nickname': user.nickname, 'reports': reports}
    try:
        job = season_recap_store.request_report(user.ouid, user.nickname)
        tasks.add_task(notify_recap, user.ouid, recap_month())
        return {'job': job}
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail='현재 결산 기록을 불러올 수 없어요. 서비스 복구 후 다시 확인해주세요.',
                            headers={'Retry-After': '300'}) from error


@app.get('/season-recap/availability', include_in_schema=False)
def season_recap_availability(request: Request, ouid: str = Query(..., min_length=8, max_length=128)) -> dict:
    if not season_recap_store.enabled():
        return {'available': False}
    _enforce_rate_limit(request, scope='season_recap_availability', max_requests=40, window_sec=60)
    return {'available': season_recap_store.preview_enabled() or season_recap_store.available(ouid)}


@app.get('/season-recap/{job_id}', include_in_schema=False)
def season_recap_status(request: Request, job_id: str = Path(pattern=r'^[0-9a-f]{32}$')) -> dict:
    _enforce_rate_limit(request, scope='monthly_recap_progress', max_requests=30, window_sec=60)
    from app.services.season_recap import recap_job

    if season_recap_store.enabled() and season_recap_store.preview_enabled() and (result := recap_job(job_id)):
        return result
    if season_recap_store.enabled() and (result := season_recap_store.report_job(job_id)):
        return result
    raise HTTPException(status_code=404, detail='월말 결산을 다시 불러와 주세요.')


@app.get('/squad-feeds')
def squad_feeds(request: Request, nickname: str = Query(..., min_length=2, max_length=100), page: int = Query(1, ge=1, le=20)) -> dict:
    _enforce_rate_limit(request, scope='squad_feeds', max_requests=20, window_sec=60)
    try:
        return search_public_feeds(nickname, page)
    except SquadFeedError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error


@app.get('/squad-feeds/{feed_id}')
def squad_feed_detail(request: Request, feed_id: str) -> dict:
    _enforce_rate_limit(request, scope='squad_feed_detail', max_requests=20, window_sec=60)
    try:
        return get_public_feed(feed_id)
    except SquadFeedError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error


def _enable_squad_scout(request: Request, scope: str, max_requests: int = 10) -> None:
    if not _is_truthy(os.getenv('HABIT_LAB_ENABLE_SQUAD_SCOUT', '0')):
        raise HTTPException(status_code=404, detail='스쿼드 보강 미리보기를 사용할 수 없습니다.')
    _enforce_rate_limit(request, scope=scope, max_requests=max_requests, window_sec=60)


@app.get('/attack-scout/team-colors')
def attack_scout_colors(request: Request) -> dict:
    _enable_squad_scout(request, 'attack_scout_colors')
    try:
        return comparison_colors()
    except DatacenterError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.get('/attack-scout/traits')
def attack_scout_traits(request: Request) -> dict:
    _enable_squad_scout(request, 'attack_scout_traits')
    return {'traits': attack_trait_catalog()}


@app.post('/attack-scout/warmup')
def attack_scout_warmup(request: Request) -> dict:
    _enable_squad_scout(request, 'attack_scout_warmup')
    # Older tabs still call this route; actual searches already load the published catalog on demand.
    active = full_card_market.manifest()
    return {'status': 'ready' if active else 'deferred', 'cached': bool(active),
            'source': 'full-card-market' if active else 'on-demand',
            'team_colors': len(active['colors']) if active else 0, 'failed_lists': 0}


@app.get('/attack-scout/recommend')
def attack_scout_recommend(request: Request,
                           budget_bp: str = Query(..., pattern=r'^[1-9][0-9]{0,19}$'),
                           grade: int = Query(8, ge=8, le=11),
                           focus: str = Query('both', max_length=6),
                           team_color_id: list[int] | None = Query(None),
                           max_grade: int | None = Query(None, ge=8, le=11),
                           trait_code: list[int] | None = Query(None),
                           preferred_trait: int | None = Query(None),
                           all_colors: bool = Query(False),
                           tracking_id: str | None = Query(None, pattern=r'^[a-f0-9]{32}$'),
                           formation: str = Query('4-2-2-2', pattern=r'^[1-5](?:-[1-5]){2,4}$')) -> dict:
    _enable_squad_scout(request, 'attack_scout_recommend')
    try:
        settings = dict(budget=int(budget_bp), grade=grade, focus=focus, color_ids=team_color_id, formation=formation,
                        max_grade=max_grade, trait_codes=trait_code, preferred_trait=preferred_trait)
        return start_search(tracking_id=tracking_id, **settings) if all_colors and team_color_id is None else recommend_attack(**settings)
    except AttackSearchBusy as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except DatacenterError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get('/attack-scout/searches/{search_id}')
def attack_scout_progress(request: Request, response: Response,
                          search_id: str = Path(..., pattern=r'^[a-f0-9]{32}$'), tracking: bool = Query(False)) -> dict:
    _enable_squad_scout(request, 'attack_scout_progress', max_requests=40)
    response.headers['Cache-Control'] = 'no-store'
    if tracking:
        search = get_tracked_search(search_id)
        return {field: search[field] for field in ('status', 'checked', 'total', 'eta_seconds') if field in search} if search else {'status': 'pending'}
    if (search := get_search(search_id)) is not None:
        return search
    raise HTTPException(status_code=404, detail='검색이 만료되었습니다. 다시 시작해주세요.')


@app.get('/scout-cards/{sp_id}')
def scout_card_details(request: Request, sp_id: int, grade: int = Query(..., ge=1, le=13)) -> dict:
    _enable_squad_scout(request, 'scout_card_details')
    if not 1 <= sp_id <= 2_147_483_647:
        raise HTTPException(status_code=400, detail='선수 카드 번호를 확인해주세요.')
    try:
        ability = card_ability(sp_id, grade)
    except DatacenterError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    try:
        price = card_price(sp_id, grade)['bp']
    except DatacenterError:
        price = None
    return {'ability': ability, 'bp': price, 'gold_traits': ability['gold_traits']}


@app.get('/scout-cards/{sp_id}/intrinsic-traits')
def scout_card_intrinsic_traits(request: Request, response: Response, sp_id: int = Path(..., ge=1, le=2_147_483_647),
                                grade: int = Query(..., ge=1, le=13)) -> dict:
    _enable_squad_scout(request, 'scout_card_intrinsic_traits', max_requests=40)
    try:
        traits = card_ability(sp_id, grade)['intrinsic_traits']
    except DatacenterError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    response.headers['Cache-Control'] = 'private, max-age=3600'
    return {'traits': traits}


@app.get('/player-card-traits')
def player_card_traits(request: Request, response: Response, sp_id: list[int] = Query(..., min_length=1, max_length=12)) -> dict:
    _enforce_rate_limit(request, 'player_card_traits', max_requests=12, window_sec=60)
    if any(not 100_000_000 <= card < 1_000_000_000 for card in sp_id):
        raise HTTPException(status_code=400, detail='선수 카드 번호를 확인해주세요.')
    traits = card_gold_traits(set(sp_id))
    response.headers['Cache-Control'] = 'private, max-age=3600' if None not in traits.values() else 'no-store'
    return {'traits': traits}


@app.get('/squad-feeds/{feed_id}/scout')
def squad_scout(request: Request, feed_id: str, sp_id: int | None = Query(None, ge=1, le=2_147_483_647),
                grade: int | None = Query(None, ge=1, le=13)) -> dict:
    _enable_squad_scout(request, 'squad_scout')
    if (sp_id is None) != (grade is None):
        raise HTTPException(status_code=400, detail='선수와 강화 단계를 함께 선택해주세요.')
    try:
        return scout_squad(feed_id, sp_id, grade)
    except SquadFeedError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get('/squad-feeds/{feed_id}/replacements')
def squad_replacements(request: Request, feed_id: str, sp_id: int = Query(..., ge=1, le=2_147_483_647),
                       position: str = Query(..., min_length=2, max_length=3),
                       budget_bp: str | None = Query(None, pattern=r'^[1-9][0-9]{0,19}$'),
                       priority: str = Query('dribble', max_length=10), keep_feature: bool = True,
                       allow_higher_grade: bool = True, max_grade: int | None = Query(None, ge=10, le=11),
                       coach_analysis: str | None = Query(None, pattern=r'^[a-f0-9]{32}$')) -> dict:
    _enable_squad_scout(request, 'squad_replacements')
    if priority not in PRIORITIES:
        raise HTTPException(status_code=400, detail='보강할 능력치를 선택해주세요.')
    budget = int(budget_bp) if budget_bp is not None else None
    grade_options = {'allow_higher_grade': allow_higher_grade}
    if max_grade is not None:
        grade_options['max_grade'] = max_grade
    try:
        if scout_coach.enabled():
            return scout_coach.recommendation_context(feed_id, sp_id, position, budget, priority, keep_feature, coach_analysis,
                                                       **grade_options)
        return recommend_replacements(feed_id, sp_id, position, budget, priority, keep_feature, **grade_options)
    except SquadFeedError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error
    except DatacenterError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post('/squad-feeds/{feed_id}/scout-coach', response_model=None)
def squad_coach(request: Request, feed_id: str, req: ScoutCoachRequest, tasks: BackgroundTasks) -> dict | Response:
    return _scout_coach(request, req, feed_id, tasks)


@app.post('/scout-coach', response_model=None)
def standalone_scout_coach(request: Request, req: ScoutCoachRequest, tasks: BackgroundTasks) -> dict | Response:
    return _scout_coach(request, req, req.feed_id, tasks)


@app.post('/scout-coach/squad-edit')
def scout_squad_edit(request: Request, response: Response, req: ScoutSquadEditRequest) -> dict:
    _enable_squad_scout(request, 'scout_squad_edit', max_requests=40)
    if not scout_coach.enabled():
        raise HTTPException(status_code=404, detail='스쿼드 코치를 사용할 수 없습니다.')
    response.headers['Cache-Control'] = 'no-store'
    try:
        return scout_coach.edit_lineup(req)
    except DatacenterError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post('/scout-coach/squad-restore')
def scout_squad_restore(request: Request, response: Response, req: ScoutSquadRestoreRequest) -> dict:
    _enable_squad_scout(request, 'scout_squad_restore', max_requests=12)
    if not scout_coach.enabled():
        raise HTTPException(status_code=404, detail='스쿼드 코치를 사용할 수 없습니다.')
    response.headers['Cache-Control'] = 'no-store'
    try:
        return scout_coach.restore_lineup(req)
    except DatacenterError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


def _authorize_publication(authorization: str | None, key_name: str) -> None:
    key = os.getenv(key_name, '').strip()
    if not key or not hmac.compare_digest((authorization or '').encode(), f'Bearer {key}'.encode()):
        raise HTTPException(status_code=404, detail='Not Found')


async def _publication_body(request: Request, authorization: str | None, key_name: str, max_bytes: int) -> bytearray:
    _authorize_publication(authorization, key_name)
    snapshot = bytearray()
    async for chunk in request.stream():
        if len(snapshot) + len(chunk) > max_bytes:
            raise HTTPException(status_code=413, detail='Snapshot too large.')
        snapshot.extend(chunk)
    return snapshot


@app.post('/internal/season-recap/claim', include_in_schema=False)
def claim_season_recaps(active: str, authorization: str | None = Header(default=None)) -> dict:
    _authorize_publication(authorization, 'HABIT_LAB_RANKER_PUBLISH_KEY')
    try:
        return season_recap_store.claim(active)
    except ValueError as error:
        raise HTTPException(status_code=400, detail='Invalid active season.') from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail={'message': 'Season recap queue unavailable.',
                                                    'reason': season_recap_store.unavailable_reason()},
                            headers={'Retry-After': '300'}) from error


@app.post('/internal/season-recap/snapshot', include_in_schema=False, status_code=204)
async def publish_season_recap(request: Request, authorization: str | None = Header(default=None)) -> Response:
    body = await _publication_body(request, authorization, 'HABIT_LAB_RANKER_PUBLISH_KEY',
                                   season_recap_store.MAX_PUBLICATION_BYTES)
    try:
        await run_in_threadpool(season_recap_store.publish, json.loads(body))
    except ValueError as error:
        raise HTTPException(status_code=400, detail='Invalid season recap snapshot.') from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail='Season recap publication unavailable.') from error
    return Response(status_code=204)


@app.post('/internal/season-recap/progress', include_in_schema=False, status_code=204)
async def publish_recap_progress(request: Request, authorization: str | None = Header(default=None)) -> Response:
    body = await _publication_body(request, authorization, 'HABIT_LAB_RANKER_PUBLISH_KEY', 1024)
    try:
        await run_in_threadpool(season_recap_store.publish_progress, json.loads(body))
    except ValueError:
        raise HTTPException(status_code=400, detail='Invalid recap progress.') from None
    except RuntimeError:
        raise HTTPException(status_code=503, detail='Recap progress unavailable.') from None
    return Response(status_code=204)


@app.post('/internal/season-recap/snapshots', include_in_schema=False, status_code=204)
async def publish_season_recaps(request: Request, authorization: str | None = Header(default=None)) -> Response:
    body = await _publication_body(request, authorization, 'HABIT_LAB_RANKER_PUBLISH_KEY',
                                   4_000_000)
    try:
        await run_in_threadpool(season_recap_store.publish_many, json.loads(body))
    except ValueError:
        raise HTTPException(400, 'Invalid season recap batch.') from None
    except RuntimeError:
        raise HTTPException(503, 'Season recap publication unavailable.') from None
    return Response(status_code=204)


@app.post('/internal/attack-market/claim', include_in_schema=False)
def claim_attack_market(authorization: str | None = Header(default=None)):
    _authorize_publication(authorization, 'HABIT_LAB_ATTACK_MARKET_PUBLISH_KEY')
    return attack_market.claim_refresh() or Response(status_code=204)


@app.post('/internal/attack-market/snapshot', include_in_schema=False, status_code=204)
async def receive_attack_market(request: Request, profile: str, issued_at: int,
                                authorization: str | None = Header(default=None),
                                x_attack_refresh: str | None = Header(default=None)) -> Response:
    snapshot = await _publication_body(request, authorization, 'HABIT_LAB_ATTACK_MARKET_PUBLISH_KEY',
                                       attack_market.MAX_PUBLICATION_BYTES)
    if not re.fullmatch(r'[a-f0-9]{32}', x_attack_refresh or ''):
        raise HTTPException(status_code=400, detail='Invalid refresh ticket.')
    try:
        market = attack_market.parse_profile(profile)
        published = await run_in_threadpool(attack_market.publish_snapshot, market, issued_at, x_attack_refresh,
                                            snapshot.decode('ascii'))
    except ValueError as error:
        raise HTTPException(status_code=400, detail='Invalid attack market snapshot.') from error
    except DatacenterError as error:
        raise HTTPException(status_code=503, detail='Attack market source unavailable.') from error
    if not published:
        raise HTTPException(status_code=409, detail='Attack market refresh is no longer active.')
    return Response(status_code=204)


@app.post('/internal/attack-market/full-market', include_in_schema=False, status_code=204)
async def receive_full_card_market(request: Request, authorization: str | None = Header(default=None)) -> Response:
    cpu_started = time.process_time()
    body = await _publication_body(request, authorization, 'HABIT_LAB_ATTACK_MARKET_PUBLISH_KEY',
                                   full_card_market.MAX_PUBLICATION_BYTES)
    try:
        published = await run_in_threadpool(full_card_market.publish, json.loads(body), attack_market.PRICE_TTL)
    except (ValueError, zlib.error) as error:
        raise HTTPException(status_code=400, detail='Invalid full card market.') from error
    if published is None:
        raise HTTPException(status_code=503, detail='Full card market is currently unavailable.')
    if not published:
        raise HTTPException(status_code=409, detail='Full card market is no longer current.')
    cpu_ms = (time.process_time() - cpu_started) * 1000
    return Response(status_code=204, headers={'Server-Timing': f'publish_cpu;dur={cpu_ms:.1f}'})


@app.post('/internal/attack-market/cards', include_in_schema=False)
async def receive_attack_card_catalog(request: Request, authorization: str | None = Header(default=None)) -> dict:
    body = await _publication_body(request, authorization, 'HABIT_LAB_ATTACK_MARKET_PUBLISH_KEY',
                                   card_catalog.MAX_PUBLICATION_BYTES)
    try:
        published = await run_in_threadpool(card_catalog.publish_cards, json.loads(body))
    except (ValueError, UnicodeError) as error:
        raise HTTPException(status_code=400, detail='Invalid card catalog batch.') from error
    if published is None:
        raise HTTPException(status_code=503, detail='Card catalog is currently unavailable.')
    return {'published': published}


@app.post('/internal/scout-shop/snapshot', include_in_schema=False, status_code=204)
async def receive_shop_snapshot(request: Request, authorization: str | None = Header(default=None)) -> Response:
    snapshot = await _publication_body(request, authorization, 'HABIT_LAB_SHOP_PUBLISH_KEY', MAX_PUBLISHED_BYTES)
    try:
        await run_in_threadpool(accept_shop_publication, snapshot.decode('ascii'))
    except ValueError as error:
        raise HTTPException(status_code=400, detail='Invalid shop snapshot.') from error
    except ShopSourceError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return Response(status_code=204)


@app.post('/internal/rankers/snapshot', include_in_schema=False, status_code=204)
async def receive_ranker_snapshot(request: Request, authorization: str | None = Header(default=None)) -> Response:
    snapshot = await _publication_body(request, authorization, 'HABIT_LAB_RANKER_PUBLISH_KEY', MAX_RANKER_PUBLICATION_BYTES)
    try:
        await run_in_threadpool(publish_ranker_benchmark, json.loads(snapshot))
    except ValueError as error:
        raise HTTPException(status_code=400, detail='Invalid ranker snapshot.') from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail='Ranker snapshot storage unavailable.') from error
    return Response(status_code=204)


@app.post('/internal/scout-patches/snapshot', include_in_schema=False, status_code=204)
async def receive_patch_snapshot(request: Request, authorization: str | None = Header(default=None)) -> Response:
    snapshot = await _publication_body(request, authorization, 'HABIT_LAB_SHOP_PUBLISH_KEY', MAX_PATCH_PUBLICATION_BYTES)
    try:
        await run_in_threadpool(publish_updates, json.loads(snapshot))
    except ValueError as error:
        raise HTTPException(status_code=400, detail='Invalid maintenance notice snapshot.') from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail='Notice snapshot storage unavailable.') from error
    return Response(status_code=204)


@app.post('/internal/scout-coach/benchmark/{case}', include_in_schema=False)
def benchmark_scout_coach(
    request: Request, case: int, authorization: str | None = Header(default=None),
) -> dict:
    key = os.getenv('HABIT_LAB_SCOUT_BENCHMARK_KEY', '').strip()
    if not key or not hmac.compare_digest((authorization or '').encode(), f'Bearer {key}'.encode()):
        raise HTTPException(status_code=404, detail='Not Found')
    if not 0 <= case < len(scout_benchmark.CASES):
        raise HTTPException(status_code=400, detail='unknown_case')
    _enforce_rate_limit(request, scope='scout_coach_benchmark', max_requests=360, window_sec=60)
    started = time.perf_counter()
    try:
        result = scout_benchmark.run_case(case)
    except CoachUnavailable as error:
        raise HTTPException(status_code=503, detail=error.reason) from None
    return {
        **result,
        'api_ms': round((time.perf_counter() - started) * 1000),
        'region': os.getenv('VERCEL_REGION'),
    }


def _scout_coach(request: Request, req: ScoutCoachRequest, feed_id: str | None, tasks: BackgroundTasks) -> dict | Response:
    _enable_squad_scout(request, 'squad_coach')
    if not scout_coach.enabled():
        raise HTTPException(status_code=404, detail='스쿼드 코치를 사용할 수 없습니다.')
    message = req.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail='질문을 입력해주세요.')
    destination = None if req.option_update else feedback_destination()
    observation = Observation()
    try:
        reply = _coach_answer(req, feed_id, message, observation)
    except HTTPException as error:
        if not destination:
            raise
        observation.outcome = 'error' if error.status_code >= 429 else 'clarification'
        reply = JSONResponse({'detail': error.detail}, status_code=error.status_code, headers=error.headers, background=tasks)
    if destination:
        event = observation.event(message if req.share_question else None)
        tasks.add_task(destination.send, event)
    return reply


def _coach_answer(req: ScoutCoachRequest, feed_id: str | None, message: str, observation: Observation) -> dict:
    try:
        return scout_coach.answer(feed_id, req.context, message, req.conversation, req.analysis,
                                  observation=observation, tracking_id=req.tracking_id,
                                  supports_unbudgeted_attack=req.supports_unbudgeted_attack)
    except AttackSearchBusy as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except SquadFeedError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error
    except CoachUnavailable as error:
        if error.reason == 'model_busy':
            raise HTTPException(status_code=429, detail='COACH톡 요청이 몰리고 있어요. 잠시 후 다시 시도해주세요.',
                                headers={'Retry-After': '3'}) from error
        getLogger(__name__).warning('Scout model unavailable: %s', error.reason)
        raise HTTPException(status_code=503, detail=str(error), headers={'Retry-After': '10'}) from error
    except DatacenterError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post("/analysis/run")
def analysis_run(request: Request, req: AnalysisRunRequest) -> dict[str, Any]:
    from app.services.analysis_progress import track_analysis_progress, update_progress
    with track_analysis_progress(req.progress_id):
        _enforce_rate_limit(request, scope="analysis_run", max_requests=8, window_sec=60)
        if req.nickname is None:
            return _analysis_run(req)
        update_progress('user')
        try:
            user = users_search(request, req.nickname)
        except HTTPException as error:
            raise HTTPException(status_code=error.status_code, headers=error.headers,
                                detail={'message': error.detail, 'code': 'analysis_user_search'}) from error
        result = _analysis_run(req.model_copy(update={'ouid': user.ouid, 'nickname': None}))
        return {**result, 'resolved_user': user.model_dump()}


@app.get('/analysis/progress/{progress_id}')
def analysis_progress(request: Request, progress_id: str):
    from app.services.analysis_progress import get_analysis_progress
    if not re.fullmatch(r'[a-f0-9]{32}', progress_id):
        raise HTTPException(status_code=404, detail='진행 정보를 찾을 수 없습니다.')
    _enforce_rate_limit(request, scope='analysis_progress', max_requests=180, window_sec=60)
    return get_analysis_progress(progress_id)


def _analysis_run(req: AnalysisRunRequest) -> dict[str, Any]:
    assert req.ouid is not None
    cache_key = f"latest_analysis:empirical_v8:{req.ouid}:{req.match_type}:{req.window}"
    request_fingerprint = hashlib.sha256(
        json.dumps(req.model_dump(exclude={'progress_id', 'nickname'}), sort_keys=True, ensure_ascii=True).encode()
    ).hexdigest()
    lock_key = f"lock:analysis_run:{req.ouid}:{req.match_type}:{req.window}"
    lock_token = cache.acquire_lock(lock_key, ttl_sec=150)
    if lock_token is None:
        cached = cache.get_json(cache_key)
        if cached and cached.get("request_fingerprint") == request_fingerprint:
            cached["refresh_warning"] = "동일한 분석이 처리 중이라 최근 분석 결과를 먼저 보여줍니다."
            return cached
        raise HTTPException(status_code=429, detail="동일한 분석이 처리 중입니다. 잠시 후 다시 시도해주세요.")
    try:
        result = run_analysis(
            ouid=req.ouid,
            match_type=int(req.match_type),
            window_size=req.window,
            current_tactic=req.current_tactic,
            manual_refresh_probe=True,
            squad_feed_id=req.squad_feed_id,
            include_forfeit_wins=req.include_forfeit_wins,
            include_forfeit_losses=req.include_forfeit_losses,
            start_match_id=req.start_match_id,
            end_match_id=req.end_match_id,
        )
        result["request_fingerprint"] = request_fingerprint
        if scout_coach.enabled() and (coach_key := scout_coach.remember_analysis(result)):
            result['scout_coach_analysis'] = coach_key
        cache.set_json(
            cache_key,
            result,
            ttl_sec=_analysis_cache_ttl_sec(),
        )
        return result
    except AnalysisRequestError as error:
        raise HTTPException(status_code=error.status_code, detail=error.detail()) from error
    except ValueError as error:
        raise HTTPException(status_code=500, detail={"message": "경기 분석 처리 중 오류가 발생했습니다. 잠시 후 다시 시도해주세요.",
                                                    "code": "analysis_processing_error", "action": "retry"}) from error
    finally:
        cache.release_lock(lock_key, lock_token)


@app.post('/analysis/compare')
def analysis_compare(request: Request, req: BeforeAfterRequest) -> dict:
    _enforce_rate_limit(request, scope='analysis_compare', max_requests=10, window_sec=60)
    try:
        return run_before_after(req.ouid, int(req.match_type), req.before_match_ids, req.after_match_ids,
                                include_forfeit_wins=req.include_forfeit_wins, include_forfeit_losses=req.include_forfeit_losses)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/analysis/latest")
def analysis_latest(
    ouid: str,
    match_type: int = Query(..., ge=1),
    window: int = Query(30, ge=0),
) -> dict[str, Any]:
    cache_key = f"latest_analysis:empirical_v8:{ouid}:{match_type}:{window}"
    cached = cache.get_json(cache_key)
    if cached:
        return cached
    payload = get_latest_analysis(ouid=ouid, match_type=match_type, window_size=window)
    if payload is None:
        raise HTTPException(status_code=404, detail="No analysis snapshot found")
    cache.set_json(cache_key, payload, ttl_sec=120)
    return payload


@app.get("/actions/latest")
def actions_latest(
    ouid: str,
    match_type: int = Query(..., ge=1),
    window: int = Query(30, ge=5),
) -> dict[str, Any]:
    payload = get_latest_actions(ouid=ouid, match_type=match_type, window_size=window)
    if not payload:
        raise HTTPException(status_code=404, detail="No action cards found")
    return {"ouid": ouid, "match_type": match_type, "window_size": window, "actions": payload}


@app.post("/experiments")
def experiments_create(req: ExperimentCreateRequest) -> dict[str, Any]:
    return create_experiment(req.model_dump())


@app.get("/experiments/latest")
def experiments_latest(
    ouid: str,
    match_type: int = Query(..., ge=1),
) -> dict[str, Any]:
    payload = get_latest_experiment(ouid=ouid, match_type=match_type)
    if payload is None:
        return {"exists": False}
    return {"exists": True, **payload}


@app.get("/experiments/evaluation")
def experiments_evaluation(
    ouid: str,
    match_type: int = Query(..., ge=1),
) -> dict[str, Any]:
    payload = evaluate_latest_experiment(ouid=ouid, match_type=match_type)
    if payload is None:
        raise HTTPException(status_code=404, detail="No experiment found")
    return payload


def _clean_analytics(request: Request, events: list[EventTrackRequest]) -> list[EventTrackRequest]:
    try:
        origin = urlsplit(request.headers.get("origin", ""))
    except ValueError:
        return []
    if origin.scheme != "https" or origin.hostname not in PRODUCTION_HOSTS:
        return []
    cleaned = []
    for event in events:
        if not event.event_name.strip():
            raise HTTPException(status_code=400, detail="event_name is required")
        properties = {key: value for key, value in event.properties.items()
                      if key not in {"nickname", "ouid", "ouid_masked", "feed_id", "match_id", "error_message"}}
        properties.update(hostname=origin.hostname, environment="production")
        cleaned.append(event.model_copy(update={"properties": properties, 'event_name': event.event_name.strip()}))
    return cleaned


@app.post('/events/batch')
async def events_batch(request: Request) -> dict:
    from pydantic import ValidationError
    _enforce_rate_limit(request, scope='events_batch', max_requests=40, window_sec=60)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 64_000:
            raise HTTPException(413, 'Events too large')
        body.extend(chunk)
    try:
        batch = EventBatchRequest.model_validate_json(body)
    except ValidationError:
        raise HTTPException(400, 'Invalid event batch') from None
    events = _clean_analytics(request, batch.events)
    if events:
        await run_in_threadpool(_save_analytics_batch, events)
    return {'ok': True, 'recorded': len(events)}


def _save_analytics_batch(events: list[EventTrackRequest]) -> None:
    record_analytics_events([event.model_dump() for event in events])
    for event in events:
        _forward_event_to_posthog(event)


@app.post("/events/track")
def events_track(request: Request, req: EventTrackRequest) -> dict[str, Any]:
    _enforce_rate_limit(request, scope="events_track", max_requests=120, window_sec=60)
    events = _clean_analytics(request, [req])
    if not events:
        return {"ok": True, "recorded": False}
    req, = events
    record_analytics_event(
        event_name=req.event_name,
        distinct_id=req.distinct_id,
        session_id=req.session_id,
        path=req.path,
        screen=req.screen,
        referrer=req.referrer,
        properties=req.properties,
    )
    _forward_event_to_posthog(req)
    return {"ok": True, "recorded": True}


@app.get("/events/summary")
def events_summary(
    hours: int = Query(24, ge=1, le=24 * 30),
    limit: int = Query(20, ge=1, le=100),
    x_admin_key: str | None = Header(default=None, alias="x-admin-key"),
) -> dict[str, Any]:
    if not _is_analytics_summary_enabled():
        raise HTTPException(status_code=404, detail="Not Found")
    _require_analytics_admin_key(x_admin_key)
    return get_analytics_summary(hours=hours, limit=limit)


@app.post("/debug/ingest")
def debug_ingest(ouid: str, match_type: int = Query(...), max_matches: int = Query(30, ge=1, le=200)) -> dict[str, Any]:
    if not _is_truthy(os.getenv("HABIT_LAB_ENABLE_DEBUG_ENDPOINTS", "0")):
        raise HTTPException(status_code=404, detail="Not Found")
    # Debug endpoint to speed up local demos without separate CLI calls.
    try:
        client = NexonOpenApiClient()
        rows = client.collect_match_rows(ouid=ouid, match_type=match_type, limit=max_matches)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"ingest failed: {exc}") from exc
    inserted = upsert_matches(ouid=ouid, match_type=match_type, rows=rows)
    return {"fetched": len(rows), "inserted": inserted}


@app.post("/rankers/refresh")
def rankers_refresh(
    request: Request,
    mode: str = Query("1vs1"),
    pages: int = Query(2, ge=1, le=5),
    max_rankers: int = Query(20, ge=5, le=80),
    per_ranker_matches: int = Query(30, ge=1, le=30),
    x_admin_key: str | None = Header(default=None, alias="x-admin-key"),
) -> dict[str, Any]:
    _enforce_rate_limit(request, scope="rankers_refresh", max_requests=3, window_sec=300)
    _require_sync_admin_key(x_admin_key)
    return ensure_official_rankers(
        mode=mode,
        match_type=50,
        pages=pages,
        max_rankers=max_rankers,
        per_ranker_matches=per_ranker_matches,
        max_age_hours=12,
        force_refresh=True,
    )


@app.get("/rankers/benchmark")
def rankers_benchmark(request: Request) -> dict[str, Any]:
    _enforce_rate_limit(request, scope="rankers_benchmark", max_requests=20, window_sec=60)
    _trigger_ranker_sync_async(force=False)
    from app.services.ranker_benchmark import get_ranker_benchmark
    return get_ranker_benchmark()


@app.get("/rankers/latest")
def rankers_latest(request: Request, mode: str = Query("1vs1"), limit: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
    _enforce_rate_limit(request, scope="rankers_latest", max_requests=30, window_sec=60)
    _trigger_ranker_sync_async(force=False)
    rows = list_official_rankers(mode=mode, limit=limit)
    if not rows:
        try:
            fetched = fetch_official_rankers(mode=mode, pages=1, timeout_sec=12)[: max(1, limit)]
            fetched_at = datetime.now(timezone.utc).isoformat()
            rows = [
                {
                    "mode": mode,
                    "rank_no": int(row.get("rank_no", 0)),
                    "nickname": str(row.get("nickname", "")),
                    "ouid": None,
                    "elo": float(row.get("elo", 0.0)),
                    "win_rate": float(row.get("win_rate", 0.0)),
                    "win_count": int(row.get("win_count", 0)),
                    "draw_count": int(row.get("draw_count", 0)),
                    "loss_count": int(row.get("loss_count", 0)),
                    "formation": str(row.get("formation", "")),
                    "team_color": str(row.get("team_color", "")),
                    "fetched_at": fetched_at,
                    "source": "fconline_datacenter_live",
                }
                for row in fetched
            ]
        except Exception as exc:
            global _LAST_AUTO_RANKER_SYNC_ERROR, _LAST_AUTO_RANKER_SYNC_AT
            _LAST_AUTO_RANKER_SYNC_ERROR = str(exc)
            _LAST_AUTO_RANKER_SYNC_AT = datetime.now(timezone.utc)
    mapped_count = sum(
        1
        for row in rows
        if row.get("ouid") is not None and str(row.get("ouid", "")).strip()
    )
    return {
        "mode": mode,
        "count": len(rows),
        "mapped_ouid_count": mapped_count,
        "rankers": rows,
        "sync": {
            "auto_enabled": _can_auto_ranker_sync(),
            "in_progress": _RANKER_SYNC_LOCK.locked(),
            "last_attempt_at": _LAST_AUTO_RANKER_SYNC_AT.isoformat() if _LAST_AUTO_RANKER_SYNC_AT else None,
            "last_error": _LAST_AUTO_RANKER_SYNC_ERROR,
        },
    }
