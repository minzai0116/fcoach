import { priceText } from "../../lib/formatScoutPrice";
import styles from "./SquadScoutPanel.module.css";

type ShopLine = { name: string; quantity: number; url?: string; unit_fc?: number };
type Plan = {
  remaining_amount?: number; spent_amount?: number; spent_fc?: number; guaranteed_bp: string; expected_bp: string | null;
  estimated?: boolean; incomplete?: boolean; items: ShopLine[];
};
const PACHINKO_MODES = { normal: "일반만", special: "스페셜만", mixed: "혼합" };
type PachinkoStrategy = {
  strategy: keyof typeof PACHINKO_MODES; expected_bp: string; estimated: boolean; spent_fc: number;
  normal_draws: number; special_draws: number; items: ShopLine[];
};
type Special = {
  kind: "keys" | "pachinko"; label: string; url: string;
  plan: { expected_bp: string; estimated: boolean; spent_fc: number; items: ShopLine[]; note: string;
    strategy?: PachinkoStrategy["strategy"]; strategies?: PachinkoStrategy[];
    details: { label: string; text?: string; bp?: string }[] } | null;
};
type ItemEstimate = { name: string; url: string; price?: number; price_fc?: number; expected_bp: string; estimated: boolean; incomplete: boolean };
export type ShopComparison = {
  status: "ready" | "maintenance" | "unavailable" | "no_topup" | "no_products";
  budget_won?: number; checked_at: string; fc_budget?: number;
  budget_amount?: number; budget_unit?: "KRW" | "FC" | "MC" | "MP" | "CASH";
  spend_budget?: number; spend_unit?: "FC" | "MC" | "MP";
  guaranteed: Plan | null; expected: Plan | null; partial: boolean;
  purchase_history?: Array<{ name: string; purchased: number; remaining: number | null }>;
  unpriced?: { name: string; url: string }[];
  item_estimates?: ItemEstimate[];
  special?: Special[];
};

const number = new Intl.NumberFormat("ko-KR");
const checkedAt = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric", hour: "numeric", minute: "2-digit" });

function expectedText(result: { expected_bp: string | null; estimated?: boolean }) {
  if (result.expected_bp === null) return "산정 불가";
  if (!result.estimated) return priceText(result.expected_bp);
  const amount = BigInt(result.expected_bp);
  const unit = amount >= 1_000_000_000n ? 10_000_000n : amount >= 1_000_000n ? 10_000n : amount >= 100_000n ? 1_000n : 1n;
  return "약 " + priceText(String(((amount + unit / 2n) / unit) * unit));
}

function ShopItems({ items }: { items: ShopLine[] }) {
  return <ul className={styles.shopItems}>{items.map(item => <li key={item.url || item.name}>
    {item.url ? <a href={item.url} target="_blank" rel="noreferrer">{item.name}</a> : <span>{item.name}</span>}
    <span>{number.format(item.quantity)}개</span>
  </li>)}</ul>;
}

function PachinkoStrategies({ strategies, leading, unit }: {
  strategies: PachinkoStrategy[]; leading?: PachinkoStrategy["strategy"]; unit: string;
}) {
  return <div className={styles.pachinkoStrategies}>
    <h5>플레이 방식별 기댓값</h5>
    {strategies.map(plan => <details key={plan.strategy}>
      <summary>
        <span>{PACHINKO_MODES[plan.strategy]}{plan.strategy === leading && <small> · 가장 높음</small>}</span>
        <strong>{expectedText(plan)}</strong>
      </summary>
      <p>{plan.normal_draws > 0 && `일반 ${number.format(plan.normal_draws)}회 · `}
        {plan.special_draws > 0 && `스페셜 ${number.format(plan.special_draws)}회 · `}
        {number.format(plan.spent_fc)} {unit} 사용</p>
      <ShopItems items={plan.items} />
    </details>)}
  </div>;
}

