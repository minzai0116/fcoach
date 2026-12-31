import { useState, type ReactNode } from "react";
import { priceText } from "../../lib/formatScoutPrice";
import styles from "./SquadScoutPanel.module.css";

type ShopLine = { name: string; quantity: number; url?: string; unit_price?: number; channel?: "pc" };
type BlackFesta = {
  coins: number; prior_entries: number; entries: number; bonus_fc: number; minimum_fc: number; expected_fc: number;
  milestones: { entries: number; fc: number }[]; next_bonus: { entries: number; fc: number; remaining: number } | null;
  url: string; exchange_until: string; fc_until: string;
};
type Plan = {
  remaining_amount?: number; spent_amount?: number; spent_fc?: number; guaranteed_bp: string; expected_bp: string | null;
  paid_won?: number; spent_cash?: number; direct_cash?: number;
  reference_terms?: boolean;
  estimated?: boolean; incomplete?: boolean; items: ShopLine[]; black_festa?: BlackFesta;
};
type PachinkoSettings = { reset_label?: string; festa: boolean; festa_available: boolean; progress: number };
type PachinkoReceipt = {
  coins: number; earned_fc: number; used_fc: number; prior_entries: number; url: string;
  steps: Array<{ name: string; quantity: number; unit_fc: number; earned_fc: number }>;
};
type PlanDetail = { label: string; text?: string; bp?: string };
type BonusPurchase = {
  strategy: keyof typeof PACHINKO_MODES; expected_bp: string; estimated: boolean; spent_fc: number; normal_draws: number; special_draws: number;
  special_tickets: number; bonus_coins: number; ss_upgrades: number; sss_upgrades: number; items: ShopLine[];
};
type BonusComparison = {
  item: BonusPurchase; coin: BonusPurchase;
  coin_alternatives: (BonusPurchase & { exchange_chances: { name: string; cost: number; reach_pct: number }[] })[];
  exchange_chances: { name: string; cost: number; item_pct: number; coin_pct: number }[];
  ticket_swap?: { upgraded: BonusPurchase; opened: BonusPurchase;
    exchange_chances: { name: string; cost: number; upgraded_pct: number; opened_pct: number }[] };
};
const PACHINKO_MODES = { normal: "일반만", special: "스페셜만", mixed: "혼합" };
type PachinkoStrategy = {
  strategy: keyof typeof PACHINKO_MODES; expected_bp: string; estimated: boolean; spent_fc: number;
  normal_draws: number; special_draws: number; items: ShopLine[]; details?: PlanDetail[]; optimized_bonus?: BonusComparison; festa?: PachinkoReceipt;
};
type ExchangeBox = {
  name: string; cost: number; quantity: number; limit: number | null; expected_bp: string | null; incomplete: boolean;
  mean_budget: number; budget_unit: "KRW" | "CASH" | "FC"; reach_pct?: number;
  budget_50?: number; budget_90?: number; expected_first_bp?: string;
  coin_bonus_quote?: { reach_pct?: number; budget_50: number; budget_90: number; expected_first_bp?: string };
  nearby?: { extra_won: number; total_won: number; reach_pct: number; expected_box_gain_bp: string | null };
};
type Special = {
  kind: "keys" | "pachinko"; label: string; url: string;
  exchange_boxes?: ExchangeBox[]; exchange_note?: string; bonus_rules_url?: string;
  plan: { expected_bp: string; estimated: boolean; spent_fc: number; items: ShopLine[]; note: string;
    strategy?: PachinkoStrategy["strategy"]; strategies?: PachinkoStrategy[];
    details: PlanDetail[]; optimized_bonus?: BonusComparison; festa?: PachinkoReceipt } | null;
};
type ItemEstimate = { name: string; url: string; price?: number; price_fc?: number; expected_bp: string; estimated: boolean; incomplete: boolean };
type InGame = { notice_url?: string; pending: string[]; expected: Plan | null; guaranteed: Plan | null;
  items: { name: string; price: number; limit: number; end: string; components: [string, number][];
    expected_bp: string | null; incomplete: boolean; reference_url?: string | null; within_budget?: boolean;
    terms_source?: string | null; price_source?: string | null }[] };
type ShopTarget = {
  target_bp: string; search_limit_won: number; festa_progress?: number | null;
  reinvestment?: CheckoutPlan[];
  options: { kind: string; label: string; paid_won: number; reaches_target: boolean; url: string;
    plan: { expected_bp: string; spent_fc?: number; guaranteed_bp?: string; incomplete?: boolean;
      estimated?: boolean; items: ShopLine[]; strategy?: PachinkoStrategy["strategy"]; black_festa?: BlackFesta } }[];
};
type CartProduct = { code: string; name: string; price: number; currency: "FC" | "CASH"; limit: number | null; coins: number };
type CartPlan = {
  paid_won: number; baseline_won: number | null; charged_won: number; initial_fc: number; reused_fc: number;
  pc_cash: number; pc_fc: number; reference_terms: boolean; pc_items: ShopLine[];
  topups: Array<ShopLine & { unit_won: number }>;
  steps: Array<ShopLine & { id: number; unit_fc: number; earned_fc: number; used_fc: number; balance_fc: number }>;
  ticket_steps?: { kind: "keys" | "pachinko"; strategy?: PachinkoStrategy["strategy"]; spent_fc: number;
    items: ShopLine[]; used_fc: number; balance_fc: number }[];
};
type CheckoutPlan = CartPlan & { kind: string; expected_bp: string; reaches_target: boolean };
type ShopRecommendation = {
  kind: string; label?: string; expected_bp: string; spent: number; paid_won: number;
  items?: ShopLine[]; checkout?: CheckoutPlan; incomplete?: boolean; reference_terms?: boolean;
};
type ShopCart = {
  plan: CartPlan | null; active: boolean; progress: number | null; error?: string; requested_cash?: number | null;
  products?: CartProduct[]; items?: Record<string, number>;
};
export type MembershipTier = "none" | "silver" | "gold";
type MembershipUpdate = { tier: MembershipTier; error?: string };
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
  retail_scope?: "web"; retail_scope_url?: string;
  ingame?: InGame;
  membership?: { tier: MembershipTier; available: boolean; url: string;
    used?: { fc: number; price: number; url: string }[] };
  exchange_only?: boolean;
  exchange_target?: number;
  scope?: "pachinko";
  pachinko_settings?: PachinkoSettings;
  target?: ShopTarget;
  cart?: ShopCart;
  recommendation?: ShopRecommendation;
  festa_progress?: number | null;
};

