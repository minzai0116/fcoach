"use client";

import { useEffect, useRef, useState } from "react";
import { requestApi } from "../../lib/apiClient";
import { revealSection } from "../../lib/revealSection";
import { COACH_CHAT_NAME, COACH_QUESTION_SHARING } from "../../lib/uiConstants";
import { trendChangePresentation } from "../../lib/comparisonInsights";
import type { ComparableMetric } from "../../types/comparison";
import { AttackLineupResults, AttackSearchProgress, trackAttackSearch, waitForAttackSearch, type AttackProgress, type AttackResult, type AttackSearch } from "./AttackLineupScout";
import { canRelaxFeatureColor, CandidateCards, RecommendationScope, type Recommendation } from "./SquadScoutPanel";
import { ScoutCardComparison, type CardComparisonResult } from "./ScoutCardComparison";
import { ScoutGroupComparison, type GroupComparisonResult } from "./ScoutGroupComparison";
import { ScoutAttackerRecommendation, type AttackerRecommendation } from "./ScoutAttackerRecommendation";
import { CoachingReviewContent, type CoachingReview } from "./CoachingReview";
import { comparisonGap, comparisonValue, MetricComparisonCards } from "./MetricComparisonCards";
import { FormationTactics, ScoutTactics, type CoachPlan, type FormationPlan, type TacticRecommendation } from "./ScoutTactics";
import { ScoutShopComparison } from "./ScoutShopComparison";
import type { MembershipTier, ShopComparison } from "../../lib/shopComparison";
import { ScoutQuestionExamples } from "./ScoutQuestionExamples";
import { ScoutSquadPitch, type ScoutSquad } from "./ScoutSquadPitch";
import type { SquadEdit } from "./SquadCardPicker";
import { documentFromReply, type SquadDocument, type SquadDraft } from "../../lib/squadStorage";
import { priceText } from "../../lib/formatScoutPrice";
import workspaceStyles from "./SquadWorkspace.module.css";
import styles from "./SquadScoutPanel.module.css";

type Source = { url: string; title: string; date?: string; trait?: string };
type TraitUsage = {
  source_url: string;
  traits: Array<{ code: number; ratio: number; count: number; rank: number; label: string }>;
};
type Reply = { answer: string; sources: Source[]; recommendation?: Recommendation; attack?: AttackResult; conversation?: string | null;
  candidate_context?: string;
  attack_search?: AttackSearch; tactics?: TacticRecommendation | null; formation_tactics?: FormationPlan;
  coach_tactics?: CoachPlan;
  card_comparison?: CardComparisonResult; review?: CoachingReview | null; trait_usage?: TraitUsage | null; insight?: CoachInsight | null;
  group_comparison?: GroupComparisonResult;
  shop_comparison?: ShopComparison; attacker_recommendation?: AttackerRecommendation; game_guide?: boolean; squad?: ScoutSquad; squad_draft?: SquadDraft };
type Turn = { question: string; reply: Reply; squadDocument?: SquadDocument };
type AnswerUpdate = { index: number; tier?: MembershipTier; error?: string };
type CoachRequest = CoachingPrompt & { update?: Omit<AnswerUpdate, "error">; squadEdit?: SquadEdit };
type CoachInsight = { kind: "trend" | "ranker"; title: string; scope: string; mine_label: string; reference_label: string;
  pairs: Array<{ mine: ComparableMetric; reference: ComparableMetric }>; action?: string };

export type CoachingPrompt = { message: string; context?: string };

const usagePercent = new Intl.NumberFormat("ko-KR", { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });

function TraitUsageTable({ usage }: { usage: TraitUsage }) {
  return <div className={styles.usageEvidence}>
    <table className={styles.matchupTable}>
      <caption>이 카드의 인기 획득 특성</caption>
      <thead><tr><th scope="col">8강 획득 특성</th><th scope="col">사용 비율</th><th scope="col">집계 건수</th></tr></thead>
      <tbody>{usage.traits.map(trait => <tr key={trait.code}>
        <th scope="row">{trait.label}</th><td data-leading={trait.rank === 1}>{usagePercent.format(trait.ratio)}</td>
        <td>{trait.count.toLocaleString("ko-KR")}건</td>
      </tr>)}</tbody>
    </table>
    <small>공식 1대1 슈퍼 챔피언스~월드클래스 3부 · 전체 포지션 · <a href={usage.source_url} target="_blank" rel="noreferrer">넥슨 집계</a></small>
  </div>;
}

