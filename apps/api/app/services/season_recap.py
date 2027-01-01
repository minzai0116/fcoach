"""Local recap collection. Only daily aggregates are persisted."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
import fcntl
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
from math import ceil
from threading import Lock
from time import monotonic
from uuid import uuid4

from app.services.openapi_client import NexonOpenApiClient
from app.services.recap_period import month_bounds, month_finished, recap_month, recent_bounds, recent_period
from app.services.recap_tiers import peak_history, tier_timeline
from app.services.season_recap_stats import KST, ROLE_LABELS, add_match, blank_summary, fold_days, match_participant, match_time
from app.services.shot_types import shot_type_label
import requests

_LOG = logging.getLogger(__name__)
_MATCH_TYPE = 50
_PAGE_SIZE = 32
_STATS_VERSION = 4
_RECENT_VERSION = 5
_POLL = ThreadPoolExecutor(max_workers=1, thread_name_prefix='season-recap')
_JOBS: dict = {}
_JOB_LOCK = Lock()


def _root() -> Path:
    return Path(os.environ.get('HABIT_LAB_SEASON_RECAP_DIR', Path.home() / '.config/fcoach-season-recap'))


@contextmanager
def _db():
    root = _root()
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with closing(sqlite3.connect(root / 'recap.sqlite3', timeout=10)) as db, db:
        db.executescript("""
          CREATE TABLE IF NOT EXISTS accounts (
            ouid TEXT PRIMARY KEY, nickname TEXT NOT NULL, tracked INTEGER NOT NULL DEFAULT 0
          );
          CREATE TABLE IF NOT EXISTS days (
            ouid TEXT NOT NULL, season TEXT NOT NULL, day TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY (ouid, season, day)
          );
          CREATE TABLE IF NOT EXISTS sync (
            ouid TEXT NOT NULL, season TEXT NOT NULL, checked TEXT NOT NULL, finished INTEGER NOT NULL, first_checked TEXT NOT NULL,
            PRIMARY KEY (ouid, season)
          );
          CREATE TABLE IF NOT EXISTS recap_source (
            ouid TEXT NOT NULL, season TEXT NOT NULL, version INTEGER NOT NULL, head TEXT,
            PRIMARY KEY (ouid, season)
          );
          CREATE TABLE IF NOT EXISTS recap_tiers (
            ouid TEXT PRIMARY KEY, checked TEXT NOT NULL, expires REAL NOT NULL, events TEXT NOT NULL
          );
        """)
        yield db


def remember_account(ouid: str, nickname: str):
    with _db() as db:
        db.execute("""
            INSERT INTO accounts (ouid, nickname, tracked) VALUES (?, ?, 1)
            ON CONFLICT (ouid) DO UPDATE SET nickname=excluded.nickname, tracked=1
            WHERE accounts.nickname<>excluded.nickname OR accounts.tracked=0
        """, (ouid, nickname))


def enabled_accounts():
    with _db() as db:
        return db.execute("SELECT ouid, nickname FROM accounts WHERE tracked=1 ORDER BY nickname").fetchall()


def _days(ouid: str, season: str, *, bounds=None):
    first, following = bounds or month_bounds(season)
    with _db() as db:
        days = db.execute("SELECT day, payload FROM days WHERE ouid=? AND season=? AND day>=? AND day<? ORDER BY day",
                          (ouid, season, first.isoformat(), following.isoformat())).fetchall()
    return [(day, json.loads(payload)) for day, payload in days]


def _store_days(ouid: str, season: str, days: dict, head: str | None, *, checked_at=None, version=_STATS_VERSION):
    with _db() as db:
        for day, summary in days.items():
            stored = db.execute("SELECT payload FROM days WHERE ouid=? AND season=? AND day=?", (ouid, season, day)).fetchone()
            if stored and json.loads(stored[0])['matches'] > summary['matches']:
                continue
            db.execute("""
                INSERT INTO days VALUES (?, ?, ?, ?) ON CONFLICT (ouid, season, day)
                DO UPDATE SET payload=excluded.payload
            """, (ouid, season, day, json.dumps(summary, separators=(',', ':'))))
        checked_at = checked_at or datetime.now(timezone.utc)
        checked = checked_at.isoformat()
        finished = month_finished(season, checked_at)
        db.execute("""
            INSERT INTO sync VALUES (?, ?, ?, ?, ?) ON CONFLICT (ouid, season)
            DO UPDATE SET checked=excluded.checked, finished=excluded.finished
        """, (ouid, season, checked, finished, checked))
        db.execute("""
            INSERT INTO recap_source VALUES (?, ?, ?, ?) ON CONFLICT (ouid, season)
            DO UPDATE SET version=excluded.version, head=excluded.head
        """, (ouid, season, version, head))


def _roles_by_position():
    from app.services.player_report import _player_role
    from app.services.metadata_catalog import position_name_map as _position_name_map
    return {position: _player_role(name) for position, name in _position_name_map().items()}


def collect_month(ouid: str, season: str, client: NexonOpenApiClient, *, progress=None):
    _collect_range(ouid, season, client, bounds=month_bounds(season), version=_STATS_VERSION, progress=progress)


def collect_recent(ouid: str, season: str, client: NexonOpenApiClient, *, progress=None):
    checked_at = datetime.now(timezone.utc)
    _collect_range(ouid, season, client, bounds=recent_bounds(checked_at), version=_RECENT_VERSION,
                   checked_at=checked_at, progress=progress)


def _collect_range(ouid, season, client, *, bounds, version, checked_at=None, progress=None):
    first, following = bounds
    with _db() as db:
        source = db.execute("SELECT version, head FROM recap_source WHERE ouid=? AND season=?", (ouid, season)).fetchone()
        last_day = db.execute("SELECT MAX(day) FROM days WHERE ouid=? AND season=?", (ouid, season)).fetchone()[0]
    current_format = source is not None and source[0] == version
    ids = client.fetch_match_id_page(ouid, _MATCH_TYPE, limit=_PAGE_SIZE, offset=0)
    head = ids[0] if ids else None
    if current_format and source[1] == head:
        _store_days(ouid, season, {}, head, checked_at=checked_at, version=version)
        return

    # Replay the latest recorded day to include late-arriving matches and replace it atomically.
    floor = date.fromisoformat(last_day) if current_format and last_day else None
    roles = _roles_by_position() if ids else {}
    if ids and not roles:
        raise ValueError('선수 포지션 데이터를 확인하지 못했어요.')
    buffered: dict[str, list] = {}
    seen = set()
    offset, detail_count = 0, 0
    while ids:
        pending = [item for item in dict.fromkeys(ids) if item not in seen]
        if not pending:
            break
        seen.update(pending)
        reached_floor = False
        for payload in client.fetch_match_details(pending):
            if payload.get('matchType') != _MATCH_TYPE:
                continue
            participant = match_participant(payload, ouid)
            if not participant:
                raise ValueError('공식경기 상세에서 구단주를 확인하지 못했어요.')
            day = match_time(payload).astimezone(KST).date()
            if day < first or floor is not None and day < floor:
                reached_floor = True
                continue
            if day < following:
                buffered.setdefault(day.isoformat(), []).append((payload, participant))
                detail_count += 1
        if progress:
            progress(detail_count)
        if reached_floor or len(ids) < _PAGE_SIZE:
            break
        offset += len(ids)
        ids = client.fetch_match_id_page(ouid, _MATCH_TYPE, offset=offset, limit=_PAGE_SIZE)

    updates = {}
    for day, records in buffered.items():
        summary = blank_summary()
        for payload, participant in sorted(records, key=lambda row: match_time(row[0])):
            add_match(summary, payload, participant, roles)
        updates[day] = summary
    _store_days(ouid, season, updates, head, checked_at=checked_at, version=version)


def sync_account(ouid: str, month: str, progress=None) -> None:
    token = hashlib.sha256(ouid.encode()).hexdigest()
    root = _root()
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (root / f'{token}.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        client = NexonOpenApiClient(timeout_sec=10, retries=2)
        collect_recent(ouid, month, client, progress=progress)


def prune_old_seasons() -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=180)).isoformat()
    with _db() as db:
        for table in ('days', 'recap_source'):
            db.execute(f'DELETE FROM {table} WHERE (ouid, season) IN (SELECT ouid, season FROM sync WHERE checked<?)', (cutoff,))
        db.execute('DELETE FROM sync WHERE checked<?', (cutoff,))
        db.execute('DELETE FROM recap_tiers WHERE checked<?', (cutoff,))


def reports_for(ouid: str, month: str) -> list[dict]:
    from app.services.metadata_catalog import season_meta_map as _season_meta_map
    from app.services.player_names import player_name_catalog
    from app.services.user_divisions import _names

    with _db() as db:
        entries = db.execute("""
            SELECT sync.season, checked, finished, first_checked, recap_source.version
            FROM sync LEFT JOIN recap_source USING (ouid, season) WHERE ouid=? AND season=?
            AND EXISTS (SELECT 1 FROM days WHERE days.ouid=sync.ouid AND days.season=sync.season)
        """, (ouid, month)).fetchall()
    if not entries:
        return []
    player_names, classes = player_name_catalog.get(), _season_meta_map()
    try:
        client = NexonOpenApiClient(timeout_sec=5, retries=1)
        tiers = _names(client)
    except (RuntimeError, requests.RequestException):
        tiers = {}
    achievements = peak_history(ouid, client, _db) if tiers else []

    def player_card(spid: int, grade: int | None) -> dict:
        meta = classes.get(spid // 1000000, {})
        return {'sp_id': spid, 'name': player_names[spid], 'class': meta.get('name', ''),
                'season_image': meta.get('image', ''), 'grade': grade}

    reports = []
    for season, checked, finished, first_checked, version in entries:
        period = recent_period(datetime.fromisoformat(checked)) if version == _RECENT_VERSION else None
        bounds = recent_bounds(datetime.fromisoformat(checked)) if period else month_bounds(season)
        days = _days(ouid, season, bounds=bounds)
        summary = fold_days([row for _, row in days])
        minimum = min(5, max(1, ceil(summary['role_matches'] * .2)))
        leaders = {}
        for key, (appearances, ratings, goals, assists) in summary.pop('roles').items():
            role, raw_id, grade = key.split(':')
            spid = int(raw_id)
            if appearances >= minimum and spid in player_names:
                order = (ratings / appearances, appearances, goals + assists, -spid)
                if role not in leaders or order > leaders[role][0]:
                    leaders[role] = (order, {**player_card(spid, int(grade)), 'role': ROLE_LABELS[role], 'matches': appearances,
                                            'rating': round(order[0] / 100, 2), 'goals': goals, 'assists': assists})
        pairs = summary.pop('goal_pairs')
        pair_grades = summary.pop('pair_grades')
        connections = []
        for key, counts in sorted(pairs.items(), key=lambda item: (-sum(item[1]), item[0])):
            one, two = map(int, key.split(':'))
            if one in player_names and two in player_names:
                variants = pair_grades.get(key, {})
                grades = [int(grade) for grade in max(variants, key=lambda value: (variants[value], value)).split(':')] if variants else [None, None]
                connections.append({'cards': [player_card(one, grades[0]), player_card(two, grades[1])],
                                    'goals': sum(counts), 'directions': counts})
                if len(connections) == 3:
                    break
        types = sorted(summary.pop('goal_types').items(), key=lambda item: (-item[1], int(item[0])))
        observations = summary.pop('tier_events')
        last_at = summary.pop('last_tier_at')
        peak, timeline = tier_timeline(observations, last_at, achievements, bounds,
                                       datetime.fromisoformat(checked), tiers)
        # 기존 발행 주기 필드는 유지하고, 실제 기록 범위는 period로 전달한다.
        reports.append({
            **summary, 'season': season, 'checked': checked, 'finished': bool(finished), 'current': not bool(finished),
            **({'period': period} if period else {}),
            'partial_coverage': datetime.fromisoformat(first_checked).astimezone(KST).date() - timedelta(days=30) > bounds[0],
            'best_tier': tiers.get(peak if peak is not None else summary['best_tier']), 'last_tier': tiers.get(summary['last_tier']),
            'role_leaders': [leaders[role][1] for role in ROLE_LABELS if role in leaders], 'minimum_appearances': minimum,
            'goal_combo': next(iter(connections), None), 'goal_connections': connections,
            'top_goal_types': [{'name': shot_type_label(int(code)), 'count': count} for code, count in types[:3]],
            'tier_timeline': timeline, 'active_days': len(days), 'longest_win_streak': summary['streak'][2],
        })
    return reports


def start_recap(ouid: str, nickname: str, preview: bool) -> str:
    with _JOB_LOCK:
        now = monotonic()
        for key, value in list(_JOBS.items()):
            if value['status'] != 'collecting' and now - value['created'] > 1800:
                del _JOBS[key]
        for key, value in _JOBS.items():
            if value['ouid'] == ouid and value['preview'] == preview and value['status'] == 'collecting':
                return key
        if sum(job['status'] == 'collecting' for job in _JOBS.values()) >= 4:
            raise OverflowError('결산 요청이 밀려 있어요. 잠시 후 다시 시도해주세요.')
        key = uuid4().hex
        _JOBS[key] = {'ouid': ouid, 'preview': preview, 'created': now, 'status': 'collecting', 'collected': 0}

    def update(**values):
        with _JOB_LOCK:
            _JOBS[key].update(values)

    def run():
        try:
            current = recap_month(preview=preview)
            if current is None:
                update(status='failed', message='월말 결산은 매월 28일부터 다음 달 2일까지 볼 수 있어요.')
                return
            if preview:
                sync_account(ouid, current, lambda count: update(collected=count))
            reports = [report for report in reports_for(ouid, current) if report['matches']]
            if reports:
                update(status='ready', nickname=nickname, reports=reports)
            else:
                update(status='failed', message='최근 30일의 공식경기 1대1 기록이 없어요.')
        except Exception as error:
            _LOG.warning('season recap failed: %s', type(error).__name__)
            update(status='failed', message='공식경기 기록을 불러오지 못했어요. 잠시 후 다시 시도해주세요.')

    _POLL.submit(run)
    return key


def recap_job(key: str) -> dict | None:
    with _JOB_LOCK:
        return {field: item for field, item in job.items() if field not in {'ouid', 'preview', 'created'}} if (job := _JOBS.get(key)) else None
