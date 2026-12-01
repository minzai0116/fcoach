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
const PACHINKO_MODES = { normal: "일반만", special: "스페셜만", mixed: "혼합" };
type PachinkoStrategy = {
  strategy: keyof typeof PACHINKO_MODES; expected_bp: string; estimated: boolean; spent_fc: number;
  normal_draws: number; special_draws: number; items: ShopLine[];
};
type ExchangeBox = {
  name: string; cost: number; quantity: number; limit: number | null; expected_bp: string | null; incomplete: boolean;
  mean_budget: number; budget_unit: "KRW" | "CASH" | "FC"; reach_pct?: number;
  budget_50?: number; budget_90?: number;
  nearby?: { extra_won: number; total_won: number; reach_pct: number; expected_box_gain_bp: string | null };
};
type Special = {
  kind: "keys" | "pachinko"; label: string; url: string;
  exchange_boxes?: ExchangeBox[]; exchange_note?: string;
  plan: { expected_bp: string; estimated: boolean; spent_fc: number; items: ShopLine[]; note: string;
    strategy?: PachinkoStrategy["strategy"]; strategies?: PachinkoStrategy[];
    details: { label: string; text?: string; bp?: string }[] } | null;
};
type ItemEstimate = { name: string; url: string; price?: number; price_fc?: number; expected_bp: string; estimated: boolean; incomplete: boolean };
type InGame = { notice_url?: string; pending: string[]; expected: Plan | null; guaranteed: Plan | null;
  items: { name: string; price: number; limit: number; end: string; components: [string, number][];
    expected_bp: string | null; incomplete: boolean; reference_url?: string | null; within_budget?: boolean }[] };
type ShopTarget = {
  target_bp: string; search_limit_won: number;
  options: { kind: string; label: string; paid_won: number; reaches_target: boolean; url: string;
    plan: { expected_bp: string; spent_fc?: number; guaranteed_bp?: string; incomplete?: boolean;
      estimated?: boolean; items: ShopLine[]; strategy?: PachinkoStrategy["strategy"]; black_festa?: BlackFesta } }[];
};
export type MembershipTier = "none" | "silver" | "gold";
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
  target?: ShopTarget;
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

function ExchangeBoxes({ event, expanded }: { event: Special; expanded?: boolean }) {
  const boxes = event.exchange_boxes;
  if (!boxes?.length) return null;
  const currency = event.kind === "keys" ? "열쇠" : "프리미엄 코인";
  const showChance = boxes.some(box => box.reach_pct !== undefined);
  const hasNearby = boxes.some(box => box.nearby);
  return <details className={styles.shopBoxPanel} open={expanded || undefined}>
    <summary><strong>{event.label} 교환 상자</strong><span>{boxes.length}종{hasNearby && " · 추가 예산 비교"}</span></summary>
    <table className={styles.shopExchanges} data-chance={showChance} aria-label={`${event.label} 상자 비교`}>
      <thead><tr><th scope="col">교환 상자</th><th scope="col">상자당 기대 BP</th><th scope="col">첫 교환 예산</th>
        {showChance && <th scope="col">내 예산 교환 확률</th>}</tr></thead>
      {boxes.map(box => <tbody key={box.name}><tr>
        <th scope="row"><strong>{box.name.replace(/^\[열쇠 \d+개\]\s*/, "").replace(/\s*\(\d{1,2}\.\d{1,2}\)$/, "")}</strong>
          <small>{currency} {number.format(box.cost)}개{box.limit !== null && ` · 최대 ${box.limit}회`}{box.quantity > 1 && ` · ${box.quantity}개 지급`}</small></th>
        <td><span aria-hidden="true">기대 BP</span><strong>{expectedText({ ...box, estimated: true })}</strong>
          {box.expected_bp && box.incomplete && <small>확인된 보상</small>}</td>
        <td><span aria-hidden="true">첫 교환 예산</span>
          {box.budget_50 !== undefined && <small className={styles.shopBudgetTarget}><b>50%</b> {exchangeBudgetText(box, box.budget_50)}</small>}
          {box.budget_90 !== undefined && <small className={styles.shopBudgetTarget}><b>90%</b> {exchangeBudgetText(box, box.budget_90)}</small>}
          <small>평균 {meanBudgetText(box)}</small>
        </td>
        {showChance && <td><span aria-hidden="true">교환 확률</span><strong>{box.reach_pct === undefined ? "—" : `${number.format(box.reach_pct)}%`}</strong></td>}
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
      {event.exchange_note && <p>{event.exchange_note}</p>}
      <p>50%와 90%는 각 교환 확률에 처음 도달하는 예산이에요. 평균은 첫 교환 비용을 여러 번 계산해 평균한 값이에요.</p>
      <a href={event.url} target="_blank" rel="noreferrer">넥슨 공식 교환소 ↗</a>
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
      {item.reference_url && <a href={item.reference_url} target="_blank" rel="noreferrer">구성과 기간 참고 · FCGG ↗</a>}
    </div>)}
    {data.pending.map(name => <div className={styles.shopInGameItem} key={name}>
      <strong>{name}</strong><p>공식 공지에서 PC 전용 판매를 확인했어요. 가격·구매 한도·구성품·판매 기간이 확인되면 예산 비교에 포함돼요.</p>
    </div>)}
    {data.notice_url && <a href={data.notice_url} target="_blank" rel="noreferrer">넥슨 유료화 상품 판매 공지 ↗</a>}
  </details>;
}