const number = new Intl.NumberFormat("ko-KR");
const percentText = (value: number | undefined) => value === undefined ? "—" : `${number.format(value)}%`;
const wonText = (value: number) => `${number.format(value)}원`;
const checkedAt = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric", hour: "numeric", minute: "2-digit" });

function expectedText(result: { expected_bp: string | null; estimated?: boolean }) {
  if (result.expected_bp === null) return "산정 불가";
  if (!result.estimated) return priceText(result.expected_bp);
  const amount = BigInt(result.expected_bp);
  const unit = amount >= 1_000_000_000n ? 10_000_000n : amount >= 1_000_000n ? 10_000n : amount >= 100_000n ? 1_000n : 1n;
  return "약 " + priceText(String(((amount + unit / 2n) / unit) * unit));
}

function meanBudgetText(box: ExchangeBox) {
  const step = box.budget_unit === "FC" ? 10 : 1000;
  return "약 " + exchangeBudgetText(box, Math.round(box.mean_budget / step) * step);
}

function exchangeBudgetText(box: ExchangeBox, amount: number) {
  const suffix = { KRW: "원", CASH: "캐시", FC: " FC" }[box.budget_unit];
  return number.format(amount) + suffix;
}

const eventDate = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric" });

function BlackFestaReward({ reward }: { reward: BlackFesta }) {
  const endDate = (until: string) => eventDate.format(Date.parse(until) - 1);
  return <details className={styles.shopExtra}>
    <summary>블랙 페스타 · 쓸돌 {number.format(reward.coins)}개 · <strong>평균 {number.format(Math.round(reward.expected_fc))} 기간제 FC</strong></summary>
    <p>최소 {number.format(reward.minimum_fc)} FC · 누적 보너스 {number.format(reward.bonus_fc)} FC 포함</p>
    <p>누적 참여 {number.format(reward.prior_entries)}회 → {number.format(reward.entries)}회</p>
    {reward.milestones.length > 0 && <p>{reward.milestones.map(row =>
      `${number.format(row.entries)}회 +${number.format(row.fc)} FC`).join(" · ")}</p>}
    {reward.next_bonus && <p>다음 보너스 {number.format(reward.next_bonus.fc)} FC까지 코인 {number.format(reward.next_bonus.remaining)}개</p>}
    <p>코인 참여 {endDate(reward.exchange_until)}까지 · 기간제 FC 사용 {endDate(reward.fc_until)}까지</p>
    <a href={reward.url} target="_blank" rel="noreferrer">넥슨 블랙 페스타 안내 ↗</a>
  </details>;
}

function ShopItems({ items }: { items: ShopLine[] }) {
  return <ul className={styles.shopItems}>{items.map(item => <li key={item.name}>
    <div>{item.url ? <a href={item.url} target="_blank" rel="noreferrer">{item.name}</a> : <span>{item.name}</span>}
      {item.channel === "pc" && <small>PC 인게임 · {number.format(item.unit_price ?? 0)}캐시</small>}</div>
    <span>{number.format(item.quantity)}개</span>
  </li>)}</ul>;
}

function ShopPlanDetails({ details }: { details: PlanDetail[] }) {
  return <dl className={styles.shopDetails}>
    {details.map(detail => <div key={detail.label}><dt>{detail.label}</dt>
      <dd>{detail.text}{detail.text && detail.bp && " · "}
        {detail.bp === "0" ? "0 BP" : detail.bp && expectedText({ expected_bp: detail.bp, estimated: true })}
      </dd>
    </div>)}
  </dl>;
}

function BonusPurchaseSummary({ plan }: { plan: BonusPurchase }) {
  return <>
    <p>{plan.normal_draws > 0 && `일반 ${number.format(plan.normal_draws)}회 · `}
      스페셜 {number.format(plan.special_draws)}회 개봉 · {number.format(plan.spent_fc)} FC
      {plan.sss_upgrades > 0 && ` · SSS ${number.format(plan.sss_upgrades)}회`}
      {plan.ss_upgrades > 0 && ` · SS ${number.format(plan.ss_upgrades)}회`}
    </p>
    <details><summary>구매 구성</summary><ShopItems items={plan.items} /></details>
  </>;
}

function PachinkoBonusComparison({ comparison }: { comparison: BonusComparison }) {
  const swap = comparison.ticket_swap;
  const exampleBox = swap?.exchange_chances.find(row => row.cost === 20);
  return <div className={styles.shopBonusComparison}>
    <strong>7회 보너스 수령별 최적 조합</strong>
    <div className={styles.shopBonusPlans}>
      <section><h5>아이템</h5><strong>{expectedText(comparison.item)}</strong>
        <BonusPurchaseSummary plan={comparison.item} /></section>
      <section><h5>프리미엄 코인 {number.format(comparison.coin.bonus_coins)}개</h5>
        <strong>{expectedText(comparison.coin)}</strong><BonusPurchaseSummary plan={comparison.coin} /></section>
    </div>
    <p>같은 예산에서 참여권 구매와 업그레이드를 각각 다시 골랐어요. 코인 교환 BP도 포함돼요.</p>
    {comparison.exchange_chances.length > 0 && <details>
      <summary>최적 조합의 상자 교환 확률</summary>
      <p>각 조합에서 기대 BP를 우선해 게임판 보상을 고를 때, 상자 1개에 필요한 코인을 모을 확률이에요.</p>
      <ul className={styles.shopItems}>
        {comparison.exchange_chances.map(row => <li key={row.name}>
          <span>{row.name} · {number.format(row.cost)}개</span>
          <span>아이템 {percentText(row.item_pct)} → 코인 {percentText(row.coin_pct)}</span>
        </li>)}
      </ul>
    </details>}
    {comparison.coin_alternatives.length > 1 && <details>
      <summary>코인 수령 · SSS 업그레이드 vs 추가 개봉</summary>
      {swap && <p>
        같은 {number.format(swap.upgraded.spent_fc)} FC에서 SSS에 쓸 참여권 4장만 추가 개봉으로 바꾸면
        기대 BP가 {expectedText(swap.upgraded)}에서 {expectedText(swap.opened)}로 달라져요.
        {exampleBox && <> {number.format(exampleBox.cost)}코인 상자 교환 확률은
          {" "}{percentText(exampleBox.upgraded_pct)} → {percentText(exampleBox.opened_pct)}예요.</>}
      </p>}
      <div className={styles.shopBonusPlans}>
        {comparison.coin_alternatives.map(plan => <section key={String(plan.sss_upgrades > 0)}>
          <h5>{plan.sss_upgrades ? "참여권 4장씩 SSS에 사용" : "참여권 전부 개봉"}</h5>
          <strong>{expectedText(plan)}</strong>
          <p>보너스 코인 {number.format(plan.bonus_coins)}개</p>
          <BonusPurchaseSummary plan={plan} />
          {!!plan.exchange_chances.length && <ul className={styles.shopItems}>
            {plan.exchange_chances.map(row => <li key={row.name}>
              <span>{row.name} · {number.format(row.cost)}개</span><span>{percentText(row.reach_pct)}</span>
            </li>)}
          </ul>}
        </section>)}
      </div>
    </details>}
  </div>;
}

