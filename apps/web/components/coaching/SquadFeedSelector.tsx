"use client";

import { useEffect, useRef, useState } from "react";
import { requestApi } from "../../lib/apiClient";
import { analyticsError, trackEvent } from "../../lib/analytics";
import { feedNicknameKey, type SquadFeedList, type SquadFeedSnapshot, type SquadFeedSummary } from "../../types/squadFeed";
import { SquadFeedSettings } from "./SquadFeedSettings";

const PREVIEW_COUNT = 3;

export function SquadFeedSelector({ nickname, selected, disabled, onChange, onSelectingChange }: {
  nickname: string; selected: SquadFeedSnapshot | null; disabled: boolean;
  onChange: (snapshot: SquadFeedSnapshot | null) => void; onSelectingChange: (selecting: boolean) => void;
}) {
  const [items, setItems] = useState<SquadFeedSummary[]>([]);
  const [page, setPage] = useState(0);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [visible, setVisible] = useState(PREVIEW_COUNT);
  const [settingsFeed, setSettingsFeed] = useState<string>();
  const sequence = useRef(0);

  async function run<T>(stage: "squad_feed_list" | "squad_feed_selection", load: () => Promise<T>, apply: (value: T) => Record<string, unknown>) {
    const request = ++sequence.current;
    const selecting = stage === "squad_feed_selection";
    setLoading(true);
    setError("");
    if (selecting) onSelectingChange(true);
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
    finally {
      if (request === sequence.current) {
        setLoading(false);
        if (selecting) onSelectingChange(false);
      }
    }
  }

  function loadPage(nextPage: number) {
    void run("squad_feed_list", () => requestApi<SquadFeedList>(`/squad-feeds?nickname=${encodeURIComponent(nickname.trim())}&page=${nextPage}`), result => {
      setItems(previous => nextPage === 1 ? result.items : [...new Map([...previous, ...result.items].map(item => [item.feed_id, item])).values()]);
      setPage(result.page); setMore(result.has_more);
      setVisible(nextPage === 1 ? PREVIEW_COUNT : visible + PREVIEW_COUNT);
      if (nextPage === 1 && !result.has_more && selected && !result.items.some(item => item.feed_id === selected.feed_id)) onChange(null);
      trackEvent(result.items.length ? "squad_feed_list_with_results" : "squad_feed_list_empty", {
        screen: "search", properties: { page: result.page, has_more: result.has_more },
      });
      return { page: result.page, result_count: result.items.length, has_more: result.has_more };
    });
  }

  useEffect(() => {
    const start = setTimeout(() => loadPage(1), 0);
    return () => {
      clearTimeout(start);
      sequence.current += 1;
      onSelectingChange(false);
    };
  }, [nickname, onSelectingChange]);

  function choose(feedId: string) {
    void run("squad_feed_selection", () => requestApi<SquadFeedSnapshot>(`/squad-feeds/${encodeURIComponent(feedId)}`), snapshot => {
      if (feedNicknameKey(snapshot.author) !== feedNicknameKey(nickname)) {
        throw Object.assign(new Error("피드 작성자가 입력한 감독명과 다릅니다. 목록을 다시 불러오세요."), { code: "author_mismatch" });
      }
      onChange(snapshot);
      return { player_count: snapshot.players.length };
    });
  }

  return <section className="squad-feed-selector" aria-label="공개 피드 선택" aria-busy={loading}>
    <header className="feed-selector-heading">
      <h4>공개 스쿼드 피드 <small>선택 사항</small></h4>
      {selected && <button className="feed-text-button" type="button" disabled={disabled || loading} onClick={() => onChange(null)}>선택 해제</button>}
    </header>
    {loading && <p className="feed-status" role="status">{page === 0 ? "공개 피드를 불러오고 있어요." : "피드를 확인하고 있어요."}</p>}
    {error && <div className="feed-status" role="alert">{error}{page === 0 && <button type="button" className="feed-text-button"
      disabled={disabled || loading} onClick={() => loadPage(1)}>다시 불러오기</button>}</div>}
    {!loading && !error && page > 0 && !items.length && <p className="feed-status">{more ? "이 페이지에 일치하는 피드가 없어요." : "공개 피드가 없어요. 경기 기록으로 분석할 수 있어요."}</p>}
    {!loading && !error && page > 0 && !items.length && !more && <a className="feed-text-button" href="https://fconline.nexon.com/SquadMaker/feed/my" target="_blank" rel="noopener noreferrer">스쿼드메이커에서 공개 피드 확인</a>}
    {items.length > 0 && <div className="feed-options">{items.slice(0, visible).map(item => {
      const active = selected?.feed_id === item.feed_id;
      return <button key={item.feed_id} type="button" className="feed-option" aria-pressed={active} disabled={disabled || loading || active} onClick={() => choose(item.feed_id)}>
        <span><strong>{item.title}</strong><small>{[item.formation, item.mode === 1 ? "1대1" : item.mode === 2 ? "감독 모드" : "", item.created_at?.slice(0, 10)].filter(Boolean).join(" · ")}</small></span>
        <b>{active ? "선택됨" : "선택"}</b>
      </button>;
    })}</div>}
    {(selected || visible < items.length || more) && <div className="feed-selector-actions">
      {(visible < items.length || more) && <button className="feed-text-button" disabled={disabled || loading} type="button"
        onClick={() => visible < items.length ? setVisible(visible + PREVIEW_COUNT) : loadPage(page + 1)}>피드 더 보기</button>}
      {selected && <button className="feed-text-button" type="button" aria-expanded={settingsFeed === selected.feed_id}
        onClick={() => setSettingsFeed(settingsFeed === selected.feed_id ? undefined : selected.feed_id)}>선택한 피드 설정 보기</button>}
    </div>}
    {selected && settingsFeed === selected.feed_id && <div className="feed-preview"><SquadFeedSettings snapshot={selected} /></div>}
  </section>;
}
