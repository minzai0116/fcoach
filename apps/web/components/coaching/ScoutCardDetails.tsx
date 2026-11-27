"use client";

import { useEffect, useId, useRef, useState } from "react";
import { requestApi } from "../../lib/apiClient";
import { priceText } from "../../lib/formatScoutPrice";
import { OfficialPlayerBadges } from "../player/OfficialPlayerBadges";
import { ScoutAbilityBreakdown, ScoutRating, type AbilitySummary } from "./ScoutAbilityBreakdown";
import styles from "./SquadScoutPanel.module.css";

export type FootProfile = { left_foot: number | null; right_foot: number | null; dominant_foot: "L" | "R" | null };
type Profile = FootProfile & { height_cm: number | null; weight_kg: number | null };
type ScoutTrait = { code: number | null; label: string; icon_url?: string | null };
export type ScoutCardAbility = {
  name: string; season_code: string; overall: number; salary: number;
  attributes: Record<string, number>; summary: AbilitySummary[]; profile?: Profile | null; positions?: Record<string, number>;
};
type Details = { ability: ScoutCardAbility; bp: string | null; gold_traits: ScoutTrait[]; adjusted?: boolean };

export function GoldTraits({ traits, relevant = [] }: { traits: ScoutTrait[]; relevant?: ScoutTrait[] }) {
  if (!traits.length) return null;
  return <ul className={styles.traits} aria-label="금색 특성">
    {traits.map(trait => <li key={trait.code} data-relevant={relevant.some(item => item.code === trait.code)}>
      {trait.icon_url && <img src={trait.icon_url} width="21" height="21" alt="" />}
      {trait.label}
    </li>)}
  </ul>;
}

export function CardFeet({ profile }: { profile?: FootProfile | null }) {
  if (!profile || (profile.left_foot == null && profile.right_foot == null)) return null;
  const foot = (side: "L" | "R", rating: number | null) => {
    const main = profile.dominant_foot === side;
    const label = profile.dominant_foot ? main ? "주발" : "약발" : "";
    return <span className={styles.foot} data-main={main}
      aria-label={`${side === "L" ? "왼발" : "오른발"} ${rating ?? "미확인"}${label ? `, ${label}` : ""}`}>
      <svg viewBox="0 0 22 26" width="15" height="18" aria-hidden="true">
        <g transform={side === "L" ? undefined : "translate(22) scale(-1 1)"} fill="currentColor">
          <path d="M8 1.5c3.9-.8 7.1 1.8 7.1 6.3 0 3.8-2.8 6.5-3.1 9.5H6.9C5.9 13.5 3 12 3 7.8 3 4.7 5.1 2.2 8 1.5Z" />
          <path d="M7.1 19.3h4.7l-.4 2.8a2.2 2.2 0 0 1-4.3-.7Z" />
        </g>
      </svg>
      <b>{rating ?? "—"}</b>{label && <small>{label}</small>}
    </span>;
  };
  return <span className={styles.feet} role="group" aria-label="왼발·오른발 수치">
    {foot("L", profile.left_foot)}{foot("R", profile.right_foot)}
  </span>;
}

export function CardProfile({ profile }: { profile?: Profile | null }) {
  if (!profile) return null;
  return <div className={styles.profile}>
    {profile.height_cm && <span>키 <b>{profile.height_cm} cm</b></span>}
    {profile.weight_kg && <span>몸무게 <b>{profile.weight_kg} kg</b></span>}
    <CardFeet profile={profile} />
  </div>;
}

export function ScoutCardDetailsButton({ spId, grade, name, data }: {
  spId: number; grade: number; name: string; data?: Details;
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  return <>
    <button ref={trigger} type="button" className={styles.cardDetailsButton} aria-haspopup="dialog" aria-label={name + " 카드 상세 보기"}
      onClick={() => setOpen(true)}>카드 상세 보기</button>
    {open && <ScoutCardDialog spId={spId} grade={grade} name={name} data={data} close={() => { setOpen(false); trigger.current?.focus(); }} />}
  </>;
}

function ScoutCardDialog({ spId, grade, name, data, close }: {
  spId: number; grade: number; name: string; data?: Details; close: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const title = useId();
  const [loaded, setLoaded] = useState<Details>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const details = data ?? loaded;

  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => { dialog?.close(); };
  }, []);

  useEffect(() => {
    if (data) return;
    let active = true;
    void requestApi<Details>("/scout-cards/" + spId + "?grade=" + grade)
      .then(value => { if (active) setLoaded(value); })
      .catch(failure => { if (active) setError(failure instanceof Error ? failure.message : "카드 상세를 불러오지 못했습니다."); });
    return () => { active = false; };
  }, [data, grade, retry, spId]);

  function closeDialog() {
    ref.current?.close();
    close();
  }

  const card = details?.ability;
  const seasonImage = card?.season_code
    ? "https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/" + card.season_code + ".png" : undefined;
  return <dialog ref={ref} aria-labelledby={title} className={styles.cardDialog}
    onCancel={event => { event.preventDefault(); closeDialog(); }}
    onClick={event => { if (event.target === event.currentTarget) closeDialog(); }}>
    <div className={styles.cardDialogInner}>
      <header className={styles.dialogHeader}>
        <div><h3 id={title}>{name}</h3>
          <OfficialPlayerBadges seasonImg={seasonImage} seasonName={card?.season_code} grade={grade} />
        </div>
        <button type="button" className={styles.dialogClose} aria-label="카드 상세 닫기" onClick={closeDialog}>×</button>
      </header>
      <div className={styles.cardDialogBody}>
        {card && details ? <>
          <div className={styles.dialogCardOverview}>
            <div><small>기준가</small><strong>{priceText(details.bp)}</strong></div>
            <div><small>OVR</small><ScoutRating value={card.overall} /></div>
            <div><small>급여</small><strong>{card.salary}</strong></div>
          </div>
          <CardProfile profile={card.profile} />
          <GoldTraits traits={details.gold_traits} />
          {card.positions && Object.keys(card.positions).length > 0 && <ul className={styles.dialogPositions} aria-label="포지션별 OVR">
            {Object.entries(card.positions).map(([role, rating]) => <li key={role}>{role} <ScoutRating value={rating} /></li>)}
          </ul>}
          <ScoutAbilityBreakdown summary={card.summary} attributes={card.attributes} focus={[]} />
          <p className={styles.note}>{details.adjusted ? "피드의 적응도·팀컬러 적용 능력치" : "선택한 강화 단계의 카드 능력치"} · FC온라인 데이터센터</p>
        </> : error ? <div role="alert">{error}
          <button type="button" className="btn secondary" onClick={() => { setError(""); setRetry(value => value + 1); }}>다시 조회</button>
        </div> : <p role="status">카드 상세를 불러오는 중입니다…</p>}
      </div>
    </div>
  </dialog>;
}
