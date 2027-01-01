import type {
  ActionCard,
  AnalysisPayload,
  CoachExplanation,
  MatchType,
  PlayerChemistryPair,
  PlayerReport,
  PlayerReportEntry,
  RawActionCard,
  WindowSize,
} from "../types/analysis";
import { normalizePlayerEntry } from "./playerReport";
import { METRIC_LABEL_KO } from "./uiConstants";

export function reportRows(report?: PlayerReport): PlayerReportEntry[] {
  return Array.isArray(report?.players) ? report.players.map(normalizePlayerEntry)
    .filter(player => player.sp_id > 0 && player.appearances > 0) : [];
}

type PlayerSpotlight = {
  title: string;
  player: PlayerReportEntry;
  primaryMetric: string;
  stats: Array<{ label: string; value: string }>;
  detail: string;
};

export function toActionCards(raw: RawActionCard[] | undefined): ActionCard[] {
  if (!raw || raw.length === 0) return [];
  return raw
    .map((item, index) => ({
      rank: item.rank ?? item.action_rank ?? index + 1,
      actionCode: item.action_code,
      title: item.title,
      description: item.description,
      evidence: item.evidence,
      tacticDirection: item.tactic_direction,
      tacticDelta: item.tactic_delta ?? {},
      confidence: item.confidence ?? 0,
      createdAt: item.created_at,
    }))
    .sort((left, right) => left.rank - right.rank);
}

export function formatPercent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

export function formatFixed(value: number, digits = 2): string {
  return Number.isFinite(value) ? value.toFixed(digits) : "0.00";
}

export function formatDate(value: string | undefined): string {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("ko-KR", { hour12: false });
}

function perAppearance(value: number | undefined, appearances: number): number {
  return appearances > 0 ? Number(value ?? 0) / appearances : 0;
}

export function playerStableKey(player: Pick<PlayerReportEntry, "sp_id" | "sp_grade">): string {
  return `${player.sp_id}:${player.sp_grade}`;
}

function playerDefenseActions(player: PlayerReportEntry | null | undefined): number {
  return Number(player?.tackles ?? 0) + Number(player?.intercepts ?? 0) + Number(player?.blocks ?? 0);
}

function playerGoalShare(player: PlayerReportEntry | null | undefined, totalGoalInvolvements: number): number {
  return totalGoalInvolvements > 0 ? Number(player?.goal_involvements ?? 0) / totalGoalInvolvements : 0;
}

function pickMaxPlayer(players: PlayerReportEntry[], score: (player: PlayerReportEntry) => number): PlayerReportEntry | null {
  let best: PlayerReportEntry | null = null;
  let bestScore = Number.NEGATIVE_INFINITY;
  for (const player of players) {
    const value = score(player);
    if (!Number.isFinite(value)) continue;
    if (best === null || value > bestScore) {
      best = player;
      bestScore = value;
    }
  }
  return best;
}

