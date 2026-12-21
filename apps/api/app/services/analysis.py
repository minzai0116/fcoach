from __future__ import annotations

import json
import math
import os
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

import requests

from app.db import connect, nexon_api_data_cutoff_iso, purge_stale_nexon_api_data, upsert_matches, utc_now_iso
from app.services.action_explainer import build_action_explanation
from app.services.analysis_constants import (
    BENCHMARKS,
    CONFIDENCE_BASE,
    CONFIDENCE_SAMPLE_FULL_MATCHES,
    CONFIDENCE_SAMPLE_WEIGHT,
    CONFIDENCE_SEVERITY_WEIGHT,
    CONFIDENCE_TACTIC_MISSING_PENALTY,
    ISSUE_MIN_ACTION_SCORE,
    MATCH_CACHE_TTL_SEC_DEFAULT,
    MATCH_HEAD_PROBE_TTL_SEC,
    MATCH_REFRESH_THRESHOLD,
    OFFICIAL_BENCHMARK_SOURCE,
    OFFICIAL_RANKER_FALLBACK_CACHE_TTL,
    SEASON_META_URL,
    SPPOSITION_META_URL,
    STATIC_BENCHMARK_SOURCE,
)
from app.services.analysis_models import MatchStats
from app.services.analysis_metrics import compute_metrics as _compute_metrics
from app.services.analysis_metrics import goal_profile_summary as _goal_profile_summary
from app.services.analysis_metrics import goal_type_summary as _goal_type_summary
from app.services.analysis_metrics import shot_zone_summary as _shot_zone_summary
from app.services.analysis_metrics import time_bucket_counts as _time_bucket_counts
from app.services.analysis_utils import is_truthy as _is_truthy
from app.services.analysis_utils import normalize_nickname as _normalize_nickname
from app.services.cache import CacheClient
from app.services.openapi_client import NexonOpenApiClient, OpenApiRateLimitError
from app.services.ranker_source import fetch_official_rankers, list_official_rankers
from app.services.tactic_recommendation import get_issue_tactic_mapping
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
from app.services.player_names import name_index, player_name, player_name_catalog

_MATCH_CACHE = CacheClient()
_OFFICIAL_RANKER_FALLBACK_CACHE_AT: datetime | None = None
_OFFICIAL_RANKER_FALLBACK_CACHE_ROWS: list[dict[str, Any]] = []


def _match_cache_ttl_sec() -> int:
    raw = os.getenv("HABIT_LAB_MATCH_CACHE_TTL_SEC", str(MATCH_CACHE_TTL_SEC_DEFAULT)).strip()
    try:
        return max(120, min(86_400, int(raw)))
    except Exception:
        return MATCH_CACHE_TTL_SEC_DEFAULT


def _match_cache_key(ouid: str, match_type: int) -> str:
    return f"matches_raw:{ouid}:{int(match_type)}"