function PachinkoControls({ data, onChange, disabled }: {
  data: PachinkoSettings; onChange?: (question: string) => void; disabled?: boolean;
}) {
  return <div className={styles.shopPachinkoControls}>
    {data.reset_label && <p>판 운영 · {data.reset_label}</p>}
    {data.festa_available && onChange && <label>
      <input type="checkbox" checked={data.festa} disabled={disabled} onChange={event =>
        onChange(event.target.checked ? "빠칭코 쓸돌 FC 적용" : "빠칭코 쓸돌 FC 제외")} />
      <span>쓸돌 FC 재사용{data.festa && ` · 누적 ${number.format(data.progress)}회부터`}</span>
    </label>}
  </div>;
}

function PachinkoReceiptDetails({ receipt }: { receipt: PachinkoReceipt }) {
  return <details className={styles.shopExtra}>
    <summary>쓸돌 FC 재사용 · {number.format(receipt.used_fc)} FC</summary>
    <p>새로 적립한 쓸돌 {number.format(receipt.coins)}개 · 최소 {number.format(receipt.earned_fc)} FC를 받는 기준</p>
    <ol className={styles.shopItems}>
      {receipt.steps.map((step, index) => <li key={index}>
        <span>{step.name} × {number.format(step.quantity)}</span>
        <span>{number.format(step.unit_fc)} FC/개 · +{number.format(step.earned_fc)} FC 적립</span>
      </li>)}
    </ol>
    <a href={receipt.url} target="_blank" rel="noreferrer">넥슨 블랙 페스타 안내 ↗</a>
  </details>;
}

function PachinkoBudget({ event, unit }: { event: Special; unit: string }) {
  const plan = event.plan;
  const strategies = plan?.strategies;
  if (!plan || !strategies?.length) return <p>현재 예산에서 빠칭코의 기대 BP를 계산할 수 없어요.</p>;
  return <>
    {plan.optimized_bonus && <PachinkoBonusComparison comparison={plan.optimized_bonus} />}
    <div className={styles.shopPlans} aria-label="빠칭코 방식별 기대 BP">
      {strategies.map(strategy => {
        const leading = strategies.length > 1 && strategy.strategy === plan.strategy;
        return <article className={styles.shopPlan} key={strategy.strategy} data-leading={leading}>
          <div className={styles.shopCardHeading}>
            <h4>{PACHINKO_MODES[strategy.strategy]}</h4>
            {leading && <span>기대 BP 1위</span>}
          </div>
          <strong className={styles.shopAmount}>{expectedText(strategy)}</strong>
          <p>{number.format(strategy.spent_fc)} {unit} 사용</p>
          {strategy.details && <ShopPlanDetails details={strategy.details} />}
          {strategy.festa && <PachinkoReceiptDetails receipt={strategy.festa} />}
          {strategy.optimized_bonus && (plan.optimized_bonus?.item.strategy !== strategy.strategy ||
            plan.optimized_bonus?.coin.strategy !== strategy.strategy) && <details>
            <summary>이 방식의 보너스 비교</summary><PachinkoBonusComparison comparison={strategy.optimized_bonus} />
          </details>}
          <details><summary>구매 구성</summary><ShopItems items={strategy.items} /></details>
        </article>;
      })}
    </div>
    <details className={styles.shopExtra}><summary>계산 기준</summary><p>{plan.note}</p></details>
  </>;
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
      {plan.optimized_bonus && <PachinkoBonusComparison comparison={plan.optimized_bonus} />}
    </details>)}
  </div>;
}

