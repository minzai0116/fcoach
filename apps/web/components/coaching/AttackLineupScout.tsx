"use client";

import { Fragment, useEffect, useRef, useState, type FormEvent } from "react";
import { priceText } from "../../lib/formatScoutPrice";
import { requestApi } from "../../lib/apiClient";
import { revealSection } from "../../lib/revealSection";
import { OfficialPlayerBadges } from "../player/OfficialPlayerBadges";
import { CardFeet, ScoutCardDetailsButton, type FootProfile } from "./ScoutCardDetails";
import styles from "./SquadScoutPanel.module.css";

type TeamColor = { id: number; name: string };
type Focus = "both" | "speed" | "hearts";
type Trait = { code: number; label: string; icon_url?: string | null };
type SelectableTrait = Trait & { can_equip: boolean };
type IntrinsicTrait = Trait & { is_gold: boolean };
type Player = {
  sp_id: number; name: string; season_code: string; bp: string; salary: number; grade: number;
  slot: string; registered_position: string; overall: number; intrinsic_traits: number[]; additional_trait: number | null; trait_origin_unverified?: boolean;
  ranker_pick?: { percent: number; position: string | null; grade_specific: boolean } | null;
  ranker_appearances?: { date: string; appearances: number } | null;
  feet?: FootProfile | null;
  role_stats?: Record<string, number>;
};
type Lineup = TeamColor & {
  total_bp: string; total_salary: number; total_overall: number; covered: number; dual: number;
  speed_count: number; hearts_count: number; players: Player[];
  registered_slots?: number; lowest_overall?: number;
  trait_counts?: Record<string, number>;
  weak_slot_upgrade?: { player: Player; total_bp: string; dual: number };
  uses_gold_fallback?: boolean;
  budget_upgrade?: { previous_bp: string; previous_total_overall: number; previous_lowest_overall: number };
};
export type AttackResult = {
  lineups: Lineup[];
  value_lineups?: Lineup[];
  checked: (TeamColor & { status: "matched" | "no_lineup" | "unavailable"; cards?: number; limit_reached?: boolean })[];
  budget_bp: string | null; grade: number; max_grade?: number; focus: Focus; formation?: string; slot_count?: number;
  traits?: Trait[]; preferred_trait?: number | null;
  pick_scope?: { date: string; rank_from: number; rank_to: number; url: string; complete?: boolean } | null;
  team_scope?: "selected" | "daily" | "default" | "all";
  excluded_teams?: string[];
  budget_target_percent?: number;
  lowest_cost?: boolean;
  wing_min_weak_foot?: number; wing_dual_traits?: boolean; crossing?: boolean; wing_pair_only?: boolean;
  slot_traits?: Record<string, { codes: number[]; match: "any" | "all" }>;
  squad_budget_bp?: string; estimated_attack_budget?: boolean; price_checked_at?: string;
};

export type AttackSearch = { id: string; status: "searching" | "complete" | "failed"; checked: number; total: number | null;
  eta_seconds?: number; error?: string; result?: AttackResult };
export type AttackProgress = Pick<AttackSearch, "status" | "checked" | "total" | "eta_seconds">;

const searchPollInterval = 3000;
const waitForSearchPoll = () => new Promise(resolve => setTimeout(resolve, searchPollInterval));

export async function trackAttackSearch(id: string, update: (search: AttackProgress) => void, signal: AbortSignal) {
  while (!signal.aborted) {
    await waitForSearchPoll();
    if (signal.aborted) return;
    const state = await requestApi<AttackProgress | { status: "pending" }>(`/attack-scout/searches/${id}?tracking=true`,
      { cache: "no-store" }, { timeoutMs: 5000 }).catch(() => undefined);
    if (signal.aborted || state?.status === "complete" || state?.status === "failed") return;
    if (state?.status === "searching") update(state);
  }
}

export async function waitForAttackSearch(initial: AttackSearch, update: (search: AttackSearch) => void): Promise<AttackResult> {
  let search = initial;
  const deadline = Date.now() + 120_000;
  while (search.status === "searching") {
    if (Date.now() >= deadline) throw new Error("팀컬러 검색 시간이 길어지고 있어요. 잠시 뒤 다시 시도해 주세요.");
    update(search);
    await waitForSearchPoll();
    search = await requestApi<AttackSearch>("/attack-scout/searches/" + search.id);
  }
  if (!search.result) throw new Error(search.error ?? "전체 팀컬러 검색을 완료하지 못했습니다.");
  return search.result;
}

