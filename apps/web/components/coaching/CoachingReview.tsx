"use client";

import type { RankerFinding, RankerCoaching } from "../../types/comparison";
import { comparisonValue, MetricComparisonCards } from "./MetricComparisonCards";
import styles from "./SquadScoutPanel.module.css";

type Advice = RankerCoaching["advice"][number];
export type CoachingReview = {
  strengths: RankerFinding[]; weaknesses: RankerFinding[]; priority: Advice | null;
  alternatives: Advice[]; ranker_count: number; record_count: number; note: string;
};
export function reviewFromRanker(data?: RankerCoaching): CoachingReview | undefined {
  if (!data) return undefined;
  const [priority, ...alternatives] = data.advice.filter(item => item.metric_id && item.play).slice(0, 3);
  const strengths = data.strengths.slice(0, 2);
  const weaknesses = data.weaknesses.slice(0, 2);
  if (!priority && !strengths.length && !weaknesses.length) return undefined;
  return { strengths, weaknesses, priority: priority ?? null, alternatives,
    ranker_count: data.ranker_count, record_count: data.record_count, note: data.note };
}

function ReviewFindings({ label, findings, kind }: { label: string; findings: RankerFinding[]; kind: "strength" | "weakness" }) {
  if (!findings.length) return null;
  return <section className={styles.reviewFindingList} data-kind={kind} aria-label={label}>
    <h3>{label}</h3>
    <ul>{findings.map(finding => {
      const unit = finding.mine.unit;
      const maximum = Math.max(Math.abs(finding.mine.value ?? 0), Math.abs(finding.reference.value ?? 0));
      const digits = unit === "rate" || unit === "percent" || maximum >= 0.1 ? 1 : 4;
      return <li key={finding.id}>
        <strong>{finding.label}</strong>
        <span><span>내 기록 </span><b>{comparisonValue(finding.mine.value, unit, digits)}</b></span>
        <span><span>랭커 </span>{comparisonValue(finding.reference.value, unit, digits)}</span>
      </li>;
    })}</ul>
  </section>;
}

export function CoachingReviewContent({ review, onAsk }: { review: CoachingReview; onAsk?: (advice: Advice) => void }) {
  const { priority } = review;
  const weaknesses = review.weaknesses.filter(finding => finding.id !== priority?.comparison.id);
  return <div className={styles.review}>
    {priority && <article className={styles.reviewPriority}>
      <div className={styles.reviewLead}>
        <div className={styles.reviewAction}>
          <span>다음 경기 우선 과제</span>
          <h3>{priority.title}</h3>
          <p>{priority.play}</p>
          {onAsk && <button className="btn secondary" type="button" onClick={() => onAsk(priority)}>AI 코치에게 더 묻기</button>}
        </div>
        <div className={styles.reviewChart}>
          <MetricComparisonCards compact precise referenceLabel="랭커 평균" mineLabel="내 기록" tone="purple"
            metrics={[{ mine: priority.comparison.mine, reference: priority.comparison.reference }]} />
        </div>
      </div>
      {priority.context && <p className={styles.reviewContext}>{priority.context}</p>}
      <div className={styles.reviewSteps}>
        <section><h4>경기에서 해볼 것</h4>{priority.setting && <small>피드 저장값 · {priority.setting.label} {priority.setting.value}</small>}<p>{priority.tactic}</p></section>
        <section><h4>경기 후 확인할 것</h4><p>{priority.check}</p></section>
      </div>
      {!!priority.players?.length && <details className={styles.reviewEvidence}>
        <summary>선수별 근거 보기</summary>
        <ul>{priority.players.map(player => <li key={player.position + ":" + player.name}>
          <strong>{player.position} · {player.name}</strong>
          <span>{player.label} {player.success}/{player.trials}회</span>
        </li>)}</ul>
      </details>}
    </article>}
    {!!(review.strengths.length || weaknesses.length) && <div className={styles.reviewOtherFindings}>
      <ReviewFindings label="유지할 강점" findings={review.strengths} kind="strength" />
      <ReviewFindings label={priority ? "함께 볼 보완점" : "보완할 지표"} findings={weaknesses} kind="weakness" />
    </div>}
    {review.alternatives.length > 0 && <details className={styles.reviewDetails}>
      <summary>다른 플레이 제안</summary>
      {!!review.alternatives.length && <ul>{review.alternatives.map(item => <li key={item.metric_id}><strong>{item.title}</strong><p>{item.play}</p>
        <p>{item.tactic}</p><p>{item.check}</p>
        {onAsk && <button type="button" className="btn secondary" onClick={() => onAsk(item)}>AI 코치에게 이 제안 묻기</button>}
      </li>)}</ul>}
    </details>}
  </div>;
}