function ExchangeBoxes({ event, expanded }: { event: Special; expanded?: boolean }) {
  const boxes = event.exchange_boxes;
  if (!boxes?.length) return null;
  const currency = event.kind === "keys" ? "열쇠" : "프리미엄 코인";
  const showChance = boxes.some(box => box.reach_pct !== undefined);
  const hasNearby = boxes.some(box => box.nearby);
  return <details className={styles.shopBoxPanel} open={expanded || undefined}>
    <summary><strong>{event.kind === "pachinko" ? "코인 우선 상자 교환" : `${event.label} 교환 상자`}</strong><span>{boxes.length}종{hasNearby && " · 추가 예산 비교"}</span></summary>
    {event.kind === "pachinko" && event.exchange_note && <p className={styles.shopExchangeNote}>{event.exchange_note}</p>}
    <table className={styles.shopExchanges} data-chance={showChance} aria-label={`${event.label} 상자 비교`}>
      <thead><tr><th scope="col">교환 상자</th><th scope="col">상자당 기대 BP</th><th scope="col">첫 교환 예산</th>
        {showChance && <th scope="col">{event.kind === "pachinko" ? "코인 우선 교환 확률" : "내 예산 교환 확률"}</th>}</tr></thead>
      {boxes.map(box => <tbody key={box.name}><tr>
        <th scope="row"><strong>{box.name.replace(/^\[열쇠 \d+개\]\s*/, "").replace(/\s*\(\d{1,2}\.\d{1,2}\)$/, "")}</strong>
          <small>{currency} {number.format(box.cost)}개{box.limit !== null && ` · 최대 ${box.limit}회`}{box.quantity > 1 && ` · ${box.quantity}개 지급`}</small></th>
        <td><span aria-hidden="true">기대 BP</span><strong>{expectedText({ ...box, estimated: true })}</strong>
          {box.expected_bp && box.incomplete && <small>확인된 보상</small>}</td>
        <td><span aria-hidden="true">첫 교환 예산</span>
          {box.budget_50 !== undefined && <small className={styles.shopBudgetTarget}><b>50%</b> {exchangeBudgetText(box, box.budget_50)}</small>}
          {box.budget_90 !== undefined && <small className={styles.shopBudgetTarget}><b>90%</b> {exchangeBudgetText(box, box.budget_90)}</small>}
          <small>평균 {meanBudgetText(box)}</small>
          {!showChance && box.coin_bonus_quote && <small>코인 수령 시 50% {exchangeBudgetText(box, box.coin_bonus_quote.budget_50)}
            {" · "}90% {exchangeBudgetText(box, box.coin_bonus_quote.budget_90)}</small>}
        </td>
        {showChance && <td><span aria-hidden="true">교환 확률</span>
          {box.coin_bonus_quote ? <>
            <small>보너스 아이템 <b>{percentText(box.reach_pct)}</b></small>
            <small>보너스 코인 <b>{percentText(box.coin_bonus_quote.reach_pct)}</b></small>
          </> : <strong>{percentText(box.reach_pct)}</strong>}
        </td>}
      </tr>{box.nearby && <tr className={styles.shopExchangeExtra}><td colSpan={showChance ? 4 : 3}>
        <div className={styles.shopExchangeNearby}>
          <strong>+{number.format(box.nearby.extra_won)}원</strong>
          <span>교환 확률 <b>{number.format(box.reach_pct ?? 0)}% → {number.format(box.nearby.reach_pct)}%</b></span>
          <small>총 {number.format(box.nearby.total_won)}원{box.nearby.expected_box_gain_bp && Number(box.nearby.expected_box_gain_bp) > 0 &&
            ` · 첫 상자 기대 BP +${expectedText({ expected_bp: box.nearby.expected_box_gain_bp, estimated: true }).replace(/^약 /, "")}`}</small>
        </div>
      </td></tr>}</tbody>)}
    </table>
    <details className={styles.shopExtra}><summary>계산 기준과 출처</summary>
      {event.kind !== "pachinko" && event.exchange_note && <p>{event.exchange_note}</p>}
      <p>50%와 90%는 각 교환 확률에 처음 도달하는 예산이에요. 평균은 첫 교환 비용을 여러 번 계산해 평균한 값이에요.</p>
      {event.bonus_rules_url && <p>첫 교환 예산과 추가 예산 비교는 보너스를 아이템으로 받을 때의 값이에요.</p>}
      <a href={event.url} target="_blank" rel="noreferrer">넥슨 공식 교환소 ↗</a>
      {event.bonus_rules_url && <> · <a href={event.bonus_rules_url} target="_blank" rel="noreferrer">넥슨 공식 보너스 안내 ↗</a></>}
    </details>
  </details>;
}

function InGameProducts({ data }: { data: InGame }) {
  if (!data.items.length && !data.pending.length) return null;
  return <details className={styles.shopExtra}>
    <summary>인게임 전용 상품{data.pending.length > 0 && ` · 조건 확인 대기 ${data.pending.length}종`}</summary>
    {data.items.map(item => <div key={item.name} className={styles.shopInGameItem}>
      <strong>{item.name}</strong>
      <p>{number.format(item.price)}캐시 · {item.limit === 0 ? "이전 구매 반영" : item.reference_url ? "1회 구매 기준" : `${item.limit}회까지`} · {checkedAt.format(new Date(item.end))}까지</p>
      {item.within_budget === false ? <p>현재 예산 초과</p> : item.limit > 0 &&
        <p>상품당 {expectedText({ ...item, estimated: true })}{item.incomplete && " · 확인된 보상 기준"}</p>}
      <ShopItems items={item.components.map(([name, quantity]) => ({ name, quantity }))} />
      {item.terms_source === "user_ingame_screenshot" && <p>가격은 사용자 제보, 구성·구매 한도·종료일은 인게임 화면 확인 기준</p>}
      {item.reference_url && <a href={item.reference_url} target="_blank" rel="noreferrer">
        {item.terms_source === "user_ingame_screenshot" ? "인게임 상품 안내 ↗" : "구성과 기간 참고 · FCGG ↗"}
      </a>}
    </div>)}
    {data.pending.map(name => <div className={styles.shopInGameItem} key={name}>
      <strong>{name}</strong><p>공식 공지에서 PC 전용 판매를 확인했어요. 가격·구매 한도·구성품·판매 기간이 확인되면 예산 비교에 포함돼요.</p>
    </div>)}
    {data.notice_url && <a href={data.notice_url} target="_blank" rel="noreferrer">넥슨 유료화 상품 판매 공지 ↗</a>}
  </details>;
}

function ShopFundingSelect({ tier, onChange, disabled, update }: {
  tier: MembershipTier; onChange: (tier: MembershipTier) => void; disabled?: boolean; update?: MembershipUpdate;
}) {
  return <div className={styles.shopFundingOption}>
    <label>충전 조건
    <select value={update && !update.error ? update.tier : tier} disabled={disabled}
      onChange={event => onChange(event.target.value as MembershipTier)}>
      <option value="none">일반 충전</option><option value="silver">실버 멤버십</option><option value="gold">골드 이상 멤버십</option>
    </select>
    </label>
    {update && (update.error ? <p className={styles.optionError} role="alert">{update.error}</p>
      : <span className={styles.optionStatus} role="status"><span className={styles.sendSpinner} aria-hidden="true" /> 계산 중</span>)}
  </div>;
}

function cartPrice(product: CartProduct) {
  return `${number.format(product.price)} ${product.currency === "FC" ? "FC" : "캐시"}`;
}