export function AttackSearchProgress({ search, allColors = true, startedAt }: {
  search?: AttackProgress; allColors?: boolean; startedAt?: number;
}) {
  const [mountedAt] = useState(() => Date.now());
  const [now, setNow] = useState(mountedAt);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const elapsed = Math.max(0, Math.floor((now - (startedAt ?? mountedAt)) / 1000));
  const total = search?.total;
  const checked = search?.checked ?? 0;
  const checking = !!total && checked < total;
  const percent = checking ? Math.floor(100 * checked / total) : 0;
  const label = checking ? `팀컬러 확인 ${checked}/${total}곳`
    : total ? "조합 마무리 · 랭커 기록 확인 중"
      : allColors ? "팀컬러와 시세 불러오는 중" : "인기 팀컬러 조회 중";
  let remaining = "";
  if (checking && search.eta_seconds !== undefined) {
    const low = Math.floor(search.eta_seconds * 0.75 / 5) * 5;
    const high = Math.max(5, Math.ceil((search.eta_seconds * 1.25 + 3) / 5) * 5);
    remaining = low > 0 ? `현재 속도로 약 ${low}~${high}초 남았어요.` : `현재 속도로 약 ${high}초 이내로 예상돼요.`;
  } else if (allColors && (!total || checking)) {
    remaining = "실시간 시세를 확인하면 30초 이상 걸릴 수 있어요.";
  }
  return <div className={styles.attackProgress}>
    <div className={styles.attackProgressHeading}>
      <strong role="status">{label}</strong>
      <span>{checking ? `${percent}% · ` : ""}{elapsed}초 경과</span>
    </div>
    {checking && checked > 0 ? <div className={styles.attackProgressTrack} role="progressbar" aria-label="팀컬러 검색 진행률"
      aria-valuenow={checked} aria-valuemax={total} aria-valuetext={`${checked}/${total}곳 확인`}>
      <div className={styles.attackProgressFill} style={{ width: `${percent}%` }} />
    </div> : <div className={styles.attackProgressTrack} aria-hidden="true"><span /></div>}
    {remaining && <small>{remaining}</small>}
  </div>;
}

const DEFAULT_TRAITS: Trait[] = [{ code: 63, label: "스피드스터" }, { code: 55, label: "2개의 심장" }];
const rateText = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 1 });
function budgetShare(bp: bigint, budget: bigint) {
  const tenths = bp * 1000n / budget;
  return bp > 0n && tenths === 0n ? "<0.1%" : `${rateText.format(Number(tenths) / 10)}%`;
}
const FORMATIONS = ["4-2-2-2", "4-1-2-3", "4-3-3", "4-2-1-3", "4-2-3-1", "4-2-2-1-1"];
const TWO_STRIKER_SLOT_ORDER: Readonly<Record<string, number>> = { LM: 0, LS: 1, RS: 2, RM: 3 };
const GRADE_OPTIONS = [
  { label: "8~11강", min: "8", max: "11" },
  { label: "8~10강", min: "8", max: "10" },
  { label: "11강만", min: "11", max: "11" },
] as const;

