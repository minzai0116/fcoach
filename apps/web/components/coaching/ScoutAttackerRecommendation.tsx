import { priceText } from "../../lib/formatScoutPrice";
import { OfficialPlayerBadges } from "../player/OfficialPlayerBadges";
import { CardFeet, ScoutCardDetailsButton, type FootProfile } from "./ScoutCardDetails";
import styles from "./SquadScoutPanel.module.css";

type AttackerCard = {
  sp_id: number; grade: number; name: string; season_code: string; bp: string; position: string; overall: number;
  salary: number; colors: string[]; feet?: FootProfile | null; traits: { code: number; label: string }[]; additional_trait?: string;
  metrics: { label: string; value: number }[];
  ranker_usage?: { percent: number | null; date: string | null; scope: string };
};
export type AttackerRecommendation = {
  position: string; scope: string; colors: string[]; budget_bp: string | null; grade: number; max_grade: number;
  salary_range?: [number, number] | null;
  pair?: boolean;
  season_label?: string;
  focus: string; basis: string; cards: AttackerCard[]; partial: boolean;
};

export function ScoutAttackerRecommendation({ result }: { result: AttackerRecommendation }) {
  const position = ({ GK: "골키퍼", WING: "측면 공격수", CB: "센터백", FB: "풀백", LB: "왼쪽 풀백",
    RB: "오른쪽 풀백", CDM: "수비형 미드필더", CM: "중앙 미드필더" } as Record<string, string>)[result.position] ?? result.position;
  const grade = result.grade === result.max_grade ? `${result.grade}강` : `${result.grade}~${result.max_grade}강`;
  const details = [result.season_label ? `${result.season_label} 단일` : result.pair ? "두 자리 조합" : "한 자리", grade,
    result.salary_range ? `급여 ${result.salary_range[0]}~${result.salary_range[1]}` : "",
    result.budget_bp ? `${result.pair ? "합산 " : ""}${priceText(result.budget_bp)} 이하` : ""].filter(Boolean).join(" · ");
  return <section className={styles.attackResults} aria-label={`${position} 추천`}>
    <div className={styles.heading}><h3>{position} 추천 · {result.focus}</h3>
      <p>{details}</p></div>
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
        {card.ranker_usage && <p><strong>{card.ranker_usage.percent == null ? "능력치로 보완한 대안 · 사용 표본 없음" : `포지션별 사용률 ${card.ranker_usage.percent}%`}</strong>
          <small> · {card.ranker_usage.scope}{card.ranker_usage.date && ` · ${card.ranker_usage.date}`}</small></p>}
        <CardFeet profile={card.feet} />
        {!!card.traits.length && <ul className={styles.traits} aria-label="역할에 맞는 고유 특성">
          {card.traits.map(trait => <li key={trait.code}>{trait.label}</li>)}</ul>}
        {card.additional_trait && <p>추천 장착 특성 · {card.additional_trait}</p>}
        <ScoutCardDetailsButton spId={card.sp_id} grade={card.grade} name={card.name} />
      </li>)}
    </ul>
    <details className={styles.note}>
      <summary>추천 범위 · {result.scope}{result.season_label || !result.colors.length ? "" : ` ${result.colors.length}곳`}</summary>
      <p>{result.colors.join(" · ")}</p>
      <p>등록 포지션과 시세를 확인한 후보를 역할 능력치와 고유 특성{result.position !== "GK" && ", 발 능력치"}으로 비교했어요.
        {result.partial && " 일부 조회 결과는 제한됐어요."}</p>
    </details>
  </section>;
}
