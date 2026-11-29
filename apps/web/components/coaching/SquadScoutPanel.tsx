"use client";

import { useEffect, useId, useRef, useState } from "react";
import { priceText } from "../../lib/formatScoutPrice";
import { requestApi } from "../../lib/apiClient";
import { revealSection } from "../../lib/revealSection";
import { COACH_CHAT_NAME } from "../../lib/uiConstants";
import type { PositionPlayer } from "../../types/coaching";
import type { AvailableFeedCoaching, FeedFeature, FeedPlayer } from "../../types/squadFeed";
import { OfficialPlayerBadges } from "../player/OfficialPlayerBadges";
import styles from "./SquadScoutPanel.module.css";
import { ScoutAbilityBreakdown, ScoutRating, scoutFocusStats } from "./ScoutAbilityBreakdown";
import { CardProfile, GoldTraits, ScoutCardDetailsButton, type ScoutCardAbility } from "./ScoutCardDetails";

const priorities = {
  dribble: "돌파·드리블",
  pass: "패스·빌드업",
  shot: "슈팅·마무리",
  defence: "수비·경합",
  keeper: "골키퍼 선방",
} as const;
type Priority = keyof typeof priorities;
type Card = {
  sp_id: number;
  grade: number | null;
  ability: ScoutCardAbility | null;
  price: { bp: string | null } | null;
  adjusted: boolean;
  gold_traits: FeedFeature[];
};
type Change = { label: string; current: number; candidate: number; delta: number };
type Candidate = Card & {
  trait_alternative?: boolean;
  focus_stats: Change[];
  relevant_traits: FeedFeature[];
  tradeoffs: Change[];
  salary_delta: number;
  feature_changes: Array<{ name: string; level?: number; players: number; remaining: number; minimum: number | null }>;
  ranker_appearances: number | null;
};
export type Recommendation = {
  candidates: Candidate[]; search_partial: boolean; adjusted: boolean;
  missing_prices?: number;
  ranker_sample: { date: string; rank_from: string; rank_to: string } | null;
  budget_bp?: string | null;
  min_budget_bp?: string | null;
  auto_budget_bp?: string | null;
  auto_min_budget_bp?: string | null;
  grade_range?: [number, number];
  coach_context?: string;
  budget_eok?: string | null;
  keep_feature?: boolean;
  required_trait?: string | null;
};

const playerKey = (player: FeedPlayer) => `${player.sp_id}:${player.grade}:${player.position}`;
const cardKey = (card: Pick<Card, "sp_id" | "grade">) => `${card.sp_id}:${card.grade}`;
const deltaText = (value: number) => value > 0 ? `+${value}` : String(value);
const errorText = (error: unknown) => error instanceof Error ? error.message : "데이터센터 조회를 완료하지 못했습니다.";

const metricPriority: Partial<Record<string, Priority>> = {
  dribble: "dribble", pass: "pass", shot: "shot", finishing: "shot",
  tackle: "defence", block: "defence", aerial: "defence", ball_possession: "dribble",
};

function positionPriority(position: string | null): Priority {
  if (position === "GK") return "keeper";
  if (position && /^(LW|RW|LM|RM)$/.test(position)) return "dribble";
  if (position && /^(ST|LS|RS|CF|LF|RF)$/.test(position)) return "shot";
  if (position && /^(CB|LB|RB|LCB|RCB|LWB|RWB|SW)$/.test(position)) return "defence";
  return "pass";
}

