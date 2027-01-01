from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
from logging import getLogger
import json
import os
from time import monotonic, time
from uuid import uuid4

from app.services import full_card_market
from app.services.attack_market import PRICE_TTL, market_profile, record_interest, snapshot_versions
from app.services.attack_scout import DEFAULT_FORMATION, recommend_attack
from app.services.cache import CacheClient, shared_coach_state_required
from app.services.player_datacenter import DatacenterError


_pool = ThreadPoolExecutor(max_workers=1)
_cache = CacheClient()
_log = getLogger(__name__)
_LEASE = 'attack-search:v2:active'
_JOB_TTL = 300


class AttackSearchBusy(Exception):
    pass


def _key(search_id: str) -> str:
    return f'attack-search:v2:status:{search_id}'


def _tracking_key(tracking_id: str) -> str:
    return f'attack-search:v2:tracking:{tracking_id}'


def get_search(search_id: str) -> dict | None:
    result = _cache.get_json(_key(search_id))
    if result is None:
        return None
    updated = result.pop('updated', 0)
    if result['status'] == 'searching' and time() - updated > 45:
        return {**result, 'status': 'failed', 'error': '팀컬러 검색 연결이 끊겼어요. 다시 시도해주세요.'}
    return result


def get_tracked_search(tracking_id: str) -> dict | None:
    search_id = _cache.get_json(_tracking_key(tracking_id))
    return get_search(search_id) if isinstance(search_id, str) else None


def _matching_job(signature: str) -> dict | None:
    if (search_id := _cache.get_json(signature)) and (job := get_search(search_id)):
        if job['status'] in ('searching', 'complete'):
            return job
    return None


def start_search(*, tracking_id: str | None = None, **settings) -> dict:
    profile = (market_profile(settings.get('formation', DEFAULT_FORMATION), settings.get('grade', 8),
                              settings.get('trait_codes')) if not settings.get('slot_traits') else None)
    full = full_card_market.manifest()
    versions = () if full else snapshot_versions(profile)
    digest = sha256(json.dumps([settings, versions, full_card_market.catalog_version(full) if full else 0], sort_keys=True).encode()).hexdigest()
    signature = f'attack-search:v10:settings:{digest}'

    def track(job):
        if tracking_id is not None and job['status'] == 'searching':
            _cache.set_json(_tracking_key(tracking_id), job['id'], ttl_sec=_JOB_TTL)
        if profile:
            record_interest(profile)
        return job

    if job := _matching_job(signature):
        return track(job)
    token = _cache.acquire_lock(_LEASE, ttl_sec=130, shared_only=shared_coach_state_required())
    if token is None:
        if job := _matching_job(signature):
            return track(job)
        raise AttackSearchBusy('팀컬러 검색을 시작할 수 없어요. 잠시 후 다시 시도해주세요.')

    search_id = uuid4().hex
    view = {'id': search_id, 'status': 'searching', 'checked': 0, 'total': None}
    last_update = 0.0
    scan_started = 0.0

    def update(*, ttl_sec=_JOB_TTL, **fields):
        nonlocal last_update
        view.update(fields)
        last_update = monotonic()
        _cache.set_json(_key(search_id), {**view, 'updated': time()}, ttl_sec=ttl_sec)

    def progress(checked, total):
        nonlocal scan_started
        now = monotonic()
        if checked == 0:
            scan_started = now
        view.update(checked=checked, total=total)
        if 24 <= checked < total and now - scan_started >= 3:
            view['eta_seconds'] = round((now - scan_started) * (total - checked) / checked)
        else:
            view.pop('eta_seconds', None)
        if checked in (0, total) or now - last_update >= 2:
            update()

    def run():
        try:
            result = recommend_attack(**settings, all_colors=True, progress=progress)
            ttl = _JOB_TTL
            expires = result.get('market_expires_at')
            checked = result.get('checked')
            if (checked and all(team['status'] != 'unavailable' for team in checked)
                    and (observed := result.get('price_checked_at'))):
                price_expires = datetime.fromisoformat(observed).timestamp() + PRICE_TTL
                ttl = int(min(expires or price_expires, price_expires) - time())
            elif expires is not None:
                ttl = min(_JOB_TTL, int(expires - time()))
            if ttl <= 0:
                result = recommend_attack(**settings, all_colors=True, progress=progress, allow_market_snapshot=False)
                ttl = _JOB_TTL
            _cache.set_json(signature, search_id, ttl_sec=ttl)
            update(status='complete', result=result, ttl_sec=ttl)
        except (DatacenterError, ValueError) as error:
            update(status='failed', error=str(error))
        except Exception:
            _log.exception('Attack team-color search failed')
            update(status='failed', error='전체 팀컬러 검색을 완료하지 못했습니다.')
        finally:
            _cache.release_lock(_LEASE, token)
        return view.copy()

    update()
    _cache.set_json(signature, search_id, ttl_sec=_JOB_TTL)
    track(view)
    if os.getenv('VERCEL') == '1':
        # Keep long-running work inside a live invocation; other instances can read progress from Redis.
        return run()
    initial = view.copy()
    _pool.submit(run)
    return initial
