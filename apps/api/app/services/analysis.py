from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from typing import Any

import requests

from app.db import connect, nexon_api_data_cutoff_iso, purge_stale_nexon_api_data, upsert_matches, utc_now_iso
from app.services.analysis_constants import (
    MATCH_CACHE_TTL_SEC_DEFAULT,
    MATCH_HEAD_PROBE_TTL_SEC,
    MATCH_REFRESH_THRESHOLD,
)
from app.services.analysis_models import MatchStats
from app.services.analysis_utils import to_float as _to_float, to_int as _to_int
from app.services.player_report import build_player_report
from app.services.metadata_catalog import position_name_map as _position_name_map, season_meta_map as _season_meta_map
from app.services.analysis_metrics import compute_metrics as _compute_metrics
from app.services.analysis_metrics import goal_profile_summary as _goal_profile_summary
from app.services.analysis_metrics import goal_type_summary as _goal_type_summary
from app.services.analysis_metrics import shot_zone_summary as _shot_zone_summary
from app.services.analysis_metrics import time_bucket_counts as _time_bucket_counts
from app.services.analysis_utils import is_truthy as _is_truthy
from app.services.cache import CacheClient
from app.services.openapi_client import NexonOpenApiClient, OpenApiRateLimitError
from app.services.position_coaching import build_position_coaching
from app.services.passing_coaching import extract_pass_breakdown
from app.services.coaching_data import extract_coaching_data, extract_player_coaching, is_shootout, shot_minute, shot_player_labels
from app.services.squad_feed import get_public_feed
from app.services.feed_coaching import build_feed_coaching
from app.services.match_selection import select_match_sample
from app.services.analysis_errors import AnalysisRequestError, MatchSyncWarning
from app.services.comparison_evidence import previous_matches
from app.services.metric_catalog import metric_catalog
from app.services.match_trends import build_match_trends
from app.services.recent_analysis import load_recent_modes, mode_history, opponent_comparison
from app.services.opponent_controllers import opponent_controller_comparison, recorded_controller
from app.services.analysis_progress import update_progress
from app.services.analysis_inputs import load_analysis_inputs
from app.services.team_history_coaching import VERSION as COACHING_VERSION, build_team_history_coaching
from app.services.player_names import name_index, player_name_catalog

_MATCH_CACHE = CacheClient()


def _match_cache_ttl_sec() -> int:
    raw = os.getenv("HABIT_LAB_MATCH_CACHE_TTL_SEC", str(MATCH_CACHE_TTL_SEC_DEFAULT)).strip()
    try:
        return max(120, min(86_400, int(raw)))
    except Exception:
        return MATCH_CACHE_TTL_SEC_DEFAULT


def _match_cache_key(ouid: str, match_type: int) -> str:
    return f"matches_raw:{ouid}:{int(match_type)}"


def _sync_fetch_limit(window_size: int) -> int:
    # 몰수 경기가 섞여도 정상 종료 표본을 채울 수 있도록 ID 후보만 넓게 조회한다.
    return min(100, max(12, window_size * 3))


def _spid_name_map() -> dict[int, str]:
    return player_name_catalog.get()


def _normalize_xy(x_value: Any, y_value: Any) -> tuple[float, float]:
    x = _to_float(x_value)
    y = _to_float(y_value)
    if x > 1.5 or y > 1.5:
        x /= 100.0
        y /= 100.0
    x = max(0.0, min(1.0, x))
    y = max(0.0, min(1.0, y))
    return x, y


def _is_in_box(x_value: float, y_value: float) -> bool:
    # The API can return either normalized (0-1) or percent-like coordinates.
    if x_value > 1.5 or y_value > 1.5:
        return x_value >= 83 and 18 <= y_value <= 82
    return x_value >= 0.83 and 0.18 <= y_value <= 0.82


def _parse_iso_datetime(value: str) -> datetime | None:
    text = value.strip()
    if not text:
        return None
    try:
        normalized = text.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except Exception:
        return None


