import { PachinkoBonusComparison, PachinkoControls, PachinkoBudget, PachinkoStrategies, ExchangeBoxes } from "./ShopSpecialRewards";
import type { InGame, MembershipTier, MembershipUpdate, ShopComparison } from "../../lib/shopComparison";
import { number, percentText, expectedText, checkedAt, PACHINKO_MODES } from "../../lib/shopComparison";
import { BlackFestaReward, ShopItems, ShopPlanDetails } from "./ShopLineItems";
import { ShopBest, ShopCartComparison, ShopTargetComparison } from "./ShopCheckout";
import { priceText } from "../../lib/formatScoutPrice";
import styles from "./SquadScoutPanel.module.css";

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