function AttackPlayerTraits({ player, selected, load }: { player: Player; selected: Trait[]; load: boolean }) {
  const [confirmed, setConfirmed] = useState<IntrinsicTrait[]>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!load) return;
    let cancelled = false;
    requestApi<{ traits: IntrinsicTrait[] }>(`/scout-cards/${player.sp_id}/intrinsic-traits?grade=${player.grade}`)
      .then(({ traits }) => { if (!cancelled) setConfirmed(traits); })
      .catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; };
  }, [load, player.sp_id, player.grade]);

  const selectedCodes = new Set(selected.map(trait => trait.code));
  const intrinsic = confirmed ?? selected.filter(trait => player.intrinsic_traits.includes(trait.code));
  const additional = selected.find(trait => trait.code === player.additional_trait);
  const primary = confirmed?.filter(trait => trait.is_gold || selectedCodes.has(trait.code)) ?? intrinsic;
  const other = confirmed?.filter(trait => !trait.is_gold && !selectedCodes.has(trait.code)) ?? [];
  return <div className={styles.attackTraits}>
    <ul className={styles.traits} aria-label="선수 특성">
      {primary.map(trait => <li key={trait.code}>
        {trait.icon_url && <img src={trait.icon_url} width="18" height="18" alt="" />}
        {trait.label} · 고유
      </li>)}
      {additional && !intrinsic.some(trait => trait.code === additional.code) && <li data-relevant="true">{additional.label} · 장착 추천</li>}
    </ul>
    {!!other.length && <details className={styles.attackOtherTraits}>
      <summary>다른 고유 특성 {other.length}개</summary>
      <ul>{other.map(trait => <li key={trait.code}>{trait.label}</li>)}</ul>
    </details>}
    {(failed || (confirmed === undefined && player.trait_origin_unverified)) && <small>고유 특성을 확인하지 못했어요.</small>}
  </div>;
}

const priceCheckedTime = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "long", day: "numeric", hour: "numeric", minute: "2-digit",
});

