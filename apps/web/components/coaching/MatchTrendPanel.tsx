"use client";
import { useEffect, useRef, useState } from "react";
import type { AnalysisPayload } from "../../types/analysis";
import type { MatchTrends } from "../../types/comparison";
import { notableTrends, trendChangePresentation } from "../../lib/comparisonInsights";
import { TrendBaselineComparison } from "./TrendBaselineComparison";
import { comparisonGap, comparisonValue } from "./MetricComparisonCards";
import { ShareImageButton } from "../share/ShareImageButton";
import { sharePeriod } from "../../lib/shareImage";
import { COACH_CHAT_NAME } from "../../lib/uiConstants";

function ChangeHighlights({ data, onSelect }: { data: MatchTrends; onSelect: (group: string, metric: string) => void }) {
  const changes = notableTrends(data);
  if (!changes.length) return null;
  return <section className="trend-highlights" aria-label="변화가 큰 지표"><header className="trend-highlights-heading"><h3>변화가 큰 지표</h3><span className="trend-legend"><span>개선</span><span>악화</span></span></header><div>{changes.map(item => {
    const change = trendChangePresentation(item.latest, item.first, item.unit, item.direction);
    const min = Math.min(...item.values), range = Math.max(...item.values) - min || 1;
    const points = item.values.map((value, i) => `${4 + i / Math.max(1, item.values.length - 1) * 120},${34 - (value - min) / range * 28}`).join(" ");
    return <button key={item.id} type="button" className="trend-change-card" data-direction={change.direction} style={{ color: change.color }} onClick={() => onSelect(item.group, item.id)}><span>{item.label}</span><strong><small className="trend-direction-label">{change.label}</small>{comparisonGap(item.latest, item.first, item.unit)}</strong><svg viewBox="0 0 128 40" aria-hidden="true"><polyline points={points} fill="none" stroke="currentColor" strokeWidth="2.5" /></svg><small>{comparisonValue(item.first, item.unit)} → {comparisonValue(item.latest, item.unit)}</small><small className="trend-window-scope">{item.firstWindow === item.lastWindow ? `각 ${item.lastWindow}경기 집계` : `집계 ${item.firstWindow} → ${item.lastWindow}경기`}</small></button>;
  })}</div></section>;
}