function ShopCartPicker({ cart, onCartSubmit, disabled }: {
  cart: ShopCart; onCartSubmit?: (question: string) => void; disabled?: boolean;
}) {
  const products = cart.products ?? [];
  const [code, setCode] = useState("");
  const [items, setItems] = useState(cart.items ?? {});
  const product = products.find(row => row.code === code);
  const selected = products.filter(row => items[row.code]);
  const stale = Object.keys(items).filter(key => !products.some(row => row.code === key));
  const blocked = disabled || !onCartSubmit;
  const total = Object.values(items).reduce((sum, count) => sum + count, 0);
  const overLimit = total > 100 || stale.length > 0 || selected.some(row => row.limit !== null && items[row.code] > row.limit);
  function setQuantity(key: string, quantity: number) {
    setItems(current => {
      const next = { ...current };
      if (quantity > 0) next[key] = quantity;
      else delete next[key];
      return next;
    });
  }
  return <div className={styles.shopCartPicker}>
    <p>{cart.error || "살 상품을 고르고 수량을 정하면 최소 초기 충전액을 계산해요."}</p>
    <div className={styles.shopCartControls}>
      <label>상품 선택
        <select value={code} disabled={blocked} onChange={event => setCode(event.target.value)}>
          <option value="">웹샵·인게임 상품</option>
          {products.map(row => <option value={row.code} key={row.code}>
            {cartPrice(row)} · {row.name}{cart.active && row.coins > 0 ? ` · 쓸돌 ${row.coins}개` : ""}
          </option>)}
        </select>
      </label>
      <button type="button" className="btn secondary" disabled={blocked || !product || total >= 100 ||
        (items[code] ?? 0) >= (product.limit ?? 100)} onClick={() => setQuantity(code, (items[code] ?? 0) + 1)}>추가</button>
    </div>
    {selected.length > 0 && <ul className={styles.shopItems}>{selected.map(row => <li key={row.code}>
      <div><strong>{row.name}</strong><p>{cartPrice(row)}{row.limit !== null && ` · 남은 한도 ${row.limit}개`}</p></div>
      <div className={styles.shopCartQuantity}>
        <input aria-label={`${row.name} 수량`} type="number" min={1} max={row.limit ?? 100} value={items[row.code]}
          disabled={blocked} onChange={event => {
            const value = event.target.valueAsNumber;
            if (Number.isInteger(value) && value > 0) setQuantity(row.code, value);
          }} />
        <button type="button" className="btn secondary" disabled={blocked} onClick={() => setQuantity(row.code, 0)}>삭제</button>
      </div>
    </li>)}</ul>}
    {stale.length > 0 && <button type="button" className="btn secondary" disabled={blocked}
      onClick={() => setItems(current => Object.fromEntries(Object.entries(current).filter(([key]) => !stale.includes(key))))}>
      판매 종료·한도 소진 상품 빼기
    </button>}
    <button type="button" className="btn" disabled={blocked || !selected.length || overLimit} onClick={() =>
      onCartSubmit?.(`쓸돌 장바구니 ${selected.map(row => `상품코드 ${row.code} ${items[row.code]}개`).join(", ")}`)}>
      최소 초기 충전액 계산
    </button>
  </div>;
}

function CheckoutSteps({ plan, cashUnit = "원", usingBalance = false }: { plan: CartPlan; cashUnit?: string; usingBalance?: boolean }) {
  return <ol className={styles.shopReuseSteps}>
    {plan.initial_fc > 0 && <li><strong>{usingBalance ? "보유 FC로 시작" : `${number.format(plan.charged_won)}${cashUnit} 충전`}</strong>
      <p>{number.format(plan.initial_fc)} FC{!usingBalance && " 확보"}</p>
      {plan.topups.length > 0 && <details className={styles.shopExtra}><summary>충전 상품 보기</summary><ul className={styles.shopItems}>
        {plan.topups.map(item => <li key={item.url}><a href={item.url} target="_blank" rel="noreferrer">{item.name}</a>
          <span>{number.format(item.unit_won)}{cashUnit} × {item.quantity}</span></li>)}</ul></details>}
    </li>}
    {plan.pc_items.length > 0 && <li><strong>인게임 상품 구매 · {number.format(plan.pc_cash)}캐시</strong><ShopItems items={plan.pc_items} />
      {plan.pc_fc > 0 && <p>코인 교환으로 최소 +{number.format(plan.pc_fc)} 기간제 FC</p>}
      {plan.reference_terms && <p>인게임 상품 구성과 코인 수는 참고 자료 기준</p>}
    </li>}
    {plan.steps.map((step, index) => <li key={`${step.id}-${index}`}>
      <a href={step.url} target="_blank" rel="noreferrer">{step.name}</a>
      <p>{number.format(step.unit_fc)} FC{step.quantity > 1 && ` × ${step.quantity}개`}
        {step.used_fc > 0 && ` · 기간제 FC ${number.format(step.used_fc)} 사용`}</p>
      {step.earned_fc > 0 && <p><b>코인 교환 후 최소 +{number.format(step.earned_fc)} 기간제 FC</b>
        {step.quantity > 1 && " · 한 개씩 결제하고 교환"}</p>}
      <p>교환 후 잔액 {number.format(step.balance_fc)} FC</p>
    </li>)}
    {plan.ticket_steps?.map(ticket => <li key={ticket.kind}>
      <strong>{ticket.kind === "keys" ? "열쇠 상자 구매" : "빠칭코 참여권 구매"}{ticket.strategy && ` · ${PACHINKO_MODES[ticket.strategy]}`}</strong>
      <p>{number.format(ticket.spent_fc)} FC{ticket.used_fc > 0 && ` · 기간제 FC ${number.format(ticket.used_fc)} 사용`}</p>
      <ShopItems items={ticket.items} /><p>결제 후 잔액 {number.format(ticket.balance_fc)} FC</p>
    </li>)}
  </ol>;
}

function checkoutLabel(plan: CheckoutPlan) {
  return [plan.steps.length || plan.pc_items.length ? "패키지" : "",
    ...(plan.ticket_steps ?? []).map(ticket => ticket.kind === "keys" ? "열쇠 상점" : "빠칭코")].filter(Boolean).join(" + ");
}

