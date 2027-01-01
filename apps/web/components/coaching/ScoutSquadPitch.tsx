"use client";

import { useEffect, useId, useRef, useState, type CSSProperties } from "react";
import { priceText } from "../../lib/formatScoutPrice";
import { PlayerPortrait } from "../player/PlayerPortrait";
import { SQUAD_GRADES, SquadCardMarks, SquadCardPicker, type SquadEdit } from "./SquadCardPicker";
import { squadCardCost, squadCoreStats } from "../../lib/squadPresentation";
import { SquadPlayerAttributes } from "./SquadPlayerAttributes";
import { SquadSalaryBadge, SquadTraitMarks } from "./SquadPlayerMarks";
import styles from "./ScoutSquadPitch.module.css";

export type SquadPlayer = {
  position: string; sp_id: number; name: string; season: string; grade: number;
  bp: string; salary: number; ovr: number; locked: boolean;
  ranker_share?: number | null; ranker_card_share?: number | null; ranker_lineup_uses?: number;
  new_traits?: { intrinsic: string[]; additional: string | null;
    icons?: { code: number; label: string; icon_url?: string | null; source: "intrinsic" | "additional" }[] };
  style_stats: Array<{ label: string; value: number }>;
  attributes?: Record<string, number>;
};
type Slot = SquadPlayer | { position: string; sp_id?: never };
const hasPlayer = (slot: Slot): slot is SquadPlayer => Boolean(slot.sp_id);

export type ScoutSquad = {
  formation: string; team: string; budget: string; salary_cap: number; total_bp: string; total_salary: number;
  checked_at: string; rows: Slot[][];
  min_grade: number; max_grade: number;
  remaining_bp?: string; budget_utilization?: number; budget_note?: string;
  ranker_lineups?: number; ranker_budget_lineups?: number;
  allocation_basis?: "team_formation" | "formation" | "positions" | "default";
  trait_request?: {
    matched: number; total: number;
    slots: { position: string; name?: string | null; matched: boolean; requested: string[];
      match: "any" | "all"; available: string[] }[];
  } | null;
};

const allocationLabels = {
  team_formation: "같은 팀컬러·포메이션",
  formation: "같은 포메이션",
  positions: "비슷한 예산의 포지션별 배분",
  default: "포지션별 기본 예산 배분",
};
const ovrGroups = [
  { title: "공격", positions: new Set("ST CF LS RS LW RW LF RF".split(" ")) },
  { title: "미드", positions: new Set("CAM LAM RAM LM RM CM LCM RCM CDM LDM RDM".split(" ")) },
  { title: "수비", positions: new Set("LB RB LWB RWB CB LCB RCB SW".split(" ")) },
];
const checkedTime = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "long", day: "numeric", hour: "numeric", minute: "2-digit",
});
const portraitStorage = "fcoach:squad-portraits:v1";

async function portraitThumbnail(file: File) {
  if (!["image/png", "image/jpeg", "image/webp"].includes(file.type) || file.size > 5 * 1024 * 1024)
    throw new Error("5MB 이하의 PNG, JPG, WebP 이미지를 골라주세요.");
  const bitmap = await createImageBitmap(file);
  try {
    const canvas = document.createElement("canvas");
    const scale = Math.min(1, 192 / Math.max(bitmap.width, bitmap.height));
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    const context = canvas.getContext("2d");
    if (!context) throw new Error("이미지를 불러올 수 없어요.");
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/webp", .83);
  } finally {
    bitmap.close();
  }
}

function SquadPortrait({ card, mode, className }: { card: SquadPlayer; mode?: string; className: string }) {
  return <PlayerPortrait key={`${card.sp_id}:${mode === "face" ? "face" : Boolean(mode)}`}
    player={{ sp_id: card.sp_id, face_img: "", action_img: "", fallback_img: "" }}
    preferredImage={mode?.startsWith("data:image/") ? mode : undefined} alt=""
    className={className} actionFirst={mode !== "face"} />;
}

