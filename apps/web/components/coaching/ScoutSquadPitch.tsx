"use client";

import { useId, useRef, useState, type CSSProperties } from "react";
import { priceText } from "../../lib/formatScoutPrice";
import { OfficialPlayerBadges } from "../player/OfficialPlayerBadges";
import { PlayerPortrait } from "../player/PlayerPortrait";
import styles from "./ScoutSquadPitch.module.css";

type Player = {
  position: string; sp_id: number; name: string; season: string; grade: number;
  bp: string; salary: number; ovr: number; locked: boolean;
  style_traits: string[]; style_stats: Array<{ label: string; value: number }>;
};

export type ScoutSquad = {
  formation: string; team: string; color_id: number | null; style: string;
  budget: string; salary_cap: number; total_bp: string; total_salary: number;
  average_ovr: number; checked_at: string; rows: Player[][];
};

const checkedTime = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "long", day: "numeric", hour: "numeric", minute: "2-digit",
});

function Lock({ open = false }: { open?: boolean }) {
  return <svg width="15" height="15" viewBox="0 0 20 20" fill="none" aria-hidden="true">
    <rect x="4.5" y="9" width="11" height="8" rx="2" stroke="currentColor" strokeWidth="1.5" />
    <path d={open ? "M7 9V6a3 3 0 0 1 6-.5" : "M7 9V6a3 3 0 1 1 6 0v3"} stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    <path d="M10 12v2" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
  </svg>;
}

export function ScoutSquadPitch({ squad, busy, onPin }: {
  squad: ScoutSquad; busy: boolean; onPin?: (position: string, locked: boolean) => void;
}) {
  const titleId = useId();
  const detailId = useId();
  const detailRef = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState(squad.rows[0][0].position);
  const players = squad.rows.flat();
  const player = players.find(item => item.position === position) ?? players[0];
  const lockedCount = players.filter(card => card.locked).length;

  function selectPlayer(slot: string) {
    setPosition(slot);
    if (window.matchMedia("(max-width: 760px)").matches)
      requestAnimationFrame(() => detailRef.current?.scrollIntoView({ block: "nearest" }));
  }

  return <section className={styles.squad} aria-labelledby={titleId}>
    <div className={styles.header}>
      <div>
        <div className={styles.context}>
          <span>{squad.formation}</span><span>{squad.style}</span>
          {squad.color_id !== null && <span>소속 11/11</span>}
        </div>
        <h3 id={titleId}>{squad.team} 선발 11명</h3>
      </div>
      <time dateTime={squad.checked_at}>시세 {checkedTime.format(new Date(squad.checked_at))} 기준</time>
    </div>
    <dl className={styles.totals}>
      <div><dt>선발 기준가 합계</dt><dd>{priceText(squad.total_bp)}</dd><span>예산 {priceText(squad.budget)}</span></div>
      <div><dt>총급여</dt><dd>{squad.total_salary}<span> / {squad.salary_cap}</span></dd></div>
      <div><dt>평균 기본 OVR</dt><dd>{squad.average_ovr.toFixed(1)}</dd></div>
    </dl>
    <div className={styles.workspace}>
      <div className={styles.field} role="group" aria-label={`${squad.formation} 포메이션 배치`}>
        <div className={styles.markings} aria-hidden="true">
          <i className={styles.halfway} /><i className={styles.circle} />
          <i className={styles.topBox} /><i className={styles.bottomBox} />
          <i className={styles.topGoal} /><i className={styles.bottomGoal} />
        </div>
        {squad.rows.map(row => <div className={styles.line} key={row[0].position}
          data-pair={row.length === 2 ? (["LM", "LAM"].includes(row[0].position) ? "wide" : "central") : undefined}
          style={{ "--positions": row.length } as CSSProperties}>
          {row.map(card => <button key={card.position} type="button" className={styles.player}
            aria-label={`${card.position} ${card.season} ${card.name} ${card.grade}강${card.locked ? " · 고정됨" : ""}`}
            aria-pressed={card.position === player.position} aria-controls={detailId}
            onClick={() => selectPlayer(card.position)}>
            <span className={styles.playerTop}><b>{card.position}</b><span>{card.ovr}</span></span>
            <span className={styles.avatar}>
              <PlayerPortrait player={{ sp_id: card.sp_id, face_img: "", action_img: "", fallback_img: "" }}
                alt="" className={styles.photo} actionFirst />
              {card.locked && <span className={styles.lock}><Lock /></span>}
            </span>
            <span className={styles.playerName} title={card.name}>{card.name}</span>
            <span className={styles.playerClass}><span>{card.season}</span><b>+{card.grade}</b></span>
          </button>)}
        </div>)}
      </div>
      <div className={styles.detail} id={detailId} ref={detailRef}>
        <div className={styles.detailHeading}>
          <div>
            <div className={styles.playerIdentity}>
              <span>{player.position} · {player.season}</span><OfficialPlayerBadges grade={player.grade} />
            </div>
            <h4>{player.name}</h4>
          </div>
          {onPin && <button type="button" className={styles.pinButton} disabled={busy}
            aria-pressed={player.locked} onClick={() => onPin(player.position, player.locked)}>
            <Lock open={!player.locked} />{player.locked ? "고정 해제" : "이 선수 고정"}
          </button>}
        </div>
        <div className={styles.cardData}>
          <span>기준가 <strong>{priceText(player.bp)}</strong></span>
          <span>급여 <strong>{player.salary}</strong></span>
          <span>기본 OVR <strong>{player.ovr}</strong></span>
        </div>
        {(player.style_traits.length > 0 || player.style_stats.length > 0) && <ul className={styles.styleData} aria-label="플레이스타일에 반영한 특성과 능력치">
          {player.style_traits.map(trait => <li key={trait}>{trait}</li>)}
          {player.style_stats.map(stat => <li key={stat.label}>{stat.label} <strong>{stat.value}</strong></li>)}
        </ul>}
        <div className={styles.detailFooter}>
          <a href={`https://fconline.nexon.com/DataCenter/PlayerInfo?n1Strong=${player.grade}&spid=${player.sp_id}`}
            target="_blank" rel="noreferrer">넥슨 데이터센터 ↗</a>
          {lockedCount > 0 && <span role="status">고정 {lockedCount}명 · 다음 추천에 유지</span>}
        </div>
      </div>
    </div>
  </section>;
}