def _extract_user_match(payload: dict[str, Any], ouid: str) -> MatchStats | None:
    match_info = payload.get("matchInfo")
    if not isinstance(match_info, list):
        return None

    user = None
    opp = None
    for item in match_info:
        if not isinstance(item, dict):
            continue
        if str(item.get("ouid", "")) == ouid:
            user = item
        else:
            opp = item
    if user is None:
        return None
    opponent_record_available = opp is not None
    opp = opp or {}

    user_detail = user.get("matchDetail", {}) if isinstance(user.get("matchDetail"), dict) else {}
    opp_detail = opp.get("matchDetail", {}) if isinstance(opp.get("matchDetail"), dict) else {}
    user_shoot = user.get("shoot", {}) if isinstance(user.get("shoot"), dict) else {}
    opp_shoot = opp.get("shoot", {}) if isinstance(opp.get("shoot"), dict) else {}
    user_pass = user.get("pass", {}) if isinstance(user.get("pass"), dict) else {}
    user_defence = user.get("defence", {}) if isinstance(user.get("defence"), dict) else {}

    result = str(user_detail.get("matchResult", ""))
    match_end_type = _to_int(user_detail.get("matchEndType"))
    goals_for = _to_float(user_shoot.get("goalTotal"))
    goals_against = _to_float(opp_shoot.get("goalTotal"))
    shots = _to_float(user_shoot.get("shootTotal"))
    shots_on_target = _to_float(user_shoot.get("effectiveShootTotal"))
    offside = _to_float(user_detail.get("offsideCount"))

    user_shot_detail = user.get("shootDetail") if isinstance(user.get("shootDetail"), list) else []
    opp_shot_detail = opp.get("shootDetail") if isinstance(opp.get("shootDetail"), list) else []
    user_players = user.get("player") if isinstance(user.get("player"), list) else []
    player_grade_by_spid: dict[int, int] = {}
    for player in user_players:
        if not isinstance(player, dict):
            continue
        sp_id = _to_int(player.get("spId"))
        if sp_id is None:
            continue
        player_grade_by_spid[sp_id] = _to_int(player.get("spGrade")) or 0

    in_box_shots = 0.0
    total_shots_detail = 0.0
    shot_links: list[dict[str, float | int | bool]] = []
    goals_for_minutes: list[float] = []
    goals_for_types: list[int] = []
    for shot in user_shot_detail:
        if not isinstance(shot, dict) or is_shootout(shot.get('goalTime')):
            continue
        total_shots_detail += 1
        shot_x = _to_float(shot.get("x"))
        shot_y = _to_float(shot.get("y"))
        if _is_in_box(shot_x, shot_y):
            in_box_shots += 1
        norm_x, norm_y = _normalize_xy(shot.get("x"), shot.get("y"))
        result_code = _to_float(shot.get("result"))
        is_goal = result_code == 3 or str(shot.get("spResult", "")) in {"goal", "3"}
        shooter_sp_id = _to_int(shot.get("spId"))
        assist_sp_id = _to_int(shot.get("assistSpId"))
        if (
            _is_truthy(shot.get("assist"))
            and shooter_sp_id is not None
            and assist_sp_id is not None
            and assist_sp_id > 0
            and assist_sp_id != shooter_sp_id
        ):
            shot_links.append(
                {
                    "from_sp_id": int(assist_sp_id),
                    "from_sp_grade": int(player_grade_by_spid.get(assist_sp_id, 0)),
                    "to_sp_id": int(shooter_sp_id),
                    "to_sp_grade": int(_to_int(shot.get("spGrade")) or player_grade_by_spid.get(shooter_sp_id, 0)),
                    "is_goal": bool(is_goal),
                    "result": int(result_code),
                    "x": norm_x,
                    "y": norm_y,
                }
            )
        if is_goal:
            minute = shot_minute(shot.get("goalTime"))
            if minute is not None:
                goals_for_minutes.append(minute)
            shot_type = _to_int(shot.get("type"))
            if shot_type is not None:
                goals_for_types.append(shot_type)

    late_goals_against = 0.0
    goals_against_minutes: list[float] = []
    for shot in opp_shot_detail:
        if not isinstance(shot, dict) or is_shootout(shot.get('goalTime')):
            continue
        is_goal = _to_float(shot.get("result")) == 3 or str(shot.get("spResult", "")) in {"goal", "3"}
        if not is_goal:
            continue
        goal_time = shot_minute(shot.get("goalTime"))
        if goal_time is None:
            continue
        goals_against_minutes.append(goal_time)
        if goal_time >= 60:
            late_goals_against += 1

    xg_for = shots * 0.12 + shots_on_target * 0.20
    xg_against = _to_float(opp_shoot.get("shootTotal")) * 0.12 + _to_float(opp_shoot.get("effectiveShootTotal")) * 0.20

    player_stats: list[dict[str, float | int]] = []
    for player in user_players:
        if not isinstance(player, dict):
            continue
        status = player.get("status") if isinstance(player.get("status"), dict) else {}
        sp_id = _to_int(player.get("spId"))
        sp_position = _to_int(player.get("spPosition"))
        if sp_id is None or sp_position is None:
            continue
        player_stats.append(
            {
                "sp_id": int(sp_id),
                "sp_position": int(sp_position),
                "sp_grade": _to_float(player.get("spGrade")),
                "goals": _to_float(status.get("goal")),
                "assists": _to_float(status.get("assist")),
                "shots": _to_float(status.get("shoot")),
                "effective_shots": _to_float(status.get("effectiveShoot")),
                "pass_try": _to_float(status.get("passTry")),
                "pass_success": _to_float(status.get("passSuccess")),
                "tackle_try": _to_float(status.get("tackleTry")),
                "tackle_success": _to_float(status.get("tackle")),
                "intercept": _to_float(status.get("intercept")),
                "block_try": _to_float(status.get("blockTry")),
                "block_success": _to_float(status.get("block")),
                "dribble_try": _to_float(status.get("dribbleTry")),
                "dribble_success": _to_float(status.get("dribbleSuccess")),
                "defending_actions": _to_float(status.get("defending")),
                "rating": _to_float(status.get("spRating")),
                **extract_player_coaching(status),

            }
        )

    # 넥슨의 시간대 없는 matchDate는 명세상 UTC0이다.
    match_date = _parse_iso_datetime(str(payload.get("matchDate") or utc_now_iso()))
    coaching_data = extract_coaching_data(user, opp)
    shots_for_points = [{**shot, "is_goal": shot["result"] == 3} for shot in coaching_data["shots"]
                        if shot["x"] is not None and shot["y"] is not None]
    return MatchStats(
        match_type=int(payload.get("matchType") or 60),
        match_date=match_date.isoformat() if match_date else str(payload.get("matchDate", "")),
        result=result,
        opponent_nickname=str(opp.get("nickname", "")).strip(),
        goals_for=goals_for,
        goals_against=goals_against,
        shots=shots,
        shots_on_target=shots_on_target,
        offside=offside,
        xg_for=xg_for,
        xg_against=xg_against,
        late_goals_against=late_goals_against,
        in_box_shots=in_box_shots,
        total_shots_detail=total_shots_detail,
        possession=_to_float(user_detail.get("possession"), default=-1.0),
        pass_try=_to_float(user_pass.get("passTry")),
        pass_success=_to_float(user_pass.get("passSuccess")),
        through_pass_try=_to_float(user_pass.get("throughPassTry")),
        through_pass_success=_to_float(user_pass.get("throughPassSuccess")),
        tackle_try=_to_float(user_defence.get("tackleTry")),
        tackle_success=_to_float(user_defence.get("tackleSuccess")),
        shots_for_points=shots_for_points,
        goals_for_minutes=goals_for_minutes,
        goals_against_minutes=goals_against_minutes,
        goals_for_types=goals_for_types,
        shots_on_target_against=_to_float(opp_shoot.get("effectiveShootTotal")),
        goals_heading=_to_float(user_shoot.get("goalHeading")),
        goals_freekick=_to_float(user_shoot.get("goalFreekick")),
        goals_penaltykick=_to_float(user_shoot.get("goalPenaltyKick")),
        goals_in_penalty=_to_float(user_shoot.get("goalInPenalty")),
        goals_out_penalty=_to_float(user_shoot.get("goalOutPenalty")),
        controller=recorded_controller(user_detail.get("controller")) or "",
        opponent_controller=recorded_controller(opp_detail.get("controller")),
        opponent_record_available=opponent_record_available,
        player_stats=player_stats,
        shot_links=shot_links,
        pass_breakdown=extract_pass_breakdown(user_pass),
        coaching_data=coaching_data,
        user_nickname=str(user.get('nickname') or '').strip(),
        match_end_type=match_end_type if match_end_type is not None else -1,
    )


