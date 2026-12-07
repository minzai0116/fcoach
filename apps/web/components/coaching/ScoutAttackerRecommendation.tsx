import { priceText } from "../../lib/formatScoutPrice";
import { OfficialPlayerBadges } from "../player/OfficialPlayerBadges";
import { CardFeet, ScoutCardDetailsButton, type FootProfile } from "./ScoutCardDetails";
import styles from "./SquadScoutPanel.module.css";

type AttackerCard = {
  sp_id: number; grade: number; name: string; season_code: string; bp: string; position: string; overall: number;
  salary: number; colors: string[]; feet?: FootProfile | null; traits: { code: number; label: string }[];
  metrics: { label: string; value: number }[];
};
export type AttackerRecommendation = {
  position: string; scope: string; colors: string[]; budget_bp: string; grade: number; max_grade: number;
  season_label?: string;
  focus: string; basis: string; cards: AttackerCard[]; partial: boolean;
};

export function ScoutAttackerRecommendation({ result }: { result: AttackerRecommendation }) {
  const position = result.position === "GK" ? "골키퍼" : result.position === "WING" ? "측면 공격수" : result.position;
  const grade = result.grade === result.max_grade ? `${result.grade}강` : `${result.grade}~${result.max_grade}강`;
  return <section className={styles.attackResults} aria-label={`${position} 추천`}>
    <div className={styles.heading}><h3>{position} 추천 · {result.focus}</h3>
      <p>{result.season_label ? `${result.season_label} 단일` : "한 자리"} · {grade} · {priceText(result.budget_bp)} 이하</p></div>
    {result.basis && <p>{result.basis}</p>}
    <ul className={styles.attackPlayers} data-player-count={result.cards.length}>
      {result.cards.map(card => <li key={card.sp_id} className={styles.attackPlayerCard}>
        <div className={styles.attackPlayerHeader}>
          <strong>{card.name}</strong>
          <OfficialPlayerBadges seasonName={card.season_code} grade={card.grade}
            seasonImg={card.season_code ? `https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/${card.season_code}.png` : undefined} />
        </div>
        <div className={styles.attackPlayerPrice}><strong>{priceText(card.bp)}</strong><small>급여 {card.salary}</small></div>
        <small>{card.position} 등록 OVR {card.overall} · {card.colors.join(" · ")}</small>
        <p>{card.metrics.map(metric => `${metric.label} ${metric.value}`).join(" · ")}</p>
        <CardFeet profile={card.feet} />
        {!!card.traits.length && <ul className={styles.traits} aria-label="역할에 맞는 고유 특성">
          {card.traits.map(trait => <li key={trait.code}>{trait.label}</li>)}</ul>}
        <ScoutCardDetailsButton spId={card.sp_id} grade={card.grade} name={card.name} />
      </li>)}
    </ul>
    <details className={styles.note}>
      <summary>추천 범위 · {result.scope}{result.season_label ? "" : ` ${result.colors.length}곳`}</summary>
      <p>{result.colors.join(" · ")}</p>
      <p>등록 포지션과 시세를 확인한 후보를 역할 능력치와 고유 특성{result.position !== "GK" && ", 발 능력치"}으로 비교했어요.
        {result.partial && " 일부 조회 결과는 제한됐어요."}</p>
    </details>
  </section>;
}
