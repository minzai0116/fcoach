import type { BlackFesta, ShopLine, PlanDetail } from "../../lib/shopComparison";
import { number, eventDate, expectedText } from "../../lib/shopComparison";
import styles from "./SquadScoutPanel.module.css";

export function BlackFestaReward({ reward }: { reward: BlackFesta }) {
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

export function ShopItems({ items }: { items: ShopLine[] }) {
  return <ul className={styles.shopItems}>{items.map(item => <li key={item.name}>
    <div>{item.url ? <a href={item.url} target="_blank" rel="noreferrer">{item.name}</a> : <span>{item.name}</span>}
      {item.channel === "pc" && <small>PC 인게임 · {number.format(item.unit_price ?? 0)}캐시</small>}</div>
    <span>{number.format(item.quantity)}개</span>
  </li>)}</ul>;
}

export function ShopPlanDetails({ details }: { details: PlanDetail[] }) {
  return <dl className={styles.shopDetails}>
    {details.map(detail => <div key={detail.label}><dt>{detail.label}</dt>
      <dd>{detail.text}{detail.text && detail.bp && " · "}
        {detail.bp === "0" ? "0 BP" : detail.bp && expectedText({ expected_bp: detail.bp, estimated: true })}
      </dd>
    </div>)}
  </dl>;
}