function Insight({ data }: { data: CoachInsight }) {
  return <section className={styles.insight} aria-label={data.title}>
    <header><h3>{data.title}</h3>{data.scope && <small>{data.scope}</small>}</header>
    {data.kind === "ranker" ? <MetricComparisonCards compact precise tone="purple" metrics={data.pairs}
      mineLabel={data.mine_label} referenceLabel={data.reference_label} /> : <div className={styles.insightTrends}>
      {data.pairs.map(({ mine, reference }) => {
        const change = trendChangePresentation(mine.value, reference.value, mine.unit, mine.direction);
        const gap = comparisonGap(mine.value, reference.value, mine.unit);
        return <article key={mine.id}>
          <header><h4>{mine.label}</h4><b style={{ color: change.color }}>{gap === "같은 수치" ? gap : `${change.label} ${gap}`}</b></header>
          <div className={styles.insightPair}>
            <div><small>{data.reference_label}</small><strong>{comparisonValue(reference.value, reference.unit)}</strong><small>{reference.matches}경기</small></div>
            <span aria-hidden="true">→</span>
            <div><small>{data.mine_label}</small><strong>{comparisonValue(mine.value, mine.unit)}</strong><small>{mine.matches}경기</small></div>
          </div>
        </article>;
      })}
    </div>}
    {data.action && <p className={styles.insightAction}><strong>다음 경기 제안</strong> {data.action}</p>}
  </section>;
}

