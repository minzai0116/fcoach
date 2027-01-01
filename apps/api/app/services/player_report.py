from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

from app.services.analysis_models import MatchStats
from app.services.analysis_utils import to_float as _to_float, to_int as _to_int
from app.services.player_names import player_name, player_name_catalog


def _player_image_urls(sp_id: int) -> dict[str, str]:
    pid = sp_id % 1_000_000
    return {
        "face_img": f"https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/players/p{pid}.png",
        "action_img": f"https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/playersAction/p{sp_id}.png",
        "fallback_img": "https://ssl.nexon.com/s2/game/fc/mobile/squadMaker/default/d_player.png",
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


def _quantile(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        return 0.0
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
        sorted_values = sorted(values)
        low = _quantile(sorted_values, 0.1)
        high = _quantile(sorted_values, 0.9)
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


def build_player_report(rows: list[MatchStats], names: dict[int, str] | None = None, *,
                        position_names: dict[int, str], season_meta: dict[int, dict[str, str]]) -> dict[str, Any]:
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

    spid_names = player_name_catalog.get() if names is None else names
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