def _player_report_summary(rows: list[MatchStats], names: dict[int, str] | None = None, *,
                           positions: dict[int, str] | None = None,
                           seasons: dict[int, dict[str, str]] | None = None) -> dict[str, Any]:
    return build_player_report(rows, _spid_name_map() if names is None else names,
                               position_names=_position_name_map() if positions is None else positions,
                               season_meta=_season_meta_map() if seasons is None else seasons)


def _build_visual_summary(rows: list[MatchStats], names: dict[int, str] | None = None, *,
                          positions: dict[int, str] | None = None,
                          seasons: dict[int, dict[str, str]] | None = None) -> dict[str, Any]:
    shot_points: list[dict[str, Any]] = []
    player_names = _spid_name_map() if names is None else names
    goals_for_minutes: list[float] = []
    goals_against_minutes: list[float] = []
    goals_for_types: list[int] = []
    for row in rows:
        shot_points.extend({**point, **shot_player_labels(point, player_names),
                            "date": row.match_date, "match_id": row.match_id} for point in row.shots_for_points)
        goals_for_minutes.extend(row.goals_for_minutes)
        goals_against_minutes.extend(row.goals_against_minutes)
        goals_for_types.extend(row.goals_for_types)
    return {
        "shot_map": shot_points,
        "shot_zone": _shot_zone_summary(shot_points),
        "goal_timing_for": _time_bucket_counts(goals_for_minutes),
        "goal_timing_against": _time_bucket_counts(goals_against_minutes),
        "goal_profile": _goal_profile_summary(rows),
        "player_report": _player_report_summary(rows, player_names, positions=positions, seasons=seasons),
        "goal_type_for": _goal_type_summary(goals_for_types),
        "goal_type_note": "공식 문서에 정의된 1~12번 유형을 사용합니다. 코드 14는 실제 경기에서도 반환되지만 공식 이름이 공개되지 않아 종류 미확인으로 구분합니다.",
    }


def _recent_match_summary(rows: list[MatchStats], limit: int = 5) -> list[dict[str, Any]]:
    return [
        {
            "match_id": row.match_id,
            "match_type": row.match_type,
            "match_end_type": row.match_end_type,
            "match_date": row.match_date,
            "opponent_nickname": row.opponent_nickname or "상대 정보 미제공",
            "result": row.result or "-",
            "score_for": round(row.goals_for, 2),
            "score_against": round(row.goals_against, 2) if row.opponent_record_available else None,
            "opponent_record_available": row.opponent_record_available,
            "score_for_display": row.coaching_data.get("shoot", {}).get("goalTotalDisplay"),
            "score_against_display": row.coaching_data.get("opponent_shoot", {}).get("goalTotalDisplay"),
            "controller": row.controller or "unknown",
            "opponent_controller": row.opponent_controller,
        }
        for row in rows[:limit]
    ]


def list_match_stats(ouid: str, match_type: int) -> list[MatchStats]:
    cutoff = nexon_api_data_cutoff_iso()
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT mr.match_id, mr.payload_json
            FROM matches_raw mr
            INNER JOIN (
              SELECT match_id, MAX(id) AS latest_id
              FROM matches_raw
              WHERE ouid = ? AND match_type = ? AND created_at >= ?
              GROUP BY match_id
            ) latest
              ON latest.latest_id = mr.id
            ORDER BY mr.match_date DESC, mr.id DESC
            """,
            (ouid, match_type, cutoff),
        )
        stats: list[MatchStats] = []
        for row in cur.fetchall():
            payload = json.loads(row["payload_json"])
            parsed = _extract_user_match(payload, ouid)
            if parsed is not None:
                parsed.match_id = row['match_id']
                stats.append(parsed)
        return stats
    finally:
        conn.close()


def _list_match_stats_from_cache(ouid: str, match_type: int, *, skip_ids: set[str] | None = None) -> list[MatchStats]:
    payload = _MATCH_CACHE.get_json(_match_cache_key(ouid, match_type))
    if not isinstance(payload, list):
        return []
    stats: list[MatchStats] = []
    seen_match_ids = set(skip_ids or ())
    for row in payload:
        if not isinstance(row, dict):
            continue
        match_id = str(row.get("match_id", "")).strip()
        if match_id and match_id in seen_match_ids:
            continue
        raw_payload = row.get("payload")
        if not isinstance(raw_payload, dict):
            continue
        parsed = _extract_user_match(raw_payload, ouid)
        if parsed is not None:
            parsed.match_id = match_id
            stats.append(parsed)
            if match_id:
                seen_match_ids.add(match_id)
    return stats


def _merge_match_stats(db_rows: list[MatchStats], cached_rows: list[MatchStats]) -> list[MatchStats]:
    seen, rows = set(), []
    for row in [*db_rows, *cached_rows]:
        if row.match_id and row.match_id in seen:
            continue
        if row.match_id:
            seen.add(row.match_id)
        rows.append(row)
    return sorted(rows, key=lambda row: (_parse_iso_datetime(row.match_date) or datetime.min.replace(tzinfo=timezone.utc), row.match_id), reverse=True)


def _available_match_stats(ouid: str, match_type: int) -> list[MatchStats]:
    return _merge_match_stats(list_match_stats(ouid, match_type), _list_match_stats_from_cache(ouid, match_type))


def _completed_match_rows(rows: list[MatchStats]) -> list[MatchStats]:
    return [row for row in rows if row.match_end_type == 0]


def _cached_match_ids(ouid: str, match_type: int) -> set[str]:
    payload = _MATCH_CACHE.get_json(_match_cache_key(ouid, match_type))
    if not isinstance(payload, list):
        return set()
    return {
        match_id
        for row in payload
        if isinstance(row, dict)
        if (match_id := str(row.get("match_id", "")).strip())
    }


def _save_match_rows_to_cache(ouid: str, match_type: int, match_rows: list[dict[str, Any]]) -> None:
    if not match_rows:
        return
    cached = _MATCH_CACHE.get_json(_match_cache_key(ouid, match_type))
    candidates = [*match_rows, *(cached if isinstance(cached, list) else [])]
    deduped: list[dict[str, Any]] = []
    seen_match_ids: set[str] = set()
    for row in sorted(
        (row for row in candidates if isinstance(row, dict)),
        key=lambda row: str(row.get("match_date", "")),
        reverse=True,
    ):
        match_id = str(row.get("match_id", "")).strip()
        if match_id and match_id in seen_match_ids:
            continue
        if match_id:
            seen_match_ids.add(match_id)
        deduped.append(row)
        if len(deduped) >= 120:
            break
    _MATCH_CACHE.set_json(_match_cache_key(ouid, match_type), deduped, ttl_sec=_match_cache_ttl_sec())


def _latest_known_match_ids(ouid: str, match_type: int, limit: int) -> list[str]:
    cutoff = nexon_api_data_cutoff_iso()
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT match_id
            FROM matches_raw
            WHERE ouid = ? AND match_type = ? AND created_at >= ?
            GROUP BY match_id
            ORDER BY MAX(match_date) DESC, MAX(id) DESC
            LIMIT ?
            """,
            (ouid, match_type, cutoff, limit),
        )
        return [str(row["match_id"]) for row in cur.fetchall() if row["match_id"]]
    finally:
        conn.close()