type TrendMetric = MatchTrends["groups"][number]["metrics"][number];
const pointResult = (point: MatchTrends["points"][number]) => point.match_end_type === 1 ? "몰수승" : point.match_end_type === 2 ? "몰수패" : point.result ?? "";
function TrendChart({ metric, points, baseline }: { metric: TrendMetric; points: MatchTrends["points"]; baseline: number | null }) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640), [selected, setSelected] = useState<number | null>(null);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(() => setWidth(Math.max(240, element.clientWidth)));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  useEffect(() => setSelected(null), [metric.id, points.at(-1)?.date]);
  const values = metric.history.flatMap(point => point.value === null ? [] : [point.value]);
  if (!values.length) return null;
  const ratio = ["rate", "percent"].includes(metric.unit), minimum = Math.min(...values), maximum = Math.max(...values);
  const padding = Math.max((maximum - minimum) * 0.18, ratio ? 0.025 : 0.2);
  const lower = Math.max(0, minimum - padding), upper = ratio ? Math.min(1, maximum + padding) : maximum + padding;
  const height = width < 600 ? 232 : 292;
  const left = 54, right = width - 16, top = 18, bottom = height - 40;
  const x = (i: number) => left + i / Math.max(1, metric.history.length - 1) * (right - left);
  const y = (value: number) => bottom - (value - lower) / Math.max(0.001, upper - lower) * (bottom - top);
  const path = metric.history.map((point, index) => point.value === null ? "" : `${index === 0 || metric.history[index - 1].value === null ? "M" : "L"}${x(index)},${y(point.value)}`).join(" ");
  const index = selected !== null && selected < metric.history.length ? selected : metric.history.length - 1, point = metric.history[index], context = points[index];
  return <div className="match-trend-chart" ref={ref}>
    <svg viewBox={`0 0 ${width} ${height}`} role="group" aria-label={`${metric.label}의 경기 진행에 따른 최근 30경기 집계 변화`}>
      {Array.from({ length: 5 }, (_, tick) => { const value = lower + (upper - lower) * tick / 4, py = y(value); return <g key={tick}><line x1={left} x2={right} y1={py} y2={py} stroke="#d6e1ef" strokeDasharray="4 4" /><text x={left - 8} y={py + 4} textAnchor="end" fill="#425b76" fontSize="11">{comparisonValue(value, metric.unit)}</text></g>; })}
      {baseline !== null && <g aria-label="기준 경기"><line x1={x(baseline)} x2={x(baseline)} y1={top} y2={bottom} stroke="#173e87" strokeWidth="2" strokeDasharray="6 4" /><text x={Math.max(left + 36, Math.min(right - 36, x(baseline)))} y={top + 12} textAnchor="middle" fill="#173e87" fontSize="12">기준 경기</text></g>}
      <path d={path} fill="none" stroke="#a8b8cd" strokeWidth="2" />
      {metric.history.slice(1).map((point, i) => {
        const previous = metric.history[i].value;
        if (point.value === null || previous === null) return null;
        const change = trendChangePresentation(point.value, previous, metric.unit, metric.direction);
        return <line key={i} x1={x(i)} x2={x(i + 1)} y1={y(previous)} y2={y(point.value)} stroke={change.color} strokeWidth="3" />;
      })}
      {metric.history.map((value, i) => value.value === null ? null : <g key={i} role="button" tabIndex={0} aria-label={`${i + 1}번째 경기 시점 ${comparisonValue(value.value, metric.unit)}`} aria-pressed={i === index} onClick={() => setSelected(i)} onFocus={() => setSelected(i)} onKeyDown={event => { if (["Enter", " "].includes(event.key)) { event.preventDefault(); setSelected(i); } }}>
        <circle cx={x(i)} cy={y(value.value)} r="12" fill="transparent" /><circle cx={x(i)} cy={y(value.value)} r={i === index ? 5.5 : 3} fill={trendChangePresentation(value.value, metric.history[i - 1]?.value ?? value.value, metric.unit, metric.direction).color} stroke={i === index ? "#173e87" : "none"} strokeWidth="1.5" pointerEvents="none" />
      </g>)}
      {[0, Math.floor((metric.history.length - 1) / 2), metric.history.length - 1].filter((n, i, all) => all.indexOf(n) === i).map(i => <text key={i} x={x(i)} y={height - 14} textAnchor={i === 0 ? "start" : i === metric.history.length - 1 ? "end" : "middle"} fontSize="12" fill="#425b76">{i === metric.history.length - 1 ? "최근 경기" : `${i + 1}번째 경기`}</text>)}
    </svg>
    <div className="trend-point-picker"><button type="button" aria-label="이전 경기 시점" disabled={index === 0} onClick={() => setSelected(index - 1)}>‹</button><select aria-label="최근 경기 추이 시점 선택" value={index} onChange={event => setSelected(Number(event.target.value))}>{points.map((point, i) => <option key={i} value={i}>{i + 1}번째 · {new Date(point.date).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })} · {pointResult(point)}</option>)}</select><button type="button" aria-label="다음 경기 시점" disabled={index === points.length - 1} onClick={() => setSelected(index + 1)}>›</button></div>
    {context && <div className="trend-point-detail" aria-live="polite"><div><strong>{comparisonValue(point.value, metric.unit)}</strong><span>{new Date(context.date).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })} · {pointResult(context)}</span></div><span>직전 {context.window_matches}경기 중 유효 기록 {point.observed_matches}경기</span></div>}
  </div>;
}