def _load_official_rankers(limit: int = 80) -> list[dict[str, Any]]:
    global _OFFICIAL_RANKER_FALLBACK_CACHE_AT, _OFFICIAL_RANKER_FALLBACK_CACHE_ROWS
    safe_limit = max(1, min(100, int(limit)))
    try:
        rows = list_official_rankers(mode="1vs1", limit=safe_limit)
    except Exception:
        rows = []
    if rows:
        return rows

    now = datetime.now(timezone.utc)
    if (
        _OFFICIAL_RANKER_FALLBACK_CACHE_AT is not None
        and now - _OFFICIAL_RANKER_FALLBACK_CACHE_AT <= OFFICIAL_RANKER_FALLBACK_CACHE_TTL
        and _OFFICIAL_RANKER_FALLBACK_CACHE_ROWS
    ):
        return _OFFICIAL_RANKER_FALLBACK_CACHE_ROWS[:safe_limit]

    try:
        fetched = fetch_official_rankers(mode="1vs1", pages=1, timeout_sec=12)[:safe_limit]
    except Exception:
        return []

    fetched_at = now.isoformat()
    fallback_rows = [
        {
            "mode": "1vs1",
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
    _OFFICIAL_RANKER_FALLBACK_CACHE_AT = now
    _OFFICIAL_RANKER_FALLBACK_CACHE_ROWS = fallback_rows
    return fallback_rows[:safe_limit]


def _sync_fetch_limit(window_size: int) -> int:
    # 몰수 경기가 섞여도 정상 종료 표본을 채울 수 있도록 ID 후보만 넓게 조회한다.
    return min(100, max(12, window_size * 3))


def _safe_get_json(url: str) -> Any:
    try:
        response = requests.get(url, timeout=5)
        if response.status_code != 200:
            return None
        return response.json()
    except Exception:
        return None


def _spid_name_map() -> dict[int, str]:
    return player_name_catalog.get()


@lru_cache(maxsize=1)
def _position_name_map() -> dict[int, str]:
    payload = _safe_get_json(SPPOSITION_META_URL)
    if not isinstance(payload, list):
        return {}
    mapping: dict[int, str] = {}
    for row in payload:
        if not isinstance(row, dict):
            continue
        pos = _to_int(row.get("spposition"))
        desc = str(row.get("desc", "")).strip()
        if pos is None or not desc:
            continue
        mapping[pos] = desc
    return mapping


@lru_cache(maxsize=1)
def _season_meta_map() -> dict[int, dict[str, str]]:
    payload = _safe_get_json(SEASON_META_URL)
    if not isinstance(payload, list):
        return {}
    mapping: dict[int, dict[str, str]] = {}
    for row in payload:
        if not isinstance(row, dict):
            continue
        season_id = _to_int(row.get("seasonId"))
        name = str(row.get("className", "")).strip() or f"시즌 {season_id}"
        image = str(row.get("seasonImg", "")).strip()
        if season_id is None or not name:
            continue
        mapping[season_id] = {"name": name, "image": image}
    return mapping


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


def _clamp_tactic_1_10(value: Any, fallback: int) -> int:
    try:
        numeric = int(value)
    except Exception:
        numeric = fallback
    return max(1, min(10, numeric))


def _goal_time_to_minute(raw_value: Any) -> float:
    return shot_minute(raw_value) or 0.0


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


def _to_int(value: Any) -> int | None:
    try:
        return int(value)
    except Exception:
        return None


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


def _player_image_urls(sp_id: int) -> dict[str, str]:
    pid = sp_id % 1_000_000
    return {
        "face_img": f"https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/players/p{pid}.png",
        "action_img": f"https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/playersAction/p{sp_id}.png",
        "fallback_img": "https://ssl.nexon.com/s2/game/fc/mobile/squadMaker/default/d_player.png",
    }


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


def _smooth_issue_score(gap: float, scale: float) -> float:
    if gap <= 0:
        return 0.0
    return min(99.0, round((1.0 - math.exp(-(gap / max(scale, 1e-6)))) * 100.0, 2))


def _issue_scores(metrics: dict[str, float], benchmark: dict[str, float]) -> dict[str, float]:
    if metrics.get("match_count", 0.0) <= 0:
        return {"MAINTAIN_PERFORMANCE": 0.0}

    candidate_gap = {
        "HIGH_LATE_CONCEDE": metrics["late_concede_ratio"] - benchmark["late_concede_ratio"],
        "LOW_FINISHING": benchmark.get("goals_per_sot", 0.4) - metrics.get("goals_per_sot", 0.0),
        "POOR_SHOT_SELECTION": (
            (benchmark.get("in_box_shot_ratio", 0.56) - metrics.get("in_box_shot_ratio", 0.0)) * 0.65
            + (benchmark["shot_on_target_rate"] - metrics["shot_on_target_rate"]) * 0.35
        ),
        "OFFSIDE_RISK": metrics["offside_avg"] - benchmark["offside_avg"],
        "BUILDUP_INEFFICIENCY": (
            (benchmark.get("pass_success_rate", 0.81) - metrics.get("pass_success_rate", 0.0)) * 0.45
            + (benchmark.get("through_pass_success_rate", 0.29) - metrics.get("through_pass_success_rate", 0.0)) * 0.55
        ),
        "DEFENSE_DUEL_WEAKNESS": (
            (benchmark.get("tackle_success_rate", 0.39) - metrics.get("tackle_success_rate", 0.0)) * 0.6
            + (metrics.get("goals_against_per_match", 0.0) - benchmark.get("goals_against_per_match", 1.28)) * 0.4
        ),
        "CHANCE_CREATION_LOW": (
            (benchmark.get("shots_per_match", 7.3) - metrics.get("shots_per_match", 0.0)) * 0.45
            + (benchmark.get("xg_for_per_match", 1.45) - metrics.get("xg_for_per_match", 0.0)) * 0.55
        ),
        "POSSESSION_CONTROL_RISK": benchmark.get("possession_avg", 50.0) - metrics.get("possession_avg", 0.0),
    }
    scale = {
        "HIGH_LATE_CONCEDE": 0.18,
        "LOW_FINISHING": 0.16,
        "POOR_SHOT_SELECTION": 0.13,
        "OFFSIDE_RISK": 0.65,
        "BUILDUP_INEFFICIENCY": 0.10,
        "DEFENSE_DUEL_WEAKNESS": 0.20,
        "CHANCE_CREATION_LOW": 0.55,
        "POSSESSION_CONTROL_RISK": 6.0,
    }
    candidates = {
        issue_code: _smooth_issue_score(candidate_gap[issue_code], scale[issue_code])
        for issue_code in candidate_gap
    }
    ranked = sorted(candidates.items(), key=lambda item: item[1], reverse=True)
    selected = [(issue_code, score) for issue_code, score in ranked if score >= 3.0][:4]
    if not selected:
        return {"MAINTAIN_PERFORMANCE": 0.0}
    return {issue_code: round(score, 2) for issue_code, score in selected}


def _apply_tactic_delta(issue_code: str, current_tactic: dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
    direction, delta = get_issue_tactic_mapping(issue_code)
    if not current_tactic:
        return direction, delta

    next_values = {}
    numeric_mappings = [
        ("defense_depth", "defense_depth_delta"),
        ("defense_width", "defense_width_delta"),
        ("attack_width", "attack_width_delta"),
        ("box_players", "box_players_delta"),
    ]
    for field_name, delta_key in numeric_mappings:
        if delta_key in delta and field_name in current_tactic:
            target_key = f"{field_name}_target"
            next_values[target_key] = _clamp_tactic_1_10(
                _clamp_tactic_1_10(current_tactic.get(field_name), 5) + int(delta[delta_key]),
                5,
            )
    if next_values:
        delta = {**delta, **next_values}
    return direction, delta


def _issue_label(issue_code: str) -> str:
    labels = {
        "HIGH_LATE_CONCEDE": "후반 실점 리스크",
        "LOW_FINISHING": "마무리 효율 저하",
        "POOR_SHOT_SELECTION": "슈팅 선택 품질 저하",
        "OFFSIDE_RISK": "오프사이드 빈도 리스크",
        "BUILDUP_INEFFICIENCY": "빌드업 효율 저하",
        "DEFENSE_DUEL_WEAKNESS": "수비 경합 약세",
        "CHANCE_CREATION_LOW": "찬스 생성량 저하",
        "POSSESSION_CONTROL_RISK": "점유 안정성 리스크",
        "MAINTAIN_PERFORMANCE": "고우선순위 이슈 없음",
    }
    return labels.get(issue_code, issue_code)


def _confidence_detail(match_count: float, issue_score: float, tactic_input_known: bool = True) -> dict[str, float]:
    sample_score = max(0.0, min(1.0, match_count / CONFIDENCE_SAMPLE_FULL_MATCHES))
    severity_score = max(0.0, min(1.0, issue_score / 100.0))
    confidence = CONFIDENCE_BASE + CONFIDENCE_SAMPLE_WEIGHT * sample_score + CONFIDENCE_SEVERITY_WEIGHT * severity_score
    if issue_score < 10:
        confidence *= 0.90
    if issue_score < 1:
        confidence *= 0.85
    if not tactic_input_known:
        confidence *= CONFIDENCE_TACTIC_MISSING_PENALTY
        confidence = min(confidence, 0.88)
    confidence = max(0.0, min(0.95, confidence))
    return {
        "base_score": CONFIDENCE_BASE,
        "sample_weight": CONFIDENCE_SAMPLE_WEIGHT,
        "severity_weight": CONFIDENCE_SEVERITY_WEIGHT,
        "tactic_missing_penalty": CONFIDENCE_TACTIC_MISSING_PENALTY,
        "sample_score": round(sample_score, 2),
        "severity_score": round(severity_score, 2),
        "tactic_input_known": 1.0 if tactic_input_known else 0.0,
        "final_confidence": round(confidence, 2),
    }


def _benchmark_compare(issue_code: str, metrics: dict[str, float], benchmark: dict[str, float], benchmark_source: str) -> dict[str, Any]:
    candidates: dict[str, list[tuple[str, bool, float]]] = {
        "HIGH_LATE_CONCEDE": [("late_concede_ratio", False, 0.18)],
        "LOW_FINISHING": [("goals_per_sot", True, 0.16)],
        "POOR_SHOT_SELECTION": [
            ("in_box_shot_ratio", True, 0.13),
            ("shot_on_target_rate", True, 0.13),
        ],
        "OFFSIDE_RISK": [("offside_avg", False, 0.65)],
        "BUILDUP_INEFFICIENCY": [
            ("pass_success_rate", True, 0.10),
            ("through_pass_success_rate", True, 0.10),
        ],
        "DEFENSE_DUEL_WEAKNESS": [
            ("tackle_success_rate", True, 0.20),
            ("goals_against_per_match", False, 0.50),
        ],
        "CHANCE_CREATION_LOW": [
            ("shots_per_match", True, 2.0),
            ("xg_for_per_match", True, 0.55),
        ],
        "POSSESSION_CONTROL_RISK": [("possession_avg", True, 6.0)],
    }
    defaults = {
        "goals_per_sot": 0.4,
        "in_box_shot_ratio": 0.56,
        "pass_success_rate": 0.81,
        "through_pass_success_rate": 0.29,
        "tackle_success_rate": 0.39,
        "goals_against_per_match": 1.28,
        "shots_per_match": 7.3,
        "xg_for_per_match": 1.45,
        "possession_avg": 50.0,
    }
    issue_candidates = candidates.get(issue_code, [("win_rate", True, 0.20)])

    def adverse_gap(candidate: tuple[str, bool, float]) -> float:
        name, higher_is_better, scale = candidate
        user = metrics.get(name, 0.0)
        reference = benchmark.get(name, defaults.get(name, 0.0))
        gap = reference - user if higher_is_better else user - reference
        return max(0.0, gap) / max(scale, 1e-6)

    metric_name, higher_is_better, _ = max(issue_candidates, key=adverse_gap)
    user_value = metrics.get(metric_name, 0.0)
    benchmark_value = benchmark.get(metric_name, defaults.get(metric_name, 0.0))

    return {
        "metric_name": metric_name,
        "higher_is_better": higher_is_better,
        "user_value": round(user_value, 4),
        "benchmark_value": round(benchmark_value, 4),
        "gap_value": round(user_value - benchmark_value, 4),
        "source": benchmark_source,
    }


def _metric_gap_table(metrics: dict[str, float], benchmark: dict[str, float], benchmark_source: str) -> list[dict[str, Any]]:
    rows = [
        ("win_rate", "승률", metrics["win_rate"], benchmark["win_rate"], True),
        ("shot_on_target_rate", "유효슈팅 비율", metrics["shot_on_target_rate"], benchmark["shot_on_target_rate"], True),
        ("goals_per_sot", "유효슈팅 대비 득점률", metrics.get("goals_per_sot", 0.0), benchmark.get("goals_per_sot", 0.4), True),
        ("in_box_shot_ratio", "박스 안 슈팅 비중", metrics.get("in_box_shot_ratio", 0.0), benchmark.get("in_box_shot_ratio", 0.56), True),
        ("pass_success_rate", "패스 성공률", metrics.get("pass_success_rate", 0.0), benchmark.get("pass_success_rate", 0.81), True),
        (
            "through_pass_success_rate",
            "스루패스 성공률",
            metrics.get("through_pass_success_rate", 0.0),
            benchmark.get("through_pass_success_rate", 0.29),
            True,
        ),
        ("tackle_success_rate", "태클 성공률", metrics.get("tackle_success_rate", 0.0), benchmark.get("tackle_success_rate", 0.39), True),
        ("xg_for_per_match", "경기당 xG", metrics.get("xg_for_per_match", 0.0), benchmark.get("xg_for_per_match", 1.45), True),
        ("shots_per_match", "경기당 슈팅수", metrics.get("shots_per_match", 0.0), benchmark.get("shots_per_match", 7.3), True),
        ("possession_avg", "평균 점유율", metrics.get("possession_avg", 0.0), benchmark.get("possession_avg", 50.0), True),
        ("offside_avg", "오프사이드 평균", metrics["offside_avg"], benchmark["offside_avg"], False),
        ("late_concede_ratio", "후반 실점 비율", metrics["late_concede_ratio"], benchmark["late_concede_ratio"], False),
        (
            "goals_against_per_match",
            "경기당 실점",
            metrics.get("goals_against_per_match", 0.0),
            benchmark.get("goals_against_per_match", 1.28),
            False,
        ),
    ]
    return [
        {
            "metric_name": metric_name,
            "metric_label": metric_label,
            "user_value": round(user_value, 4),
            "benchmark_value": round(benchmark_value, 4),
            "gap_value": round(user_value - benchmark_value, 4),
            "higher_is_better": higher_is_better,
            "source": benchmark_source,
        }
        for metric_name, metric_label, user_value, benchmark_value, higher_is_better in rows
    ]


def _maintain_action(metrics: dict[str, float], benchmark_source: str, metric_gap_table: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "rank": 1,
        "action_code": "MAINTAIN_PERFORMANCE",
        "title": _issue_label("MAINTAIN_PERFORMANCE"),
        "description": "고우선순위 이슈가 없어 현재 전술 유지 후 다음 플레이 구간을 모니터링하세요.",
        "evidence": {
            "issue_score": 0.0,
            "benchmark_compare": {
                "metric_name": "overall",
                "user_value": round(metrics["win_rate"], 4),
                "benchmark_value": 0.5,
                "gap_value": round(metrics["win_rate"] - 0.5, 4),
                "source": benchmark_source,
            },
            "confidence_detail": {
                "base_score": CONFIDENCE_BASE,
                "sample_weight": CONFIDENCE_SAMPLE_WEIGHT,
                "severity_weight": CONFIDENCE_SEVERITY_WEIGHT,
                "tactic_missing_penalty": CONFIDENCE_TACTIC_MISSING_PENALTY,
                "sample_score": round(max(0.0, min(1.0, metrics["match_count"] / CONFIDENCE_SAMPLE_FULL_MATCHES)), 2),
                "severity_score": 0.0,
                "final_confidence": 0.45,
            },
            "coach_explanation": {
                "coach_message": "고우선순위 리스크가 없어 전술을 유지하고 표본을 추가 확보하세요.",
                "root_cause": "현재 핵심 지표가 급격히 이탈하지 않았습니다.",
                "execution_checklist": [
                    "현재 전술을 다음 플레이 구간 동안 유지",
                    "경기당 실점/득점 추세만 모니터링",
                    "연패 시점에만 재분석",
                ],
                "in_game_signals": [
                    "전반 슈팅 수와 유효슈팅 비율이 급락하면 해당 경기는 유지하고 종료 후 재진단",
                    "후반 집중력 저하가 2경기 연속이면 다음 경기에서 수비 깊이 1단계 조정",
                ],
                "failure_patterns": [
                    "2경기 연속 대량 실점 시 유지 전략 중단",
                ],
                "expected_effect": "표본이 늘수록 추천 신뢰도가 상승합니다.",
                "source": "rules",
            },
            "metric_gap_table": metric_gap_table,
            "metrics": metrics,
        },
        "tactic_direction": "현재 전술 유지 및 추가 표본 확보",
        "tactic_delta": {},
        "confidence": 0.45,
    }


_ATTACK_POSITIONS = {"ST", "CF", "LF", "RF", "LS", "RS", "LW", "RW", "LWF", "RWF"}
_MIDFIELD_POSITIONS = {"CAM", "LAM", "RAM", "CM", "LCM", "RCM", "CDM", "LDM", "RDM", "LM", "RM"}
_DEFENSE_POSITIONS = {"CB", "LCB", "RCB", "LB", "RB", "LWB", "RWB", "SW"}
_PLAYER_ROLE_WEIGHTS: dict[str, dict[str, float]] = {
    "ATT": {
        "goals_per_match": 0.30,
        "assists_per_match": 0.12,
        "effective_shots_per_match": 0.22,
        "shot_accuracy": 0.16,
        "avg_rating": 0.14,
        "dribble_success_rate": 0.06,
    },
    "MID": {
        "assists_per_match": 0.16,
        "pass_success_rate": 0.25,
        "dribble_success_rate": 0.13,
        "tackle_success_rate": 0.12,
        "intercepts_per_match": 0.12,
        "effective_shots_per_match": 0.08,
        "shot_accuracy": 0.06,
        "goals_per_match": 0.08,
        "avg_rating": 0.10,
    },
    "DEF": {
        "tackle_success_rate": 0.27,
        "tackles_per_match": 0.18,
        "intercepts_per_match": 0.23,
        "blocks_per_match": 0.16,
        "pass_success_rate": 0.08,
        "avg_rating": 0.06,
        "assists_per_match": 0.01,
        "goals_per_match": 0.01,
    },
    "GK": {
        "save_rate_proxy": 0.45,
        "save_events_per_match": 0.20,
        "avg_rating": 0.18,
        "pass_success_rate": 0.12,
        "intercepts_per_match": 0.05,
    },
    "SUB": {
        "assists_per_match": 0.16,
        "pass_success_rate": 0.25,
        "dribble_success_rate": 0.13,
        "tackle_success_rate": 0.12,
        "intercepts_per_match": 0.12,
        "effective_shots_per_match": 0.08,
        "shot_accuracy": 0.06,
        "goals_per_match": 0.08,
        "avg_rating": 0.10,
    },
}


def _safe_divide(numerator: float, denominator: float) -> float:
    if denominator <= 0:
        return 0.0
    return numerator / denominator


def _player_role(position_name: str) -> str:
    position = position_name.strip().upper()
    if position == "SUB":
        return "SUB"
    if position == "GK":
        return "GK"
    if position in _ATTACK_POSITIONS:
        return "ATT"
    if position in _MIDFIELD_POSITIONS:
        return "MID"
    if position in _DEFENSE_POSITIONS:
        return "DEF"
    if "DM" in position or "CM" in position or "AM" in position:
        return "MID"
    if position.endswith("B") or "WB" in position:
        return "DEF"
    if "W" in position or "F" in position:
        return "ATT"
    return "MID"


def _quantile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    sorted_values = sorted(values)
    if len(sorted_values) == 1:
        return sorted_values[0]
    index = (len(sorted_values) - 1) * q
    lower_index = int(math.floor(index))
    upper_index = int(math.ceil(index))
    if lower_index == upper_index:
        return sorted_values[lower_index]
    weight = index - lower_index
    return sorted_values[lower_index] * (1.0 - weight) + sorted_values[upper_index] * weight


def _robust_bounds(values: list[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 1.0
    if len(values) >= 5:
        low = _quantile(values, 0.1)
        high = _quantile(values, 0.9)
    elif len(values) >= 2:
        low = min(values)
        high = max(values)
    else:
        center = values[0]
        span = max(0.1, abs(center) * 0.15)
        return center - span, center + span
    if high - low < 1e-6:
        span = max(0.1, abs(high) * 0.1)
        return low - span, high + span
    return low, high


def _normalize_to_unit(value: float, low: float, high: float) -> float:
    if high <= low:
        return 0.5
    return max(0.0, min(1.0, (value - low) / (high - low)))


def _player_report_summary(rows: list[MatchStats], names: dict[int, str] | None = None) -> dict[str, Any]:
    def participated_in_match(player: dict[str, float | int]) -> bool:
        rating = _to_float(player.get("rating"), default=0.0)
        if rating > 0:
            return True
        activity_keys = (
            "goals",
            "assists",
            "shots",
            "effective_shots",
            "pass_try",
            "pass_success",
            "tackle_try",
            "tackle_success",
        )
        return any(_to_float(player.get(key)) > 0 for key in activity_keys)

    aggregates: dict[tuple[int, int], dict[str, Any]] = {}
    link_aggregates: dict[tuple[tuple[int, int], tuple[int, int]], dict[str, float]] = {}
    controller_breakdown: dict[str, int] = defaultdict(int)
    for row in rows:
        controller = row.controller.strip() or "unknown"
        controller_breakdown[controller] += 1
        seen_keys: set[tuple[int, int]] = set()
        for player in row.player_stats:
            sp_id = _to_int(player.get("sp_id"))
            sp_position = _to_int(player.get("sp_position"))
            sp_grade = _to_int(player.get("sp_grade")) or 0
            if sp_id is None or sp_position is None:
                continue
            key = (sp_id, sp_grade)
            if key not in aggregates:
                aggregates[key] = {
                    "appearances": 0.0,
                    "goals": 0.0,
                    "assists": 0.0,
                    "shots": 0.0,
                    "effective_shots": 0.0,
                    "pass_try": 0.0,
                    "pass_success": 0.0,
                    "tackle_try": 0.0,
                    "tackle_success": 0.0,
                    "intercept": 0.0,
                    "block_try": 0.0,
                    "block_success": 0.0,
                    "dribble_try": 0.0,
                    "dribble_success": 0.0,
                    "defending_actions": 0.0,
                    "gk_conceded": 0.0,
                    "gk_saved": 0.0,
                    "rating_sum": 0.0,
                    "rating_count": 0.0,
                    "last_position": float(sp_position),
                    "position_counts": {},
                }
            target = aggregates[key]
            target["last_position"] = float(sp_position)
            target["goals"] += _to_float(player.get("goals"))
            target["assists"] += _to_float(player.get("assists"))
            target["shots"] += _to_float(player.get("shots"))
            target["effective_shots"] += _to_float(player.get("effective_shots"))
            target["pass_try"] += _to_float(player.get("pass_try"))
            target["pass_success"] += _to_float(player.get("pass_success"))
            target["tackle_try"] += _to_float(player.get("tackle_try"))
            target["tackle_success"] += _to_float(player.get("tackle_success"))
            target["intercept"] += _to_float(player.get("intercept"))
            target["block_try"] += _to_float(player.get("block_try"))
            target["block_success"] += _to_float(player.get("block_success"))
            target["dribble_try"] += _to_float(player.get("dribble_try"))
            target["dribble_success"] += _to_float(player.get("dribble_success"))
            target["defending_actions"] += _to_float(player.get("defending_actions"))
            rating = _to_float(player.get("rating"), default=-1.0)
            if rating >= 0:
                target["rating_sum"] += rating
                target["rating_count"] += 1
            if key not in seen_keys and participated_in_match(player):
                target["appearances"] += 1
                if sp_position == 0:
                    goals_conceded = max(0.0, row.goals_against)
                    shots_on_target_against = max(0.0, row.shots_on_target_against)
                    target["gk_conceded"] += goals_conceded
                    target["gk_saved"] += max(0.0, shots_on_target_against - goals_conceded)
                position_counts = target.get("position_counts")
                if isinstance(position_counts, dict):
                    position_counts[sp_position] = _to_float(position_counts.get(sp_position)) + 1.0
                seen_keys.add(key)

        match_link_keys: set[tuple[tuple[int, int], tuple[int, int]]] = set()
        for link in row.shot_links:
            if not isinstance(link, dict):
                continue
            from_sp_id = _to_int(link.get("from_sp_id"))
            to_sp_id = _to_int(link.get("to_sp_id"))
            if from_sp_id is None or to_sp_id is None or from_sp_id == to_sp_id:
                continue
            from_key = (from_sp_id, _to_int(link.get("from_sp_grade")) or 0)
            to_key = (to_sp_id, _to_int(link.get("to_sp_grade")) or 0)
            link_key = (from_key, to_key)
            if link_key not in link_aggregates:
                link_aggregates[link_key] = {
                    "connected_matches": 0.0,
                    "shot_connections": 0.0,
                    "goal_connections": 0.0,
                }
            target = link_aggregates[link_key]
            target["shot_connections"] += 1.0
            if bool(link.get("is_goal")):
                target["goal_connections"] += 1.0
            if link_key not in match_link_keys:
                target["connected_matches"] += 1.0
                match_link_keys.add(link_key)

    spid_names = _spid_name_map() if names is None else names
    position_names = _position_name_map()
    season_meta = _season_meta_map()
    raw_players: list[dict[str, Any]] = []
    metric_pools_global: dict[str, list[float]] = defaultdict(list)
    metric_pools_by_role: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for (sp_id, sp_grade), value in aggregates.items():
        appearances_actual = max(0.0, value["appearances"])
        appearances = max(1.0, appearances_actual)
        avg_rating = value["rating_sum"] / value["rating_count"] if value["rating_count"] > 0 else 0.0
        pass_success_rate = value["pass_success"] / value["pass_try"] if value["pass_try"] > 0 else 0.0
        tackle_success_rate = value["tackle_success"] / value["tackle_try"] if value["tackle_try"] > 0 else 0.0
        primary_position = _to_int(value.get("last_position"))
        position_counts = value.get("position_counts")
        if isinstance(position_counts, dict) and position_counts:
            primary_position = max(
                position_counts.items(),
                key=lambda item: (
                    _to_float(item[1]),
                    0 if str(position_names.get(_to_int(item[0]) or -1, "")).upper() != "SUB" else -1,
                ),
            )[0]
        sp_position = int(primary_position) if primary_position is not None else -1
        position_name = position_names.get(sp_position, str(sp_position))
        role_group = _player_role(position_name)
        goalie_saved = max(0.0, _to_float(value.get("gk_saved")))
        goalie_conceded = max(0.0, _to_float(value.get("gk_conceded")))
        defending_actions = max(0.0, _to_float(value.get("defending_actions")))
        saves_proxy = max(goalie_saved, defending_actions)
        impact_metrics = {
            "goals_per_match": _safe_divide(value["goals"], appearances),
            "assists_per_match": _safe_divide(value["assists"], appearances),
            "effective_shots_per_match": _safe_divide(value["effective_shots"], appearances),
            "shot_accuracy": _safe_divide(value["effective_shots"], value["shots"]),
            "pass_success_rate": pass_success_rate,
            "tackle_success_rate": tackle_success_rate,
            "tackles_per_match": _safe_divide(value["tackle_success"], appearances),
            "intercepts_per_match": _safe_divide(value["intercept"], appearances),
            "blocks_per_match": _safe_divide(value["block_success"], appearances),
            "dribble_success_rate": _safe_divide(value["dribble_success"], value["dribble_try"]),
            "save_events_per_match": _safe_divide(saves_proxy, appearances),
            "save_rate_proxy": _safe_divide(saves_proxy, saves_proxy + goalie_conceded),
            "avg_rating": avg_rating,
        }
        for metric_name, metric_value in impact_metrics.items():
            metric_pools_global[metric_name].append(metric_value)
            metric_pools_by_role[role_group][metric_name].append(metric_value)
        season_id = sp_id // 1_000_000
        raw_players.append(
            {
                "sp_id": sp_id,
                "player_name": player_name(spid_names, sp_id),
                "season_id": season_id,
                "season_name": season_meta.get(season_id, {}).get("name", f"시즌 {season_id}"),
                "season_img": season_meta.get(season_id, {}).get("image", ""),
                **_player_image_urls(sp_id),
                "sp_position": sp_position,
                "position_name": position_name,
                "sp_grade": sp_grade,
                "appearances": int(appearances_actual),
                "goals": round(value["goals"], 2),
                "assists": round(value["assists"], 2),
                "goal_involvements": round(value["goals"] + value["assists"], 2),
                "shots": round(value["shots"], 2),
                "effective_shots": round(value["effective_shots"], 2),
                "tackles": round(value["tackle_success"], 2),
                "intercepts": round(value["intercept"], 2),
                "blocks": round(value["block_success"], 2),
                "pass_success_rate": round(pass_success_rate, 4),
                "tackle_success_rate": round(tackle_success_rate, 4),
                "dribble_success_rate": round(_safe_divide(value["dribble_success"], value["dribble_try"]), 4),
                "avg_rating": round(avg_rating, 3),
                "_role_group": role_group,
                "_appearances_actual": appearances_actual,
                "_impact_metrics": impact_metrics,
            }
        )

    bounds_cache: dict[tuple[str, str], tuple[float, float]] = {}
    for role_group, weights in _PLAYER_ROLE_WEIGHTS.items():
        for metric_name in weights:
            role_values = metric_pools_by_role.get(role_group, {}).get(metric_name, [])
            pool = role_values if len(role_values) >= 3 else metric_pools_global.get(metric_name, role_values)
            bounds_cache[(role_group, metric_name)] = _robust_bounds(pool)

    players: list[dict[str, Any]] = []
    sample_match_count = max(1.0, float(len(rows)))
    for raw_player in raw_players:
        role_group = str(raw_player.pop("_role_group", "MID"))
        appearances_actual = _to_float(raw_player.pop("_appearances_actual", 0.0))
        impact_metrics = raw_player.pop("_impact_metrics", {})
        if not isinstance(impact_metrics, dict):
            impact_metrics = {}
        weights = _PLAYER_ROLE_WEIGHTS.get(role_group, _PLAYER_ROLE_WEIGHTS["MID"])
        weighted_score = 0.0
        impact_components: list[dict[str, Any]] = []
        for metric_name, weight in weights.items():
            value = _to_float(impact_metrics.get(metric_name))
            low, high = bounds_cache.get((role_group, metric_name), (0.0, 1.0))
            normalized = _normalize_to_unit(value, low, high)
            contribution = normalized * weight
            weighted_score += contribution
            impact_components.append(
                {
                    "metric": metric_name,
                    "weight": round(weight, 3),
                    "raw": round(value, 4),
                    "normalized": round(normalized, 4),
                    "weighted_score": round(contribution, 4),
                }
            )
        impact_components.sort(key=lambda item: _to_float(item.get("weighted_score")), reverse=True)

        sample_reference = max(3.0, sample_match_count * 0.35)
        sample_factor = 0.0 if appearances_actual <= 0 else min(1.0, math.sqrt(appearances_actual / sample_reference))
        reliability_scale = 0.65 + 0.35 * sample_factor
        impact_score = weighted_score * 100.0 * reliability_scale
        raw_player["role_group"] = role_group
        raw_player["impact_model"] = "role_weighted_v2"
        raw_player["impact_confidence"] = round(0.35 + 0.65 * sample_factor, 3)
        raw_player["impact_components"] = impact_components
        raw_player["impact_score"] = round(impact_score, 3)
        players.append(raw_player)

    players.sort(key=lambda item: (-int(item["appearances"]), -float(item["impact_score"]), -float(item["goal_involvements"])))
    preferred_top = [player for player in players if str(player.get("position_name", "")).upper() != "SUB"]
    top_players = (preferred_top or players)[:11]

    top_scorer = max(players, key=lambda item: float(item["goals"]), default=None)
    top_assister = max(players, key=lambda item: float(item["assists"]), default=None)
    most_used = max(players, key=lambda item: int(item["appearances"]), default=None)
    player_lookup = {(int(player["sp_id"]), int(player["sp_grade"])): player for player in players}
    player_lookup_by_spid: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for player in players:
        player_lookup_by_spid[int(player["sp_id"])].append(player)
    for candidates in player_lookup_by_spid.values():
        candidates.sort(key=lambda item: (-int(item.get("appearances", 0)), -_to_float(item.get("impact_score"))))

    def resolve_player(key: tuple[int, int]) -> dict[str, Any] | None:
        exact = player_lookup.get(key)
        if exact is not None:
            return exact
        candidates = player_lookup_by_spid.get(key[0], [])
        return candidates[0] if candidates else None

    chemistry_pairs: list[dict[str, Any]] = []
    min_link_connections = 1 if len(rows) <= 3 else 2
    for (left_key, right_key), value in link_aggregates.items():
        connection_count = int(value["shot_connections"])
        goal_connection_count = int(value["goal_connections"])
        if connection_count < min_link_connections and goal_connection_count <= 0:
            continue
        left = resolve_player(left_key)
        right = resolve_player(right_key)
        if left is None or right is None:
            continue
        connected_matches = int(value["connected_matches"])
        connection_per_match = _safe_divide(connection_count, len(rows))
        goal_rate = _safe_divide(goal_connection_count, connection_count)
        avg_rating = (_to_float(left.get("avg_rating")) + _to_float(right.get("avg_rating"))) / 2
        avg_impact = (_to_float(left.get("impact_score")) + _to_float(right.get("impact_score"))) / 2
        chemistry_score = (
            min(1.0, connection_count / max(2.0, float(len(rows)) * 0.35)) * 48.0
            + min(1.0, goal_rate) * 24.0
            + min(1.0, avg_rating / 8.0) * 16.0
            + min(1.0, avg_impact / 100.0) * 12.0
        )
        if goal_connection_count > 0:
            summary = f"{left['player_name']}가 만든 찬스가 {right['player_name']}의 골로 {goal_connection_count}번 이어졌어요."
        elif connection_count >= 3:
            summary = f"{left['player_name']}가 {right['player_name']}에게 슛 찬스를 {connection_count}번 만들어줬어요."
        else:
            summary = "최근 경기에서 실제로 슛까지 이어진 조합이에요."
        chemistry_pairs.append(
            {
                "players": [
                    {
                        "sp_id": int(left["sp_id"]),
                        "player_name": str(left["player_name"]),
                        "season_name": str(left["season_name"]),
                        "season_img": str(left.get("season_img", "")),
                        "face_img": str(left.get("face_img", "")),
                        "action_img": str(left.get("action_img", "")),
                        "fallback_img": str(left.get("fallback_img", "")),
                        "position_name": str(left["position_name"]),
                        "sp_grade": int(left["sp_grade"]),
                    },
                    {
                        "sp_id": int(right["sp_id"]),
                        "player_name": str(right["player_name"]),
                        "season_name": str(right["season_name"]),
                        "season_img": str(right.get("season_img", "")),
                        "face_img": str(right.get("face_img", "")),
                        "action_img": str(right.get("action_img", "")),
                        "fallback_img": str(right.get("fallback_img", "")),
                        "position_name": str(right["position_name"]),
                        "sp_grade": int(right["sp_grade"]),
                    },
                ],
                "appearances": connected_matches,
                "connection_count": connection_count,
                "goal_connection_count": goal_connection_count,
                "connection_per_match": round(connection_per_match, 3),
                "goals": round(float(goal_connection_count), 2),
                "assists": round(float(connection_count), 2),
                "goal_involvements": round(float(goal_connection_count), 2),
                "goal_involvements_per_match": round(_safe_divide(goal_connection_count, len(rows)), 3),
                "avg_rating": round(avg_rating, 3),
                "chemistry_score": round(chemistry_score, 3),
                "evidence_type": "assisted_shot",
                "direction": "assist_to_shooter",
                "summary": summary,
            }
        )
    chemistry_pairs.sort(
        key=lambda item: (
            -_to_float(item.get("chemistry_score")),
            -int(item.get("connection_count", 0)),
            -int(item.get("goal_connection_count", 0)),
        )
    )

    return {
        "sample_matches": len(rows),
        "controller_breakdown": dict(sorted(controller_breakdown.items(), key=lambda item: item[1], reverse=True)),
        "player_count": len(players),
        "top_players": top_players,
        "players": players,
        "top_scorer": top_scorer,
        "top_assister": top_assister,
        "most_used": most_used,
        "chemistry_pairs": chemistry_pairs[:6],
    }


def _build_visual_summary(rows: list[MatchStats], names: dict[int, str] | None = None) -> dict[str, Any]:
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
        "player_report": _player_report_summary(rows, player_names),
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


def _participant_row(user: dict[str, Any], opp: dict[str, Any]) -> dict[str, Any] | None:
    user_detail = user.get("matchDetail", {}) if isinstance(user.get("matchDetail"), dict) else {}
    opp_shoot = opp.get("shoot", {}) if isinstance(opp.get("shoot"), dict) else {}
    user_shoot = user.get("shoot", {}) if isinstance(user.get("shoot"), dict) else {}
    user_pass = user.get("pass", {}) if isinstance(user.get("pass"), dict) else {}
    user_defence = user.get("defence", {}) if isinstance(user.get("defence"), dict) else {}
    opp_shot_detail = opp.get("shootDetail") if isinstance(opp.get("shootDetail"), list) else []
    user_shot_detail = user.get("shootDetail") if isinstance(user.get("shootDetail"), list) else []

    ouid = str(user.get("ouid", "")).strip()
    if not ouid:
        return None
    nickname = str(user.get("nickname", "")).strip()

    shots = _to_float(user_shoot.get("shootTotal"))
    shots_on_target = _to_float(user_shoot.get("effectiveShootTotal"))
    goals_for = _to_float(user_shoot.get("goalTotal"))
    goals_against = _to_float(opp_shoot.get("goalTotal"))
    late_goals_against = 0.0
    in_box_shots = 0.0
    total_shots_detail = 0.0
    for shot in user_shot_detail:
        if not isinstance(shot, dict) or is_shootout(shot.get('goalTime')):
            continue
        total_shots_detail += 1
        if _is_in_box(_to_float(shot.get("x")), _to_float(shot.get("y"))):
            in_box_shots += 1
    for shot in opp_shot_detail:
        if not isinstance(shot, dict) or is_shootout(shot.get('goalTime')):
            continue
        is_goal = _to_float(shot.get("result")) == 3 or str(shot.get("spResult", "")) in {"goal", "3"}
        if not is_goal:
            continue
        if _goal_time_to_minute(shot.get("goalTime")) >= 60:
            late_goals_against += 1

    return {
        "ouid": ouid,
        "nickname": nickname,
        "match_count": 1.0,
        "win_count": 1.0 if str(user_detail.get("matchResult", "")) == "승" else 0.0,
        "goals_for": goals_for,
        "goals_against": goals_against,
        "xg_for": shots * 0.12 + shots_on_target * 0.20,
        "shots": shots,
        "shots_on_target": shots_on_target,
        "in_box_shots": in_box_shots,
        "total_shots_detail": total_shots_detail,
        "offside_total": _to_float(user_detail.get("offsideCount")),
        "late_goals_against": late_goals_against,
        "pass_try": _to_float(user_pass.get("passTry")),
        "pass_success": _to_float(user_pass.get("passSuccess")),
        "through_pass_try": _to_float(user_pass.get("throughPassTry")),
        "through_pass_success": _to_float(user_pass.get("throughPassSuccess")),
        "tackle_try": _to_float(user_defence.get("tackleTry")),
        "tackle_success": _to_float(user_defence.get("tackleSuccess")),
        "possession_total": _to_float(user_detail.get("possession")) if user_detail.get("possession") is not None else 0.0,
        "possession_count": 1.0 if user_detail.get("possession") is not None else 0.0,
    }


def _collect_user_profiles(match_type: int, limit_rows: int = 3000) -> list[dict[str, Any]]:
    cutoff = nexon_api_data_cutoff_iso()
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT payload_json
            FROM matches_raw
            WHERE match_type = ? AND created_at >= ?
            ORDER BY match_date DESC, id DESC
            LIMIT ?
            """,
            (match_type, cutoff, limit_rows),
        )
        aggregates: dict[str, dict[str, Any]] = defaultdict(
            lambda: {
                "nickname": "",
                "match_count": 0.0,
                "win_count": 0.0,
                "goals_for": 0.0,
                "goals_against": 0.0,
                "xg_for": 0.0,
                "shots": 0.0,
                "shots_on_target": 0.0,
                "in_box_shots": 0.0,
                "total_shots_detail": 0.0,
                "offside_total": 0.0,
                "late_goals_against": 0.0,
                "pass_try": 0.0,
                "pass_success": 0.0,
                "through_pass_try": 0.0,
                "through_pass_success": 0.0,
                "tackle_try": 0.0,
                "tackle_success": 0.0,
                "possession_total": 0.0,
                "possession_count": 0.0,
            }
        )
        for raw_row in cur.fetchall():
            payload = json.loads(raw_row["payload_json"])
            match_info = payload.get("matchInfo")
            if not isinstance(match_info, list) or len(match_info) < 2:
                continue
            for idx, item in enumerate(match_info[:2]):
                if not isinstance(item, dict):
                    continue
                opp = match_info[1 - idx]
                if not isinstance(opp, dict):
                    continue
                parsed = _participant_row(item, opp)
                if parsed is None:
                    continue
                target = aggregates[str(parsed["ouid"])]
                if parsed.get("nickname") and not target["nickname"]:
                    target["nickname"] = str(parsed["nickname"])
                for key in (
                    "match_count",
                    "win_count",
                    "goals_for",
                    "goals_against",
                    "xg_for",
                    "shots",
                    "shots_on_target",
                    "in_box_shots",
                    "total_shots_detail",
                    "offside_total",
                    "late_goals_against",
                    "pass_try",
                    "pass_success",
                    "through_pass_try",
                    "through_pass_success",
                    "tackle_try",
                    "tackle_success",
                    "possession_total",
                    "possession_count",
                ):
                    target[key] += float(parsed[key])

        profiles: list[dict[str, Any]] = []
        for ouid, values in aggregates.items():
            match_count = values["match_count"]
            if match_count <= 0:
                continue
            win_rate = values["win_count"] / match_count
            shot_on_target_rate = values["shots_on_target"] / values["shots"] if values["shots"] > 0 else 0.0
            offside_avg = values["offside_total"] / match_count
            late_concede_ratio = values["late_goals_against"] / values["goals_against"] if values["goals_against"] > 0 else 0.0
            xg_for_per_match = values["xg_for"] / match_count
            goals_per_sot = values["goals_for"] / values["shots_on_target"] if values["shots_on_target"] > 0 else 0.0
            in_box_shot_ratio = values["in_box_shots"] / values["total_shots_detail"] if values["total_shots_detail"] > 0 else 0.0
            pass_success_rate = values["pass_success"] / values["pass_try"] if values["pass_try"] > 0 else 0.0
            through_pass_success_rate = (
                values["through_pass_success"] / values["through_pass_try"] if values["through_pass_try"] > 0 else 0.0
            )
            tackle_success_rate = values["tackle_success"] / values["tackle_try"] if values["tackle_try"] > 0 else 0.0
            shots_per_match = values["shots"] / match_count
            goals_against_per_match = values["goals_against"] / match_count
            possession_avg = values["possession_total"] / values["possession_count"] if values["possession_count"] > 0 else 0.0
            profiles.append(
                {
                    "ouid": ouid,
                    "nickname": str(values.get("nickname", "")),
                    "match_count": match_count,
                    "win_rate": win_rate,
                    "shot_on_target_rate": shot_on_target_rate,
                    "offside_avg": offside_avg,
                    "late_concede_ratio": late_concede_ratio,
                    "xg_for_per_match": xg_for_per_match,
                    "goals_per_sot": goals_per_sot,
                    "in_box_shot_ratio": in_box_shot_ratio,
                    "pass_success_rate": pass_success_rate,
                    "through_pass_success_rate": through_pass_success_rate,
                    "tackle_success_rate": tackle_success_rate,
                    "shots_per_match": shots_per_match,
                    "goals_against_per_match": goals_against_per_match,
                    "possession_avg": possession_avg,
                }
            )
        return profiles
    finally:
        conn.close()


def _resolve_benchmark(
    match_type: int,
    official_rankers: list[dict[str, Any]] | None = None,
    ranker_profiles: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, float], dict[str, Any]]:
    if official_rankers is None:
        official_rankers = _load_official_rankers(limit=50)
    rank_map = {str(row["ouid"]): int(row["rank_no"]) for row in official_rankers if row.get("ouid")}
    rank_map_by_nickname: dict[str, int] = {}
    for row in official_rankers:
        normalized_nickname = _normalize_nickname(str(row.get("nickname", "")))
        if not normalized_nickname:
            continue
        rank_map_by_nickname[normalized_nickname] = int(row["rank_no"])
    total_rankers = len(official_rankers)
    mapped_ouid_count = len(rank_map)
    mapped_nickname_count = len(rank_map_by_nickname)
    if not rank_map and not rank_map_by_nickname:
        return BENCHMARKS.get(match_type, BENCHMARKS[50]), {
            "source": STATIC_BENCHMARK_SOURCE,
            "cohort_size": 0,
            "note": "fallback_static_benchmark_sync_rankers_first",
            "total_rankers": total_rankers,
            "mapped_ouid_count": mapped_ouid_count,
            "mapped_nickname_count": mapped_nickname_count,
        }

    if ranker_profiles is None:
        ranker_profiles = [
            profile
            for profile in _collect_user_profiles(match_type=50)
            if str(profile["ouid"]) in rank_map
            or _normalize_nickname(str(profile.get("nickname", ""))) in rank_map_by_nickname
        ]
    else:
        ranker_profiles = [
            profile
            for profile in ranker_profiles
            if str(profile["ouid"]) in rank_map
            or _normalize_nickname(str(profile.get("nickname", ""))) in rank_map_by_nickname
        ]

    def rank_no(profile: dict[str, Any]) -> int:
        by_ouid = rank_map.get(str(profile["ouid"]))
        if by_ouid is not None:
            return by_ouid
        return rank_map_by_nickname.get(_normalize_nickname(str(profile.get("nickname", ""))), 999999)

    stable_profiles = [profile for profile in ranker_profiles if float(profile["match_count"]) >= 3.0 and rank_no(profile) < 999999]
    if len(stable_profiles) < 5:
        return BENCHMARKS.get(match_type, BENCHMARKS[50]), {
            "source": STATIC_BENCHMARK_SOURCE,
            "cohort_size": len(stable_profiles),
            "note": "fallback_static_benchmark_insufficient_ranker_profile",
            "total_rankers": total_rankers,
            "mapped_ouid_count": mapped_ouid_count,
            "mapped_nickname_count": mapped_nickname_count,
        }

    stable_profiles.sort(key=rank_no)
    selected = stable_profiles[: min(30, len(stable_profiles))]
    total_matches = sum(float(row["match_count"]) for row in selected)
    shot_numerator = sum(float(row["shot_on_target_rate"]) * float(row["match_count"]) for row in selected)
    offside_total = sum(float(row["offside_avg"]) * float(row["match_count"]) for row in selected)
    late_denominator = sum(max(1.0, float(row["match_count"])) for row in selected)
    late_numerator = sum(float(row["late_concede_ratio"]) * max(1.0, float(row["match_count"])) for row in selected)
    benchmark = {
        "win_rate": sum(float(row["win_rate"]) * float(row["match_count"]) for row in selected) / total_matches if total_matches > 0 else 0.5,
        "shot_on_target_rate": shot_numerator / total_matches if total_matches > 0 else 0.4,
        "offside_avg": offside_total / total_matches if total_matches > 0 else 1.0,
        "late_concede_ratio": late_numerator / late_denominator if late_denominator > 0 else 0.33,
        "goals_per_sot": (
            sum(float(row.get("goals_per_sot", 0.0)) * float(row["match_count"]) for row in selected) / total_matches
            if total_matches > 0
            else 0.4
        ),
        "in_box_shot_ratio": (
            sum(float(row.get("in_box_shot_ratio", 0.0)) * float(row["match_count"]) for row in selected) / total_matches
            if total_matches > 0
            else 0.56
        ),
        "pass_success_rate": (
            sum(float(row.get("pass_success_rate", 0.0)) * float(row["match_count"]) for row in selected) / total_matches
            if total_matches > 0
            else 0.81
        ),
        "through_pass_success_rate": (
            sum(float(row.get("through_pass_success_rate", 0.0)) * float(row["match_count"]) for row in selected) / total_matches
            if total_matches > 0
            else 0.29
        ),
        "tackle_success_rate": (
            sum(float(row.get("tackle_success_rate", 0.0)) * float(row["match_count"]) for row in selected) / total_matches
            if total_matches > 0
            else 0.39
        ),
        "shots_per_match": (
            sum(float(row.get("shots_per_match", 0.0)) * float(row["match_count"]) for row in selected) / total_matches
            if total_matches > 0
            else 7.3
        ),
        "xg_for_per_match": (
            sum(float(row.get("xg_for_per_match", 0.0)) * float(row["match_count"]) for row in selected) / total_matches
            if total_matches > 0
            else 1.45
        ),
        "goals_against_per_match": (
            sum(float(row.get("goals_against_per_match", 0.0)) * float(row["match_count"]) for row in selected) / total_matches
            if total_matches > 0
            else 1.28
        ),
        "possession_avg": (
            sum(float(row.get("possession_avg", 0.0)) * float(row["match_count"]) for row in selected) / total_matches
            if total_matches > 0
            else 50.0
        ),
    }
    return benchmark, {
        "source": OFFICIAL_BENCHMARK_SOURCE,
        "cohort_size": len(selected),
        "note": "official_rankers_top_1vs1_based_benchmark",
        "total_rankers": total_rankers,
        "mapped_ouid_count": mapped_ouid_count,
        "mapped_nickname_count": mapped_nickname_count,
    }


def _similar_rankers(
    target_metrics: dict[str, float],
    top_k: int = 3,
    official_rankers: list[dict[str, Any]] | None = None,
    ranker_profiles: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if official_rankers is None:
        official_rankers = _load_official_rankers(limit=80)
    official_by_ouid = {str(row["ouid"]): row for row in official_rankers if row.get("ouid")}
    official_by_nickname: dict[str, dict[str, Any]] = {}
    for row in official_rankers:
        normalized_nickname = _normalize_nickname(str(row.get("nickname", "")))
        if not normalized_nickname:
            continue
        official_by_nickname[normalized_nickname] = row
    if not official_by_ouid and not official_by_nickname:
        return []

    if ranker_profiles is None:
        ranker_profiles = [
            profile
            for profile in _collect_user_profiles(match_type=50, limit_rows=3000)
            if str(profile["ouid"]) in official_by_ouid
            or _normalize_nickname(str(profile.get("nickname", ""))) in official_by_nickname
        ]
    else:
        ranker_profiles = [
            profile
            for profile in ranker_profiles
            if str(profile["ouid"]) in official_by_ouid
            or _normalize_nickname(str(profile.get("nickname", ""))) in official_by_nickname
        ]
    pool = [profile for profile in ranker_profiles if float(profile["match_count"]) >= 3.0]
    if len(pool) < 5:
        pool = [profile for profile in ranker_profiles if float(profile["match_count"]) >= 1.0]
    if not pool:
        return []

    def feature_vector(profile: dict[str, Any]) -> list[float]:
        return [
            float(profile["win_rate"]),
            float(profile["shot_on_target_rate"]),
            min(float(profile.get("goals_per_sot", 0.0)), 1.0),
            min(float(profile.get("in_box_shot_ratio", 0.0)), 1.0),
            min(float(profile.get("pass_success_rate", 0.0)), 1.0),
            min(float(profile.get("through_pass_success_rate", 0.0)), 1.0),
            min(float(profile.get("tackle_success_rate", 0.0)), 1.0),
            min(float(profile["offside_avg"]) / 3.0, 1.0),
            float(profile["late_concede_ratio"]),
            min(float(profile["xg_for_per_match"]) / 3.0, 1.0),
        ]

    target_vector = feature_vector(
        {
            "win_rate": target_metrics.get("win_rate", 0.0),
            "shot_on_target_rate": target_metrics.get("shot_on_target_rate", 0.0),
            "goals_per_sot": target_metrics.get("goals_per_sot", 0.0),
            "in_box_shot_ratio": target_metrics.get("in_box_shot_ratio", 0.0),
            "pass_success_rate": target_metrics.get("pass_success_rate", 0.0),
            "through_pass_success_rate": target_metrics.get("through_pass_success_rate", 0.0),
            "tackle_success_rate": target_metrics.get("tackle_success_rate", 0.0),
            "offside_avg": target_metrics.get("offside_avg", 0.0),
            "late_concede_ratio": target_metrics.get("late_concede_ratio", 0.0),
            "xg_for_per_match": target_metrics.get("xg_for", 0.0) / max(1.0, target_metrics.get("match_count", 1.0)),
        }
    )

    similar: list[dict[str, Any]] = []
    for candidate in pool:
        candidate_vector = feature_vector(candidate)
        distance = sum((left - right) ** 2 for left, right in zip(target_vector, candidate_vector)) ** 0.5
        similarity = 1.0 / (1.0 + distance)
        normalized_nickname = _normalize_nickname(str(candidate.get("nickname", "")))
        meta = official_by_ouid.get(str(candidate["ouid"])) or official_by_nickname.get(normalized_nickname, {})
        rank_no = int(meta.get("rank_no", 999999))
        target_xg_per_match = target_metrics.get("xg_for", 0.0) / max(1.0, target_metrics.get("match_count", 1.0))
        similar.append(
            {
                "ranker_proxy_rank": rank_no,
                "ouid": str(meta.get("ouid") or candidate["ouid"] or f"nickname:{normalized_nickname}"),
                "nickname": str(meta.get("nickname", candidate.get("nickname", ""))),
                "similarity": round(similarity, 4),
                "match_count": int(candidate["match_count"]),
                "win_rate": round(float(candidate["win_rate"]), 4),
                "reliability": round(min(1.0, float(candidate["match_count"]) / 15.0), 2),
                "source": OFFICIAL_BENCHMARK_SOURCE if meta.get("ouid") else f"{OFFICIAL_BENCHMARK_SOURCE}_nickname_proxy",
                "formation": str(meta.get("formation", "")),
                "team_color": str(meta.get("team_color", "")),
                "gaps": {
                    "win_rate": round(float(target_metrics.get("win_rate", 0.0)) - float(candidate["win_rate"]), 4),
                    "shot_on_target_rate": round(float(target_metrics.get("shot_on_target_rate", 0.0)) - float(candidate["shot_on_target_rate"]), 4),
                    "goals_per_sot": round(float(target_metrics.get("goals_per_sot", 0.0)) - float(candidate.get("goals_per_sot", 0.0)), 4),
                    "in_box_shot_ratio": round(
                        float(target_metrics.get("in_box_shot_ratio", 0.0)) - float(candidate.get("in_box_shot_ratio", 0.0)),
                        4,
                    ),
                    "pass_success_rate": round(
                        float(target_metrics.get("pass_success_rate", 0.0)) - float(candidate.get("pass_success_rate", 0.0)),
                        4,
                    ),
                    "through_pass_success_rate": round(
                        float(target_metrics.get("through_pass_success_rate", 0.0))
                        - float(candidate.get("through_pass_success_rate", 0.0)),
                        4,
                    ),
                    "tackle_success_rate": round(
                        float(target_metrics.get("tackle_success_rate", 0.0)) - float(candidate.get("tackle_success_rate", 0.0)),
                        4,
                    ),
                    "offside_avg": round(float(target_metrics.get("offside_avg", 0.0)) - float(candidate["offside_avg"]), 4),
                    "late_concede_ratio": round(float(target_metrics.get("late_concede_ratio", 0.0)) - float(candidate["late_concede_ratio"]), 4),
                    "xg_for_per_match": round(target_xg_per_match - float(candidate["xg_for_per_match"]), 4),
                },
                "metric_comparisons": [
                    {
                        "metric_name": "win_rate",
                        "metric_label": "승률",
                        "higher_is_better": True,
                        "user_value": round(float(target_metrics.get("win_rate", 0.0)), 4),
                        "candidate_value": round(float(candidate["win_rate"]), 4),
                        "gap_value": round(float(target_metrics.get("win_rate", 0.0)) - float(candidate["win_rate"]), 4),
                    },
                    {
                        "metric_name": "shot_on_target_rate",
                        "metric_label": "유효슈팅 비율",
                        "higher_is_better": True,
                        "user_value": round(float(target_metrics.get("shot_on_target_rate", 0.0)), 4),
                        "candidate_value": round(float(candidate["shot_on_target_rate"]), 4),
                        "gap_value": round(float(target_metrics.get("shot_on_target_rate", 0.0)) - float(candidate["shot_on_target_rate"]), 4),
                    },
                    {
                        "metric_name": "goals_per_sot",
                        "metric_label": "유효슈팅 대비 득점률",
                        "higher_is_better": True,
                        "user_value": round(float(target_metrics.get("goals_per_sot", 0.0)), 4),
                        "candidate_value": round(float(candidate.get("goals_per_sot", 0.0)), 4),
                        "gap_value": round(
                            float(target_metrics.get("goals_per_sot", 0.0)) - float(candidate.get("goals_per_sot", 0.0)),
                            4,
                        ),
                    },
                    {
                        "metric_name": "in_box_shot_ratio",
                        "metric_label": "박스 안 슈팅 비중",
                        "higher_is_better": True,
                        "user_value": round(float(target_metrics.get("in_box_shot_ratio", 0.0)), 4),
                        "candidate_value": round(float(candidate.get("in_box_shot_ratio", 0.0)), 4),
                        "gap_value": round(
                            float(target_metrics.get("in_box_shot_ratio", 0.0))
                            - float(candidate.get("in_box_shot_ratio", 0.0)),
                            4,
                        ),
                    },
                    {
                        "metric_name": "offside_avg",
                        "metric_label": "오프사이드 평균",
                        "higher_is_better": False,
                        "user_value": round(float(target_metrics.get("offside_avg", 0.0)), 4),
                        "candidate_value": round(float(candidate["offside_avg"]), 4),
                        "gap_value": round(float(target_metrics.get("offside_avg", 0.0)) - float(candidate["offside_avg"]), 4),
                    },
                    {
                        "metric_name": "pass_success_rate",
                        "metric_label": "패스 성공률",
                        "higher_is_better": True,
                        "user_value": round(float(target_metrics.get("pass_success_rate", 0.0)), 4),
                        "candidate_value": round(float(candidate.get("pass_success_rate", 0.0)), 4),
                        "gap_value": round(
                            float(target_metrics.get("pass_success_rate", 0.0)) - float(candidate.get("pass_success_rate", 0.0)),
                            4,
                        ),
                    },
                    {
                        "metric_name": "through_pass_success_rate",
                        "metric_label": "스루패스 성공률",
                        "higher_is_better": True,
                        "user_value": round(float(target_metrics.get("through_pass_success_rate", 0.0)), 4),
                        "candidate_value": round(float(candidate.get("through_pass_success_rate", 0.0)), 4),
                        "gap_value": round(
                            float(target_metrics.get("through_pass_success_rate", 0.0))
                            - float(candidate.get("through_pass_success_rate", 0.0)),
                            4,
                        ),
                    },
                    {
                        "metric_name": "tackle_success_rate",
                        "metric_label": "태클 성공률",
                        "higher_is_better": True,
                        "user_value": round(float(target_metrics.get("tackle_success_rate", 0.0)), 4),
                        "candidate_value": round(float(candidate.get("tackle_success_rate", 0.0)), 4),
                        "gap_value": round(
                            float(target_metrics.get("tackle_success_rate", 0.0)) - float(candidate.get("tackle_success_rate", 0.0)),
                            4,
                        ),
                    },
                    {
                        "metric_name": "late_concede_ratio",
                        "metric_label": "후반 실점 비율",
                        "higher_is_better": False,
                        "user_value": round(float(target_metrics.get("late_concede_ratio", 0.0)), 4),
                        "candidate_value": round(float(candidate["late_concede_ratio"]), 4),
                        "gap_value": round(float(target_metrics.get("late_concede_ratio", 0.0)) - float(candidate["late_concede_ratio"]), 4),
                    },
                    {
                        "metric_name": "xg_for_per_match",
                        "metric_label": "경기당 xG",
                        "higher_is_better": True,
                        "user_value": round(target_xg_per_match, 4),
                        "candidate_value": round(float(candidate["xg_for_per_match"]), 4),
                        "gap_value": round(target_xg_per_match - float(candidate["xg_for_per_match"]), 4),
                    },
                ],
            }
        )

    similar.sort(key=lambda row: (-row["similarity"], row["ranker_proxy_rank"]))
    return similar[:top_k]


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
    visuals = _build_visual_summary(selected, names)
    if match_type == 0 and len(official_rows) < len(selected):
        recent_official, _ = select_match_sample([row for row in rows if row.match_type == 50], window_size,
                                                include_forfeit_wins=include_forfeit_wins,
                                                include_forfeit_losses=include_forfeit_losses)
        visuals['player_report_official'] = _player_report_summary(recent_official, names)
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