function ShopBest({ plan, unit = "KRW", goal, reached, progress }: {
  plan: ShopRecommendation; unit?: ShopComparison["budget_unit"]; goal?: string; reached?: boolean; progress?: number | null;
}) {
  const money = unit === "KRW" || unit === "CASH";
  const cashUnit = unit === "CASH" ? "캐시" : "원";
  const checkout = plan.checkout;
  const saving = checkout?.baseline_won != null ? checkout.baseline_won - checkout.paid_won : 0;
  return <article className={styles.shopBest}>
    <h4>{goal ? reached ? "목표 기댓값 도달 · 비교한 조합 중 최소" : `목표 ${goal} 미달 · 계산 범위 내 최대` : "예산 내 최고 기댓값 · 비교한 조합 기준"}</h4>
    <dl className={styles.shopBestMetrics}>
      <div><dt>{money ? "결제액" : "필요한 보유 재화"}</dt>
        <dd>{money ? `${number.format(plan.paid_won)}${cashUnit}` : `${number.format(plan.spent)} ${unit}`}</dd></div>
      <div><dt>기대 BP</dt><dd>{expectedText({ expected_bp: plan.expected_bp, estimated: true })}</dd></div>
    </dl>
    <p><b>{checkout ? checkoutLabel(checkout) : plan.label}</b>
      {checkout && checkout.reused_fc > 0 && ` · 쓸돌 FC ${number.format(checkout.reused_fc)} 사용`}</p>
    {saving > 0 && money && <p>같은 구성에서 쓸돌 FC로 <b>{number.format(saving)}{cashUnit} 절약</b></p>}
    {checkout && checkout.reused_fc > 0 && progress != null && <p>쓸돌 누적 {number.format(progress)}회 이후의 확정 보상 기준</p>}
    {checkout?.reference_terms || plan.reference_terms ? <p>인게임 상품 조건은 참고 자료 기준</p>
      : plan.incomplete && <p>확인한 보상과 판매 조건 기준</p>}
    <details className={styles.shopExtra}><summary>{checkout ? "충전 상품과 구매 순서" : "구매 구성 보기"}</summary>
      {checkout ? <CheckoutSteps plan={checkout} cashUnit={cashUnit} usingBalance={!money} /> : <ShopItems items={plan.items ?? []} />}
    </details>
  </article>;
}

function ShopCartComparison({ data, onCartSubmit, fundingControl, disabled }: {
  data: ShopComparison & { cart: ShopCart }; onCartSubmit?: (question: string) => void;
  fundingControl?: ReactNode; disabled?: boolean;
}) {
  const { cart } = data;
  const plan = cart.plan;
  return <section className={styles.shopComparison} aria-label="쓸돌 장바구니 계산">
    <div className={styles.shopHeading}><h3>쓸돌 장바구니</h3>{fundingControl}
    </div>
    {!plan ? <ShopCartPicker key={JSON.stringify(cart.items)} cart={cart} onCartSubmit={onCartSubmit} disabled={disabled} /> : <>
      <div className={styles.shopCartAmounts}>
        <div><p>{plan.pc_cash > 0 ? "필요한 총 현금" : "처음 충전할 현금"}</p><strong>{wonText(plan.paid_won)}</strong>
          {plan.baseline_won !== null && plan.baseline_won > plan.paid_won &&
            <p><b>{wonText(plan.baseline_won - plan.paid_won)} 절약</b></p>}
        </div>
        {plan.baseline_won !== null && <div><p>쓸돌 FC 미사용</p><strong>{wonText(plan.baseline_won)}</strong></div>}
      </div>
      {cart.requested_cash != null && <p>
        {wonText(cart.requested_cash)} 기준 {cart.requested_cash < plan.paid_won
          ? <b>{wonText(plan.paid_won - cart.requested_cash)} 더 필요해요.</b> : <b>선택한 상품을 모두 결제할 수 있어요.</b>}
      </p>}
      {data.membership?.tier !== "none" && data.membership?.available === false &&
        <p>멤버십 상품을 확인할 수 없어 일반 충전으로 계산했어요.</p>}
      {plan.pc_cash > 0 && <p>FC 충전 {wonText(plan.charged_won)} + 인게임 캐시 결제 {wonText(plan.pc_cash)}</p>}
      <CheckoutSteps plan={plan} />
      {cart.active ? <p>누적 {number.format(cart.progress ?? 0)}회에서 시작해 코인당 최소 10 FC와 확정 보너스를 반영했어요.
        상품별 판매 기한 내에 결제하고 기간제 FC는 12월 31일까지 사용해야 해요.{" "}
        <a href="https://shop.fconline.nexon.com/Events/261126/BlackFesta" target="_blank" rel="noreferrer">공식 안내 ↗</a></p>
        : <p>현재는 이 블랙 페스타의 기간제 FC 교환 기간이 아니에요.</p>}
      {onCartSubmit && <button type="button" className="btn secondary" disabled={disabled}
        onClick={() => onCartSubmit("쓸돌 장바구니 수정")}>상품·수량 수정</button>}
    </>}
  </section>;
}