export function buildPlayerSpotlights(players: PlayerReportEntry[]): PlayerSpotlight[] {
  if (players.length === 0) return [];
  const eligible = players.filter((player) => player.appearances > 0);
  const totalGoalInvolvements = eligible.reduce((sum, player) => sum + Number(player.goal_involvements ?? 0), 0);
  const used = new Set<string>();
  const spotlights: PlayerSpotlight[] = [];
  const unused = (candidates = eligible) => candidates.filter((player) => !used.has(playerStableKey(player)));
  const pickUnused = (candidates: PlayerReportEntry[], score: (player: PlayerReportEntry) => number) => pickMaxPlayer(unused(candidates), score);
  const add = (
    title: string,
    player: PlayerReportEntry | null,
    primaryMetric: string,
    stats: Array<{ label: string; value: string }>,
    detail: string,
  ) => {
    if (!player) return;
    const key = playerStableKey(player);
    if (used.has(key)) return;
    used.add(key);
    spotlights.push({ title, player, primaryMetric, stats: stats.slice(0, 4), detail });
  };

  const mvp = pickMaxPlayer(eligible, (player) => player.impact_score);
  add(
    "우리 팀 MVP",
    mvp,
    `종합 ${formatFixed(mvp?.impact_score ?? 0, 1)}`,
    [
      { label: "출전", value: `${mvp?.appearances ?? 0}경기` },
      { label: "평점", value: formatFixed(mvp?.avg_rating ?? 0, 2) },
      Number(mvp?.goal_involvements ?? 0) > 0
        ? { label: "골관여", value: `${formatFixed(Number(mvp?.goal_involvements ?? 0), 0)}회` }
        : { label: "수비액션", value: `${formatFixed(perAppearance(playerDefenseActions(mvp), mvp?.appearances ?? 0), 2)}/경기` },
      Number(mvp?.goal_involvements ?? 0) > 0
        ? { label: "팀 관여", value: formatPercent(playerGoalShare(mvp, totalGoalInvolvements)) }
        : { label: "신뢰도", value: formatPercent(mvp?.impact_confidence ?? 0) },
    ],
    "출전 빈도, 평점, 포지션별 핵심 기록을 함께 본 종합 1순위입니다.",
  );

  const finisher = pickUnused(
    eligible.filter((player) => player.shots > 0 && player.goals > 0),
    (player) => perAppearance(player.goals, player.appearances) * 2 + player.goals / Math.max(1, player.shots),
  );
  add(
    "해결사",
    finisher,
    `${formatFixed(finisher?.goals ?? 0, 0)}골`,
    [
      { label: "경기당", value: `${formatFixed(perAppearance(finisher?.goals, finisher?.appearances ?? 0), 2)}골` },
      { label: "득점 전환", value: formatPercent((finisher?.goals ?? 0) / Math.max(1, finisher?.shots ?? 0)) },
      { label: "유효슛", value: `${formatFixed(finisher?.effective_shots ?? 0, 0)}회` },
      { label: "골관여", value: `${formatFixed(finisher?.goal_involvements ?? 0, 0)}회` },
    ],
    "슈팅을 실제 득점으로 바꾸는 힘이 가장 좋은 선수입니다.",
  );

  const creator = pickUnused(
    eligible.filter((player) => player.assists > 0),
    (player) => perAppearance(player.assists, player.appearances) * 2 + player.pass_success_rate,
  );
  add(
    "찬스메이커",
    creator,
    `${formatFixed(creator?.assists ?? 0, 0)}도움`,
    [
      { label: "경기당", value: `${formatFixed(perAppearance(creator?.assists, creator?.appearances ?? 0), 2)}도움` },
      { label: "패스", value: formatPercent(creator?.pass_success_rate ?? 0) },
      { label: "골관여", value: `${formatFixed(creator?.goal_involvements ?? 0, 0)}회` },
      { label: "평점", value: formatFixed(creator?.avg_rating ?? 0, 2) },
    ],
    "마무리 전 찬스를 가장 꾸준히 만들어주는 선수입니다.",
  );

  const defender = pickUnused(
    eligible.filter((player) => ["DEF", "MID", "GK"].includes(String(player.role_group ?? ""))),
    (player) =>
      perAppearance(Number(player.tackles ?? 0) + Number(player.intercepts ?? 0) + Number(player.blocks ?? 0), player.appearances)
      + player.tackle_success_rate,
  );
  add(
    "수비 핵심",
    defender,
    `${formatFixed(perAppearance(playerDefenseActions(defender), defender?.appearances ?? 0), 2)}/경기`,
    [
      { label: "태클", value: formatPercent(defender?.tackle_success_rate ?? 0) },
      { label: "인터셉트", value: `${formatFixed(defender?.intercepts ?? 0, 0)}회` },
      { label: "블록", value: `${formatFixed(defender?.blocks ?? 0, 0)}회` },
      { label: "평점", value: formatFixed(defender?.avg_rating ?? 0, 2) },
    ],
    "태클, 차단, 블록을 합쳐 수비 관여가 가장 뚜렷한 선수입니다.",
  );

  const ironman = pickUnused(eligible, (player) => player.appearances);
  add(
    "붙박이 주전",
    ironman,
    `${ironman?.appearances ?? 0}경기`,
    [
      { label: "평점", value: formatFixed(ironman?.avg_rating ?? 0, 2) },
      { label: "골관여", value: `${formatFixed(ironman?.goal_involvements ?? 0, 0)}회` },
      { label: "종합", value: formatFixed(ironman?.impact_score ?? 0, 1) },
      { label: "포지션", value: ironman?.position_name ?? "-" },
    ],
    "최근 경기에서 가장 자주 기용된 핵심 로테이션입니다.",
  );

  const fallbackTitles = ["숨은 기여자", "컨디션 좋은 카드"];
  while (spotlights.length < Math.min(4, eligible.length)) {
    const player = pickUnused(eligible, (candidate) => candidate.impact_score);
    if (!player) break;
    const title = fallbackTitles[spotlights.length - 3] ?? "핵심 선수";
    add(
      title,
      player,
      `종합 ${formatFixed(player?.impact_score ?? 0, 1)}`,
      [
        { label: "출전", value: `${player?.appearances ?? 0}경기` },
        { label: "평점", value: formatFixed(player?.avg_rating ?? 0, 2) },
        { label: "골관여", value: `${formatFixed(player?.goal_involvements ?? 0, 0)}회` },
        { label: "수비액션", value: `${formatFixed(perAppearance(playerDefenseActions(player), player?.appearances ?? 0), 2)}/경기` },
      ],
      "주요 역할 카드에 들지는 않았지만 최근 경기에서 기여도가 높은 선수입니다.",
    );
  }

  return spotlights.slice(0, 4);
}