function ShopFundingSelect({ tier, onChange, disabled }: {
  tier: MembershipTier; onChange: (tier: MembershipTier) => void; disabled?: boolean;
}) {
  return <label>충전 조건
    <select value={tier} disabled={disabled} onChange={event => onChange(event.target.value as MembershipTier)}>
      <option value="none">일반 충전</option><option value="silver">실버 멤버십</option><option value="gold">골드 이상 멤버십</option>
    </select>
  </label>;
}

function ShopTargetComparison({ target, data, onMembershipChange, disabled }: {
  target: ShopTarget; data: ShopComparison; onMembershipChange?: (tier: MembershipTier) => void; disabled?: boolean;
}) {
  const lead = target.options[0];
  const label = priceText(target.target_bp);
  return <section className={styles.shopComparison} aria-label="목표 BP 예산 비교">
    <div className={styles.shopHeading}>
      <h3>{label}에 필요한 예산</h3>
      <span>{checkedAt.format(new Date(data.checked_at))} 확인</span>
    </div>
    <div className={styles.shopFunding}>
      <p>{lead?.reaches_target
        ? <>비교한 방식 중 최소 <strong>{number.format(lead.paid_won)}원</strong> · {lead.label}</>
        : lead
          ? <>{number.format(target.search_limit_won)}원 이내에서 확인된 기댓값은 최대 <strong>{expectedText(lead.plan)}</strong>이에요.</>
          : "목표 예산을 계산할 수 있는 판매 상품과 보상 정보를 확인하지 못했어요."}</p>
      {data.membership && onMembershipChange && <ShopFundingSelect tier={data.membership.tier} onChange={onMembershipChange} disabled={disabled} />}
    </div>
    {data.membership?.tier !== "none" && data.membership?.available === false &&
      <p>멤버십 상품을 확인할 수 없어 일반 충전으로 계산했어요.</p>}
    {target.options.length > 0 && <div className={styles.shopPlans}>
      {target.options.map((row, index) => <article className={styles.shopPlan} key={row.kind} data-leading={index === 0 && row.reaches_target}>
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
    </div>}
    <p>보유 FC·BP 0 기준이에요. 선수팩은 판매 수수료 차감 전 기준가로 계산하며, 실제 획득 BP는 개봉 결과에 따라 달라져요.</p>
  </section>;
}

export function ScoutShopComparison({ data, onMembershipChange, disabled }: {
  data: ShopComparison; onMembershipChange?: (tier: MembershipTier) => void; disabled?: boolean;
}) {
  if (data.target) return <ShopTargetComparison target={data.target} data={data}
    onMembershipChange={onMembershipChange} disabled={disabled} />;
  const unit = data.spend_unit ?? "FC";
  const budget = number.format(data.budget_amount ?? data.budget_won ?? 0);
  const charged = data.budget_unit === "KRW" || data.budget_unit === "CASH" || data.budget_unit === undefined;
  const title = data.exchange_only ? "교환 상자 비교" : charged
    ? data.budget_unit === "CASH" ? `${budget} 넥슨캐시 예산 비교` : `${budget}원 예산 비교`
    : `보유 ${budget} ${unit} 비교`;
  const categories = [
    { label: data.ingame?.expected ? "웹샵 패키지" : "일반 패키지", kind: "retail", plan: data.expected, url: "" },
    ...(data.ingame?.expected ? [{ label: data.ingame.expected.reference_terms ? "인게임 1회 포함" : "인게임 포함", kind: "ingame", plan: data.ingame.expected, url: data.ingame.notice_url ?? "" }] : []),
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
      <summary>반영한 상품 구매 횟수</summary>
      <ul className={styles.shopItems}>{data.purchase_history.map(row => <li key={row.name}>
        <span>{row.name}</span><span>{number.format(row.purchased)}회 구매{row.remaining !== null && ` · ${number.format(row.remaining)}회 남음`}</span>
      </li>)}</ul>
    </details> : data.status === "ready" && data.purchase_history && <p>일반 상품 이전 구매 0회 기준</p>}
    {data.exchange_only && data.special?.map(event => <ExchangeBoxes key={event.kind} event={event} expanded />)}
    {data.exchange_only && <p>선수팩은 수수료 차감 전 데이터센터 기준가를 사용했어요.</p>}
    {data.status === "ready" && !data.exchange_only && <>
      {charged && <div className={styles.shopFunding}>
        <p>최대 <strong>{number.format(data.spend_budget ?? data.fc_budget ?? 0)} FC</strong>
          {data.membership?.tier === "none" || !data.membership?.available ? " · 일반 충전" : " · 멤버십 기준"}</p>
        {data.membership && onMembershipChange && <ShopFundingSelect tier={data.membership.tier} onChange={onMembershipChange} disabled={disabled} />}
      </div>}
      {data.membership && data.membership.tier !== "none" && <p className={styles.shopDiscounts}>
        {data.membership.available ? (data.membership.used?.length ?
          <>최대 FC 계산에 적용된 월 1회 할인 {data.membership.used.map(item => <a key={item.url} href={item.url} target="_blank" rel="noreferrer">
            {number.format(item.fc)} FC
          </a>)}</> : "이 예산에서 적용 가능한 월간 할인 상품이 없어요.") : "멤버십 상품을 확인할 수 없어 일반 충전으로 계산했어요."}
      </p>}
      {data.retail_scope === "web" && !data.ingame && <p>일반 패키지는 공식 웹 상점 기준이에요. {data.retail_scope_url &&
        <a href={data.retail_scope_url} target="_blank" rel="noreferrer">인게임 전용 상품 안내 ↗</a>}</p>}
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
              {"reference_terms" in plan && plan.reference_terms ? <p>상세 조건은 참고 자료 기준</p> :
                "incomplete" in plan && plan.incomplete && <p>가치를 확인한 보상 기준</p>}
              {"direct_cash" in plan && plan.direct_cash ? <p>총 {number.format(plan.spent_cash ?? plan.paid_won ?? 0)}{data.budget_unit === "CASH" ? "캐시" : "원"} · 인게임 {number.format(plan.direct_cash)}캐시{(plan.spent_fc ?? 0) > 0 && ` + 웹샵 ${number.format(plan.spent_fc ?? 0)} FC`}</p> :
              <p>{number.format(("spent_amount" in plan ? plan.spent_amount : undefined) ?? plan.spent_fc ?? 0)} {unit} 사용
                {"remaining_amount" in plan && !charged && plan.remaining_amount !== undefined && <> · {number.format(plan.remaining_amount)} {unit} 남음</>}
              </p>}
              {"details" in plan && <dl className={styles.shopDetails}>
                {plan.details.map(detail => <div key={detail.label}><dt>{detail.label}</dt>
                  <dd>{detail.text}{detail.text && detail.bp && " · "}{detail.bp && expectedText({ expected_bp: detail.bp, estimated: true })}</dd>
                </div>)}
              </dl>}
              {"black_festa" in plan && plan.black_festa && <BlackFestaReward reward={plan.black_festa} />}
              <details><summary>구매 구성{kind !== "retail" && "과 계산 기준"}</summary>
                <ShopItems items={plan.items} />
                {kind === "pachinko" && "strategies" in plan && plan.strategies && plan.strategies.length > 1 &&
                  <PachinkoStrategies strategies={plan.strategies} leading={plan.strategy} unit={unit} />}
                {"note" in plan && <p>{plan.note}</p>}
                {kind === "retail" && "incomplete" in plan && plan.incomplete &&
                  <p>가치를 확인하지 못한 교환 재료와 보상을 제외했어요.</p>}
                {url && <a href={url} target="_blank" rel="noreferrer">공식 상점 안내 ↗</a>}
              </details>
            </> : <p>보상 가치를 충분히 확인하지 못해 기댓값을 표시할 수 없어요.</p>}
          </article>;
        })}
      </div>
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
      {(data.partial || !!data.unpriced?.length) && <p>판매 정보나 보상 가치를 확인한 일반 상품으로 비교했어요.</p>}
      <p>선수팩은 수수료 차감 전 데이터센터 기준가로 환산했어요. 실제 개봉 결과와 선정 명단에 따라 달라질 수 있어요.</p>
    </>}
  </section>;
}