export function ScoutShopComparison({ data }: { data: ShopComparison }) {
  const unit = data.spend_unit ?? "FC";
  const budget = number.format(data.budget_amount ?? data.budget_won ?? 0);
  const charged = data.budget_unit === "KRW" || data.budget_unit === "CASH" || data.budget_unit === undefined;
  const title = charged
    ? data.budget_unit === "CASH" ? `${budget} 넥슨캐시 예산 비교` : `${budget}원 예산 비교`
    : `보유 ${budget} ${unit} 비교`;
  const categories = [
    { label: "일반 패키지", kind: "retail", plan: data.expected, url: "" },
    ...(data.special ?? []),
  ];
  const highest = categories.reduce((best, row) => {
    const value = BigInt(row.plan?.expected_bp ?? "0");
    return value > best ? value : best;
  }, 0n);
  return <section className={styles.shopComparison} aria-label="웹샵 상품 비교">
    <div className={styles.shopHeading}>
      <h3>{title}</h3>
      <span>{checkedAt.format(new Date(data.checked_at))} 확인</span>
    </div>
    {data.purchase_history?.length ? <details className={styles.shopExtra}>
      <summary>반영한 일반 상품 구매 횟수</summary>
      <ul className={styles.shopItems}>{data.purchase_history.map(row => <li key={row.name}>
        <span>{row.name}</span><span>{number.format(row.purchased)}회 구매{row.remaining !== null && ` · ${number.format(row.remaining)}회 남음`}</span>
      </li>)}</ul>
    </details> : data.status === "ready" && data.purchase_history && <p>일반 상품 이전 구매 0회 기준</p>}
    {data.status === "ready" && <>
      {charged && <p>최대 <strong>{number.format(data.spend_budget ?? data.fc_budget ?? 0)} FC</strong> · 일반 충전 · 개인 할인 제외</p>}
      <div className={styles.shopPlans}>
        {categories.map(({ label, kind, plan, url }) => {
          const leading = categories.length > 1 && highest > 0n && categories.every(row => row.plan) &&
            !(plan && "incomplete" in plan && plan.incomplete) && BigInt(plan?.expected_bp ?? "0") === highest;
          return <article className={styles.shopPlan} key={kind} data-leading={leading}>
            <div className={styles.shopCardHeading}>
              <h4>{label}</h4>
              {leading && <span>기댓값 1위</span>}
              {kind === "pachinko" && plan && "strategy" in plan && plan.strategy && <span>{PACHINKO_MODES[plan.strategy]}</span>}
            </div>
            {plan ? <>
              <strong className={styles.shopAmount}>{expectedText(plan)}</strong>
              {"incomplete" in plan && plan.incomplete && <p>가치를 확인한 보상 기준</p>}
              <p>{number.format(("spent_amount" in plan ? plan.spent_amount : undefined) ?? plan.spent_fc ?? 0)} {unit} 사용
                {"remaining_amount" in plan && !charged && plan.remaining_amount !== undefined && <> · {number.format(plan.remaining_amount)} {unit} 남음</>}
              </p>
              {"details" in plan && <dl className={styles.shopDetails}>
                {plan.details.map(detail => <div key={detail.label}><dt>{detail.label}</dt>
                  <dd>{detail.text}{detail.text && detail.bp && " · "}{detail.bp && expectedText({ expected_bp: detail.bp, estimated: true })}</dd>
                </div>)}
              </dl>}
              {kind === "pachinko" && "strategies" in plan && plan.strategies && plan.strategies.length > 1 &&
                <PachinkoStrategies strategies={plan.strategies} leading={plan.strategy} unit={unit} />}
              <details><summary>구매 구성{kind !== "retail" && "과 계산 기준"}</summary>
                <ShopItems items={plan.items} />
                {"note" in plan && <p>{plan.note}</p>}
                {kind === "retail" && "incomplete" in plan && plan.incomplete &&
                  <p>가치를 확인하지 못한 교환 재료와 보상을 제외했어요.</p>}
                {url && <a href={url} target="_blank" rel="noreferrer">공식 상점 안내 ↗</a>}
              </details>
            </> : <p>보상 가치를 충분히 확인하지 못해 기댓값을 표시할 수 없어요.</p>}
          </article>;
        })}
      </div>
      {data.guaranteed && <details className={styles.shopExtra}>
        <summary>일반 패키지 즉시 확정 BP · {priceText(data.guaranteed.guaranteed_bp)}</summary>
        <ShopItems items={data.guaranteed.items} />
      </details>}
      {!!data.item_estimates?.length && <details className={styles.shopExtra}>
        <summary>일반 상품별 기댓값</summary>
        <ul className={styles.shopItems}>{data.item_estimates.map(item => <li key={item.url}>
          <div><a href={item.url} target="_blank" rel="noreferrer">{item.name}</a>
            <p>{number.format(item.price ?? item.price_fc ?? 0)} {unit}{item.incomplete && " · 확인된 보상만"}</p>
          </div>
          <strong>{expectedText(item)}</strong>
        </li>)}</ul>
      </details>}
      {(data.partial || !!data.unpriced?.length) && <p>판매 정보나 보상 가치를 확인한 일반 상품으로 비교했어요.</p>}
      <p>선수팩은 수수료 차감 전 데이터센터 기준가로 환산했어요. 실제 개봉 결과와 선정 명단에 따라 달라질 수 있어요.</p>
    </>}
  </section>;
}