def _detect_new_match_head(ouid: str, match_type: int, known_match_ids: set[str]) -> bool:
    if not known_match_ids:
        return True
    cache_key = f"match_head_probe:{ouid}:{match_type}"
    cached = _MATCH_CACHE.get_json(cache_key)
    if isinstance(cached, dict):
        latest_match_id = str(cached.get("latest_match_id", "")).strip()
        if latest_match_id:
            return latest_match_id not in known_match_ids
    api = NexonOpenApiClient(timeout_sec=8, retries=1)
    latest_ids = api.fetch_match_ids(ouid=ouid, match_type=match_type, limit=min(max(len(known_match_ids) + 1, 3), 10))
    latest_match_id = latest_ids[0] if latest_ids else ""
    _MATCH_CACHE.set_json(
        cache_key,
        {"latest_match_id": latest_match_id, "checked_at": utc_now_iso()},
        ttl_sec=MATCH_HEAD_PROBE_TTL_SEC,
    )
    return bool(latest_match_id and latest_match_id not in known_match_ids)


def _refresh_match_rows(
    ouid: str,
    match_type: int,
    window_size: int,
    existing_rows: list[MatchStats],
    include_forfeits: bool = False,
) -> tuple[list[MatchStats], int]:
    api = NexonOpenApiClient(timeout_sec=15, retries=2)
    existing_completed_count = len(_completed_match_rows(existing_rows))
    has_enough_rows = (len(existing_rows) if include_forfeits else existing_completed_count) >= window_size
    base_candidate_limit = min(100, window_size) if include_forfeits else _sync_fetch_limit(window_size)
    candidate_limit = (
        base_candidate_limit
        if has_enough_rows or include_forfeits
        else min(100, max(base_candidate_limit, len(existing_rows) + window_size * 3))
    )
    known_match_ids = set(_latest_known_match_ids(ouid, match_type, limit=candidate_limit)) if existing_rows else set()
    known_match_ids.update(_cached_match_ids(ouid, match_type))
    refreshed_match_rows = 0
    sync_error: Exception | None = None
    for fetch_limit in [candidate_limit]:
        try:
            if known_match_ids and has_enough_rows:
                match_rows = api.collect_incremental_match_rows(
                    ouid=ouid,
                    match_type=match_type,
                    known_match_ids=known_match_ids,
                    limit=fetch_limit,
                )
            else:
                match_rows = api.collect_match_rows(
                    ouid=ouid,
                    match_type=match_type,
                    limit=fetch_limit,
                    known_match_ids=known_match_ids,
                    completed_match_target=None if include_forfeits else window_size,
                    existing_completed_count=existing_completed_count,
                    total_match_target=window_size if include_forfeits else None,
                    existing_match_count=len(existing_rows),
                )
            if match_rows:
                refreshed_match_rows = upsert_matches(ouid=ouid, match_type=match_type, rows=match_rows)
                _save_match_rows_to_cache(ouid, match_type, match_rows)
            elif existing_rows:
                return existing_rows, 0
            rows = _merge_match_stats(_available_match_stats(ouid, match_type), existing_rows)
            sync_error = None
            return rows, refreshed_match_rows
        except requests.HTTPError as exc:
            sync_error = exc
            status_code = exc.response.status_code if exc.response is not None else None
            if status_code == 429:
                continue
            raise
    if sync_error is not None:
        raise sync_error
    return existing_rows, refreshed_match_rows