export function normalizeChemistryPair(item: unknown): PlayerChemistryPair | null {
  if (!item || typeof item !== "object") return null;
  const value = item as PlayerChemistryPair;
  if (!Array.isArray(value.players) || value.players.length < 2) return null;
  const players = value.players.slice(0, 2).map((player) => ({
    sp_id: Number(player.sp_id ?? 0),
    player_name: String(player.player_name ?? ""),
    season_name: String(player.season_name ?? ""),
    season_img: String(player.season_img ?? ""),
    face_img: String(player.face_img ?? ""),
    action_img: String(player.action_img ?? ""),
    fallback_img: String(player.fallback_img ?? ""),
    position_name: String(player.position_name ?? "-"),
    sp_grade: Number(player.sp_grade ?? 0),
  }));
  if (players.some((player) => player.sp_id <= 0 || !player.player_name)) return null;
  return {
    players,
    appearances: Number(value.appearances ?? 0),
    connection_count: Number(value.connection_count ?? value.assists ?? 0),
    goal_connection_count: Number(value.goal_connection_count ?? value.goals ?? 0),
    connection_per_match: Number(value.connection_per_match ?? value.goal_involvements_per_match ?? 0),
    goals: Number(value.goals ?? 0),
    assists: Number(value.assists ?? 0),
    goal_involvements: Number(value.goal_involvements ?? 0),
    goal_involvements_per_match: Number(value.goal_involvements_per_match ?? 0),
    avg_rating: Number(value.avg_rating ?? 0),
    chemistry_score: Number(value.chemistry_score ?? 0),
    evidence_type: String(value.evidence_type ?? ""),
    direction: String(value.direction ?? ""),
    summary: String(value.summary ?? ""),
  };
}

export function getBenchmarkCompare(evidence: Record<string, unknown> | undefined): Record<string, unknown> | null {
  if (!evidence) return null;
  const raw = evidence["benchmark_compare"];
  if (!raw || typeof raw !== "object") return null;
  return raw as Record<string, unknown>;
}

export function getCoachExplanation(evidence: Record<string, unknown> | undefined): CoachExplanation | null {
  if (!evidence) return null;
  const raw = evidence["coach_explanation"];
  if (!raw || typeof raw !== "object") return null;
  const value = raw as Record<string, unknown>;
  return {
    coach_message: String(value.coach_message ?? ""),
    root_cause: String(value.root_cause ?? ""),
    problem_detail: String(value.problem_detail ?? ""),
    improvement_goal: String(value.improvement_goal ?? ""),
    progress_check: String(value.progress_check ?? ""),
    execution_checklist: Array.isArray(value.execution_checklist) ? value.execution_checklist.map(String) : [],
    in_game_signals: Array.isArray(value.in_game_signals) ? value.in_game_signals.map(String) : [],
    failure_patterns: Array.isArray(value.failure_patterns) ? value.failure_patterns.map(String) : [],
    expected_effect: String(value.expected_effect ?? ""),
    source: String(value.source ?? ""),
  };
}

