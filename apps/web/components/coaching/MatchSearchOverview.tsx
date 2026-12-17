"use client";

import { useEffect, useId, useState, type ReactNode } from "react";
import { requestApi } from "../../lib/apiClient";
import { matchScoreText } from "../../lib/footballDisplay";
import { MATCH_LABELS } from "../../lib/uiConstants";
import { currentTierLabel, type UserDivisions } from "../../lib/userDivisions";
import type { RecentMatchSummary, UserSearchResponse } from "../../types/analysis";
import styles from "./MatchSearchOverview.module.css";

export type MatchSearchResult = {
  user: UserSearchResponse;
  items: RecentMatchSummary[];
  sync_warning?: string | null;
};

const matchDate = new Intl.DateTimeFormat("ko-KR", { month: "numeric", day: "numeric", timeZone: "Asia/Seoul" });

export function MatchSearchOverview({ result, loadingMatches, busy, withFeed, feedSelector, onAnalyze, onCoach }: {
  result: MatchSearchResult;
  loadingMatches: boolean;
  busy: boolean;
  withFeed: boolean;
  feedSelector?: ReactNode;
  onAnalyze: () => void;
  onCoach?: () => void;
}) {
  const { user, items, sync_warning: warning } = result;
  const matchListId = useId();
  const [expanded, setExpanded] = useState(false);
  const mobileCount = Math.min(3, items.length);
  const hiddenCount = items.length - mobileCount;
  const [tier, setTier] = useState<UserDivisions["current"] | null>();
  useEffect(() => {
    let active = true;
    requestApi<UserDivisions>(`/users/divisions?ouid=${encodeURIComponent(user.ouid)}`).then(data => {
      if (active) setTier(data.current);
    }).catch(() => { if (active) setTier(null); });
    return () => { active = false; };
  }, [user.ouid]);
  return <section className={styles.overview} aria-label="구단주 조회 결과">
    <header className={styles.profile}>
      <div><small>조회한 구단주</small><h3>{user.nickname}</h3></div>
      {tier !== null && <div className={styles.tier}>
        {tier?.icon_url && <img src={tier.icon_url} width={34} height={34} alt="" decoding="async"
          onError={event => { event.currentTarget.hidden = true; }} />}
        <div><small>최근 공식경기 티어</small><strong>{tier === undefined ? "조회 중…" : currentTierLabel(tier)}</strong></div>
      </div>}
    </header>
    <div className={feedSelector ? styles.resultGrid : undefined}>
      <div className={styles.matches} aria-busy={loadingMatches}>
        <div className={styles.matchHeading}>
          <h4>최근 경기{items.length > 0 && <>
            <span className={styles.desktopCount}>{items.length}경기</span>
            <span className={styles.mobileCount}>{expanded ? items.length : mobileCount}경기</span>
          </>}</h4>
          {hiddenCount > 0 && <button type="button" className={styles.moreMatches} aria-controls={matchListId}
            aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {expanded ? "접기" : `${hiddenCount}경기 더 보기`}
          </button>}
        </div>
        {items.length > 0 ? <ul id={matchListId} data-expanded={expanded}>{items.map(match => {
          const result = match.match_end_type === 1 ? "몰수승" : match.match_end_type === 2 ? "몰수패" : match.result;
          const date = new Date(match.match_date);
          return <li key={match.match_id ?? `${match.match_date}:${match.opponent_nickname}`}>
            <span className={styles.outcome} data-result={result.slice(-1)}>{result}</span>
            <b className={styles.score}>{matchScoreText(match)}</b>
            <span className={styles.opponent}>{match.opponent_nickname}</span>
            <small>{match.match_type ? MATCH_LABELS[match.match_type] : "1대1"}</small>
            <time dateTime={match.match_date}>{Number.isNaN(date.getTime()) ? "—" : matchDate.format(date)}</time>
          </li>;
        })}</ul> : <p role="status">{loadingMatches ? "최근 경기를 불러오고 있어요." : "조회할 수 있는 최근 경기가 없어요."}</p>}
        {warning && <p role="status">{warning}</p>}
      </div>
      {feedSelector}
    </div>
    {items.length > 0 && <div>
      <div className={styles.actions}>
        <button type="button" className="btn" disabled={busy} onClick={onAnalyze}>{withFeed ? "선택한 피드로 경기 분석 보기" : "경기 분석 보기"}</button>
        {onCoach && <button type="button" className="btn secondary" disabled={busy} onClick={onCoach}>이 기록으로 COACH톡에 묻기</button>}
      </div>
      <p className={styles.scope}>공식경기·공식 친선 최근 최대 30경기를 사용해요.</p>
    </div>}
  </section>;
}