function ShopTargetComparison({ target, data, fundingControl }: {
  target: ShopTarget; data: ShopComparison; fundingControl?: ReactNode;
}) {
  const lead = target.options[0];
  const checkout = target.reinvestment?.[0];
  const checkoutLeads = checkout && (!lead || (checkout.reaches_target
    ? !lead.reaches_target || checkout.paid_won < lead.paid_won ||
      checkout.paid_won === lead.paid_won && BigInt(checkout.expected_bp) > BigInt(lead.plan.expected_bp)
    : !lead.reaches_target && BigInt(checkout.expected_bp) > BigInt(lead.plan.expected_bp)));
  const best: ShopRecommendation | undefined = checkoutLeads ? { ...checkout, spent: checkout.initial_fc, checkout } : lead && {
    kind: lead.kind, label: lead.label, paid_won: lead.paid_won, spent: lead.plan.spent_fc ?? 0,
    expected_bp: lead.plan.expected_bp, items: lead.plan.items, incomplete: lead.plan.incomplete,
  };
  const label = priceText(target.target_bp);
  return <section className={styles.shopComparison} aria-label="목표 BP 예산 비교">
    <div className={styles.shopHeading}>
      <h3>{label}에 필요한 예산</h3>
      <span>{checkedAt.format(new Date(data.checked_at))} 확인</span>
    </div>
    {best ? <ShopBest plan={best} goal={label} reached={checkoutLeads ? checkout.reaches_target : lead?.reaches_target}
      progress={target.festa_progress} /> : <p>목표 예산을 계산할 수 있는 판매 상품과 보상 정보를 확인하지 못했어요.</p>}
    {fundingControl}
    {data.membership?.tier !== "none" && data.membership?.available === false &&
      <p>멤버십 상품을 확인할 수 없어 일반 충전으로 계산했어요.</p>}
    {target.festa_progress != null && !best?.checkout?.reused_fc && <p>쓸돌 누적 {number.format(target.festa_progress)}회 기준</p>}
    {best && (checkoutLeads ? !checkout.reaches_target : !lead?.reaches_target) &&
      <p>비교한 결제 범위는 최대 {wonText(target.search_limit_won)}이에요.</p>}
    {!!(target.options.length || target.reinvestment?.length) && <details className={styles.shopExtra}>
      <summary>다른 구매 방식 비교</summary><div className={styles.shopPlans}>
      {target.reinvestment?.filter(plan => plan !== best?.checkout).map(plan => <article className={styles.shopPlan} key={plan.kind}>
        <div className={styles.shopCardHeading}><h4>{checkoutLabel(plan)}</h4></div>
        <strong className={styles.shopAmount}>{wonText(plan.paid_won)}</strong>
        <p>{plan.reaches_target ? "목표 도달" : "목표 미달"} · 기대 BP {expectedText({ ...plan, estimated: true })}</p>
        <details className={styles.shopExtra}><summary>충전 상품과 구매 순서</summary><CheckoutSteps plan={plan} /></details>
      </article>)}
      {target.options.map(row => <article className={styles.shopPlan} key={row.kind}>
        <div className={styles.shopCardHeading}><h4>{row.label}</h4>
          {row.plan.strategy && <span>{PACHINKO_MODES[row.plan.strategy]}</span>}</div>
        <strong className={styles.shopAmount}>{number.format(row.paid_won)}원</strong>
        <p>{row.reaches_target ? "목표 도달" : "목표 미달"} · 기대 BP {expectedText(row.plan)}</p>
        {row.plan.guaranteed_bp && row.plan.guaranteed_bp !== "0" && <p>즉시 확정 BP {priceText(row.plan.guaranteed_bp)}</p>}
        {row.plan.incomplete && <p>보상 또는 조건을 확인한 범위 기준</p>}
        {row.plan.black_festa && <BlackFestaReward reward={row.plan.black_festa} />}
        <details><summary>구매 구성</summary><ShopItems items={row.plan.items} />
          {row.url && <a href={row.url} target="_blank" rel="noreferrer">공식 상점 ↗</a>}</details>
      </article>)}
    </div></details>}
    <p>보유 FC·BP 0 기준이에요. 선수팩은 판매 수수료 차감 전 기준가로 계산하며, 실제 획득 BP는 개봉 결과에 따라 달라져요.</p>
  </section>;
}

