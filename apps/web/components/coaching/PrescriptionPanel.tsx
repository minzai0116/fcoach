"use client";

import type { ReactNode } from "react";
import { COACH_CHAT_NAME } from "../../lib/uiConstants";
import { positionPlayerKey, type PositionCoaching, type PositionPlayer } from "../../types/coaching";
import type { RankerCoaching } from "../../types/comparison";
import { ReviewFindings, reviewFromRanker } from "./CoachingReview";
import { FeedPlanCard } from "./FeedPlanCard";
import { comparisonValue } from "./MetricComparisonCards";
import styles from "./PrescriptionPanel.module.css";

const PASS_ACTIONS: Record<string, { title: string; play: string }> = {
  short: { title: "막힌 짧은 패스는 옆으로 돌리기", play: "전방 패스 길이 막히면 옆이나 뒤의 동료에게 연결하고 다시 전진하세요." },
  long: { title: "받는 선수에게 공간이 있을 때 길게 패스하기", play: "상대와 경합할 공이라면 가까운 동료에게 연결하세요." },
  through: { title: "침투 경로가 열렸을 때 패스하기", play: "동료가 출발하고 수비수 사이로 공이 지나갈 길이 열렸을 때 보내세요." },
  lobbed_through: { title: "동료가 먼저 뛰면 뒷공간으로 띄우기", play: "수비 뒷공간을 보고, 골키퍼가 먼저 닿을 공이면 짧게 연결하세요." },
};

const POSITION_GROUPS = [
  new Set(["ST", "LS", "RS", "CF", "LF", "RF", "LW", "RW"]),
  new Set(["CAM", "LAM", "RAM", "LM", "RM", "CM", "LCM", "RCM", "CDM", "LDM", "RDM"]),
  new Set(["LB", "RB", "LCB", "RCB", "CB", "LWB", "RWB", "SW"]),
];

const ACTION_LABELS: Record<string, string> = { play: "플레이", coach: "훈련코치", setting: "전술 설정" };

type Advice = RankerCoaching["advice"][number];
type Player = PositionPlayer & { guidance: NonNullable<PositionPlayer["guidance"]> };
type AvailableFeed = Extract<PositionCoaching["squad_feed"], { status: "available" }>;

function selectPlayers(coaching: PositionCoaching | null | undefined, feed: AvailableFeed | undefined): Player[] {
  const linked = new Map(feed?.comparisons.filter(player => player.linked).map(player => [
    `${player.sp_id}:${player.sp_grade}:${player.position_name}`, player.guidance,
  ]));
  const selected: Array<Player | undefined> = new Array(POSITION_GROUPS.length);
  for (const player of coaching?.players ?? []) {
    const group = POSITION_GROUPS.findIndex(positions => positions.has(player.position_name));
    if (group < 0) continue;
    const guidance = linked.get(`${player.sp_id}:${player.sp_grade}:${player.position_name}`) ?? player.guidance;
    if (!guidance?.recommendations.length) continue;
    const previous = selected[group];
    const improvementCount = guidance.improvements.length;
    if (!previous || improvementCount > previous.guidance.improvements.length ||
      (improvementCount === previous.guidance.improvements.length && player.appearances > previous.appearances)) {
      selected[group] = { ...player, guidance };
    }
  }
  return selected.filter((player): player is Player => !!player);
}

function PlayerAction({ player }: { player: Player }) {
  const { guidance } = player;
  const [lead, ...otherActions] = guidance.recommendations;
  const records = guidance.improvements.length || guidance.strengths.length ? [
    { label: "개선할 점 · 이전 경기 대비", entries: guidance.improvements.map(record => record.evidence) },
    { label: "좋아진 점 · 이전 경기 대비", entries: guidance.strengths.map(record => record.evidence) },
  ] : [{ label: "경기 기록", entries: guidance.observations }];
  return <details className={styles.player}>
    <summary>
      <span className={styles.position}>{player.position_name}</span>
      <span className={styles.playerLabel}><strong>{player.player_name}</strong><span>{lead.title}</span></span>
      <span className={styles.chevron} aria-hidden="true" />
    </summary>
    <div className={styles.detailsBody}>
      <p>{lead.description}</p>
      {records.filter(record => record.entries.length).map(record => <div className={styles.playerRecords} key={record.label}>
        <strong>{record.label}</strong>
        <ul>{record.entries.map(entry => <li key={entry}>{entry}</li>)}</ul>
      </div>)}
      {otherActions.map(item => <div className={styles.playerExtra} key={`${item.kind}:${item.title}`}>
        <small>{ACTION_LABELS[item.kind] ?? "추가 제안"}</small>
        <strong>{item.title.replace(/^역할별 코치 선택지 · /, "")}</strong>
        <p>{item.description}</p>
      </div>)}
    </div>
  </details>;
}