function CandidateCard({ candidate, rank, onAsk }: { candidate: Candidate; rank: number; onAsk?: (message: string) => void }) {
  const card = candidate.ability!;
  const seasonImg = card.season_code ? `https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/${card.season_code}.png` : undefined;
  const strengths = candidate.focus_stats.filter(stat => stat.delta > 0).sort((a, b) => b.delta - a.delta).slice(0, 2);
  return <article className={styles.candidate}>
    <div className={styles.cardHeader}>
      <div><small>{rank}번 후보</small><h5>{card.name}</h5>{candidate.trait_alternative && <span className={styles.alternateTrait}>대체 특성 후보</span>}<OfficialPlayerBadges seasonImg={seasonImg} seasonName={card.season_code} grade={candidate.grade} /></div>
      <div><strong>{priceText(candidate.price?.bp)}</strong><small>급여 {card.salary} ({deltaText(candidate.salary_delta)})</small></div>
    </div>
    <CardProfile profile={card.profile} />
    <p className={styles.note}>추천 근거 · {[...strengths.map(stat => `${stat.label} ${deltaText(stat.delta)}`),
      ...candidate.relevant_traits.map(trait => trait.label)].join(" · ")}</p>
    <GoldTraits traits={candidate.gold_traits} relevant={candidate.relevant_traits} />
    <ul className={styles.deltas}>
      {[...candidate.focus_stats, ...candidate.tradeoffs].map(stat => <li key={stat.label}>
        <span>{stat.label}</span><span className={styles.deltaValues}><ScoutRating value={stat.current} /> → <ScoutRating value={stat.candidate} /></span>
        <strong data-tone={stat.delta > 0 ? "up" : stat.delta < 0 ? "down" : undefined}>{deltaText(stat.delta)}</strong>
      </li>)}
    </ul>
    {!!candidate.feature_changes.length && <p className={styles.warn}>{candidate.feature_changes.map(color => {
      const count = `${color.name} 적용 인원 ${color.players} → ${color.remaining}명`;
      return color.minimum != null && color.level != null
        ? `${count} · ${color.level}단계 ${color.remaining < color.minimum ? "요건 미달" : "요건 충족"} (최소 ${color.minimum}명)`
        : count;
    }).join(" / ")}</p>}
    {candidate.ranker_appearances != null && <small>공식 데일리 차트 · 같은 시즌·강화 {candidate.ranker_appearances}회 출전</small>}
    {(candidate.grade != null || onAsk) && <div className={styles.cardActions}>
      {candidate.grade != null && <ScoutCardDetailsButton spId={candidate.sp_id} grade={candidate.grade} name={card.name}
        data={{ ability: card, bp: candidate.price?.bp ?? null, gold_traits: candidate.gold_traits, adjusted: candidate.adjusted }} />}
      {onAsk && <button type="button" className="btn secondary" aria-label={`${COACH_CHAT_NAME}에 묻기 · ${rank}번 후보 ${card.name}`}
        onClick={() => onAsk(`${rank}번 후보 ${card.name}의 추천 이유를 알려줘.`)}>{COACH_CHAT_NAME}에 묻기</button>}
    </div>}
  </article>;
}