export function ScoutCoachChat({ feedId, selection, analysis, prompt, active, entry, onSquadReady,
  sharedConversation, onConversationChange, externalBusy = false, onBusyChange }: {
  feedId?: string;
  analysis?: string;
  prompt?: CoachingPrompt;
  active: boolean;
  entry: number;
  selection?: { context: string };
  onSquadReady?: (document: SquadDocument) => void;
  sharedConversation?: string | null;
  onConversationChange?: (key: string | null) => void;
  externalBusy?: boolean;
  onBusyChange?: (busy: boolean) => void;
}) {
  const [draft, setDraft] = useState<CoachingPrompt>({ message: "" });
  const [turns, setTurns] = useState<Turn[]>([]);
  const [waiting, setBusy] = useState(false);
  const busy = waiting || externalBusy;
  useEffect(() => { onBusyChange?.(waiting); }, [waiting, onBusyChange]);
  const [pendingQuestion, setPendingQuestion] = useState("");
  const [error, setError] = useState("");
  const [answerUpdate, setAnswerUpdate] = useState<AnswerUpdate>();
  const [conversation, setConversation] = useState<string>();
  const [attackProgress, setAttackProgress] = useState<AttackProgress>();
  const [attackStartedAt, setAttackStartedAt] = useState<number>();
  const [replacement, setReplacement] = useState<{ initial?: string; context?: string }>();
  const activeContext = replacement && replacement.initial === selection?.context ? replacement.context : selection?.context;

  const input = useRef<HTMLTextAreaElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const appliedPrompt = useRef<CoachingPrompt>(null);
  const latestTurn = useRef<HTMLDivElement>(null);
  const pendingTurn = useRef<HTMLDivElement>(null);
  const lastUpdate = useRef<{ count: number; pending: string; attack?: AttackResult }>({ count: 0, pending: "" });
  const newest = turns.at(-1);
  const latestAttack = newest?.reply.attack;
  const turnCount = turns.length;

  async function ask(request?: CoachRequest) {
    const message = (request?.message ?? draft.message).trim();
    if (!message || busy) return false;
    const update = request?.update;
    const squadEdit = request?.squadEdit;
    const original = update ? turns[update.index] : undefined;
    if (update && !original || squadEdit && !original?.reply.conversation) return false;
    if (update) {
      setAnswerUpdate(update);
    } else {
      if (window.matchMedia("(pointer: coarse)").matches) input.current?.blur();
      setPendingQuestion(message);
      setError("");
    }
    setBusy(true);
    const tracker = new AbortController();
    const teamQuestion = /팀\s*(?:컬러|[캐케]미|추천|어디|있)|구단\s*가치|공격진|전체\s*팀/i.test(message);
    const trackingId = !update && teamQuestion ? globalThis.crypto?.randomUUID?.().replaceAll("-", "") : undefined;
    if (trackingId) {
      setAttackStartedAt(Date.now());
      void trackAttackSearch(trackingId, setAttackProgress, tracker.signal);
    }
    try {
      const reply = await requestApi<Reply>(squadEdit ? "/scout-coach/squad-edit" : "/scout-coach", {
        method: "POST",
        body: JSON.stringify(squadEdit ? { ...squadEdit, conversation: original?.reply.conversation }
          : { context: request?.context ?? (update ? undefined : draft.context ?? activeContext), feed_id: feedId,
          conversation: update ? original?.reply.conversation ?? undefined : sharedConversation !== undefined ? sharedConversation ?? undefined : conversation, analysis, message,
          option_update: Boolean(update), share_question: COACH_QUESTION_SHARING && !update, tracking_id: trackingId,
          supports_unbudgeted_attack: true }),
      }, { timeoutMs: 115_000 });
      tracker.abort();
      const squadDocument = documentFromReply(reply, message);
      if (original) {
        const valid = original.reply.shop_comparison ? reply.shop_comparison?.status === "ready" :
          original.reply.squad ? Boolean(reply.squad) : Boolean(reply.recommendation);
        if (!valid) throw new Error(reply.answer || "조건을 적용하지 못했어요. 잠시 후 다시 시도해 주세요.");
        setTurns(previous => previous.map(turn => turn === original
          ? { ...turn, reply: squadEdit ? { ...turn.reply, ...reply } : reply } : turn));
        setAnswerUpdate(undefined);
      } else {
        setTurns(previous => [...previous, { question: message, reply, squadDocument }]);
        setPendingQuestion("");
        if (!request) setDraft(current => current === draft ? { message: "" } : current);
      }
      if (!original || original === newest) {
        if (reply.conversation !== undefined) {
          setConversation(reply.conversation ?? undefined);
          onConversationChange?.(reply.conversation ?? null);
        }
        const context = reply.recommendation?.coach_context ?? reply.candidate_context;
        if (context || reply.conversation !== undefined) {
          setReplacement(current => current === replacement ? { initial: selection?.context, context } : current);
        }
      }
      if (reply.attack_search) {
        const attack = await waitForAttackSearch(reply.attack_search, setAttackProgress);
        setTurns(previous => previous.map(turn => turn.reply === reply
          ? { ...turn, reply: { ...reply, answer: "", attack, attack_search: undefined } } : turn));
      }
      if (!update && reply.squad?.rows.flat().filter(card => card.sp_id).length === 11) {
        if (squadDocument) onSquadReady?.(squadDocument);
      }
      return true;
    } catch (failure) {
      const message = failure instanceof Error ? failure.message : `${COACH_CHAT_NAME}에 연결하지 못했습니다.`;
      if (update) setAnswerUpdate({ ...update, error: message });
      else setError(message);
      return false;
    } finally {
      tracker.abort();
      setBusy(false);
      setPendingQuestion("");
      setAttackProgress(undefined);
      setAttackStartedAt(undefined);
    }
  }

  useEffect(() => {
    if (!active || !prompt || appliedPrompt.current === prompt) return;
    appliedPrompt.current = prompt;
    setDraft(prompt);
    input.current?.focus({ preventScroll: true });
  }, [active, prompt]);

  useEffect(() => {
    if (active) return revealSection(form.current, "nearest", false);
  }, [active, entry]);

  useEffect(() => {
    const previous = lastUpdate.current;
    lastUpdate.current = { count: turnCount, pending: pendingQuestion, attack: latestAttack };
    if (!active) return;
    if (pendingQuestion && pendingQuestion !== previous.pending) return revealSection(pendingTurn.current, "start");
    if (!draft.message && (turnCount > previous.count || latestAttack && latestAttack !== previous.attack)) {
      return revealSection(latestTurn.current, "start");
    }
  }, [active, draft.message, latestAttack, pendingQuestion, turnCount]);

  function prepareQuestion(message: string, context?: string) {
    setDraft({ message, context });
    input.current?.focus({ preventScroll: true });
    revealSection(form.current);
  }

  const started = turns.length > 0 || Boolean(pendingQuestion);
  const examples = { hasFeed: Boolean(feedId), hasAnalysis: Boolean(analysis && feedId),
    hasCandidates: Boolean(activeContext), busy, onSelect: prepareQuestion };

  return <section className={styles.coach} aria-labelledby="scout-coach-heading">
    <header className={styles.chatHeader}>
      <span className={styles.coachAvatar} aria-hidden="true">✦</span>
      <h2 id="scout-coach-heading">{COACH_CHAT_NAME}</h2>
    </header>
    {!started && <div className={styles.chatWelcome}>
      <h3>무엇이 궁금하세요?</h3>
      <ScoutQuestionExamples {...examples} initiallyOpen />
    </div>}
    {started && <div className={styles.turns} data-squad={Boolean(newest?.reply.squad)} role="log" aria-label={`${COACH_CHAT_NAME} 답변`}>
      {turns.map((turn, index) => {
        const update = answerUpdate?.index === index ? answerUpdate : undefined;
        const cart = turn.reply.shop_comparison?.cart;
        const hasCards = Boolean(turn.reply.attack || turn.reply.attack_search || turn.reply.attacker_recommendation ||
          turn.reply.tactics || turn.reply.formation_tactics || turn.reply.coach_tactics || turn.reply.card_comparison ||
          turn.reply.group_comparison || turn.reply.squad || turn.reply.trait_usage || turn.reply.review ||
          turn.reply.insight || turn.reply.shop_comparison || turn.reply.recommendation);
        return <div key={index} className={styles.turn} ref={index === turns.length - 1 ? latestTurn : undefined}>
          <p className={styles.question}>{turn.question}</p>
          <div className={styles.answerLine}>
            <span className={styles.coachAvatar} aria-hidden="true">✦</span>
            <div className={styles.reply} data-wide={hasCards} data-arrived={turn === newest && !turn.reply.attack_search}
              aria-label={`${COACH_CHAT_NAME} 답변 내용`}>
              {!turn.reply.review && !turn.reply.formation_tactics && !turn.reply.coach_tactics && !turn.reply.group_comparison && turn.reply.answer &&
                <div className={styles.replyText}>{turn.reply.answer.trim().split(/\n[ \t]*\n+/).map((paragraph, i) => <p key={i}>{paragraph}</p>)}</div>}
              {turn.reply.attack && <AttackLineupResults result={turn.reply.attack} compact />}
              {turn.reply.attacker_recommendation && <ScoutAttackerRecommendation result={turn.reply.attacker_recommendation} />}
              {turn.reply.attack_search && turn === newest && !pendingQuestion && attackProgress && <AttackSearchProgress search={attackProgress} startedAt={attackStartedAt} />}
              {turn.reply.tactics && <ScoutTactics data={turn.reply.tactics} />}
              {turn.reply.formation_tactics && <FormationTactics plan={turn.reply.formation_tactics} />}
              {turn.reply.coach_tactics && <FormationTactics plan={turn.reply.coach_tactics} />}
              {turn.reply.card_comparison && <ScoutCardComparison result={turn.reply.card_comparison} />}
              {turn.reply.group_comparison && <ScoutGroupComparison result={turn.reply.group_comparison} />}
              {turn.reply.squad && onSquadReady && turn.reply.squad_draft ? <section className={workspaceStyles.chatSquad} aria-label="추천 스쿼드 연결">
                <span className={workspaceStyles.chatSquadIcon} aria-hidden="true">XI</span>
                <div><strong>{turn.reply.squad.team} {turn.reply.squad.formation}</strong>
                  <p>선발 {turn.reply.squad.rows.flat().filter(card => card.sp_id).length}명 · {priceText(turn.reply.squad.total_bp)} · 급여 {turn.reply.squad.total_salary}</p>
                  <small>스쿼드 추천에서 선수 수정과 저장을 이어갈 수 있어요.</small></div>
                <button type="button" disabled={busy} onClick={() => {
                  const document = turn.squadDocument ?? documentFromReply(turn.reply, turn.question);
                  if (document) onSquadReady(document);
                }}>스쿼드 열기 ↗</button>
              </section> : turn.reply.squad && <ScoutSquadPitch squad={turn.reply.squad} busy={busy} conversation={turn.reply.conversation}
                editError={update?.error} onEdit={turn.reply.conversation
                  ? squadEdit => ask({ message: "선발 편집", squadEdit, update: { index } }) : undefined}
                onPin={turn.reply.conversation
                ? (position, locked) => void ask({ message: `${position} 고정${locked ? " 해제" : ""}`, update: { index } })
                : undefined} onGrade={turn.reply.conversation
                ? strict => void ask({ message: strict ? "전원 11강" : "8~11강 허용", update: { index } })
                : undefined} />}
              {turn.reply.trait_usage && <TraitUsageTable usage={turn.reply.trait_usage} />}
              {turn.reply.review && <CoachingReviewContent review={turn.reply.review} />}
              {turn.reply.insight && <Insight data={turn.reply.insight} />}
              {turn.reply.shop_comparison && <ScoutShopComparison data={turn.reply.shop_comparison} disabled={busy}
                membershipUpdate={update?.tier ? { tier: update.tier, error: update.error } : undefined}
                onCartSubmit={turn.reply.conversation ? message => void ask({ message, update: { index } }) : undefined}
                onPachinkoChange={turn.reply.conversation ? message => void ask({ message, update: { index } }) : undefined}
                onMembershipChange={turn.reply.conversation ? tier => {
                  const message = tier === "gold" ? "골드 멤버십 할인 적용" : tier === "silver" ? "실버 멤버십 할인 적용" : "일반 충전으로 다시 비교";
                  void ask({ message: cart && !cart.plan ? `쓸돌 장바구니 수정. ${message}` : message, update: { index, tier } });
                } : undefined} />}
              {turn.reply.recommendation && <RecommendationScope result={turn.reply.recommendation} />}
              {turn.reply.recommendation && canRelaxFeatureColor(turn.reply.recommendation) &&
                turn.reply.recommendation.coach_context && <button type="button" className="btn secondary" disabled={busy}
                  onClick={() => {
                    const context = turn.reply.recommendation?.coach_context;
                    if (context) void ask({ context, update: { index }, message: "특성 팀컬러 변경 허용으로 다시 찾기" });
                  }}>특성 팀컬러 변경 허용으로 다시 찾기</button>}
              {update && !update.tier && (update.error ? (!turn.reply.squad && <p className="notice error" role="alert">{update.error}</p>)
                : <p className={styles.optionStatus} role="status"><span className={styles.sendSpinner} aria-hidden="true" /> 결과를 다시 계산하고 있어요.</p>)}
              {!!turn.reply.recommendation?.candidates.length && <CandidateCards candidates={turn.reply.recommendation.candidates}
                onAsk={turn.reply.recommendation.coach_context ? message => prepareQuestion(message, turn.reply.recommendation?.coach_context) : undefined} />}
              {!turn.reply.formation_tactics && turn.reply.shop_comparison?.status !== "ready" && turn.reply.sources.length > 0 && <details className={styles.replySources} open={turn.reply.game_guide || undefined}><summary>답변 출처</summary><ul>
                {turn.reply.sources.map(source => <li key={source.trait ?? source.url}><a href={source.url} target="_blank" rel="noreferrer">
                  {source.trait ? `${source.trait} · ` : ""}{source.title}{source.date ? ` (${source.date})` : ""} ↗
                </a></li>)}
              </ul></details>}
            </div>
          </div>
        </div>;
      })}
      {pendingQuestion && <div ref={pendingTurn} className={styles.turn} data-pending>
        <p className={styles.question}>{pendingQuestion}</p>
        <div className={styles.answerLine}>
          <span className={styles.coachAvatar} aria-hidden="true">✦</span>
          {attackStartedAt ? <div className={styles.reply}><AttackSearchProgress search={attackProgress} startedAt={attackStartedAt} /></div>
            : <p className={styles.pendingReply} role="status"><span className={styles.waitingDots} aria-hidden="true"><i /><i /><i /></span> 답변을 준비하고 있어요</p>}
        </div>
      </div>}
    </div>}
    <div className={styles.chatFooter}>
    <form ref={form} onSubmit={event => { event.preventDefault(); void ask(); }} className={styles.coachForm}>
      <div><textarea ref={input} aria-label={`${COACH_CHAT_NAME}에 보낼 질문`} value={pendingQuestion ? "" : draft.message} rows={1} maxLength={600}
        aria-describedby={COACH_QUESTION_SHARING ? "coach-question-sharing" : undefined}
        onChange={event => {
          const message = event.target.value;
          setDraft(current => ({ ...current, message }));
        }}
        onKeyDown={event => {
          if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return;
          event.preventDefault();
          event.currentTarget.form?.requestSubmit();
        }}
        placeholder={`${COACH_CHAT_NAME}에 질문하기`} required readOnly={Boolean(pendingQuestion)} />
        <button className={styles.sendQuestion} type="submit" aria-label="보내기" disabled={busy || !draft.message.trim()}>
          <span className={pendingQuestion ? styles.sendSpinner : styles.sendArrow} aria-hidden="true" />
        </button>
      </div>
      {COACH_QUESTION_SHARING && <p id="coach-question-sharing" className={styles.questionSharing}>
        보낸 질문은 답변 개선을 위해 운영자에게 공유돼요. 개인정보는 입력하지 마세요.
      </p>}
      {error && <p className="notice error" role="alert">{error}</p>}
    </form>
    {started && <ScoutQuestionExamples {...examples} initiallyOpen={false} />}
    </div>
  </section>;
}
