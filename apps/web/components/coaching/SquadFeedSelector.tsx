"use client";

import { useEffect, useRef, useState } from "react";
import { requestApi } from "../../lib/apiClient";
import { revealSection } from "../../lib/revealSection";
import { analyticsError, trackEvent } from "../../lib/analytics";
import { feedNicknameKey, type SquadFeedList, type SquadFeedSnapshot, type SquadFeedSummary } from "../../types/squadFeed";
import { SquadFeedSettings } from "./SquadFeedSettings";

export function SquadFeedSelector({ nickname, selected, disabled, onChange, onLoadingChange }: {
  nickname: string; selected: SquadFeedSnapshot | null; disabled: boolean;
  onChange: (snapshot: SquadFeedSnapshot | null) => void; onLoadingChange: (loading: boolean) => void;
}) {
  const [items, setItems] = useState<SquadFeedSummary[]>([]);
  const [page, setPage] = useState(0);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [showAlternatives, setShowAlternatives] = useState(false);
  const showOptions = !selected || showAlternatives;
  const sequence = useRef(0);
  const preview = useRef<HTMLDivElement>(null);
  const previousFeed = useRef(selected?.feed_id);
  useEffect(() => () => { sequence.current += 1; onLoadingChange(false); }, [onLoadingChange]);
  useEffect(() => {
    const current = selected?.feed_id;
    const changed = current !== previousFeed.current;
    previousFeed.current = current;
    if (changed && current) return revealSection(preview.current);
  }, [selected?.feed_id]);

  async function run<T>(stage: "squad_feed_list" | "squad_feed_selection", load: () => Promise<T>, apply: (value: T) => Record<string, unknown>) {
    const request = ++sequence.current;
    setLoading(true); onLoadingChange(true); setError("");
    try {
      const value = await load();
      if (request === sequence.current) {
        const properties = apply(value);
        trackEvent(`${stage}_completed`, { screen: "search", properties });
      }
    } catch (error) {
      if (request === sequence.current) {
        setError(error instanceof Error ? error.message : "공개 피드를 불러오지 못했습니다.");
        trackEvent(`${stage}_failed`, { screen: "search", properties: analyticsError(error) });
      }
    }
    finally { if (request === sequence.current) { setLoading(false); onLoadingChange(false); } }
  }

  function loadPage(nextPage: number) {
    if (selected) setShowAlternatives(true);
    void run("squad_feed_list", () => requestApi<SquadFeedList>(`/squad-feeds?nickname=${encodeURIComponent(nickname.trim())}&page=${nextPage}`), result => {
      setItems(previous => nextPage === 1 ? result.items : [...new Map([...previous, ...result.items].map(item => [item.feed_id, item])).values()]);
      setPage(result.page); setMore(result.has_more);
      if (nextPage === 1 && !result.has_more && selected && !result.items.some(item => item.feed_id === selected.feed_id)) onChange(null);
      trackEvent(result.items.length ? "squad_feed_list_with_results" : "squad_feed_list_empty", {
        screen: "search", properties: { page: result.page, has_more: result.has_more },
      });
      return { page: result.page, result_count: result.items.length, has_more: result.has_more };
    });
  }

  function choose(feedId: string) {
    void run("squad_feed_selection", () => requestApi<SquadFeedSnapshot>(`/squad-feeds/${encodeURIComponent(feedId)}`), snapshot => {
      if (feedNicknameKey(snapshot.author) !== feedNicknameKey(nickname)) {
        throw Object.assign(new Error("피드 작성자가 입력한 감독명과 다릅니다. 목록을 다시 불러오세요."), { code: "author_mismatch" });
      }
      onChange(snapshot);
      setShowAlternatives(false);
      return { player_count: snapshot.players.length };
    });
  }

  return <section className="squad-feed-selector" aria-label="공개 피드 선택" aria-busy={loading}>
    <header className="feed-selector-heading"><div><h3>공개 피드 <small>{selected ? "연결됨" : "선택 사항"}</small></h3>{!selected && <p className="coaching-scope-note">저장한 스쿼드와 전술도 함께 분석해요.</p>}</div>
      <button className="btn secondary" type="button" disabled={disabled || loading || nickname.trim().length < 2} onClick={() => loadPage(1)}>{loading ? "불러오는 중…" : selected ? "다른 피드 찾기" : page ? "새로고침" : "공개 피드 찾기"}</button>
    </header>
    {error && <p className="notice error" role="alert">{error}</p>}
    {selected && <div ref={preview} className="feed-preview" aria-live="polite"><div className="coaching-section-heading"><strong>{selected.title}</strong><button className="btn secondary" type="button" disabled={disabled || loading} onClick={() => onChange(null)}>선택 해제</button></div>
      <details className="detail-block"><summary>피드 설정 보기</summary><SquadFeedSettings snapshot={selected} /></details>
    </div>}
    {showOptions && page > 0 && <p className="search-feedback" role="status">{items.length ? `공개 피드 ${items.length}개 · 사용할 피드를 선택하세요.` : more ? "이 페이지에는 일치하는 피드가 없습니다." : "공개 피드를 찾지 못했습니다. 스쿼드메이커에서 공개 여부와 감독명을 확인해 주세요."}</p>}
    {showOptions && page > 0 && !items.length && !more && <a href="https://fconline.nexon.com/SquadMaker/feed/my" target="_blank" rel="noopener noreferrer">공식 스쿼드메이커에서 공개 피드 확인하기</a>}
    {showOptions && items.length > 0 && <div className="feed-options">{items.map(item => <button key={item.feed_id} type="button" className="feed-option" disabled={disabled || loading || selected?.feed_id === item.feed_id} onClick={() => choose(item.feed_id)}>
      <span><strong>{item.title}</strong><small>{[item.formation, item.mode === 1 ? "1대1" : item.mode === 2 ? "감독 모드" : "", item.created_at?.slice(0, 10)].filter(Boolean).join(" · ")}</small></span><b>{selected?.feed_id === item.feed_id ? "연결됨" : "선택"}</b>
    </button>)}</div>}
    {showOptions && more && <button className="btn secondary" disabled={disabled || loading} type="button" onClick={() => loadPage(page + 1)}>피드 더 보기</button>}
  </section>;
}