export function getMetricGapTable(evidence: Record<string, unknown> | undefined): Record<string, unknown>[] {
  if (!evidence) return [];
  const raw = evidence["metric_gap_table"];
  if (!Array.isArray(raw)) return [];
  return raw.filter((item) => item && typeof item === "object") as Record<string, unknown>[];
}

export function toProgressPercent(value: number, maxValue: number): number {
  if (!Number.isFinite(value) || !Number.isFinite(maxValue) || maxValue <= 0) return 0;
  const ratio = Math.max(0, Math.min(1, value / maxValue));
  return Math.round(ratio * 100);
}

export function normalizeMatchType(value: unknown, fallback: MatchType): MatchType {
  const numeric = Number(value);
  if (numeric === 0 || numeric === 50 || numeric === 52 || numeric === 60) return numeric;
  return fallback;
}

export function normalizeWindowSize(value: unknown, fallback: WindowSize): WindowSize {
  const numeric = Number(value);
  if (numeric === 5 || numeric === 10 || numeric === 30) return numeric;
  return fallback;
}

type MetricGapEntry = {
  metric_name: string;
  metric_label: string;
  user_value: number;
  benchmark_value: number;
  gap_value: number;
  higher_is_better: boolean;
};

type CoachKpiTarget = {
  metricName: string;
  metricLabel: string;
  higherIsBetter: boolean;
  currentText: string;
  targetText: string;
  benchmarkText: string;
  similarText?: string;
  reasonText: string;
  formulaText: string;
};

const ACTION_TARGET_METRICS: Record<string, string[]> = {
  CHANCE_CREATION_LOW: ["xg_for_per_match", "shots_per_match"],
  LOW_FINISHING: ["goals_per_sot", "in_box_shot_ratio"],
  OFFSIDE_RISK: ["offside_avg", "through_pass_success_rate"],
  HIGH_LATE_CONCEDE: ["late_concede_ratio", "goals_against_per_match"],
  POOR_SHOT_SELECTION: ["in_box_shot_ratio", "shot_on_target_rate"],
  BUILDUP_INEFFICIENCY: ["pass_success_rate", "through_pass_success_rate"],
  DEFENSE_DUEL_WEAKNESS: ["tackle_success_rate", "goals_against_per_match"],
  POSSESSION_CONTROL_RISK: ["possession_avg", "pass_success_rate"],
};

const RATE_METRICS = new Set([
  "win_rate",
  "shot_on_target_rate",
  "goals_per_sot",
  "goals_per_shot",
  "pass_success_rate",
  "through_pass_success_rate",
  "tackle_success_rate",
  "late_concede_ratio",
  "in_box_shot_ratio",
]);


function toMetricGapEntries(rows: Record<string, unknown>[]): MetricGapEntry[] {
  return rows
    .map((row) => ({
      metric_name: String(row.metric_name ?? ""),
      metric_label: String(row.metric_label ?? row.metric_name ?? ""),
      user_value: Number(row.user_value ?? 0),
      benchmark_value: Number(row.benchmark_value ?? 0),
      gap_value: Number(row.gap_value ?? 0),
      higher_is_better: Boolean(row.higher_is_better),
    }))
    .filter((row) => row.metric_name.length > 0);
}

function formatMetricValue(metricName: string, value: number): string {
  if (metricName === "possession_avg") return `${formatFixed(value, 1)}%`;
  if (RATE_METRICS.has(metricName)) return formatPercent(value);
  if (metricName === "offside_avg") return formatFixed(value, 2);
  if (metricName === "shots_per_match") return formatFixed(value, 1);
  return formatFixed(value, 2);
}

export function confidenceBand(value: number): { label: string; className: string } {
  if (value >= 0.78) return { label: "높음", className: "issue-low" };
  if (value >= 0.52) return { label: "보통", className: "issue-mid" };
  if (value >= 0.35) return { label: "초기", className: "issue-mid" };
  return { label: "낮음", className: "issue-high" };
}

