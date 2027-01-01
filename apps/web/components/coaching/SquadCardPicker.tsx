"use client";

import { useEffect, useState } from "react";
import { requestApi } from "../../lib/apiClient";
import { priceText } from "../../lib/formatScoutPrice";
import type { SquadPlayer } from "./ScoutSquadPitch";
import { SquadSalaryBadge, SquadTraitMarks } from "./SquadPlayerMarks";
import styles from "./ScoutSquadPitch.module.css";

export type SquadEdit = { action: "remove"; slot: string } |
  { action: "replace"; slot: string; sp_id: number; grade: number };
type Candidate = SquadPlayer & { disabled_reason?: string };
type PoolFilters = { colors: { id: number; name: string }[]; features: { id: number; name: string }[];
  selected_color_id: number | null; feature_available: boolean };
export const SQUAD_GRADES = [8, 9, 10, 11] as const;

export function SquadCardMarks({ season, grade }: { season: string; grade: number }) {
  const [failed, setFailed] = useState("");
  const showClass = /^[a-z0-9_-]+$/i.test(season) && failed !== season;
  return <span className={styles.marks}>
    {showClass ? <img src={`https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/${season.toLowerCase()}.png`}
      alt={`${season} 클래스`} title={season} onError={() => setFailed(season)} />
      : <span className={styles.classText}>{season}</span>}
    <span className={styles.gradeMark} data-platinum={grade >= 11} role="img" aria-label={`${grade}강`} title={`${grade}강`}>{grade}</span>
  </span>;
}