export function ScoutSquadPitch({ squad, busy, conversation, editError, onPin, onGrade, onEdit }: {
  squad: ScoutSquad; busy: boolean; conversation?: string | null; editError?: string;
  onPin?: (position: string, locked: boolean) => void;
  onGrade?: (strict: boolean) => void;
  onEdit?: (edit: SquadEdit) => Promise<boolean>;
}) {
  const titleId = useId();
  const detailId = useId();
  const detailRef = useRef<HTMLDivElement>(null);
  const pickerRef = useRef<HTMLDivElement>(null);
  const slots = squad.rows.flat();
  const players = slots.filter(hasPlayer);
  const [position, setPosition] = useState(slots[0].position);
  const [picker, setPicker] = useState(false);
  const [portraits, setPortraits] = useState<Record<string, string> | null>(null);
  const [portraitError, setPortraitError] = useState("");
  const [statsOpen, setStatsOpen] = useState(false);
  const selected = slots.find(item => item.position === position) ?? slots[0];
  const player = hasPlayer(selected) ? selected : null;
  const mode = player ? portraits?.[player.sp_id] : undefined;
  useEffect(() => { setStatsOpen(false); }, [player?.sp_id, player?.grade]);

  useEffect(() => {
    try { setPortraits(JSON.parse(window.localStorage.getItem(portraitStorage) ?? "{}") ?? {}); }
    catch { setPortraits({}); }
  }, []);
  useEffect(() => {
    if (!portraits) return;
    try { window.localStorage.setItem(portraitStorage, JSON.stringify(portraits)); }
    catch { /* 기기 저장 공간이 부족하면 현재 화면에서 계속 표시합니다. */ }
  }, [portraits]);
  useEffect(() => {
    if (picker) pickerRef.current?.scrollIntoView({ block: "nearest" });
  }, [picker]);

  function selectSlot(slot: Slot) {
    setPosition(slot.position);
    setPicker(!hasPlayer(slot));
    setPortraitError("");
    if (hasPlayer(slot) && window.matchMedia("(max-width: 950px)").matches)
      requestAnimationFrame(() => detailRef.current?.scrollIntoView({ block: "nearest" }));
  }

  function choosePortrait(id: number, next?: string) {
    setPortraitError("");
    setPortraits(current => {
      const result = { ...current };
      if (next) result[id] = next;
      else delete result[id];
      return result;
    });
  }

  async function savePortrait(file: File, id: number) {
    try { choosePortrait(id, await portraitThumbnail(file)); }
    catch (error) { setPortraitError(error instanceof Error ? error.message : "이미지를 불러오지 못했어요."); }
  }

  async function applyEdit(edit: SquadEdit) {
    if (await onEdit?.(edit)) setPicker(edit.action === "remove");
  }

  return <section className={styles.squad} aria-labelledby={titleId}>
    <div className={styles.header}>
      <div>
        <span className={styles.formation}>{squad.formation}</span>
        <h3 id={titleId}>{squad.team} 선발 {players.length === 11 ? "11명" : `${players.length}/11명`}</h3>
      </div>
      <time dateTime={squad.checked_at}>시세 {checkedTime.format(new Date(squad.checked_at))} 기준</time>
    </div>
    <dl className={styles.totals}>
      <div><dt>선발 기준가 합계</dt><dd>{priceText(squad.total_bp)}</dd>
        <span>{squad.remaining_bp ? <>잔액 {priceText(squad.remaining_bp)} · {squad.budget_utilization}% 사용</> : <>예산 {priceText(squad.budget)}</>}</span>
      </div>
      <div><dt>총급여</dt><dd>{squad.total_salary}<span> / {squad.salary_cap}</span></dd></div>
    </dl>
    <dl className={styles.ovrGroups} aria-label="라인별 평균 OVR">
      {ovrGroups.map(group => {
        const line = players.filter(card => group.positions.has(card.position));
        return <div key={group.title}><dt>{group.title} 평균 OVR</dt>
          <dd>{line.length ? (line.reduce((sum, card) => sum + card.ovr, 0) / line.length).toFixed(1) : "—"}</dd></div>;
      })}
    </dl>
    {squad.trait_request && <section className={styles.requestedTraits} aria-label="요청 특성 결과">
      <strong>요청 특성 충족 {squad.trait_request.matched}/{squad.trait_request.total}자리</strong>
      <p>{Array.from(new Set(squad.trait_request.slots.map(slot => slot.requested.join(slot.match === "any" ? " 또는 " : " + ")))).join(" · ")}</p>
      {squad.trait_request.matched < squad.trait_request.total && <ul>
        {squad.trait_request.slots.filter(slot => !slot.matched).map(slot => <li key={slot.position}>
          <b>{slot.position} {slot.name ?? "빈 자리"}</b>
          {slot.available.length > 0 && <span>대안 · {slot.available.join(" + ")}</span>}
        </li>)}
      </ul>}
    </section>}
    <div className={styles.options}>
      {onGrade && <div className={styles.gradeControls} role="group" aria-label="선발 강화 범위">
        <button type="button" disabled={busy || squad.min_grade === 11}
          aria-pressed={squad.min_grade === 11} onClick={() => onGrade(true)}>전원 11강</button>
        <button type="button" disabled={busy || (squad.min_grade === 8 && squad.max_grade === 11)}
          aria-pressed={squad.min_grade === 8 && squad.max_grade === 11} onClick={() => onGrade(false)}>8~11강 허용</button>
      </div>}
      {squad.budget_note && <span className={styles.budgetNote}>{squad.budget_note}</span>}
      {(squad.allocation_basis || !!squad.ranker_budget_lineups) && <span className={styles.budgetNote}>
        {squad.allocation_basis ? allocationLabels[squad.allocation_basis] : "포지션별 예산 배분"}
        {!!squad.ranker_budget_lineups && <> · 랭커 {squad.ranker_budget_lineups}팀 참고</>}
      </span>}
    </div>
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
            data-empty={!hasPlayer(card)} aria-label={hasPlayer(card)
              ? `${card.position} ${card.season} ${card.name} ${card.grade}강${card.locked ? " · 고정됨" : ""}`
              : `${card.position} 선수 추가`}
            aria-pressed={card.position === selected.position} aria-controls={detailId} onClick={() => selectSlot(card)}>
            <span className={styles.playerTop}><b>{card.position}</b>{hasPlayer(card) && <span>{card.ovr}</span>}</span>
            {hasPlayer(card) ? <>
              <span className={styles.avatar}><SquadPortrait card={card} mode={portraits?.[card.sp_id]} className={styles.photo} />
                {card.locked && <span className={styles.lock} aria-hidden="true">
                  <svg width="12" height="12" viewBox="0 0 16 16" fill="none">
                    <rect x="3" y="7" width="10" height="7" rx="1.5" stroke="currentColor" strokeWidth="1.5" />
                    <path d="M5 7V5a3 3 0 0 1 6 0v2" stroke="currentColor" strokeWidth="1.5" />
                  </svg>
                </span>}</span>
              <span className={styles.playerName} title={card.name}>{card.name}</span>
              <SquadCardMarks season={card.season} grade={card.grade} />
              <SquadTraitMarks player={card} />
              <span className={styles.pitchCost}>{squadCardCost(card.bp)} <SquadSalaryBadge value={card.salary} /></span>
            </> : <><span className={styles.emptyIcon} aria-hidden="true">+</span><span className={styles.playerName}>선수 추가</span></>}
          </button>)}
        </div>)}
      </div>
      <div className={styles.detail} id={detailId} ref={detailRef}>
        {editError && <p className={styles.editError} role="alert">{editError}</p>}
        {player ? <>
          <div className={styles.profile}>
            <SquadPortrait card={player} mode={mode} className={styles.detailPhoto} />
            <div>
              <div className={styles.playerIdentity}><span>{player.position}</span><SquadCardMarks season={player.season} grade={player.grade} /></div>
              <h4>{player.name}</h4>
            </div>
          </div>
          <dl className={styles.cardData}>
            <div><dt>기준가</dt><dd>{priceText(player.bp)}</dd></div>
            <div><dt>급여</dt><dd><SquadSalaryBadge value={player.salary} /></dd></div>
            <div><dt>OVR</dt><dd>{player.ovr}</dd></div>
          </dl>
          <dl className={styles.coreStats} aria-label="포지션 핵심 능력치">{squadCoreStats(player).map(stat =>
            <div key={stat.label}><dt>{stat.label}</dt><dd>{stat.value}</dd></div>)}</dl>
          {player.new_traits && (player.new_traits.intrinsic.length > 0 || player.new_traits.additional) && <div className={styles.traits}>
            <h5>신규 특성</h5>
            <dl>
              {player.new_traits.intrinsic.length > 0 && <div><dt>고유</dt><dd><SquadTraitMarks player={player} source="고유" /></dd></div>}
              {player.new_traits.additional && <div><dt>장착 추천</dt><dd><SquadTraitMarks player={player} source="장착 추천" /></dd></div>}
            </dl>
          </div>}
          {onEdit && <div className={styles.actions}>
            <button type="button" className={styles.primary} disabled={busy} onClick={() => setPicker(true)}>선수 교체</button>
            <label>강화
              <select aria-label="선수 강화" value={player.grade} disabled={busy} onChange={event => void applyEdit({
                action: "replace", slot: player.position, sp_id: player.sp_id, grade: Number(event.target.value),
              })}>
                {SQUAD_GRADES.map(value => <option key={value} value={value}>{value}강</option>)}
              </select>
            </label>
            {onPin && <button type="button" disabled={busy} aria-pressed={player.locked}
              onClick={() => onPin(player.position, player.locked)}>{player.locked ? "고정 해제" : "선수 고정"}</button>}
            <button type="button" className={styles.remove} disabled={busy}
              onClick={() => void applyEdit({ action: "remove", slot: player.position })}>선수 빼기</button>
          </div>}
          <details className={styles.extra} key={`portrait-${player.sp_id}`}>
            <summary>미니 페이스온 변경</summary>
            <div className={styles.portraitOptions} role="group" aria-label="미니 페이스온">
              <button type="button" aria-pressed={!mode} onClick={() => choosePortrait(player.sp_id)}>액션샷</button>
              <button type="button" aria-pressed={mode === "face"} onClick={() => choosePortrait(player.sp_id, "face")}>기본 얼굴</button>
              <label className={styles.fileButton}>이미지 올리기<input type="file" accept="image/png,image/jpeg,image/webp"
                aria-label="미니 페이스온 이미지 올리기" onChange={event => {
                  const file = event.currentTarget.files?.[0];
                  if (file) void savePortrait(file, player.sp_id);
                  event.currentTarget.value = "";
                }} /></label>
            </div>
            {portraitError && <p role="alert">{portraitError}</p>}
            <p>이 브라우저에 저장돼요.</p>
          </details>
          <details className={styles.extra} key={`stats-${player.sp_id}-${player.grade}`}
            onToggle={event => setStatsOpen(event.currentTarget.open)}>
            <summary>전체 능력치 · 랭커 기록</summary>
            {statsOpen && <SquadPlayerAttributes key={`${player.sp_id}-${player.grade}`} player={player} />}
            {player.ranker_share != null && <p>상위 1,000위 포지션별 사용 {player.ranker_share}%</p>}
            {player.ranker_share == null && player.ranker_card_share != null && <p>같은 클래스의 포지션별 사용 {player.ranker_card_share}% · 강화 전체 합산</p>}
            {!!player.ranker_lineup_uses && <p>랭커 {squad.ranker_lineups}팀 중 {player.ranker_lineup_uses}팀이 같은 시즌·강화 사용</p>}
            <a href={`https://fconline.nexon.com/DataCenter/PlayerInfo?n1Strong=${player.grade}&spid=${player.sp_id}`}
              target="_blank" rel="noreferrer">넥슨 데이터센터 ↗</a>
          </details>
        </> : <div className={styles.emptyDetail}><h4>{selected.position} 빈 자리</h4>
          {onEdit && <button type="button" className={styles.primary} onClick={() => setPicker(true)}>선수 추가</button>}
        </div>}
        {picker && conversation && onEdit && <div ref={pickerRef}>
          <SquadCardPicker key={selected.position} conversation={conversation} slot={selected.position}
            initialGrade={player?.grade ?? squad.min_grade} busy={busy} onEdit={edit => void applyEdit(edit)} onClose={() => setPicker(false)} />
        </div>}
      </div>
    </div>
  </section>;
}
