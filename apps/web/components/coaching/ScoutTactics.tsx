import type { ComparableMetric } from "../../types/comparison";
import { comparisonValue } from "./MetricComparisonCards";
import styles from "./SquadScoutPanel.module.css";

type TacticSource = { name: string; league: string; date: string; round: string; opponent: string; url: string; image_url: string };
type TacticSetting = { label: string; value: string | number; reason?: string };
type PersonalTactic = { label: string; setting: string; play: string };

type CrossingPlan = {
  kind: "crossing_plan";
  formation: string | null;
  title: string;
  intro: string;
  steps: PersonalTactic[];
  coach_settings?: TacticSetting[] | null;
  check: string;
  metric: ComparableMetric | null;
  heading_share?: { shots: number; total_shots: number; matches: number; value: number } | null;
  fsl_reference?: {
    source_count: number;
    source: TacticSource;
    settings: Array<{ label: string; value: number; current: number | null }>;
    selection_reason?: string;
    application_reason?: string;
  } | null;
};

type FslTacticRecommendation = {
  formation: string;
  source_count: number;
  feed_url: string;
  focus?: { title: string; guidance: string; metrics: ComparableMetric[]; priority?: { id: string; benchmark: ComparableMetric } | null };
  changes: Array<{
    label: string;
    before: string | number;
    after: string | number;
    reason: string;
    selection_reason?: string;
    metric?: ComparableMetric;
    benchmark?: ComparableMetric;
    source: TacticSource;
  }>;
};

type FormationSettings = {
  formation: string;
  selection_reason: string;
  settings: TacticSetting[];
};
export type FormationPlan = FormationSettings & { kind: "formation_plan"; source: TacticSource };
export type CoachPlan = FormationSettings & { kind: "coach_plan"; personal: PersonalTactic[]; verification?: string };

export type TacticRecommendation = CrossingPlan | FslTacticRecommendation;

function TacticSourceLinks({ source }: { source: TacticSource }) {
  return <footer>
    <strong>{source.name} vs {source.opponent}</strong>
    <div>{source.league} · {source.round} · {source.date}</div>
    <a href={source.image_url} target="_blank" rel="noreferrer">공식 경기 전술 원본 ↗</a>
    {" · "}<a href={source.url} target="_blank" rel="noreferrer">FSL 선수 기록 ↗</a>
  </footer>;
}

function TacticSettings({ settings }: { settings: TacticSetting[] }) {
  return <div className={styles.tacticGrid}>
    {settings.map(({ label, value, reason }) => <div key={label} className={styles.tacticMeasure}>
      <span>{label}</span><strong>{value}</strong>
      {reason && <small>{reason}</small>}
    </div>)}
  </div>;
}

function PersonalTactics({ steps }: { steps: PersonalTactic[] }) {
  return <div className={styles.tacticGrid}>
    {steps.map(step => <article key={step.label} className={styles.tacticCard}>
      <h4>{step.label}</h4>
      <strong>{step.setting}</strong>
      <p>{step.play}</p>
    </article>)}
  </div>;
}

function CrossingTactics({ plan }: { plan: CrossingPlan }) {
  const { metric, heading_share: heading, fsl_reference: reference } = plan;
  return <section className={styles.tactics} aria-label={plan.title}>
    <header>
      <h3>{plan.title}{plan.formation && ` · ${plan.formation}`}</h3>
      <p>{plan.intro}</p>
    </header>
    {reference ? <section className={styles.tacticCard} aria-label="FSL 팀 전술">
      <h4>FSL 팀 전술</h4>
      {reference.selection_reason ? <p><strong>선정 이유</strong> · {reference.selection_reason}</p>
        : <small>같은 포메이션의 선수별 전술 {reference.source_count}건을 비교했어요.</small>}
      <div className={styles.tacticGrid}>
        {reference.settings.map(({ label, value, current }) => <div key={label} className={styles.tacticMeasure}>
          <strong>{label}</strong>{current != null && <span>내 피드 {current}</span>}<span>FSL <b>{value}</b></span>
        </div>)}
      </div>
      {reference.application_reason && <p>{reference.application_reason}</p>}
      <small>FSL 경기별 크로스 시도와 헤딩 성과는 확인할 수 없어요.</small>
      <TacticSourceLinks source={reference.source} />
    </section> : plan.coach_settings?.length ? <section className={styles.tacticCard} aria-label="코치 제안 팀 전술">
      <h4>코치 제안 · 팀 전술</h4>
      <p>같은 포메이션의 FSL 크로스 설정이 확인되지 않아 공식 가이드와 포지션 배치를 바탕으로 시작값을 골랐어요.</p>
      <TacticSettings settings={plan.coach_settings} />
    </section> : reference === null && <small>확인한 FSL 자료에서 이 포메이션의 공격 폭과 박스 안 선수 값을 함께 찾지 못했어요.</small>}
    <h4>코치 제안 · 크로스에 맞춘 개인 전술</h4>
    <PersonalTactics steps={plan.steps} />
    <section className={styles.tacticCard} aria-label="내 크로스·헤딩 기록">
      <h4>내 크로스·헤딩 기록</h4>
      <div className={styles.tacticMeasure}><strong>크로스 시도</strong><span>공개 경기 기록에서 확인 불가</span></div>
      <div className={styles.tacticMeasure}>
        <strong>헤딩 슈팅 비중</strong>
        {heading ? <span>{comparisonValue(heading.value, "rate")} · 전체 슈팅 {heading.total_shots}번 중 {heading.shots}번 · {heading.matches}경기</span>
          : <span>비중을 계산할 기록이 없습니다.</span>}
      </div>
      {metric && <div className={styles.tacticMeasure}><strong>헤딩 득점 전환율</strong>
        <span>{comparisonValue(metric.value, metric.unit)} · 헤딩 {metric.trials}번 중 {metric.success}골 · {metric.matches}경기</span>
      </div>}
    </section>
    <p><strong>적용 후 확인</strong> · {plan.check}</p>
  </section>;
}

