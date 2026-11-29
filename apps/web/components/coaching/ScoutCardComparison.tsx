"use client";

import { priceText } from "../../lib/formatScoutPrice";
import { COACH_CHAT_NAME } from "../../lib/uiConstants";
import { OfficialPlayerBadges } from "../player/OfficialPlayerBadges";
import { ScoutCardDetailsButton, type ScoutCardAbility } from "./ScoutCardDetails";
import styles from "./SquadScoutPanel.module.css";

type Card = ScoutCardAbility & {
  sp_id: number; grade: number; bp: string | null;
  gold_traits: Array<{ code: number; label: string; icon_url?: string | null }>;
};
type TeamColor = { name: string; category: string; eligible: [boolean, boolean] };
type RankerUsage = { date: string; appearances: number };
export type CardComparisonResult = {
  cards: [Card, Card]; metrics: Array<{ label: string; values: [number, number] }>; focus: string;
  team_colors: TeamColor[]; team_color_scope?: string | null;
  preferred: number | null;
  personal_pick?: string | null;
  ranker_usage?: [RankerUsage | null, RankerUsage | null];
};

function ComparisonHeader({ cards, label, showGrade = true }: { cards: [Card, Card]; label: string; showGrade?: boolean }) {
  return <thead><tr><th scope="col">{label}</th>{cards.map((card, i) => <th key={i} scope="col">
    {card.name}<small className={styles.matchupCardGrade}>{card.season_code}{showGrade && ` ${card.grade}강`}</small>
  </th>)}</tr></thead>;
}

function TeamColorTable({ cards, colors, caption }: { cards: [Card, Card]; colors: TeamColor[]; caption: string }) {
  return <table className={styles.matchupTable}>
    <caption>{caption}</caption>
    <ComparisonHeader cards={cards} label="팀컬러" />
    <tbody>{colors.map(color => <tr key={`${color.category}:${color.name}`}><th scope="row">
      <small className={styles.matchupCardGrade}>{color.category === "affiliation" ? "소속" : "특성"}</small>{color.name}
    </th>{color.eligible.map((eligible, i) => <td key={i} data-leading={eligible}>{eligible ? "대상" : "대상 외"}</td>)}</tr>)}</tbody>
  </table>;
}

export function ScoutCardComparison({ result }: { result: CardComparisonResult }) {
  const { cards, metrics, team_colors: colors, team_color_scope: team, preferred, ranker_usage: usage } = result;
  const differentUsageDates = usage?.[0] && usage[1] && usage[0].date !== usage[1].date;
  const visibleColors: TeamColor[] = [];
  const moreColors: TeamColor[] = [];
  colors.forEach((color, index) => {
    const rows = team && index >= 3 && !color.eligible.some(Boolean) ? moreColors : visibleColors;
    rows.push(color);
  });
  const summary = cards[0].summary.flatMap(row => {
    const other = cards[1].summary.find(item => item.label === row.label);
    return other ? [{ label: row.label, values: [row.value, other.value] }] : [];
  });

  return <section className={styles.cardMatchup} aria-label="선수 시즌 비교">
    <div className={styles.matchupCards}>
      {cards.map((card, i) => <article key={`${card.sp_id}:${card.grade}`} data-preferred={preferred === i}>
        <div className={styles.matchupHead}>
          <OfficialPlayerBadges seasonImg={card.season_code ? `https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/${card.season_code}.png` : undefined} seasonName={card.season_code} grade={card.grade} />
          {preferred === i && <span>추천</span>}
        </div>
        <strong>{card.name}</strong>
        <b>{priceText(card.bp)}</b>
        <small>OVR {card.overall} · 급여 {card.salary}
          {card.profile?.left_foot != null && card.profile?.right_foot != null && ` · 양발 ${card.profile.left_foot}/${card.profile.right_foot}`}
        </small>
        {!!card.gold_traits.length && <small>고유 특성 · {card.gold_traits.map(trait => trait.label).join(" · ")}</small>}
        <ScoutCardDetailsButton spId={card.sp_id} grade={card.grade} name={card.name}
          data={card.attributes ? { ability: card, bp: card.bp, gold_traits: card.gold_traits } : undefined} />
      </article>)}
    </div>
    <table className={styles.matchupTable}>
      <caption>카드 능력치 · {result.focus.replace(/ 비교$/, "")}</caption>
      <ComparisonHeader cards={cards} label="지표" />
      <tbody>{metrics.map(row => <tr key={row.label}>
        <th scope="row">{row.label}</th>{row.values.map((value, i) => <td key={i} data-leading={value > row.values[1 - i]}>{value}</td>)}
      </tr>)}</tbody>
    </table>
    {!!summary.length && <details className={styles.matchupDetails}><summary>영역별 능력치 보기</summary>
      <table className={styles.matchupTable}><ComparisonHeader cards={cards} label="영역" />
        <tbody>{summary.map(row => <tr key={row.label}><th scope="row">{row.label}</th>
          {row.values.map((value, i) => <td key={i} data-leading={value > row.values[1 - i]}>{value}</td>)}</tr>)}</tbody>
      </table>
    </details>}
    {!!visibleColors.length && <TeamColorTable cards={cards} colors={visibleColors} caption={team ? `${team} 팀컬러 자격` : "팀컬러 자격"} />}
    {!!moreColors.length && <details className={styles.matchupDetails}>
      <summary>다른 {team} 특성 팀컬러 {moreColors.length}개 보기</summary>
      <TeamColorTable cards={cards} colors={moreColors} caption={`${team}의 다른 특성 팀컬러 자격`} />
    </details>}
    {usage?.some(Boolean) && <div className={styles.usageEvidence}>
      <table className={styles.matchupTable}>
        <caption>랭커 출전 기록</caption>
        <ComparisonHeader cards={cards} label="기록" showGrade={false} />
        <tbody><tr><th scope="row">출전 횟수</th>{usage.map((sample, i) => <td key={i}>
          {sample ? `${sample.appearances.toLocaleString("ko-KR")}회` : "기록 미확인"}
          {sample && differentUsageDates && <small className={styles.matchupCardGrade}>{sample.date}</small>}
        </td>)}</tr></tbody>
      </table>
      <small>시즌 카드 기준</small>
    </div>}
    <p className={styles.note}>기준가 · 팀컬러 보정 전 능력치</p>
    {result.personal_pick && <p className={styles.personalPick}><strong>{COACH_CHAT_NAME} 추천</strong> {result.personal_pick}</p>}
  </section>;
}