export function SquadCardPicker({ conversation, slot, initialGrade, busy, onEdit, onClose }: {
  conversation: string; slot: string; initialGrade: number; busy: boolean;
  onEdit: (edit: SquadEdit) => void; onClose: () => void;
}) {
  const [draft, setDraft] = useState("");
  const [search, setSearch] = useState({ query: "", sequence: 0 });
  const [grade, setGrade] = useState(initialGrade);
  const [dual, setDual] = useState(false);
  const [pool, setPool] = useState({ color: 0, feature: 0, offset: 0 });
  const [filters, setFilters] = useState<PoolFilters | null>(null);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [results, setResults] = useState<Candidate[]>([]);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 15_000);
    let alive = true;
    setStatus("loading");
    void requestApi<{ candidates: Candidate[]; total: number; has_more: boolean; filters?: PoolFilters }>("/scout-coach/squad-edit", {
      method: "POST", signal: controller.signal,
      body: JSON.stringify({ action: "search", slot, grade, conversation, query: search.query, dual_traits: dual,
        color_id: pool.color || null, feature_color_id: pool.feature || null, offset: pool.offset, include_filters: !filters }),
    }).then(reply => {
      if (!alive) return;
      setResults(reply.candidates);
      setTotal(reply.total); setHasMore(reply.has_more);
      if (reply.filters) setFilters(reply.filters);
      setStatus("ready");
    }).catch(reason => {
      if (!alive) return;
      setError(reason instanceof Error ? reason.message : "선수 검색에 실패했어요.");
      setStatus("error");
    }).finally(() => window.clearTimeout(timeout));
    return () => { alive = false; window.clearTimeout(timeout); controller.abort(); };
  // 필터 목록은 첫 응답에서 한 번만 받고, 선택 변경 시 후보 페이지만 다시 조회합니다.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversation, slot, grade, search, dual, pool]);

  return <section className={styles.picker} aria-label={`${slot} 선수 검색`}>
    <div className={styles.pickerTitle}><h5>{slot} 선수 찾기</h5><button type="button" onClick={onClose}>닫기</button></div>
    <form className={styles.searchForm} onSubmit={event => {
      event.preventDefault();
      setPool(current => ({ ...current, offset: 0 }));
      setSearch(current => ({ query: draft.trim(), sequence: current.sequence + 1 }));
    }}>
      <input aria-label="선수 이름 또는 클래스" placeholder="선수 이름 또는 클래스" value={draft}
        maxLength={64} onChange={event => setDraft(event.target.value)} autoComplete="off" disabled={busy} />
      <button type="submit" disabled={busy}>검색</button>
    </form>
    <div className={styles.searchFilters}>
      <label>강화<select aria-label="검색 강화" value={grade} onChange={event => {
        setGrade(Number(event.target.value)); setPool(current => ({ ...current, offset: 0 }));
      }} disabled={busy}>
        {SQUAD_GRADES.map(value => <option key={value} value={value}>{value}강</option>)}
      </select></label>
      <label><input type="checkbox" checked={dual} onChange={event => {
        setDual(event.target.checked); setPool(current => ({ ...current, offset: 0 }));
      }} disabled={busy} /> 2신특만</label>
    </div>
    {filters && <div className={styles.poolFilters}>
      <label>소속 팀컬러<select aria-label="소속 팀컬러" value={pool.color} disabled={busy} onChange={event =>
        setPool({ color: Number(event.target.value), feature: 0, offset: 0 })}>
        <option value={0}>{filters.colors.find(color => color.id === filters.selected_color_id)?.name ?? "전체"} 기본 선수풀</option>
        {filters.colors.filter(color => color.id !== filters.selected_color_id).map(color =>
          <option key={color.id} value={color.id}>{color.name} 겸용</option>)}
      </select></label>
      <label>특성 팀컬러<select aria-label="특성 팀컬러" value={pool.feature} disabled={busy || !filters.feature_available}
        onChange={event => setPool(current => ({ ...current, feature: Number(event.target.value), offset: 0 }))}>
        <option value={0}>{filters.feature_available ? "전체" : "자격 자료 준비 중"}</option>
        {filters.features.map(color => <option key={color.id} value={color.id}>{color.name}</option>)}
      </select></label>
      {pool.feature > 0 && <small>해당 팀컬러 자격이 있는 카드예요. 효과 발동 인원은 별도로 맞춰야 해요.</small>}
    </div>}
    {status === "loading" && <p role="status">선수와 시세를 확인하고 있어요.</p>}
    {status === "error" && <p role="alert">{error}</p>}
    {status === "ready" && <p className={styles.poolCount}>조건에 맞는 선수풀 <b>{total.toLocaleString("ko-KR")}장</b></p>}
    {status === "ready" && (results.length ? <ul className={styles.candidates}>
      {results.map(card => <li key={card.sp_id}>
        <div className={styles.candidateTitle}><strong>{card.name}</strong><SquadCardMarks season={card.season} grade={card.grade} /></div>
        <small className={styles.candidateMeta}>{priceText(card.bp)} · <SquadSalaryBadge value={card.salary} /> · OVR {card.ovr}</small>
        <SquadTraitMarks player={card} />
        <button type="button" disabled={busy || card.grade !== grade || Boolean(card.disabled_reason)} aria-label={`${card.name} ${card.grade}강 배치`}
          onClick={() => onEdit({ action: "replace", slot, sp_id: card.sp_id, grade: card.grade })}>
          {card.disabled_reason || "배치"}
        </button>
      </li>)}
    </ul> : <p role="status">이 강화와 조건에 맞는 카드를 찾지 못했어요.</p>)}
    {status === "ready" && (pool.offset > 0 || hasMore) && <div className={styles.poolPages}>
      <button type="button" disabled={pool.offset === 0} onClick={() => setPool(current => ({ ...current, offset: Math.max(0, current.offset - 18) }))}>이전</button>
      <span>{Math.floor(pool.offset / 18) + 1} / {Math.ceil(total / 18)}</span>
      <button type="button" disabled={!hasMore || pool.offset >= 4986} onClick={() => setPool(current => ({ ...current, offset: current.offset + 18 }))}>다음</button>
    </div>}
  </section>;
}