export function AttackLineupResults({ result, compact = false }: { result: AttackResult; compact?: boolean }) {
  const { lineups, checked } = result;
  const [opened, setOpened] = useState<ReadonlySet<string>>(() => new Set());
  const count = result.slot_count ?? 4;
  const wingPair = result.wing_pair_only;
  const budgetScope = wingPair ? "양쪽 윙" : "공격진";
  const budget = result.budget_bp;
  const budgetBp = budget ? BigInt(budget) : null;
  const unmatched = checked.filter(color => color.status === "no_lineup").length;
  const failed = checked.filter(color => color.status === "unavailable");
  const groups = [{ title: result.lowest_cost ? "합산 기준가 낮은 순" : result.team_scope === "all" ? "상위 조합" : "", rows: lineups }];
  const lineupKey = (lineup: Lineup) => `${lineup.id}:${lineup.players.map(player => `${player.sp_id}:${player.grade}`).join(",")}`;
  const shownLineups = new Set(result.crossing ? lineups.map(lineupKey) : []);
  const valueLineups = result.value_lineups?.filter(lineup => !shownLineups.has(lineupKey(lineup)));
  if (valueLineups?.length) groups.push({ title: "가성비 조합", rows: valueLineups });
  const traits = result.traits ?? DEFAULT_TRAITS;
  const formation = result.formation ?? FORMATIONS[0];
  const gradeRange = result.max_grade && result.max_grade !== result.grade ? `${result.grade}~${result.max_grade}강` : `${result.grade}강`;
  const budgetTarget = result.budget_target_percent;
  const slotRules = Object.entries(result.slot_traits ?? {});
  const positional = slotRules.length > 0;
  const ruleLabel = (rule: { codes: number[]; match: "any" | "all" }) =>
    rule.codes.map(code => traits.find(trait => trait.code === code)?.label).join(rule.match === "any" ? " 또는 " : " + ");
  const restrictions = [
    result.wing_min_weak_foot && `양쪽 윙 약발 ${result.wing_min_weak_foot} 이상`,
    result.wing_dual_traits && `양쪽 윙 각각 ${traits.map(trait => trait.label).join("·")} 동시 적용`,
  ].filter(Boolean).join(" · ");
  return <div className={styles.attackResults}>
    {(!compact || result.lowest_cost || !traits.length || !!restrictions || wingPair || positional) && <div className={styles.heading}>
      <h5>{wingPair ? "양쪽 윙이 맞는 팀컬러" : positional ? "포지션별 특성이 맞는 팀컬러" : "팀컬러별 공격진 추천"}</h5>
      <p>{wingPair ? "LW·RW 2명" : `${formation} · ${positional ? "비교 포지션" : "공격진"} ${count}명`} · {gradeRange} · {budget ? `합산 예산 ${priceText(budget)}` : "예산 제한 없이 검색"}</p>
    </div>}
    {result.price_checked_at && <p className={styles.note}>시세 확인 · <time dateTime={result.price_checked_at}>
      {priceCheckedTime.format(new Date(result.price_checked_at))}
    </time></p>}
    {positional && <p className={styles.note}>{slotRules.map(([slot, rule]) => `${slot} ${ruleLabel(rule)}`).join(" · ")}</p>}
    {!!restrictions && <p className={styles.note}>{restrictions}</p>}
    {result.squad_budget_bp && budget && <p className={styles.note}>
      구단가치 {priceText(result.squad_budget_bp)} 기준 · {result.estimated_attack_budget && "초기 "}{budgetScope} 예산 {priceText(budget)}
      {result.estimated_attack_budget && " · 다른 금액을 말하면 다시 비교할 수 있어요."}
    </p>}
    {!!lineups.length && <p className={styles.note}>{result.lowest_cost
      ? "조건을 모두 충족하는 팀마다 확인된 기준가로 가장 저렴한 조합을 골랐어요."
      : result.crossing
      ? wingPair ? "등록 포지션과 최저 OVR이 비슷한 조합은 양쪽 윙의 크로스를 비교했어요."
        : "공격진의 등록 포지션과 최저 OVR을 보고, 비슷한 조합은 양쪽 윙의 크로스와 원톱의 헤더를 비교했어요."
      : traits.length
      ? "요청한 특성 적용을 먼저 비교합니다. 같은 조건에서는 포지션이 맞는 선수, 등록 OVR과 예산 배분을 봅니다."
      : "등록 포지션이 맞는 자리 수와 조합에서 가장 낮은 OVR을 먼저 비교해, 한 자리가 약해지지 않도록 골랐어요."}</p>}
    {!result.lowest_cost && result.team_scope === "all" && !!lineups.length && !result.value_lineups?.length &&
      <p className={styles.note}>예산의 30% 이상을 쓰면서 {traits.length ? "특성과 능력치" : "등록 포지션과 능력치"} 조건을 충족하는 가성비 조합이 없어요.</p>}
    {groups.map(group => <Fragment key={group.title}>
      {!!group.rows.length && group.title && <h5 className={styles.attackGroupTitle}>{group.title}</h5>}
      {group.rows.map((lineup, index) => {
      const usedBp = BigInt(lineup.total_bp);
      const coverage = positional ? `특성 조건 ${slotRules.length}자리 충족 · 최저 OVR ${lineup.lowest_overall}`
        : result.wing_dual_traits ? `양쪽 윙 두 특성 · 최저 OVR ${lineup.lowest_overall}`
        : traits.length === 2 ? `두 특성 동시 ${lineup.dual}/${count}명`
        : traits.length === 1 ? `${traits[0].label} ${lineup.covered}/${count}명`
          : `등록 포지션 ${lineup.registered_slots}/${count}명 · 최저 OVR ${lineup.lowest_overall}`;
      const upgrade = lineup.weak_slot_upgrade;
      const budgetUpgrade = lineup.budget_upgrade;
      const original = upgrade && lineup.players.find(player => player.slot === upgrade.player.slot);
      const players = formation === "4-2-2-2" ? [...lineup.players].sort((left, right) =>
        (TWO_STRIKER_SLOT_ORDER[left.slot] ?? 4) - (TWO_STRIKER_SLOT_ORDER[right.slot] ?? 4)) : lineup.players;
      const initiallyOpen = index === 0 && group === groups[0];
      const lineupKey = `${group.title}:${lineup.id}`;
      return <details key={lineup.id} className={styles.attackTeam} open={initiallyOpen} onToggle={event => {
        if (event.currentTarget.open) setOpened(previous => previous.has(lineupKey) ? previous : new Set([...previous, lineupKey]));
      }}>
      <summary>
        <div className={styles.attackTeamName}><strong>{lineup.name}</strong><span>{coverage}</span></div>
        <div className={styles.attackTeamTotals}><span>{priceText(lineup.total_bp)}</span><span>급여 {lineup.total_salary}</span></div>
      </summary>
      <div className={styles.attackTeamBody}>
        {budgetBp !== null && <p className={styles.note}>예산 {budgetShare(usedBp, budgetBp)} 사용 · 잔여 {priceText(String(budgetBp - usedBp))}</p>}
        {result.squad_budget_bp && <p className={styles.note}>구단가치 기준 나머지 {11 - count}자리 몫 {priceText(String(BigInt(result.squad_budget_bp) - usedBp))}</p>}
        {budgetUpgrade && <p className={styles.note}><strong>예산 보강</strong> · {priceText(budgetUpgrade.previous_bp)} 조합 대비
          OVR 합계 {budgetUpgrade.previous_total_overall} → {lineup.total_overall}
          {lineup.lowest_overall !== budgetUpgrade.previous_lowest_overall && ` · 최저 OVR ${budgetUpgrade.previous_lowest_overall} → ${lineup.lowest_overall}`}</p>}
        {lineup.uses_gold_fallback && <p className={styles.note}>{budgetUpgrade
          ? "예산 보강에 11강 카드를 포함했어요." : "8~10강에서 부족한 자리를 11강으로 보완했어요."}</p>}
        {initiallyOpen && !budgetUpgrade && !!budgetTarget && budgetBp !== null && usedBp * 100n < budgetBp * BigInt(budgetTarget) &&
          <p className={styles.note}>조회한 카드 중 예산을 더 활용하면서 각 자리의 능력치를 유지하거나 높이는 보강안이 제한적이었어요.</p>}
        {!!traits.length && <p className={styles.note}>{traits.map(trait => `${trait.label} ${lineup.trait_counts?.[trait.code] ?? (trait.code === 63 ? lineup.speed_count : lineup.hearts_count)}명`).join(" · ")}</p>}
        {upgrade && original && <aside className={styles.attackUpgrade}>
          <div>
            <strong>{upgrade.player.slot} 보강안</strong>
            <p>{original.name} → {upgrade.player.name} {upgrade.player.grade}강 · OVR {original.overall} → {upgrade.player.overall}</p>
            <small>두 특성 동시 {lineup.dual}/{count} → {upgrade.dual}/{count}명 · 교체 후 {priceText(upgrade.total_bp)}</small>
          </div>
          <ScoutCardDetailsButton spId={upgrade.player.sp_id} grade={upgrade.player.grade} name={upgrade.player.name} />
        </aside>}
        <ul className={styles.attackPlayers} data-player-count={players.length}>
          {players.map(player => <li key={player.slot} className={styles.attackPlayerCard}>
            <div className={styles.attackPlayerHeader}>
              <div className={styles.attackPlayerIdentity}>
                <span className={styles.attackPosition}>{player.slot}</span>
                <strong>{player.name}</strong>
              </div>
              <OfficialPlayerBadges seasonImg={player.season_code ? `https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/${player.season_code}.png` : undefined} seasonName={player.season_code} grade={player.grade} />
            </div>
            <small>{player.registered_position} 등록 OVR {player.overall} · 급여 {player.salary}</small>
            <div className={styles.attackPlayerPrice}><strong>{priceText(player.bp)}</strong>
              {budgetBp !== null && <small>예산의 {budgetShare(BigInt(player.bp), budgetBp)}</small>}</div>
            <CardFeet profile={player.feet} />
            {player.role_stats && <small>{Object.entries(player.role_stats).map(([label, value]) => `${label} ${value}`).join(" · ")}</small>}
            {player.ranker_pick ? <small>랭커 픽률 <strong>{rateText.format(player.ranker_pick.percent)}%</strong> · {player.ranker_pick.position ?? "전체 포지션"}{player.ranker_pick.grade_specific && ` · ${player.grade}강`}</small>
              : player.ranker_appearances && player.ranker_appearances.appearances > 0
                ? <small>랭커 출전 <strong>{player.ranker_appearances.appearances.toLocaleString("ko-KR")}건</strong></small>
                : <small>{result.pick_scope?.complete ? "공개 픽률 목록에 없음" : "랭커 집계 확인 불가"}</small>}
            <AttackPlayerTraits key={`${player.sp_id}:${player.grade}`} player={player}
              selected={positional ? traits.filter(trait => result.slot_traits?.[player.slot]?.codes.includes(trait.code)) : traits}
              load={initiallyOpen || opened.has(lineupKey)} />
            <ScoutCardDetailsButton spId={player.sp_id} grade={player.grade} name={player.name} />
          </li>)}
        </ul>
        <div className={styles.attackHandoff}>
          <a href="https://fconline.nexon.com/SquadMaker" className="btn secondary" target="_blank" rel="noreferrer">공식 스쿼드메이커 열기 ↗</a>
        </div>
      </div>
      </details>;
    })}</Fragment>)}
    {!lineups.length && <p role="status">{budget === null ? "조회한 팀컬러에서 요청한 조건을 모두 충족하는 조합을 찾지 못했어요."
      : positional ? "포지션별 특성과 합산 예산을 모두 충족하는 조합을 찾지 못했어요."
      : restrictions
      ? `양쪽 윙 조건과 ${budgetScope} 예산을 모두 충족하는 조합을 찾지 못했어요. 예산이나 특성·약발 조건을 바꿔 다시 찾을 수 있어요.`
      : `조회한 후보에서 예산에 맞는 ${count}인 조합을 찾지 못했습니다.`}</p>}
    {!!lineups.length && <p className={styles.note}>데이터센터 시세 기준이에요. 실제 매물은 이적시장에서 확인할 수 있어요.</p>}
    <p className={styles.note}>{result.team_scope === "all" ? result.excluded_teams?.length ? "요청한 제외 팀을 뺀 공식 소속 팀컬러" : "공식 소속 팀컬러 전체" : result.team_scope === "daily" ? "데일리 차트 인기 팀컬러" : result.team_scope === "selected" ? "지정한 팀컬러" : "자동 선정 팀컬러"} {checked.length}곳 · 조합 {checked.length - unmatched - failed.length}곳 · 조건 불충족 {unmatched}곳{failed.length > 0 && ` · 조회 실패 ${failed.length}곳`}. 팀별 공개 검색 결과 기준입니다.</p>
    {!!result.excluded_teams?.length && <p className={styles.note}>조회 제외 · {result.excluded_teams.join(" · ")}</p>}
    {checked.some(color => color.limit_reached) && <p className={styles.note}>일부 팀컬러는 데이터센터의 검색당 200장 상한에 도달했어요.</p>}
    {!!failed.length && <details className={styles.note}><summary>조회 실패한 팀컬러</summary><p>{failed.map(color => color.name).join(" · ")}</p></details>}
    {result.pick_scope && <p className={styles.note}><a href={result.pick_scope.url} target="_blank" rel="noreferrer">랭커 픽률 집계</a> · 공식 1대1 {result.pick_scope.rank_from.toLocaleString("ko-KR")}~{result.pick_scope.rank_to.toLocaleString("ko-KR")}위 · {result.pick_scope.date}</p>}
  </div>;
}