def _load_rows_for_analysis(
    ouid: str,
    match_type: int,
    window_size: int,
    live_sync_enabled: bool,
    manual_refresh_probe: bool = False,
    include_forfeits: bool = False,
) -> tuple[list[MatchStats], int, str | None, bool]:
    db_rows = list_match_stats(ouid, match_type)
    cache_rows = _list_match_stats_from_cache(ouid, match_type, skip_ids={row.match_id for row in db_rows if row.match_id})
    rows = _merge_match_stats(db_rows, cache_rows)
    refreshed_match_rows = 0
    refresh_warning: str | None = None
    sync_unavailable = False
    using_cache_only = not db_rows and bool(cache_rows)
    latest_before = rows[0].match_date if rows else None
    latest_before_dt = _parse_iso_datetime(latest_before) if latest_before else None
    should_refresh = not rows or using_cache_only
    if rows and latest_before_dt is not None:
        should_refresh = should_refresh or (datetime.now(timezone.utc) - latest_before_dt >= MATCH_REFRESH_THRESHOLD)
    if rows and latest_before_dt is None:
        should_refresh = True
    if (len(rows) if include_forfeits else len(_completed_match_rows(rows))) < window_size:
        should_refresh = True
    if manual_refresh_probe and rows and live_sync_enabled and not should_refresh:
        try:
            known_match_ids = set(_latest_known_match_ids(ouid, match_type, limit=max(window_size, 12)))
            should_refresh = _detect_new_match_head(ouid=ouid, match_type=match_type, known_match_ids=known_match_ids)
        except OpenApiRateLimitError as exc:
            sync_unavailable = True
            wait_seconds = int(round(exc.wait_seconds or 0))
            refresh_warning = (
                f"Nexon Open API 호출 제한으로 최신 동기화 여부를 확인하지 못했습니다. "
                f"{wait_seconds}초 후 다시 시도해주세요."
                if wait_seconds > 0
                else "Nexon Open API 호출 제한으로 최신 동기화 여부를 확인하지 못했습니다. 잠시 후 다시 시도해주세요."
            )
        except Exception:
            pass

    if should_refresh and live_sync_enabled:
        try:
            rows, refreshed_match_rows = _refresh_match_rows(
                ouid=ouid,
                match_type=match_type,
                window_size=window_size,
                existing_rows=rows,
                include_forfeits=include_forfeits,
            )
        except OpenApiRateLimitError as exc:
            sync_unavailable = True
            wait_seconds = int(round(exc.wait_seconds or 0))
            refresh_warning = (
                f"Nexon Open API 호출 제한으로 최신 동기화에 실패했습니다. "
                f"{wait_seconds}초 후 다시 시도해주세요."
                if wait_seconds > 0
                else "Nexon Open API 호출 제한으로 최신 동기화에 실패했습니다. 잠시 후 다시 시도해주세요."
            )
            rows = _available_match_stats(ouid, match_type)
        except requests.HTTPError as exc:
            sync_unavailable = True
            status_code = exc.response.status_code if exc.response is not None else None
            api_error_name = ""
            api_error_message = ""
            if exc.response is not None:
                try:
                    payload = exc.response.json()
                    if isinstance(payload, dict):
                        err = payload.get("error")
                        if isinstance(err, dict):
                            api_error_name = str(err.get("name", "")).strip()
                            api_error_message = str(err.get("message", "")).strip()
                except Exception:
                    pass
            if status_code == 429:
                refresh_warning = "Nexon Open API 호출 제한(429)으로 최신 동기화에 실패했습니다. 잠시 후 재시도해주세요."
            elif status_code is not None and status_code >= 500:
                refresh_warning = f"Nexon Open API 서버 응답 오류({status_code})로 최신 동기화에 실패했습니다."
            elif status_code is not None:
                refresh_warning = f"Nexon Open API 요청 오류({status_code})로 최신 동기화에 실패했습니다."
            else:
                refresh_warning = "Nexon Open API 통신 오류로 최신 동기화에 실패했습니다."
            if api_error_name or api_error_message:
                detail_parts = [part for part in (api_error_name, api_error_message) if part]
                refresh_warning = f"{refresh_warning} [{' / '.join(detail_parts)}]"
            rows = _available_match_stats(ouid, match_type)
        except Exception as exc:
            sync_unavailable = True
            refresh_warning = (
                "최신 경기 동기화에 실패해 저장된 데이터로 분석했습니다."
                f" ({type(exc).__name__})"
            )
            rows = _available_match_stats(ouid, match_type)
    elif should_refresh and not rows:
        sync_unavailable = True
        refresh_warning = "저장된 경기 데이터가 없어 최신 동기화가 필요합니다. 잠시 후 다시 시도해주세요."

    if not rows and refresh_warning:
        refresh_warning = f"{refresh_warning} 해당 모드에서 저장된 경기 데이터가 없습니다."
    if not rows and not refresh_warning:
        refresh_warning = "이 경기 모드에서 조회할 수 있는 경기 내역이 없습니다. 다른 모드를 선택해보세요."
    if sync_unavailable and refresh_warning:
        refresh_warning = MatchSyncWarning(refresh_warning)
    return rows, refreshed_match_rows, refresh_warning, should_refresh


def get_recent_matches(ouid: str, match_type: int, limit: int | None = None) -> dict:
    options = dict(window_size=limit or 30, live_sync_enabled=True, manual_refresh_probe=True,
                   include_forfeits=limit is not None)
    if match_type == 0:
        rows, new_rows, warning, _ = load_recent_modes(ouid, _load_rows_for_analysis, **options)
    else:
        rows, new_rows, warning, _ = _load_rows_for_analysis(ouid, match_type, **options)
    return {'items': _recent_match_summary(rows, limit or 100), 'fetched_at': utc_now_iso(),
            'sync_new_rows': new_rows, 'sync_warning': warning}


