"use client";

import { useState, type ReactNode } from "react";
import type { PositionCoaching } from "../../types/coaching";
import type { PlayerReportEntry, PlayStyle } from "../../types/analysis";
import type { RankerCoaching } from "../../types/comparison";
import type { MetricGroup, RankerBenchmark } from "../../types/comparison";
import { PlayerComparisonPanel } from "./PlayerComparisonPanel";
import { AllMetricsCoachingPanel } from "./AllMetricsCoachingPanel";
import { PlayerPitch } from "./PlayerPitch";
import { SquadFeedSettings } from "./SquadFeedSettings";
import { FeedPlanCard } from "./FeedPlanCard";
import { TeamTierSummary } from "./TeamTierSummary";
import { TeamPlayStyle } from "./TeamPlayStyle";
import { SquadScoutPanel } from "./SquadScoutPanel";

type PositionCoachingPanelProps = {
  nickname?: string;
  ouid?: string;
  playStyle?: PlayStyle;
  scoutCoachAnalysis?: string;
  onOpenScoutCoach?: (context: string, message: string) => void;
  section: "team" | "players";
  rankerCoaching?: RankerCoaching;
  comparisonGroups?: MetricGroup[];
  benchmark?: RankerBenchmark;
  coaching?: PositionCoaching | null;
  reportPlayers?: PlayerReportEntry[];
  renderReport?: () => ReactNode;
  renderOverview?: () => ReactNode;
  initialView?: "report";
};

export function PositionCoachingPanel({ section, coaching, reportPlayers, renderReport, renderOverview, rankerCoaching, comparisonGroups, benchmark, nickname, ouid, playStyle, scoutCoachAnalysis, onOpenScoutCoach, initialView }: PositionCoachingPanelProps) {
  const [view, setView] = useState(initialView ?? (section === "team" ? "overview" : "players"));
  const scoutEnabled = process.env.NEXT_PUBLIC_ENABLE_SQUAD_SCOUT === "1";
  const title = section === "team" ? "팀 분석" : "선수 분석";
  if (!coaching) return <article className="panel screen-empty">
    <h2 className="section-title">{title}</h2>
    <p>이번 분석에서 표시할 기록을 불러오지 못했어요.</p>
  </article>;
  const views = section === "team"
    ? [["overview", "요약"], ["team", "세부 지표"], ["tactics", "저장된 전술"]]
    : [["players", "포메이션"], ["compare", "선수 비교"], ...(renderReport ? [["report", "선수 성과"]] : []),
      ...(scoutEnabled ? [["scout", "스쿼드 보강"]] : [])];
  const feed = coaching.squad_feed?.status === "available" ? coaching.squad_feed : undefined;
  const heading = <>
    <div className="analysis-heading"><h2 className="section-title">{title}</h2></div>
    <nav className="analysis-section-nav" aria-label={section === "team" ? "팀 분석 보기" : "선수 분석 보기"}>{views.map(([key, label]) => <button key={key} type="button" aria-pressed={view === key} onClick={() => setView(key)}><strong>{label}</strong></button>)}</nav>
  </>;
  return <article className="panel position-coaching-panel" data-view={view}>
    {section === "team" ? <header className="team-analysis-header"><div>{heading}</div>
      {ouid ? <TeamTierSummary ouid={ouid} playStyle={playStyle} /> : playStyle && <TeamPlayStyle style={playStyle} />}
    </header> : heading}
    <div className="analysis-view-body">
    {view === "overview" && renderOverview?.()}
    {view === "players" && <PlayerPitch coaching={coaching} reportPlayers={reportPlayers} nickname={nickname} />}
    {view === "compare" && <PlayerComparisonPanel players={coaching.players} reports={reportPlayers} feed={feed} />}
    {view === "team" && <AllMetricsCoachingPanel coaching={coaching} comparisonGroups={comparisonGroups} benchmark={benchmark} rankerCoaching={rankerCoaching} />}
    {view === "report" && renderReport?.()}
    {view === "scout" && (feed ? <SquadScoutPanel key={feed.snapshot.feed_id} feed={feed} players={coaching.players}
      coachAnalysis={scoutCoachAnalysis} onOpenCoach={onOpenScoutCoach} />
      : <p className="notice">경기 검색에서 공개 피드를 연결하고 분석을 시작하면 선수 능력치와 시세를 볼 수 있습니다.</p>)}
    {view === "tactics" && (feed ? <section className="team-tactics-view"><div className="coaching-section-heading"><h4>{feed.snapshot.title}</h4><span className="coaching-badge">{feed.snapshot.formation}</span></div>
      {(feed.mode_status !== "matched" || feed.author_status !== "matched") && <p className="notice warn">피드 작성자 또는 경기 모드가 달라 설정을 코칭에 연결하지 않았습니다.</p>}
      {feed.team_plans?.map(plan => <FeedPlanCard key={plan.id} plan={plan} />)}
      <h5>저장된 팀 전술</h5><SquadFeedSettings snapshot={feed.snapshot} teamOnly />
      <a href={feed.snapshot.source_url} target="_blank" rel="noreferrer">공식 피드 확인 ↗</a>
    </section> : <p className="notice">경기 검색에서 공개 피드를 연결하면 팀 전술을 확인할 수 있습니다.</p>)}
    </div>
  </article>;
}
