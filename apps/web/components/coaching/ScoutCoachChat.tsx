"use client";

import { useEffect, useRef, useState } from "react";
import { requestApi } from "../../lib/apiClient";
import { revealSection } from "../../lib/revealSection";
import { COACH_CHAT_NAME } from "../../lib/uiConstants";
import { trendChangePresentation } from "../../lib/comparisonInsights";
import type { ComparableMetric } from "../../types/comparison";
import { AttackLineupResults, AttackSearchProgress, waitForAttackSearch, type AttackResult, type AttackSearch } from "./AttackLineupScout";
import { canRelaxFeatureColor, CandidateCards, RecommendationScope, type Recommendation } from "./SquadScoutPanel";
import { ScoutCardComparison, type CardComparisonResult } from "./ScoutCardComparison";
import { CoachingReviewContent, type CoachingReview } from "./CoachingReview";
import { comparisonGap, comparisonValue, MetricComparisonCards } from "./MetricComparisonCards";
import { ScoutTactics, type TacticRecommendation } from "./ScoutTactics";
import { ScoutShopComparison, type ShopComparison } from "./ScoutShopComparison";
import styles from "./SquadScoutPanel.module.css";

type Source = { url: string; title: string; date?: string; trait?: string };
type TraitUsage = {
  source_url: string;
  traits: Array<{ code: number; ratio: number; count: number; rank: number; label: string }>;
};
type Reply = { answer: string; sources: Source[]; recommendation?: Recommendation; attack?: AttackResult; conversation?: string | null;
  candidate_context?: string;
  attack_search?: AttackSearch; tactics?: TacticRecommendation | null;
  card_comparison?: CardComparisonResult; review?: CoachingReview | null; trait_usage?: TraitUsage | null; insight?: CoachInsight | null;
  shop_comparison?: ShopComparison; game_guide?: boolean };
type Turn = { question: string; reply: Reply };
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

