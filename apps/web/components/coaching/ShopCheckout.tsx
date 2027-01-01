import { useState, type ReactNode } from "react";
import { priceText } from "../../lib/formatScoutPrice";
import type { CartProduct, ShopCart, CartPlan, CheckoutPlan, ShopRecommendation, ShopComparison, ShopTarget } from "../../lib/shopComparison";
import { number, wonText, expectedText, checkedAt, PACHINKO_MODES } from "../../lib/shopComparison";
import { BlackFestaReward, ShopItems } from "./ShopLineItems";
import styles from "./SquadScoutPanel.module.css";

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
  const codes = new Set(products.map(row => row.code));
  const stale = new Set(Object.keys(items).filter(key => !codes.has(key)));
  const blocked = disabled || !onCartSubmit;
  const total = Object.values(items).reduce((sum, count) => sum + count, 0);
  const overLimit = total > 100 || stale.size > 0 || selected.some(row => row.limit !== null && items[row.code] > row.limit);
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
    {stale.size > 0 && <button type="button" className="btn secondary" disabled={blocked}
      onClick={() => setItems(current => Object.fromEntries(Object.entries(current).filter(([key]) => !stale.has(key))))}>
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

export function ShopBest({ plan, unit = "KRW", goal, reached, progress }: {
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

export function ShopCartComparison({ data, onCartSubmit, fundingControl, disabled }: {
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

export function ShopTargetComparison({ target, data, fundingControl }: {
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