function TraitOptions({ traits, excluded }: { traits: SelectableTrait[]; excluded?: number }) {
  return [true, false].map(canEquip => <optgroup key={String(canEquip)} label={canEquip ? "추가 장착 가능" : "카드 고유 특성"}>
    {traits.filter(trait => trait.can_equip === canEquip && trait.code !== excluded)
      .map(trait => <option key={trait.code} value={trait.code}>{trait.label}</option>)}
  </optgroup>);
}

export function AttackLineupScout({ active }: { active: boolean }) {
  const [formation, setFormation] = useState(FORMATIONS[0]);
  const [budget, setBudget] = useState("");
  const [grade, setGrade] = useState<(typeof GRADE_OPTIONS)[number]>(GRADE_OPTIONS[0]);
  const [firstTrait, setFirstTrait] = useState(63);
  const [secondTrait, setSecondTrait] = useState<number | null>(55);
  const [traits, setTraits] = useState<SelectableTrait[]>([]);
  const [traitsError, setTraitsError] = useState(false);
  const [traitsAttempt, setTraitsAttempt] = useState(0);
  const [allColors, setAllColors] = useState(true);
  const [search, setSearch] = useState<AttackProgress>();
  const [result, setResult] = useState<AttackResult>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const results = useRef<HTMLDivElement>(null);
  const progress = useRef<HTMLDivElement>(null);
  const shownResult = useRef<AttackResult | undefined>(undefined);

  useEffect(() => {
    if (!active || traits.length) return;
    let cancelled = false;
    setTraitsError(false);
    requestApi<{ traits: SelectableTrait[] }>("/attack-scout/traits", undefined, { timeoutMs: 10000 })
      .then(response => { if (!cancelled) setTraits(response.traits); })
      .catch(() => { if (!cancelled) setTraitsError(true); });
    return () => { cancelled = true; };
  }, [active, traits.length, traitsAttempt]);

  useEffect(() => {
    if (result === shownResult.current) return;
    shownResult.current = result;
    if (active && result) return revealSection(results.current, "start");
  }, [active, result]);

  useEffect(() => {
    if (active && busy) return revealSection(progress.current);
  }, [active, busy]);

  async function find(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const amount = budget.trim().replaceAll(",", "");
    if (!/^\d{1,12}$/.test(amount) || BigInt(amount) <= 0n) {
      setError("공격진 전체 구매 예산을 입력해주세요.");
      return;
    }
    setResult(undefined);
    setError("");
    setBusy(true);
    const tracker = new AbortController();
    try {
      const query = new URLSearchParams({ budget_bp: String(BigInt(amount) * 100_000_000n),
        grade: grade.min, max_grade: grade.max, formation });
      query.append("trait_code", String(firstTrait));
      if (secondTrait != null) query.append("trait_code", String(secondTrait));
      if (allColors) {
        query.set("all_colors", "true");
        const id = globalThis.crypto?.randomUUID?.().replaceAll("-", "");
        if (id) {
          query.set("tracking_id", id);
          void trackAttackSearch(id, setSearch, tracker.signal);
        }
      }
      const reply = await requestApi<AttackResult | AttackSearch>("/attack-scout/recommend?" + query, undefined, {timeoutMs: 115_000});
      tracker.abort();
      setResult("status" in reply ? await waitForAttackSearch(reply, setSearch) : reply);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "추천을 완료하지 못했습니다.");
    } finally {
      tracker.abort();
      setBusy(false);
      setSearch(undefined);
    }
  }

  return <section className={`${styles.panel} ${styles.attackPanel}`} aria-label="공격진 추천">
    <div className={styles.heading}>
      <h2>공격진 추천</h2>
    </div>
    <form className={styles.form} onSubmit={find}>
      <fieldset disabled={busy || !traits.length}>
        <label>포메이션<select value={formation} onChange={e => setFormation(e.target.value)}>
          {FORMATIONS.map(item => <option key={item}>{item}</option>)}
        </select></label>
        <label>공격진 예산 (억 BP)<input inputMode="numeric" placeholder="예: 1000" value={budget} onChange={e => setBudget(e.target.value)} required /></label>
        <label>강화 단계<select value={grade.label} onChange={e => setGrade(GRADE_OPTIONS[e.target.selectedIndex])}>
          {GRADE_OPTIONS.map(option => <option key={option.label}>{option.label}</option>)}
        </select></label>
        <label>첫 번째 특성<select value={firstTrait} onChange={e => {
          const code = Number(e.target.value);
          setFirstTrait(code);
          if (secondTrait === code) setSecondTrait(null);
        }}>
          <TraitOptions traits={traits} />
        </select></label>
        <label>두 번째 특성<select value={secondTrait ?? ""} onChange={e => setSecondTrait(e.target.value === "" ? null : Number(e.target.value))}>
          <option value="">선택 안 함</option>
          <TraitOptions traits={traits} excluded={firstTrait} />
        </select></label>
      <label>팀컬러 범위<select value={allColors ? "all" : "popular"} onChange={event => setAllColors(event.target.value === "all")}>
        <option value="all">전체 소속 팀컬러</option>
        <option value="popular">인기 팀컬러 6곳 · 빠른 조회</option>
      </select></label>
      </fieldset>
      <button type="submit" className="btn primary" disabled={busy || !traits.length}>{busy ? "조합 계산 중…" : "공격진 추천받기"}</button>
      {traitsError && <p role="status">특성 목록을 불러오지 못했어요. <button type="button" className="btn secondary" onClick={() => setTraitsAttempt(attempt => attempt + 1)}>다시 불러오기</button></p>}
      {busy && <div ref={progress}><AttackSearchProgress search={search} allColors={allColors} /></div>}
      {error && <p className="notice error" role="alert">{error}</p>}
    </form>
    {result && <div ref={results} className={styles.resultTarget}><AttackLineupResults result={result} /></div>}
  </section>;
}