export function syncNoticeText(payload: AnalysisPayload, fallback: string): string {
  const warning = String(payload.sync_warning ?? "").trim();
  const details = [
    payload.latest_match_date ? `최근 경기 ${formatDate(payload.latest_match_date)}` : "",
  ].filter(Boolean);
  const summary = details.length > 0 ? `${fallback} · ${details.join(" · ")}` : fallback;
  if (!warning) return summary;
  return details.length > 0 ? `${warning} (${details.join(" · ")})` : warning;
}

export function buildCoachTargets(
  actionCode: string,
  metricGapTable: Record<string, unknown>[],
  benchmarkCompare: Record<string, unknown> | null,
): CoachKpiTarget[] {
  const entries = toMetricGapEntries(metricGapTable);
  const primaryMetric = String(benchmarkCompare?.metric_name ?? "");
  const preferredMetrics = [primaryMetric, ...(ACTION_TARGET_METRICS[actionCode] ?? [])].filter(
    (metricName, index, rows) => metricName && rows.indexOf(metricName) === index,
  );
  const selected: MetricGapEntry[] = preferredMetrics
    .map((metricName) => entries.find((entry) => entry.metric_name === metricName) ?? null)
    .filter(
      (entry): entry is MetricGapEntry =>
        entry !== null && (entry.higher_is_better ? entry.gap_value < 0 : entry.gap_value > 0),
    )
    .slice(0, 2);

  if (selected.length === 0 && benchmarkCompare) {
    selected.push({
      metric_name: String(benchmarkCompare.metric_name ?? "overall"),
      metric_label: String(benchmarkCompare.metric_name ?? "overall"),
      user_value: Number(benchmarkCompare.user_value ?? 0),
      benchmark_value: Number(benchmarkCompare.benchmark_value ?? 0),
      gap_value: Number(benchmarkCompare.gap_value ?? 0),
      higher_is_better: Boolean(
        benchmarkCompare.higher_is_better ??
          !["late_concede_ratio", "offside_avg", "goals_against_per_match"].includes(String(benchmarkCompare.metric_name ?? "")),
      ),
    });
  }

  return selected.slice(0, 2).map((entry) => {
    const metricLabel = METRIC_LABEL_KO[entry.metric_name] ?? entry.metric_label;
    return {
      metricName: entry.metric_name, metricLabel, higherIsBetter: entry.higher_is_better,
      currentText: formatMetricValue(entry.metric_name, entry.user_value),
      targetText: formatMetricValue(entry.metric_name, entry.benchmark_value),
      benchmarkText: formatMetricValue(entry.metric_name, entry.benchmark_value),
      reasonText: "이전 정상 종료 경기의 실측값입니다. 정상 기준이나 달성 목표가 아닙니다.",
      formulaText: "이전 구간 성공 합계 ÷ 시도 합계",
    };
  });
}

export function normalizeErrorMessage(error: unknown, fallbackMessage: string): string {
  if (!(error instanceof Error)) return fallbackMessage;
  const message = error.message.trim();
  const lowerMessage = message.toLowerCase();
  if (!message) return fallbackMessage;
  if (message.includes("잠시 제한") || message.includes("다시 시도")) {
    return message;
  }
  if (message === "Load failed" || message === "Failed to fetch") {
    return "서비스 응답을 받지 못했습니다. 잠시 후 다시 시도해주세요. 계속 반복되면 새로고침 후 다시 실행해주세요.";
  }
  if (lowerMessage.includes("timeout") || lowerMessage.includes("abort") || message.includes("시간 초과")) {
    return "응답 시간이 길어 요청을 중단했습니다. 잠시 후 다시 시도해주세요.";
  }
  if (message.includes("429") || lowerMessage.includes("too many requests") || lowerMessage.includes("rate limit")) {
    return "현재 요청이 몰려 잠시 대기 중입니다. 잠시 후 다시 시도해주세요.";
  }
  if (message.includes("CORS")) {
    return "서비스 연결 설정 문제로 요청이 차단되었습니다. 잠시 후 다시 시도해주세요.";
  }
  return message;
}