export function CandidateCards({ candidates, onAsk }: { candidates: Candidate[]; onAsk?: (message: string) => void }) {
  const [priceOrder, setPriceOrder] = useState(false);
  const [page, setPage] = useState(0);
  const cards = useRef<HTMLDivElement>(null);
  const id = useId();
  const ordered = candidates.map((candidate, index) => ({ candidate, rank: index + 1 }));
  if (priceOrder) ordered.sort((a, b) => {
    const difference = BigInt(a.candidate.price?.bp ?? "0") - BigInt(b.candidate.price?.bp ?? "0");
    return difference < 0n ? -1 : difference > 0n ? 1 : a.rank - b.rank;
  });
  function goTo(index: number) {
    const container = cards.current;
    if (!container || !(container.children[index] instanceof HTMLElement)) return;
    const left = container.children[index].offsetLeft;
    container.scrollTo({ left, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
  }
  return <>
    {candidates.length > 1 && <label className={styles.candidateOrder}>후보 정렬
      <select value={priceOrder ? "price" : "recommended"} onChange={event => {
        setPriceOrder(event.target.value === "price");
        cards.current?.scrollTo({ left: 0, behavior: "instant" });
        setPage(0);
      }}><option value="recommended">추천순</option><option value="price">낮은 가격순</option></select>
    </label>}
    <div className={styles.candidates} id={id} ref={cards} role="region" aria-label="교체 후보 카드" tabIndex={0}
      onScroll={({ currentTarget }) => {
        const children = Array.from(currentTarget.children) as HTMLElement[];
        const nearest = children.findIndex(child => child.offsetLeft >= currentTarget.scrollLeft - currentTarget.clientWidth / 2);
        setPage(nearest < 0 ? children.length - 1 : nearest);
      }}>
      {ordered.map(({ candidate, rank }) => <CandidateCard key={cardKey(candidate)} candidate={candidate} rank={rank} onAsk={onAsk} />)}
    </div>
    {candidates.length > 1 && <div className={styles.swipe}>
      <button type="button" aria-controls={id} aria-label="이전 후보" disabled={page === 0} onClick={() => goTo(page - 1)}>‹</button>
      <span>{page + 1} / {candidates.length} · 옆으로 밀어 보기</span>
      <button type="button" aria-controls={id} aria-label="다음 후보" disabled={page === candidates.length - 1} onClick={() => goTo(page + 1)}>›</button>
    </div>}
  </>;
}

export function canRelaxFeatureColor(result: Recommendation) {
  return result.keep_feature === true && !result.candidates.length && !result.search_partial && !result.missing_prices;
}

export function SquadScoutPanel({ feed, players, coachAnalysis, onOpenCoach }: {
  feed: AvailableFeedCoaching; players: PositionPlayer[]; coachAnalysis?: string;
  onOpenCoach?: (context: string, message: string) => void;
}) {
  const { snapshot } = feed;
  const starters = snapshot.players.filter(p => p.lineup_role === "starter");
  const roster = [...starters, ...snapshot.players.filter(p => p.lineup_role !== "starter")];
  const firstPlayer = starters[0] ?? roster[0];
  const [chosen, setChosen] = useState(firstPlayer ? playerKey(firstPlayer) : "");
  const [loadedCard, setLoadedCard] = useState<Card>();
  const [lookupError, setLookupError] = useState("");
  const [reload, setReload] = useState(0);
  const [budget, setBudget] = useState("");
  const [keepFeature, setKeepFeature] = useState(true);
  const [maxGrade, setMaxGrade] = useState("10");
  const [result, setResult] = useState<Recommendation | null>(null);
  const coachContext = result?.coach_context;
  const results = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (result) return revealSection(results.current, "start");
  }, [result]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const basePath = `/squad-feeds/${encodeURIComponent(snapshot.feed_id)}`;
  const selected = roster.find(p => playerKey(p) === chosen);
  const current = selected && loadedCard && cardKey(loadedCard) === cardKey(selected) ? loadedCard : undefined;
  const selectedId = selected?.sp_id;
  const selectedGrade = selected?.grade;
  const record = feed.author_status === "matched" && feed.mode_status === "matched"
    ? players.find(p => p.sp_id === selected?.sp_id && p.sp_grade === selected.grade && p.position_name === selected.position)
    : undefined;
  const evidence = record?.measurements.filter(m => m.status === "sufficient" && m.comparison?.status === "lower"
    && m.value !== null && metricPriority[m.metric]).sort((a, b) => (a.comparison?.gap_pp ?? 0) - (b.comparison?.gap_pp ?? 0))[0];
  const priority = (evidence && metricPriority[evidence.metric]) || positionPriority(selected?.position ?? null);
  const colors = snapshot.team_colors?.filter(c => c.category !== "enhance");
  const retryRecommendation = Boolean(result && (result.search_partial || result.missing_prices));

  useEffect(() => {
    if (!selectedId || !selectedGrade) return;
    let active = true;
    const query = new URLSearchParams({ sp_id: String(selectedId), grade: String(selectedGrade) });
    void requestApi<{ cards: Card[] }>(basePath + "/scout?" + query)
      .then(data => { if (active) setLoadedCard(data.cards[0]); })
      .catch(failure => { if (active) setLookupError(errorText(failure)); });
    return () => { active = false; };
  }, [basePath, selectedId, selectedGrade, reload]);

  function clearResult() {
    setResult(null);
    setError("");
  }

  async function recommend(preserveFeature: boolean) {
    if (!selected || !selected.position || busy) return;
    clearResult();
    const input = budget.trim().replaceAll(",", "");
    if (input && (!/^\d{1,12}(\.\d{1,8})?$/.test(input) || !/[1-9]/.test(input))) {
      setError("예산을 억 BP 단위의 양수로 입력해주세요. 예를 들어 2.5는 2억 5천만 BP입니다.");
      return;
    }
    setBusy(true);
    setKeepFeature(preserveFeature);
    const params = new URLSearchParams({ sp_id: String(selected.sp_id), position: selected.position,
      priority, keep_feature: String(preserveFeature), max_grade: maxGrade });
    if (input) {
      const [whole, fraction = ""] = input.split(".");
      params.set("budget_bp", (BigInt(whole) * 100000000n + BigInt(fraction.padEnd(8, "0"))).toString());
    }
    if (coachAnalysis) params.set("coach_analysis", coachAnalysis);
    try {
      setResult(await requestApi<Recommendation>(basePath + "/replacements?" + params, undefined, { timeoutMs: 90_000 }));
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setBusy(false);
    }
  }

  return <section className={styles.panel}>
    <header className={styles.heading}>
      <div><h4>스쿼드 보강</h4><p>{snapshot.title}</p></div>
    </header>
    {selected && <section className={styles.details} aria-label="선택한 선수의 능력치">
      <div className={styles.selectedHeader}>
        <label className={styles.playerSelect}>보강할 선수
          <select value={chosen} disabled={busy} onChange={event => {
            setChosen(event.target.value);
            setLookupError("");
            clearResult();
          }}>
            {roster.map(p => <option key={playerKey(p)} value={playerKey(p)}>
              {p.position ?? "포지션 미확인"} · {p.name}{p.grade ? ` +${p.grade}` : ""}{p.lineup_role === "substitute" ? " (후보)" : ""}
            </option>)}
          </select>
        </label>
        <div className={styles.overview}>
          <OfficialPlayerBadges seasonImg={selected.season_img} seasonName={selected.season_code} grade={selected.grade} />
          {current?.ability && <span>OVR <ScoutRating value={selected.overall ?? current.ability.overall} /> · 급여 {current.ability.salary}</span>}
          <div className={styles.price}><strong>{current ? priceText(current.price?.bp) : "시세 —"}</strong></div>
        </div>
      </div>
      <CardProfile profile={current?.ability?.profile} />
      {current?.ability && <ScoutAbilityBreakdown key={chosen} summary={current.ability.summary}
        attributes={current.ability.attributes} focus={scoutFocusStats[priority]} />}
      {current && <GoldTraits traits={current.gold_traits} />}
      {!current && !lookupError && <p role="status">{selectedGrade ? "능력치와 시세를 불러오는 중입니다…" : "피드에 강화 정보가 없습니다."}</p>}
      {(lookupError || (current && (!current.ability || !current.price?.bp))) &&
        <div className={styles.lookupStatus} role="status"><span>{lookupError || "능력치 또는 시세 일부를 확인하지 못했습니다."}</span>
          <button type="button" className="btn secondary" onClick={() => { setLookupError(""); setLoadedCard(undefined); setReload(i => i + 1); }}>다시 조회</button>
        </div>}
      {current?.ability && <p className={styles.note}>{current.adjusted ? "피드의 적응도·팀컬러 적용" : "피드의 적용값을 확인할 수 없어 강화 기준 능력치를 표시합니다."}</p>}
    </section>}
    {selected?.lineup_role === "starter" && <form onSubmit={event => { event.preventDefault(); void recommend(keepFeature); }} className={styles.form}>
      <h5>보강할 선수 추천</h5>
      {!!colors?.length && <p className={styles.note}>{colors.map(color => `${color.name} ${color.level}단계`).join(" · ")}</p>}
      <fieldset disabled={busy}>
        <label>구매 예산 (억 BP, 선택)<input inputMode="decimal" value={budget} placeholder="비워두면 현재 시세로 자동 설정" onChange={e => { setBudget(e.target.value); clearResult(); }} /></label>
        <label>특성 팀컬러<select value={keepFeature ? "keep" : "allow"} onChange={e => { setKeepFeature(e.target.value === "keep"); clearResult(); }}><option value="keep">유지</option><option value="allow">변경 허용</option></select></label>
        <label>강화 범위<select value={maxGrade} onChange={e => { setMaxGrade(e.target.value); clearResult(); }}><option value="10">8~10강</option><option value="11">8~11강</option></select></label>
      </fieldset>
      <p className={styles.note}>소속 팀컬러 유지</p>
      {evidence ? <p>{record?.position_name} 경기 기록 · {evidence.label} {((evidence.value ?? 0) * 100).toFixed(1)}% ({evidence.success}/{evidence.trials}회)</p>
        : <p className={styles.note}>뚜렷한 하락 지표가 없어 {priorities[priority]} 능력치를 기준으로 비교합니다.</p>}
      <button type="submit" className="btn primary" disabled={busy || !selected.grade || !selected.position}>{busy ? "교체 후보 확인 중…" : retryRecommendation ? "다시 조회" : "교체 후보 찾기"}</button>
      {error && <p role="alert" className="notice error">{error}</p>}
    </form>}
    {result && <div ref={results} className={`${styles.results} ${styles.resultTarget}`} aria-live="polite">
      <RecommendationScope result={result} />
      {result.candidates.length ? <><h5>{result.budget_bp ? `교체 후보 ${result.candidates.length}명` : "다음 업그레이드 추천"}</h5>
        <p className={styles.note}>{result.adjusted ? "교체 후 적용되는 적응도·팀컬러 반영" : "강화 기준 능력치"}</p>
        {result.ranker_sample && <p className={styles.note}>랭커 출전 참고 · {result.ranker_sample.date} 공식 데일리 차트 {result.ranker_sample.rank_from}~{result.ranker_sample.rank_to}위 표본 · 차트에 나온 카드만 표시</p>}</>
        : <p>{retryRecommendation ? "가격과 조건을 확인한 교체 후보가 없습니다. 잠시 후 다시 조회해주세요."
          : canRelaxFeatureColor(result) ? "특성 팀컬러를 유지하는 후보가 없어요. 같은 예산과 강화 범위로 다시 찾을 수 있어요."
          : result.budget_bp ? "조건에 맞는 교체 선수가 없습니다. 예산을 조정해보세요."
          : "선택 범위에서 현재 카드보다 보강 효과가 큰 선수를 찾지 못했습니다."}</p>}
      {canRelaxFeatureColor(result) && <button type="button" className="btn secondary" disabled={busy}
        onClick={() => void recommend(false)}>특성 팀컬러 변경 허용으로 다시 찾기</button>}
      {result.candidates.length > 0 && <CandidateCards key={coachContext ?? result.candidates.map(cardKey).join(",")} candidates={result.candidates}
        onAsk={coachContext && onOpenCoach ? message => onOpenCoach(coachContext, message) : undefined} />}
    </div>}
  </section>;
}

export function RecommendationScope({ result }: { result: Recommendation }) {
  const range = result.grade_range;
  if (!range) return null;
  const [low, high] = range;
  const grades = low === high ? `${low}강` : `${low}~${high}강`;
  const alternativeCount = result.candidates.filter(candidate => candidate.trait_alternative).length;
  return <>
    <p className={styles.note}>{result.budget_bp ? result.min_budget_bp
      ? `검색 가격대 ${priceText(result.min_budget_bp)} ~ ${priceText(result.budget_bp)}`
      : `구매 예산 ${priceText(result.budget_bp)}`
      : result.auto_budget_bp && result.auto_min_budget_bp
        ? `자동 예산 ${priceText(result.auto_min_budget_bp)} ~ ${priceText(result.auto_budget_bp)}` : "자동 추천"} · {grades} 비교
      {result.required_trait && " · 우선 특성 " + result.required_trait}</p>
    {!!result.missing_prices && <p className={styles.warn}>시세를 확인하지 못한 카드 {result.missing_prices}장은 추천에서 제외했습니다.</p>}
    {result.search_partial && <p className={styles.warn}>일부 카드 정보를 확인하지 못했습니다.</p>}
    {alternativeCount > 0 && <p className={styles.note}>{result.required_trait} 후보가 부족해 다른 관련 특성을 가진 선수 {alternativeCount}명을 함께 표시합니다.</p>}
  </>;
}