def run_analysis(
    ouid: str,
    match_type: int,
    window_size: int | None,
    current_tactic: dict[str, Any] | None = None,
    force_bootstrap_sync: bool = False,
    manual_refresh_probe: bool = False,
    squad_feed_id: str | None = None,
    include_forfeit_wins: bool = False,
    include_forfeit_losses: bool = False,
    start_match_id: str | None = None,
    end_match_id: str | None = None,
) -> dict[str, Any]:
    update_progress('matches')
    if match_type == 0:
        window_size, start_match_id, end_match_id = 30, None, None
        include_forfeit_wins = include_forfeit_losses = True
    purge_stale_nexon_api_data()
    tactic_input_known = isinstance(current_tactic, dict) and len(current_tactic) > 0
    live_sync_enabled = (
        force_bootstrap_sync
        or manual_refresh_probe
        or _is_truthy(os.getenv("HABIT_LAB_ENABLE_LIVE_MATCH_SYNC", "0"))
    )
    def load_rows():
        if match_type == 0:
            return load_recent_modes(ouid=ouid, loader=_load_rows_for_analysis, window_size=59,
                                     live_sync_enabled=live_sync_enabled, manual_refresh_probe=manual_refresh_probe,
                                     include_forfeits=True)
        return _load_rows_for_analysis(ouid=ouid, match_type=match_type, window_size=window_size or 30,
                                       live_sync_enabled=live_sync_enabled, manual_refresh_probe=manual_refresh_probe)
    loaded, metadata, (snapshot, feed_error) = load_analysis_inputs(
        load_rows, {'names': _spid_name_map, 'positions': _position_name_map, 'seasons': _season_meta_map},
        (lambda: get_public_feed(squad_feed_id, refresh=True)) if squad_feed_id else None)
    rows, refreshed_match_rows, refresh_warning, should_refresh = loaded
    if not rows:
        unavailable = isinstance(refresh_warning, MatchSyncWarning)
        raise AnalysisRequestError(refresh_warning or '이 경기 모드에서 조회할 수 있는 경기 내역이 없습니다.',
                                   'match_sync_unavailable' if unavailable else 'no_match_history',
                                   'retry' if unavailable else 'reload_matches', 503 if unavailable else 404)
    selected, selection = select_match_sample(rows, window_size, include_forfeit_wins=include_forfeit_wins,
                                             include_forfeit_losses=include_forfeit_losses, start_match_id=start_match_id, end_match_id=end_match_id)
    if not selected:
        message = '조회할 수 있는 최근 경기 내역이 없습니다.' if match_type == 0 else '선택한 범위와 몰수 포함 조건에 맞는 경기 내역이 없습니다. 경기 범위나 포함 조건을 바꿔주세요.'
        raise AnalysisRequestError(message,
                                   'no_matching_matches', 'change_filters')
    if window_size is not None and len(selected) < window_size:
        sample_warning = f"선택한 조건에 맞는 경기 {len(selected)}경기만 확인되어 해당 경기만 분석했습니다."
        refresh_warning = f"{refresh_warning} {sample_warning}".strip() if refresh_warning else sample_warning
    if match_type != 0 and (selection['forfeit_win_count'] or selection['forfeit_loss_count']):
        warning = '몰수승·몰수패를 포함한 분석입니다. 경기 길이와 통계가 정상 종료 경기와 달라 수치를 직접 비교하기 어렵습니다.'
        refresh_warning = f'{refresh_warning} {warning}'.strip() if refresh_warning else warning
    if match_type == 0:
        selection['start_match_date'] = selected[-1].match_date
        selection['end_match_date'] = selected[0].match_date
        selection['direction'] = 'latest_30'
    window_size = window_size if window_size is not None else len(selected)
    update_progress('metrics')
    names = {**(name_index(snapshot['players'], 'sp_id') if snapshot else {}), **metadata['names']}
    metrics = _compute_metrics(selected)
    official_rows = [row for row in selected if row.match_type == 50]
    visuals = _build_visual_summary(selected, names, positions=metadata['positions'], seasons=metadata['seasons'])
    if match_type == 0 and len(official_rows) < len(selected):
        recent_official, _ = select_match_sample([row for row in rows if row.match_type == 50], window_size,
                                                include_forfeit_wins=include_forfeit_wins,
                                                include_forfeit_losses=include_forfeit_losses)
        visuals['player_report_official'] = _player_report_summary(recent_official, names,
                                                                 positions=metadata['positions'], seasons=metadata['seasons'])
    include_forfeits = include_forfeit_wins or include_forfeit_losses
    history = previous_matches(rows, selected, include_forfeits=include_forfeits) if match_type != 0 else []
    coaching = build_position_coaching(
        selected, visuals.get("player_report", {}), metadata['positions'], match_type=match_type,
        include_forfeits=include_forfeits,
        player_names=names, history_rows=history,
    )
    if match_type == 0:
        coaching["reference_note"] = "공식경기·공식 친선을 합친 현재 기록입니다. 선수별 누적 기록은 함께 보여주되 모드가 다른 이전 기록과 비교해 문제라고 판단하지 않습니다. 팀의 이전 기록 비교는 모드별로 분리하고, 장점·보완점은 같은 경기의 상대 기록과 직접 비교합니다."
    if snapshot:
        coaching['squad_feed'] = build_feed_coaching(snapshot, coaching, selected, match_type, history_rows=history)
    elif squad_feed_id:
        coaching['squad_feed'] = {'status': 'unavailable', 'requested_feed_id': squad_feed_id, 'message': feed_error}
    empirical = mode_history(selected, rows) if match_type == 0 else build_team_history_coaching(selected, history, match_type, include_forfeits=include_forfeits)
    benchmark, benchmark_meta = empirical['benchmark'], empirical['benchmark_meta']
    metric_gap_table, issues = empirical['metric_gap_table'], empirical['issues']
    created_at = utc_now_iso()

    actions = empirical['actions']

    from app.services.ranker_benchmark import get_ranker_benchmark
    from app.services.ranker_coaching import build_ranker_coaching
    from app.services.domain_scores import build_domain_scores
    from app.services.play_style import diagnose_play_style
    from app.services.score_sampling import score_metric_groups
    update_progress('rankers')
    benchmark_snapshot = get_ranker_benchmark()
    current_comparison = metric_catalog(selected, include_forfeits=include_forfeits)
    ranker_coaching = build_ranker_coaching(current_comparison, benchmark_snapshot, coaching)
    result = {
        "ranker_benchmark": benchmark_snapshot,
        "ranker_coaching": ranker_coaching,
        "play_style": diagnose_play_style(selected, metadata['positions']),
        "domain_scores": build_domain_scores(score_metric_groups(selected, current_comparison), benchmark_snapshot,
            scope={'matches': len(selected), 'completed_matches': sum(row.match_end_type == 0 for row in selected),
                   'official_matches': len(official_rows), 'friendly_matches': sum(row.match_type == 60 for row in selected),
                   'count_basis': 'completed_only'}),
        "coaching_version": COACHING_VERSION,
        "comparisons": empirical["comparisons"],
        "opponent_comparison": opponent_comparison(selected),
        "opponent_controller_comparison": opponent_controller_comparison(selected),
        "match_trends": build_match_trends(rows),
        "comparison_metrics": {"all": current_comparison,
                               "official": metric_catalog(official_rows, include_forfeits=include_forfeits)},
        "mode_counts": {str(mode): sum(row.match_type == mode for row in selected) for mode in (50, 60, 52)},
        "normal_mode_counts": {str(mode): sum(row.match_type == mode and row.match_end_type == 0 for row in selected) for mode in (50, 60, 52)},
        "ouid": ouid,
        "match_type": match_type,
        "window_size": window_size,
        "sample_scope": "including_forfeits" if include_forfeit_wins or include_forfeit_losses else "completed_only",
        "sample_selection": selection,
        "sample_count": len(selected),
        "tactic_input_mode": "provided" if tactic_input_known else "missing",
        "latest_match_date": selected[0].match_date if selected else None,
        "recent_matches": _recent_match_summary(selected),
        "selected_matches": _recent_match_summary(selected, len(selected)),
        "sync_attempted": should_refresh,
        "sync_new_rows": refreshed_match_rows,
        "sync_warning": refresh_warning,
        "created_at": created_at,
        "benchmark": benchmark,
        "benchmark_meta": benchmark_meta,
        "metric_gap_table": metric_gap_table,
        "similar_rankers": [],
        "metrics": metrics,
        "visuals": visuals,
        "coaching": coaching,
        "issues": issues,
        "actions": actions,
    }

    update_progress('saving')
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO user_metrics_snapshot (
                ouid, match_type, window_size, match_count, win_rate, goals_for, goals_against,
                xg_for, xg_against, issue_scores_json, kpis_json, created_at, coaching_json, analysis_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ouid,
                match_type,
                window_size,
                int(metrics["match_count"]),
                metrics["win_rate"],
                metrics["goals_for"],
                metrics["goals_against"],
                metrics["xg_for"],
                metrics["xg_against"],
                json.dumps(issues, ensure_ascii=True),
                json.dumps(metrics, ensure_ascii=True),
                created_at,
                json.dumps(coaching, ensure_ascii=True),
                json.dumps({key: value for key, value in result.items() if key != 'coaching'}, ensure_ascii=True),
            ),
        )
        result['analysis_id'] = cur.lastrowid
        for action in actions:
            cur.execute(
                """
                INSERT INTO action_cards (
                    analysis_id, ouid, match_type, window_size, action_rank, action_code, title, description,
                    evidence_json, tactic_direction, tactic_delta_json, confidence, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result['analysis_id'],
                    ouid,
                    match_type,
                    window_size,
                    action["rank"],
                    action["action_code"],
                    action["title"],
                    action["description"],
                    json.dumps(action["evidence"], ensure_ascii=True),
                    action["tactic_direction"],
                    json.dumps(action["tactic_delta"], ensure_ascii=True),
                    action["confidence"],
                    created_at,
                ),
            )
        conn.commit()
    finally:
        conn.close()

    return result


def get_latest_analysis(ouid: str, match_type: int, window_size: int) -> dict[str, Any] | None:
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT *, CASE WHEN created_at >= ? THEN coaching_json END AS fresh_coaching_json,
                   CASE WHEN created_at >= ? THEN analysis_json END AS fresh_analysis_json
            FROM user_metrics_snapshot
            WHERE ouid = ? AND match_type = ? AND window_size = ?
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (nexon_api_data_cutoff_iso(), nexon_api_data_cutoff_iso(), ouid, match_type, window_size),
        )
        row = cur.fetchone()
        if row is None:
            return None
        if row['fresh_analysis_json']:
            saved = json.loads(row['fresh_analysis_json'])
            saved['analysis_id'] = row['id']
            if saved.get('coaching_version') != COACHING_VERSION:
                return {**saved, 'coaching': None, 'benchmark': {}, 'benchmark_meta': {'source': 'unavailable'},
                        'metric_gap_table': [], 'issues': {}, 'issue_scores': {}, 'actions': []}
            return {**saved, 'coaching': json.loads(row['fresh_coaching_json']) if row['fresh_coaching_json'] else None}
        rows = list_match_stats(ouid, match_type)
        if not rows:
            rows = _list_match_stats_from_cache(ouid, match_type)
        base_rows = _completed_match_rows(rows)
        selected = base_rows[:window_size]
        return {
            "analysis_id": row["id"],
            "ouid": row["ouid"],
            "match_type": row["match_type"],
            "window_size": row["window_size"],
            "sample_scope": "completed_only",
            "sample_count": len(selected),
            "match_count": row["match_count"],
            "win_rate": row["win_rate"],
            "goals_for": row["goals_for"],
            "goals_against": row["goals_against"],
            "xg_for": row["xg_for"],
            "xg_against": row["xg_against"],
            "issue_scores": {},
            "kpis": json.loads(row["kpis_json"]),
            "created_at": row["created_at"],
            "coaching": None,
            "latest_match_date": (
                selected[0].match_date
                if selected
                else (base_rows[0].match_date if base_rows else (rows[0].match_date if rows else None))
            ),
            "recent_matches": _recent_match_summary(selected if selected else base_rows),
            "selected_matches": _recent_match_summary(selected, len(selected)),
        }
    finally:
        conn.close()


def get_latest_actions(ouid: str, match_type: int, window_size: int) -> list[dict[str, Any]]:
    latest = get_latest_analysis(ouid, match_type, window_size)
    if not latest or latest.get("coaching_version") != COACHING_VERSION:
        return []
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT *
            FROM action_cards
            WHERE analysis_id = ? AND ouid = ? AND match_type = ? AND window_size = ?
            ORDER BY action_rank ASC
            """,
            (latest['analysis_id'], ouid, match_type, window_size),
        )
        rows = cur.fetchall()
        return [
            {
                "analysis_id": row["analysis_id"],
                "action_rank": row["action_rank"],
                "action_code": row["action_code"],
                "title": row["title"],
                "description": row["description"],
                "evidence": json.loads(row["evidence_json"]),
                "tactic_direction": row["tactic_direction"],
                "tactic_delta": json.loads(row["tactic_delta_json"]),
                "confidence": row["confidence"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]
    finally:
        conn.close()


def create_experiment(payload: dict[str, Any]) -> dict[str, Any]:
    run_id = str(uuid.uuid4())
    started_at = payload.get("started_at") or utc_now_iso()
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO experiment_runs (
              id, ouid, match_type, action_code, action_title, window_size,
              started_at, ended_at, status, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                payload["ouid"],
                payload["match_type"],
                payload["action_code"],
                payload["action_title"],
                payload["window_size"],
                started_at,
                payload.get("ended_at"),
                "running" if not payload.get("ended_at") else "completed",
                payload.get("notes"),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {"experiment_id": run_id, "status": "created"}


def get_latest_experiment(ouid: str, match_type: int) -> dict[str, Any] | None:
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT *
            FROM experiment_runs
            WHERE ouid = ? AND match_type = ?
            ORDER BY started_at DESC
            LIMIT 1
            """,
            (ouid, match_type),
        )
        run = cur.fetchone()
        if run is None:
            return None

        cur.execute(
            """
            SELECT evaluated_at, delta_json
            FROM experiment_eval
            WHERE experiment_id = ?
            ORDER BY evaluated_at DESC
            LIMIT 1
            """,
            (run["id"],),
        )
        latest_eval = cur.fetchone()
        latest_delta: dict[str, Any] | None = None
        latest_evaluated_at: str | None = None
        if latest_eval is not None:
            latest_evaluated_at = str(latest_eval["evaluated_at"])
            try:
                parsed_delta = json.loads(str(latest_eval["delta_json"]))
                latest_delta = parsed_delta if isinstance(parsed_delta, dict) else None
            except Exception:
                latest_delta = None

        return {
            "experiment_id": str(run["id"]),
            "ouid": str(run["ouid"]),
            "match_type": int(run["match_type"]),
            "action_code": str(run["action_code"]),
            "action_title": str(run["action_title"]),
            "window_size": int(run["window_size"]),
            "started_at": str(run["started_at"]),
            "ended_at": str(run["ended_at"]) if run["ended_at"] else None,
            "status": str(run["status"]),
            "notes": str(run["notes"]) if run["notes"] else None,
            "latest_evaluated_at": latest_evaluated_at,
            "latest_delta": latest_delta,
        }
    finally:
        conn.close()


def evaluate_latest_experiment(ouid: str, match_type: int) -> dict[str, Any] | None:
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT *
            FROM experiment_runs
            WHERE ouid = ? AND match_type = ?
            ORDER BY started_at DESC
            LIMIT 1
            """,
            (ouid, match_type),
        )
        run = cur.fetchone()
        if run is None:
            return None
        window_size = int(run["window_size"])
        started_at = str(run["started_at"])
        rows, refreshed_match_rows, refresh_warning, should_refresh = _load_rows_for_analysis(
            ouid=ouid,
            match_type=match_type,
            window_size=window_size,
            live_sync_enabled=True,
            manual_refresh_probe=True,
        )

        base_rows = _completed_match_rows(rows)

        started_at_dt = _parse_iso_datetime(started_at)
        if started_at_dt is None:
            pre_rows = [row for row in base_rows if row.match_date < started_at][:window_size]
            post_rows = [row for row in base_rows if row.match_date >= started_at][:window_size]
        else:
            pre_rows = []
            post_rows = []
            for row in base_rows:
                row_dt = _parse_iso_datetime(row.match_date)
                if row_dt is None:
                    continue
                if row_dt < started_at_dt:
                    pre_rows.append(row)
                else:
                    post_rows.append(row)
            pre_rows = pre_rows[:window_size]
            post_rows = post_rows[:window_size]

        if not post_rows:
            missing_post_message = "실험 시작 이후의 정상 종료 경기가 없습니다. 새 경기를 플레이한 뒤 다시 비교하세요."
            refresh_warning = f"{refresh_warning} {missing_post_message}".strip() if refresh_warning else missing_post_message

        pre = _compute_metrics(pre_rows)
        post = _compute_metrics(post_rows)
        delta = {
            key: round(post[key] - pre[key], 4)
            for key in ("win_rate", "goals_for", "goals_against", "xg_for", "xg_against", "shot_on_target_rate", "offside_avg")
        }

        evaluated_at = utc_now_iso()
        cur.execute(
            """
            INSERT INTO experiment_eval (
              experiment_id, ouid, match_type, pre_window_json, post_window_json, delta_json, evaluated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run["id"],
                ouid,
                match_type,
                json.dumps(pre, ensure_ascii=True),
                json.dumps(post, ensure_ascii=True),
                json.dumps(delta, ensure_ascii=True),
                evaluated_at,
            ),
        )
        conn.commit()
        return {
            "experiment_id": run["id"],
            "window_size": window_size,
            "started_at": started_at,
            "sample_scope": "completed_only",
            "pre_match_count": len(pre_rows),
            "post_match_count": len(post_rows),
            "sync_attempted": should_refresh,
            "sync_new_rows": refreshed_match_rows,
            "sync_warning": refresh_warning,
            "latest_match_date": rows[0].match_date if rows else None,
            "pre": pre,
            "post": post,
            "delta": delta,
            "evaluated_at": evaluated_at,
        }
    finally:
        conn.close()
