import { differenceTone } from "../../lib/comparisonInsights";
import type { ComparableMetric, MetricUnit } from "../../types/comparison";

function comparisonDisplayValue(value: number | null | undefined, unit: MetricUnit, digits = 1): number | null {
  if (value == null || !Number.isFinite(value)) return null;
  const scale = unit === "rate" || unit === "percent" ? 100 : 1;
  return Number((value * scale).toFixed(digits)) / scale;
}

export function comparisonValue(value: number | null | undefined, unit: MetricUnit, digits = 1): string {
  if (value == null || !Number.isFinite(value)) return "—";
  if (unit === "rate" || unit === "percent") return `${(value * 100).toFixed(1)}%`;
  return `${value.toFixed(digits)}${unit === "meters" ? "m" : unit === "goals" ? "골" : unit === "rating" ? "점" : "회"}`;
}
export function comparisonGap(mine: number | null, reference: number | null, unit: MetricUnit, digits = 1): string | null {
  const mineValue = comparisonDisplayValue(mine, unit, digits), referenceValue = comparisonDisplayValue(reference, unit, digits);
  if (mineValue === null || referenceValue === null) return null;
  const gap = (mineValue - referenceValue) * (["rate", "percent"].includes(unit) ? 100 : 1);
  if (Math.abs(gap) < 0.5 * 10 ** -digits) return "같은 수치";
  return `${gap > 0 ? "+" : "−"}${Math.abs(gap).toFixed(digits)}${["rate", "percent"].includes(unit) ? "%p" : unit === "meters" ? "m" : unit === "goals" ? "골" : unit === "rating" ? "점" : "회"}`;
}

export function MetricComparisonCards({ metrics, referenceLabel, mineLabel = "경기 기록", tone = "amber", compact = false, showTotals = false, identityColors = false, precise = false }: {
  metrics: Array<{ mine?: ComparableMetric; reference?: ComparableMetric }>;
  referenceLabel: string; mineLabel?: string; tone?: "amber" | "purple"; compact?: boolean; showTotals?: boolean; identityColors?: boolean; precise?: boolean;
}) {
  return <div className={`metric-compare-grid reference-${tone}${compact ? " compact-comparison" : ""}${identityColors ? " identity-comparison" : ""}`}>{metrics.map(({ mine, reference }) => {
    const metric = mine ?? reference;
    if (!metric || (mine?.value == null && reference?.value == null)) return null;
    const isRate = ["rate", "percent"].includes(metric.unit);
    const maximumValue = Math.max(Math.abs(mine?.value ?? 0), Math.abs(reference?.value ?? 0));
    const digits = precise && !isRate && maximumValue > 0 && maximumValue < 0.1 ? 4 : 1;
    const mineValue = comparisonDisplayValue(mine?.value, metric.unit, digits), referenceValue = comparisonDisplayValue(reference?.value, metric.unit, digits);
    if (mineValue === null && referenceValue === null) return null;
    const maximum = isRate ? 1 : (digits > 1 ? maximumValue : Math.max(mineValue ?? 0, referenceValue ?? 0, 1)) * 1.08;
    const gap = comparisonGap(mineValue, referenceValue, metric.unit, digits);
    const metricTone = differenceTone(mineValue, referenceValue, metric.direction, digits > 1 ? undefined : metric.unit);
    return <article className="metric-compare-card" key={metric.id}>
      <header><h4>{metric.label}</h4>{gap && <strong className={`metric-gap ${identityColors ? "identity-gap" : `tone-${metricTone}`}`} aria-label={`${referenceLabel} 대비 차이 ${gap}`}>{gap}</strong>}</header>
      <div className="metric-paired-bars" role="img" aria-label={`${metric.label}: ${mineLabel} ${comparisonValue(mineValue, metric.unit, digits)}, ${referenceLabel} ${comparisonValue(referenceValue, metric.unit, digits)}${gap ? `, 차이 ${gap}` : ""}`}>
        {[{ label: mineLabel, metric: mine, value: mineValue, className: "mine" }, { label: referenceLabel, metric: reference, value: referenceValue, className: "reference" }].map(row => <div className="metric-paired-row" key={row.className}>
          <span>{row.label}</span><div className="metric-paired-track">{row.value !== null && <i className={`${row.className}${row.className === "mine" && !identityColors ? ` tone-${metricTone}` : ""}`} style={{ width: `${Math.min(100, Math.max(0, row.value / maximum * 100))}%` }} />}</div><b>{comparisonValue(row.value, metric.unit, digits)}</b>
        </div>)}
      </div>
      <footer>{mine && <span>{mine.matches}경기{mine.success != null && mine.trials != null ? ` · ${mine.success}/${mine.trials}회` : showTotals && mine.total != null && mine.unit !== "rating" ? ` · 합계 ${comparisonValue(mine.total, mine.unit)}` : ""}</span>}{reference?.ranker_count != null ? <span>랭커 {reference.ranker_count}명 평균</span> : reference && <span>{showTotals ? `${reference.matches}경기${reference.unit === "rating" ? "" : " · "}` : `${referenceLabel} `}{reference.success != null && reference.trials != null ? `${reference.success}/${reference.trials}회` : showTotals && reference.total != null && reference.unit !== "rating" ? `합계 ${comparisonValue(reference.total, reference.unit)}` : ""}</span>}</footer>
    </article>;
  })}</div>;
}