export function MatchTrendPanel({ analysis, loading, onSearch, onAsk, nickname = "" }: { analysis: AnalysisPayload | null; loading: boolean; onSearch: () => void; onAsk?: (message: string) => void; nickname?: string }) {
  const data = analysis?.match_trends;
  const [category, setCategory] = useState("overview"), [selection, setSelection] = useState("");
  const [baselineKey, setBaselineKey] = useState("");
  const baselineIndex = data?.points.findIndex(point => `${point.date}:${point.match_type}` === baselineKey) ?? -1;
  const baseline = baselineIndex > 0 ? baselineIndex : null;
  const canCompare = Boolean(data?.groups.some(group => group.metrics.some(metric => metric.history.some(point => point.match !== undefined))));
  const group = data?.groups.find(group => group.id === category && group.metrics.length) ?? data?.groups.find(group => group.metrics.length);
  const metric = group?.metrics.find(metric => metric.id === selection) ?? group?.metrics[0];
  const first = metric?.history.find(point => point.value !== null)?.value ?? null;
  const latest = metric?.history.at(-1)?.value ?? null;
  const gap = metric ? comparisonGap(latest, first, metric.unit) : null;
  const change = metric ? trendChangePresentation(latest, first, metric.unit, metric.direction) : null;
  return <section className="panel match-trend-panel"><div className="coaching-section-heading"><h2 className="section-title">경기 추이</h2><div className="button-row">{data && <ShareImageButton input={{kind: "comparison", nickname, period: sharePeriod(data.points.map(p => p.date)), matches: data.points.length, trends: data, baseline}} label={baseline === null ? "경기 추이 이미지 저장" : "전후 비교 이미지 저장"} />}{!data && <button type="button" className="btn" onClick={onSearch} disabled={loading}>{loading ? "불러오는 중…" : "경기 검색"}</button>}</div></div>
    {data && <><label className="trend-baseline-control">기준 경기<select aria-label="기준 경기" value={baseline === null ? "" : baselineKey} disabled={!canCompare} onChange={event => setBaselineKey(event.target.value)}><option value="">기준 경기 선택 안 함</option>{data.points.slice(1).map((point, i) => <option key={`${point.date}:${point.match_type}`} value={`${point.date}:${point.match_type}`}>{i + 2}번째 · {new Date(point.date).toLocaleString("ko-KR", {month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"})} · {pointResult(point)}</option>)}</select></label>
      {!canCompare && <p>기준 경기 비교에 필요한 기록이 부족합니다.</p>}
      {baseline !== null && <small className="trend-baseline-scope">선택한 경기부터 변경 후 · 그래프는 최근 30경기 집계, 전후 비교는 표시된 경기의 실제 기록</small>}
      <ChangeHighlights data={data} onSelect={(group, metric) => { setCategory(group); setSelection(metric); }} /><nav className="comparison-domain-nav" aria-label="최근 경기 추이 지표">{data.groups.filter(group => group.metrics.length).map(group => <button key={group.id} aria-pressed={category === group.id} onClick={() => { setCategory(group.id); setSelection(""); }}>{group.label}</button>)}</nav>
      {group && <label className="trend-metric-select">분석 지표<select aria-label="최근 경기 추이 분석 지표" value={metric?.id ?? ""} onChange={event => setSelection(event.target.value)}>{group.metrics.map(metric => <option key={metric.id} value={metric.id}>{metric.label}</option>)}</select></label>}
      {metric && <article className="trend-metric-card"><header><div><span>{metric.label}</span><strong>{comparisonValue(latest, metric.unit)}</strong></div>{gap && <div><span>첫 표시 시점 대비</span><b style={{ color: change?.color }}>{change?.label} {gap}</b></div>}</header><TrendChart metric={metric} points={data.points} baseline={baseline} />
        {onAsk && <button type="button" className="btn secondary" onClick={() => onAsk(
          `최근 경기 추이에서 ‘${group?.label}’의 ‘${metric.label}’ 변화${baseline === null ? "" : `를 기준 경기 ${baseline + 1}번째 전후로`} 설명해줘.`
        )}>{COACH_CHAT_NAME}에 이 지표 묻기</button>}
      </article>}
      <TrendBaselineComparison data={data} baseline={baseline} category={group?.id} />
    </>}
    {!data && !loading && analysis && <p>경기 추이를 표시할 기록이 없습니다.</p>}
  </section>;
}