export function ScoutCoachChat({ feedId, selection, analysis, prompt, active, entry }: {
  feedId?: string;
  analysis?: string;
  prompt?: CoachingPrompt;
  active: boolean;
  entry: number;
  selection?: { context: string };
}) {
  const [draft, setDraft] = useState<CoachingPrompt>({ message: "" });
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [pendingQuestion, setPendingQuestion] = useState("");
  const [error, setError] = useState("");
  const [conversation, setConversation] = useState<string>();
  const [attackProgress, setAttackProgress] = useState<AttackSearch>();
  const [replacement, setReplacement] = useState<{ initial?: string; context?: string }>();
  const activeContext = replacement && replacement.initial === selection?.context ? replacement.context : selection?.context;

  const input = useRef<HTMLTextAreaElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const appliedPrompt = useRef<CoachingPrompt>(null);
  const latestTurn = useRef<HTMLDivElement>(null);
  const pendingTurn = useRef<HTMLDivElement>(null);
  const lastUpdate = useRef<{ turn: Turn | undefined; pending: string }>({ turn: undefined, pending: "" });
  const newest = turns.at(-1);

  async function ask(retry?: { message: string; context: string }) {
    const message = (retry?.message ?? draft.message).trim();
    if (!message || busy) return;
    if (window.matchMedia("(pointer: coarse)").matches) input.current?.blur();
    setBusy(true);
    setPendingQuestion(message);
    setError("");
    try {
      const reply = await requestApi<Reply>("/scout-coach", {
        method: "POST",
        body: JSON.stringify({ context: retry?.context ?? draft.context ?? activeContext, feed_id: feedId, conversation, analysis, message }),
      }, { timeoutMs: 115_000 });
      setTurns(previous => [...previous, { question: message, reply }]);
      setPendingQuestion("");
      if (!retry) setDraft(current => current === draft ? { message: "" } : current);
      if (reply.conversation !== undefined) setConversation(reply.conversation ?? undefined);
      const context = reply.recommendation?.coach_context ?? reply.candidate_context;
      if (context || reply.conversation !== undefined) {
        setReplacement(current => current === replacement ? { initial: selection?.context, context } : current);
      }
      if (reply.attack_search) {
        const attack = await waitForAttackSearch(reply.attack_search, setAttackProgress);
        setTurns(previous => previous.map(turn => turn.reply === reply
          ? { ...turn, reply: { ...reply, answer: "", attack, attack_search: undefined } } : turn));
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : `${COACH_CHAT_NAME}에 연결하지 못했습니다.`);
    } finally {
      setBusy(false);
      setPendingQuestion("");
      setAttackProgress(undefined);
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
    lastUpdate.current = { turn: newest, pending: pendingQuestion };
    if (!active) return;
    if (pendingQuestion && pendingQuestion !== previous.pending) return revealSection(pendingTurn.current, "start");
    if (!draft.message && newest && newest !== previous.turn) return revealSection(latestTurn.current, "start");
  }, [active, draft.message, newest, pendingQuestion]);

  function prepareQuestion(message: string, context?: string) {
    setDraft({ message, context });
    input.current?.focus({ preventScroll: true });
    revealSection(form.current);
  }

  const mainPrompts = [
    { label: "선수 비교", detail: "시즌과 강화별로 비교", text: "모먼트 반바 금카 vs FSL 반바 10카 중 뭐가 나아?" },
    analysis
      ? { label: "내 경기 코칭", detail: "강점과 보완점 찾기", text: "최근 경기 랭커 대비 강점과 보완점을 종합 코칭해줘" }
      : { label: "공격진 추천", detail: "포메이션과 예산에 맞추기", text: "4-1-2-3 금카팀 공격진을 1,000억 이하로 짜줘. 두심 우선, 팀컬러는 알아서" },
    { label: "웹샵 비교", detail: "같은 예산으로 보상 비교", text: "30만 원이면 일반 패키지, 열쇠 상점, 빠칭코 중 뭐가 좋아?" },
    { label: "최근 패치", detail: "공식 업데이트 확인", text: "최근 패치 내용 알려줘" },
  ];
  const started = turns.length > 0 || Boolean(pendingQuestion);

  return <section className={styles.coach} aria-labelledby="scout-coach-heading">
    <header className={styles.chatHeader}>
      <span className={styles.coachAvatar} aria-hidden="true">✦</span>
      <h2 id="scout-coach-heading">{COACH_CHAT_NAME}</h2>
    </header>
    {!started && <div className={styles.chatWelcome}>
      <h3>무엇이 궁금하세요?</h3>
      <div className={styles.promptCards}>
        {mainPrompts.map(({ label, detail, text }) => <button key={label} type="button" onClick={() => prepareQuestion(text)}>
          <strong>{label}</strong><small>{detail}</small><span aria-hidden="true">↗</span>
        </button>)}
      </div>
    </div>}
    {started && <div className={styles.turns} role="log" aria-label={`${COACH_CHAT_NAME} 답변`}>
      {turns.map((turn, index) => <div key={index} className={styles.turn} ref={index === turns.length - 1 ? latestTurn : undefined}>
        <p className={styles.question}>{turn.question}</p>
        <div className={styles.answerLine}>
          <span className={styles.coachAvatar} aria-hidden="true">✦</span>
          <div className={styles.reply} aria-label={`${COACH_CHAT_NAME} 답변 내용`}>
            {!turn.reply.review && turn.reply.answer && <p>{turn.reply.answer}</p>}
            {turn.reply.attack && <AttackLineupResults result={turn.reply.attack} compact />}
            {turn.reply.attack_search && attackProgress?.id === turn.reply.attack_search.id && <AttackSearchProgress search={attackProgress} />}
            {turn.reply.tactics && <ScoutTactics data={turn.reply.tactics} />}
            {turn.reply.card_comparison && <ScoutCardComparison result={turn.reply.card_comparison} />}
            {turn.reply.trait_usage && <TraitUsageTable usage={turn.reply.trait_usage} />}
            {turn.reply.review && <CoachingReviewContent review={turn.reply.review} />}
            {turn.reply.insight && <Insight data={turn.reply.insight} />}
            {turn.reply.shop_comparison && <ScoutShopComparison data={turn.reply.shop_comparison} />}
            {turn.reply.recommendation && <RecommendationScope result={turn.reply.recommendation} />}
            {turn.reply.recommendation && canRelaxFeatureColor(turn.reply.recommendation) &&
              turn.reply.recommendation.coach_context && <button type="button" className="btn secondary" disabled={busy}
                onClick={() => {
                  const context = turn.reply.recommendation?.coach_context;
                  if (context) void ask({ context, message: "특성 팀컬러 변경 허용으로 다시 찾기" });
                }}>특성 팀컬러 변경 허용으로 다시 찾기</button>}
            {!!turn.reply.recommendation?.candidates.length && <CandidateCards candidates={turn.reply.recommendation.candidates}
              onAsk={turn.reply.recommendation.coach_context ? message => prepareQuestion(message, turn.reply.recommendation?.coach_context) : undefined} />}
            {turn.reply.shop_comparison?.status !== "ready" && turn.reply.sources.length > 0 && <details className={styles.replySources} open={turn.reply.game_guide || undefined}><summary>답변 출처</summary><ul>
              {turn.reply.sources.map(source => <li key={source.trait ?? source.url}><a href={source.url} target="_blank" rel="noreferrer">
                {source.trait ? `${source.trait} · ` : ""}{source.title}{source.date ? ` (${source.date})` : ""} ↗
              </a></li>)}
            </ul></details>}
          </div>
        </div>
      </div>)}
      {pendingQuestion && <div ref={pendingTurn} className={styles.turn}>
        <p className={styles.question}>{pendingQuestion}</p>
        <div className={styles.answerLine}>
          <span className={styles.coachAvatar} aria-hidden="true">✦</span>
          <p className={styles.pendingReply} role="status"><span aria-hidden="true" /> 답변을 준비하고 있어요</p>
        </div>
      </div>}
    </div>}
    <div className={styles.chatFooter}>
    <form ref={form} onSubmit={event => { event.preventDefault(); void ask(); }} className={styles.coachForm}>
      <div><textarea ref={input} aria-label={`${COACH_CHAT_NAME}에 보낼 질문`} value={draft.message} rows={1} maxLength={600}
        onChange={event => {
          const message = event.target.value;
          setDraft(current => ({ ...current, message }));
        }}
        onKeyDown={event => {
          if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return;
          event.preventDefault();
          event.currentTarget.form?.requestSubmit();
        }}
        placeholder={`${COACH_CHAT_NAME}에 질문하기`} required readOnly={busy} />
        <button className={styles.sendQuestion} type="submit" aria-label="보내기" disabled={busy || !draft.message.trim()}><span aria-hidden="true">↑</span></button></div>
      {error && <p className="notice error" role="alert">{error}</p>}
    </form>
    <details className={styles.morePrompts}>
      <summary>다른 질문 예시</summary>
      <div className={styles.prompts}>
        {[
          { label: "투톱 파트너 비교", text: "리버풀 투톱에서 FAC 이사크 11강 vs CH 토레스 11강, 침투 위주로 쓰면 누가 더 좋아요?" },
          { label: "마무리 좋은 공격수", text: "26FSL 호나우두 10강 vs UC 카카 10강, 박스 안 마무리 기준으로 비교해줘." },
          { label: "예산에 맞는 공격진", text: "4-1-2-3 공격진을 100억 이하로 짜줘. 8~10강에 두심을 우선하고 팀컬러는 알아서 골라줘." },
          ...(feedId ? [{ label: "내 스쿼드 보강", text: "현재 왼쪽 윙을 보강하고 싶어. 예산은 30억이고 특성 팀컬러는 바꿔도 돼." }] : []),
          ...(analysis && feedId ? [{ label: "내 전술 보완", text: "내 포메이션에서 다음 경기부터 바꿔볼 전술을 추천해줘." }] : []),
          ...(activeContext ? [{ label: "교체 조건 바꾸기", text: "특성 팀컬러 변경 허용으로 다시 찾기" }] : []),
          ...(feedId ? [{ label: "내 공격진 팀컬러", text: "지금 쓰는 공격진에 어떤 팀컬러가 적용돼?" }] : []),
          { label: "특성 패치 확인", text: "스피드스터는 최근 패치에서 어떻게 바뀌었어?" },
          { label: "훈련코치 효과", text: "티키타카 훈련코치는 언제 발동해?" },
          { label: "수미 인기 훈련코치", text: "최근 랭커들은 수미에 훈련코치 조합 어떻게 해?" },
          { label: "팀 전술 설정", text: "박스 안 선수 수치를 올리면 뭐가 달라져?" },
          { label: "예산별 웹샵 비교", text: "3만 원 예산으로 웹샵에서 어떤 상품을 사는 게 좋아?" },
          { label: "보유 FC로 웹샵 비교", text: "5,500 FC로 뭐 사는 게 좋아?" },
          { label: "수수료 쿠폰 받기", text: "이적시장 수수료 할인 쿠폰은 지금 어디서 받아?" },
        ].map(({ label, text }) => <button key={label} type="button" disabled={busy} onClick={() => prepareQuestion(text)}>
          <span>{label}</span><span aria-hidden="true">↗</span>
        </button>)}
      </div>
    </details>
    </div>
  </section>;
}
