"use client";

import { useEffect, useState } from "react";
import { requestApi } from "../../lib/apiClient";
import { priceText } from "../../lib/formatScoutPrice";
import type { SquadPlayer } from "./ScoutSquadPitch";
import styles from "./ScoutSquadPitch.module.css";

export type SquadEdit = { action: "remove"; slot: string } |
  { action: "replace"; slot: string; sp_id: number; grade: number };
type Candidate = SquadPlayer & { disabled_reason?: string };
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
  const [results, setResults] = useState<Candidate[]>([]);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 15_000);
    let alive = true;
    setStatus("loading");
    void requestApi<{ candidates: Candidate[] }>("/scout-coach/squad-edit", {
      method: "POST", signal: controller.signal,
      body: JSON.stringify({ action: "search", slot, grade, conversation, query: search.query, dual_traits: dual }),
    }).then(reply => {
      if (!alive) return;
      setResults(reply.candidates);
      setStatus("ready");
    }).catch(reason => {
      if (!alive) return;
      setError(reason instanceof Error ? reason.message : "선수 검색에 실패했어요.");
      setStatus("error");
    }).finally(() => window.clearTimeout(timeout));
    return () => { alive = false; window.clearTimeout(timeout); controller.abort(); };
  }, [conversation, slot, grade, search, dual]);

  return <section className={styles.picker} aria-label={`${slot} 선수 검색`}>
    <div className={styles.pickerTitle}><h5>{slot} 선수 찾기</h5><button type="button" onClick={onClose}>닫기</button></div>
    <form className={styles.searchForm} onSubmit={event => {
      event.preventDefault();
      setSearch(current => ({ query: draft.trim(), sequence: current.sequence + 1 }));
    }}>
      <input aria-label="선수 이름 또는 클래스" placeholder="선수 이름 또는 클래스" value={draft}
        maxLength={64} onChange={event => setDraft(event.target.value)} autoComplete="off" disabled={busy} />
      <button type="submit" disabled={busy}>검색</button>
    </form>
    <div className={styles.searchFilters}>
      <label>강화<select aria-label="검색 강화" value={grade} onChange={event => setGrade(Number(event.target.value))} disabled={busy}>
        {SQUAD_GRADES.map(value => <option key={value} value={value}>{value}강</option>)}
      </select></label>
      <label><input type="checkbox" checked={dual} onChange={event => setDual(event.target.checked)} disabled={busy} /> 2신특만</label>
    </div>
    {status === "loading" && <p role="status">선수와 시세를 확인하고 있어요.</p>}
    {status === "error" && <p role="alert">{error}</p>}
    {status === "ready" && (results.length ? <ul className={styles.candidates}>
      {results.map(card => <li key={card.sp_id}>
        <div className={styles.candidateTitle}><strong>{card.name}</strong><SquadCardMarks season={card.season} grade={card.grade} /></div>
        <small>{priceText(card.bp)} · 급여 {card.salary} · OVR {card.ovr}</small>
        {card.new_traits && <div className={styles.candidateTraits}>
          {card.new_traits.intrinsic.length > 0 && <span>고유 {card.new_traits.intrinsic.join(" · ")}</span>}
          {card.new_traits.additional && <span>장착 {card.new_traits.additional}</span>}
        </div>}
        <button type="button" disabled={busy || card.grade !== grade || Boolean(card.disabled_reason)} aria-label={`${card.name} ${card.grade}강 배치`}
          onClick={() => onEdit({ action: "replace", slot, sp_id: card.sp_id, grade: card.grade })}>
          {card.disabled_reason || "배치"}
        </button>
      </li>)}
    </ul> : <p role="status">이 강화와 조건에 맞는 카드를 찾지 못했어요.</p>)}
  </section>;
}