export function PrescriptionPanel({ coaching, onOpenAnalysis, onOpenTracking, rankerCoaching, onAsk, children }: {
  coaching?: PositionCoaching | null; onOpenAnalysis: () => void; onOpenTracking: () => void;
  rankerCoaching?: RankerCoaching; onAsk?: (advice: Advice) => void; children?: ReactNode;
}) {
  const feed = coaching?.squad_feed?.status === "available" ? coaching.squad_feed : undefined;
  const plans = feed?.team_plans?.filter(plan => plan.status !== "insufficient") ?? [];
  const review = reviewFromRanker(rankerCoaching);
  const priority = review?.priority;
  const players = priority ? [] : selectPlayers(coaching, feed);
  const passingTypes = priority ? [] : coaching?.passing?.types.filter(p => p.status === "sufficient" && p.failures > 0) ?? [];
  const firstPriority = coaching?.passing?.priorities[0]?.metric;
  const passing = passingTypes.find(p => p.metric === firstPriority) ?? passingTypes.reduce<typeof passingTypes[number] | undefined>((best, p) =>
    !best || (p.failure_share ?? 0) - (p.usage_share ?? 0) > (best.failure_share ?? 0) - (best.usage_share ?? 0) ? p : best, undefined);
  const passAction = passing && (PASS_ACTIONS[passing.metric] ?? {
    title: `${passing.label} 전에 패스 경로 확인하기`, play: "받는 선수가 압박을 받고 있다면 가까운 동료에게 연결하세요.",
  });
  const action = priority ?? passAction;
  const rankerMetric = priority?.comparison;
  const maxValue = Math.max(Math.abs(rankerMetric?.mine.value ?? 0), Math.abs(rankerMetric?.reference.value ?? 0));
  const digits = maxValue > 0 && maxValue < 0.1 ? 4 : 1;
  const weaknesses = review?.weaknesses.filter(finding => finding.id !== rankerMetric?.id) ?? [];
  const showRankerDetails = review && !!(priority || review.strengths.length || weaknesses.length || review.alternatives.length);
  return <article className={`panel ${styles.panel}`}>
    <header className="coaching-section-heading">
      <h2 className="section-title">맞춤 코칭</h2>
      <button type="button" className="btn secondary" onClick={onOpenAnalysis}>선수 분석 보기</button>
    </header>
    {action && <section className={styles.focus} aria-label="다음 경기에서 해볼 것">
      <div className={styles.focusMain}>
        <div className={styles.action}>
          <span>다음 경기에서 해볼 것</span>
          <h3>{action.title}</h3>
          <p>{action.play}</p>
        </div>
        <div className={rankerMetric ? styles.metric : `${styles.metric} ${styles.metricSingle}`}>
          <h4>{rankerMetric?.label ?? `${passing?.label} 성공률`}</h4>
          {rankerMetric ? <dl className={styles.metricValues}>
            <div><dt>내 기록</dt><dd>{comparisonValue(rankerMetric.mine.value, rankerMetric.mine.unit, digits)}</dd></div>
            <div><dt>랭커 평균</dt><dd>{comparisonValue(rankerMetric.reference.value, rankerMetric.reference.unit, digits)}</dd></div>
          </dl> : passing && <>
            <strong className={styles.metricNumber}>{comparisonValue(passing.success_rate, "rate")}</strong>
            <small>{passing.trials}회 중 {passing.success}회 성공</small>
          </>}
        </div>
      </div>
      <footer className={styles.focusFooter}>
        <p><strong>경기 후</strong> {priority?.check ?? "성공률과 시도 횟수를 함께 확인하세요."}</p>
        <button type="button" className={styles.textButton} onClick={onOpenTracking}>경기 추이 보기 <span aria-hidden="true">→</span></button>
      </footer>
    </section>}
    {!!players.length && <section className={styles.players}>
      <h3>선수별 플레이</h3>
      <div className={styles.playerList}>{players.map(player => <PlayerAction key={positionPlayerKey(player)} player={player} />)}</div>
    </section>}
    {showRankerDetails && <details className={styles.disclosure}>
      <summary>랭커 비교와 추가 제안 <span className={styles.chevron} aria-hidden="true" /></summary>
      <div className={styles.detailsBody}>
        {priority && <section className={styles.extraSection}>
          <h3>함께 조정할 전술</h3>
          {priority.setting && <small>피드 설정 · {priority.setting.label} {priority.setting.value}</small>}
          <p>{priority.tactic}</p>
          {priority.context && <p>{priority.context}</p>}
          {!!priority.players?.length && <ul>{priority.players.map(player => <li key={`${player.position}:${player.name}`}>
            {player.position} · {player.name} · {player.label} {player.success}/{player.trials}회
          </li>)}</ul>}
        </section>}
        {(!!review.strengths.length || !!weaknesses.length) && <div className={styles.findings}>
          <ReviewFindings label="유지할 강점" findings={review.strengths} kind="strength" />
          <ReviewFindings label="보완할 지표" findings={weaknesses} kind="weakness" />
        </div>}
        {review.alternatives.map(item => <section key={item.metric_id} className={styles.extraSection}>
          <h3>{item.title}</h3><p>{item.play}</p><p>{item.tactic}</p><p>{item.check}</p>
          {onAsk && <button type="button" className="btn secondary" onClick={() => onAsk(item)}>{COACH_CHAT_NAME}에 이 제안 묻기</button>}
        </section>)}
      </div>
    </details>}
    {!!plans.length && <details className={styles.disclosure} open={!action && !players.length && !showRankerDetails}>
      <summary>피드 전술 제안 <span className={styles.chevron} aria-hidden="true" /></summary>
      <div className={styles.detailsBody}>{plans.map(plan => <FeedPlanCard key={plan.id} plan={plan} />)}</div>
    </details>}
    {!action && !players.length && !showRankerDetails && !plans.length && !children && <p>선택한 경기에서 코칭에 필요한 기록을 찾지 못했어요.</p>}
    {priority && onAsk && <button type="button" className={`btn secondary ${styles.ask}`} onClick={() => onAsk(priority)}>{COACH_CHAT_NAME}에 이 과제 묻기</button>}
    {children}
  </article>;
}