export function FormationTactics({ plan }: { plan: FormationPlan | CoachPlan }) {
  const observed = plan.kind === "formation_plan";
  const title = `${plan.formation} ${observed ? "FSL 팀 전술" : "코치 제안"}`;
  return <section className={styles.tactics} aria-label={title}>
    <header><h3>{title}</h3></header>
    <section className={styles.tacticCard} aria-label="추천 팀 전술 설정">
      {observed ? <p><strong>선정 이유</strong> · {plan.selection_reason}</p> : <><h4>팀 전술</h4><p>{plan.selection_reason}</p></>}
      <TacticSettings settings={plan.settings} />
      {observed && <TacticSourceLinks source={plan.source} />}
    </section>
    {!observed && <>
      <h4>개인 전술</h4>
      <PersonalTactics steps={plan.personal} />
      {plan.verification && <p><strong>적용 후 확인</strong> · {plan.verification}</p>}
    </>}
  </section>;
}

export function ScoutTactics({ data }: { data: TacticRecommendation }) {
  if ("kind" in data) return <CrossingTactics plan={data} />;
  const focus = data.focus;
  const title = focus ? `${focus.title} 전술` : "내 전술 보완";
  return <section className={styles.tactics} aria-label={title}>
    <header>
      <h3>{title}</h3>
      <p>{data.formation} · {data.source_count ? `같은 포메이션의 FSL 선수별 전술 ${data.source_count}건 비교` : "같은 포메이션의 FSL 전술 확인 불가"}</p>
    </header>
    {focus && <section className={styles.tacticCard} aria-label="전술과 함께 볼 내 경기 기록">
      <h4>전술과 함께 볼 내 경기 기록</h4>
      {focus.metrics.map(metric => <div key={metric.id} className={styles.tacticMeasure}>
        <strong>{metric.label}</strong>
        <span>{comparisonValue(metric.value, metric.unit)} · {metric.matches}경기
          {metric.trials ? ` · ${metric.success}/${metric.trials}회` : ""}</span>
        {focus.priority?.id === metric.id && <span>우선 점검 · 랭커 평균 {comparisonValue(focus.priority.benchmark.value, metric.unit)}</span>}
      </div>)}
      {!focus.metrics.length && <p>이 플레이에 해당하는 경기 기록을 아직 확인하지 못했어요.</p>}
      <p>{focus.guidance}</p>
      {!!focus.metrics.length && data.source_count > 0 && !data.changes.length && <small>현재 피드와 비교해 적용할 만한 FSL 설정 차이를 찾지 못했어요.</small>}
    </section>}
    <div className={styles.tacticGrid}>
      {data.changes.map(({ label, before, after, reason, selection_reason, metric, benchmark, source }) =>
        <article key={label} className={styles.tacticCard}>
          <h4>팀 전술 · {label}</h4>
          <div className={styles.tacticChange}>
            <div><small>내 피드</small><strong>{before}</strong></div>
            <span aria-hidden="true">→</span>
            <div><small>추천 설정</small><strong>{after}</strong></div>
          </div>
          <p>{reason}</p>
          {selection_reason && <small><strong>선정 이유</strong> · {selection_reason}</small>}
          {metric && benchmark && <div className={styles.tacticMeasure}>
            <small>바꾼 뒤 확인할 지표</small>
            <strong>{metric.label}</strong>
            <span>내 {comparisonValue(metric.value, metric.unit)}{metric.matches ? ` · ${metric.matches}경기` : ""}{metric.unit === "rate" && metric.trials ? ` · ${metric.success}/${metric.trials}회` : ""}</span>
            <span>랭커 평균 {comparisonValue(benchmark.value, benchmark.unit)}</span>
          </div>}
          <TacticSourceLinks source={source} />
        </article>)}
    </div>
    <p>한 번에 설정 하나를 바꾸고, 최근 경기 추이에서 변경한 첫 경기를 기준으로 비교해보세요.</p>
    <small>내 설정은 연결한 피드의 저장값 · <a href={data.feed_url} target="_blank" rel="noreferrer">내 피드 ↗</a></small>
  </section>;
}
