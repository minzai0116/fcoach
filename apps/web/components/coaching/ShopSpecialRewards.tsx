import type { BonusPurchase, BonusComparison, PachinkoSettings, PachinkoReceipt, PachinkoStrategy, Special } from "../../lib/shopComparison";
import { number, percentText, expectedText, meanBudgetText, exchangeBudgetText, PACHINKO_MODES } from "../../lib/shopComparison";
import { ShopItems, ShopPlanDetails } from "./ShopLineItems";
import styles from "./SquadScoutPanel.module.css";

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

export function PachinkoBonusComparison({ comparison }: { comparison: BonusComparison }) {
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

export function PachinkoControls({ data, onChange, disabled }: {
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

export function PachinkoBudget({ event, unit }: { event: Special; unit: string }) {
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

export function PachinkoStrategies({ strategies, leading, unit }: {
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

export function ExchangeBoxes({ event, expanded }: { event: Special; expanded?: boolean }) {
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