export function ScoutShopComparison({ data, onMembershipChange, onCartSubmit, onPachinkoChange, disabled, membershipUpdate }: {
  data: ShopComparison; onMembershipChange?: (tier: MembershipTier) => void; onCartSubmit?: (question: string) => void;
  onPachinkoChange?: (question: string) => void; disabled?: boolean;
  membershipUpdate?: MembershipUpdate;
}) {
  const fundingControl = data.membership && onMembershipChange && <ShopFundingSelect tier={data.membership.tier}
    onChange={onMembershipChange} disabled={disabled} update={membershipUpdate} />;
  if (data.cart) return <ShopCartComparison data={{ ...data, cart: data.cart }} onCartSubmit={onCartSubmit}
    fundingControl={fundingControl} disabled={disabled} />;
  if (data.target) return <ShopTargetComparison target={data.target} data={data} fundingControl={fundingControl} />;
  const unit = data.spend_unit ?? "FC";
  const budget = number.format(data.budget_amount ?? data.budget_won ?? 0);
  const charged = data.budget_unit === "KRW" || data.budget_unit === "CASH" || data.budget_unit === undefined;
  const title = data.exchange_only ? "교환 상자 비교" : charged
    ? data.budget_unit === "CASH" ? `${budget} 넥슨캐시 예산 비교` : `${budget}원 예산 비교`
    : `보유 ${budget} ${unit} 비교`;
  if (data.exchange_target) {
    const event = data.special?.find(row => row.kind === "pachinko");
    return <section className={styles.shopComparison} aria-label="프리미엄 코인 교환 확률">
      <div className={styles.shopHeading}><h3>{title} · 코인 {data.exchange_target}개 상자</h3>
        <span>{checkedAt.format(new Date(data.checked_at))} 확인</span></div>
      {event?.exchange_boxes?.map(box => {
        const coin = box.coin_bonus_quote;
        const expected = coin ? coin.expected_first_bp : box.expected_first_bp;
        return <article key={box.name} className={styles.shopBest}>
          <h4>{box.name}</h4>
          <dl className={styles.shopBestMetrics}>
            <div><dt>{coin ? "보너스도 코인으로 받을 때 교환 확률" : "내 예산에서 첫 교환 확률"}</dt>
              <dd>{percentText(coin?.reach_pct ?? box.reach_pct)}</dd></div>
            <div><dt>교환한 상자 1개 기대 BP</dt><dd>{expectedText({ ...box, estimated: true })}</dd></div>
          </dl>
          {expected !== undefined && <p>교환 확률을 반영한 첫 교환 기대 BP <b>{priceText(expected)}</b> · 상자 보상만 계산</p>}
          {coin && <p>7회 보너스를 아이템으로 받으면 교환 확률 <b>{percentText(box.reach_pct)}</b>
            {box.expected_first_bp !== undefined && <> · 첫 교환 기대 BP <b>{priceText(box.expected_first_bp)}</b></>}</p>}
          {box.incomplete && <p>가치를 확인한 보상 기준</p>}
        </article>;
      })}
      {event && <ExchangeBoxes event={event} />}
      {event && <p><a href={event.url} target="_blank" rel="noreferrer">넥슨 공식 교환소 ↗</a></p>}
    </section>;
  }
  const pachinko = data.scope === "pachinko" ? data.special?.find(event => event.kind === "pachinko") : undefined;
  const categories = [
    { label: data.ingame?.expected ? "웹샵 패키지" : "일반 패키지", kind: "retail", plan: data.expected, url: "" },
    ...(data.ingame?.expected ? [{ label: data.ingame.expected.reference_terms ? "인게임 1회 포함" : "인게임 포함", kind: "ingame", plan: data.ingame.expected, url: data.ingame.notice_url ?? "" }] : []),
    ...(data.special ?? []),
  ];
  const highest = categories.reduce((best, row) => {
    const value = BigInt(row.plan?.expected_bp ?? "0");
    return value > best ? value : best;
  }, BigInt(data.recommendation?.expected_bp ?? "0"));
  return <section className={styles.shopComparison} aria-label="웹샵 상품 비교">
    <div className={styles.shopHeading}>
      <h3>{pachinko ? `${pachinko.label} · ${title}` : title}</h3>
      <span>{checkedAt.format(new Date(data.checked_at))} 확인</span>
    </div>
    {!pachinko && data.recommendation && <ShopBest plan={data.recommendation} unit={data.budget_unit} progress={data.festa_progress} />}
    {data.purchase_history?.length ? <details className={styles.shopExtra}>
      <summary>반영한 상품 구매 횟수</summary>
      <ul className={styles.shopItems}>{data.purchase_history.map(row => <li key={row.name}>
        <span>{row.name}</span><span>{number.format(row.purchased)}회 구매{row.remaining !== null && ` · ${number.format(row.remaining)}회 남음`}</span>
      </li>)}</ul>
    </details> : !pachinko && data.status === "ready" && data.purchase_history && <p>일반 상품 이전 구매 0회 기준</p>}
    {data.exchange_only && data.special?.map(event => <ExchangeBoxes key={event.kind} event={event} expanded />)}
    {data.exchange_only && <p>선수팩은 수수료 차감 전 데이터센터 기준가를 사용했어요.</p>}
    {data.status === "ready" && !data.exchange_only && <>
      {charged && <div className={styles.shopFunding}>
        <p>최대 <strong>{number.format(data.spend_budget ?? data.fc_budget ?? 0)} FC</strong>
          {data.membership?.tier === "none" || !data.membership?.available ? " · 일반 충전" : " · 멤버십 기준"}</p>
        {fundingControl}
      </div>}
      {data.membership && data.membership.tier !== "none" && <p className={styles.shopDiscounts}>
        {data.membership.available ? (data.membership.used?.length ?
          <>최대 FC 계산에 적용된 월 1회 할인 {data.membership.used.map(item => <a key={item.url} href={item.url} target="_blank" rel="noreferrer">
            {number.format(item.fc)} FC
          </a>)}</> : "이 예산에서 적용 가능한 월간 할인 상품이 없어요.") : "멤버십 상품을 확인할 수 없어 일반 충전으로 계산했어요."}
      </p>}
      {data.retail_scope === "web" && !data.ingame && <p>일반 패키지는 공식 웹 상점 기준이에요. {data.retail_scope_url &&
        <a href={data.retail_scope_url} target="_blank" rel="noreferrer">인게임 전용 상품 안내 ↗</a>}</p>}
      {pachinko && data.pachinko_settings &&
        <PachinkoControls data={data.pachinko_settings} onChange={onPachinkoChange} disabled={disabled} />}
      {pachinko ? <PachinkoBudget event={pachinko} unit={unit} /> : <details className={styles.shopExtra} open={!data.recommendation}>
        <summary>상품·상점별 비교</summary><div className={styles.shopPlans}>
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
              {"reference_terms" in plan && plan.reference_terms ? <p>상세 조건은 참고 자료 기준</p> :
                "incomplete" in plan && plan.incomplete && <p>가치를 확인한 보상 기준</p>}
              {"direct_cash" in plan && plan.direct_cash ? <p>총 {number.format(plan.spent_cash ?? plan.paid_won ?? 0)}{data.budget_unit === "CASH" ? "캐시" : "원"} · 인게임 {number.format(plan.direct_cash)}캐시{(plan.spent_fc ?? 0) > 0 && ` + 웹샵 ${number.format(plan.spent_fc ?? 0)} FC`}</p> :
              <p>{number.format(("spent_amount" in plan ? plan.spent_amount : undefined) ?? plan.spent_fc ?? 0)} {unit} 사용
                {"remaining_amount" in plan && !charged && plan.remaining_amount !== undefined && <> · {number.format(plan.remaining_amount)} {unit} 남음</>}
              </p>}
              {"details" in plan && <ShopPlanDetails details={plan.details} />}
              {"black_festa" in plan && plan.black_festa && <BlackFestaReward reward={plan.black_festa} />}
              <details><summary>구매 구성{kind !== "retail" && "과 계산 기준"}</summary>
                <ShopItems items={plan.items} />
                {kind === "pachinko" && "strategies" in plan && plan.strategies && plan.strategies.length > 1 &&
                  <PachinkoStrategies strategies={plan.strategies} leading={plan.strategy} unit={unit} />}
                {kind === "pachinko" && "optimized_bonus" in plan && plan.optimized_bonus &&
                  <PachinkoBonusComparison comparison={plan.optimized_bonus} />}
                {"note" in plan && <p>{plan.note}</p>}
                {kind === "retail" && "incomplete" in plan && plan.incomplete &&
                  <p>가치를 확인하지 못한 교환 재료와 보상을 제외했어요.</p>}
                {url && <a href={url} target="_blank" rel="noreferrer">공식 상점 안내 ↗</a>}
              </details>
            </> : <p>보상 가치를 충분히 확인하지 못해 기댓값을 표시할 수 없어요.</p>}
          </article>;
        })}
      </div></details>}
      {data.ingame && <InGameProducts data={data.ingame} />}
      {data.special?.map(event => <ExchangeBoxes key={event.kind} event={event} />)}
      {data.ingame?.guaranteed && <details className={styles.shopExtra}>
        <summary>인게임 포함 즉시 확정 BP · {priceText(data.ingame.guaranteed.guaranteed_bp)}</summary>
        <ShopItems items={data.ingame.guaranteed.items} />
        {data.ingame.guaranteed.black_festa && <BlackFestaReward reward={data.ingame.guaranteed.black_festa} />}
      </details>}
      {data.guaranteed && <details className={styles.shopExtra}>
        <summary>일반 패키지 즉시 확정 BP · {priceText(data.guaranteed.guaranteed_bp)}</summary>
        <ShopItems items={data.guaranteed.items} />
        {data.guaranteed.black_festa && <BlackFestaReward reward={data.guaranteed.black_festa} />}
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
      {!pachinko && (data.partial || !!data.unpriced?.length) && <p>판매 정보나 보상 가치를 확인한 일반 상품으로 비교했어요.</p>}
      <p>선수팩은 수수료 차감 전 데이터센터 기준가로 환산했어요. 실제 개봉 결과와 선정 명단에 따라 달라질 수 있어요.</p>
    </>}
  </section>;
}
