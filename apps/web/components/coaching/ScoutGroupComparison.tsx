import { priceText } from "../../lib/formatScoutPrice";
import { OfficialPlayerBadges } from "../player/OfficialPlayerBadges";
import styles from "./ScoutGroupComparison.module.css";

type Stat = { label: string; value: number };
type Player = { sp_id: number; name: string; season_code: string; grade: number; position: string; metrics: Stat[] };
type Option = {
  index: number; label: string; cards: Player[]; bp: string | null; salary: number | null;
  conditions: string[]; issues: string[]; notes: string[];
};
export type GroupComparisonResult = {
  heading: string; focus: string; scope: string[]; options: Option[]; is_lineup: boolean;
  preferred: number | null; recommendation: string; notice: string; notes: string[];
};

function CardBadges({ card }: { card: Player }) {
  return <OfficialPlayerBadges
    seasonImg={card.season_code ? `https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/${card.season_code}.png` : undefined}
    seasonName={card.season_code} grade={card.grade} />;
}

function PlayerTable({ options, preferred }: { options: Option[]; preferred: number | null }) {
  const metrics = [...new Set(options.flatMap(option => option.cards[0]?.metrics.map(stat => stat.label) ?? []))];
  const hasIssues = options.some(option => option.issues.length);
  const hasMixedConditions = options.some(option => option.conditions.join("·") !== options[0].conditions.join("·"));
  const wide = options.length > 3;
  return <>
    {wide && <p className={styles.scrollHint}>좌우로 밀어 나머지 후보를 비교할 수 있어요.</p>}
    <div className={styles.tableWrap} data-wide={wide} role={wide ? "region" : undefined}
      aria-label={wide ? "선수 비교표 스크롤" : undefined} tabIndex={wide ? 0 : undefined}>
      <table className={styles.table} aria-label="선수 후보별 기준가, 급여 및 능력치">
        <thead><tr>
          <th scope="col">항목</th>
          {options.map(option => <th key={option.index} scope="col" data-picked={option.index === preferred}>
            <span className={styles.playerName}>{option.cards[0]?.name ?? option.label}</span>
            {option.cards[0] && <CardBadges card={option.cards[0]} />}
          </th>)}
        </tr></thead>
        <tbody>
          <tr><th scope="row">기준가 <small className={styles.unit}>BP</small></th>
            {options.map(option => <td key={option.index} className={styles.price} data-picked={option.index === preferred}>{option.cards.length ? priceText(option.bp).replace(/ BP$/, "") : "—"}</td>)}
          </tr>
          <tr><th scope="row">급여</th>
            {options.map(option => <td key={option.index} data-picked={option.index === preferred}>{option.salary ?? "—"}</td>)}
          </tr>
          {metrics.map(label => {
            const values = options.map(option => option.cards[0]?.metrics.find(stat => stat.label === label)?.value);
            const known = values.filter((value): value is number => value != null);
            const best = known.length < 2 || known.every(value => value === known[0]) ? null : Math.max(...known);
            return <tr key={label}><th scope="row">{label}</th>
              {values.map((value, index) => <td key={options[index].index} data-picked={options[index].index === preferred}
                data-leading={value != null && value === best}>{value ?? "—"}</td>)}
            </tr>;
          })}
          {hasMixedConditions && <tr><th scope="row">자격</th>
            {options.map(option => <td key={option.index} data-picked={option.index === preferred}>{option.conditions.join(" · ") || "—"}</td>)}
          </tr>}
          {hasIssues && <tr><th scope="row">조건</th>
            {options.map(option => <td key={option.index} data-picked={option.index === preferred} data-warning={!!option.issues.length}>
              {option.issues.join(" · ") || "충족"}</td>)}
          </tr>}
        </tbody>
      </table>
    </div>
  </>;
}

function LineupOptions({ options, preferred }: { options: Option[]; preferred: number | null }) {
  return <div className={styles.lineups}>{options.map(option => <article className={styles.lineup} key={option.index}
    data-picked={option.index === preferred}>
    <header>
      <h4>{option.index}번 조합</h4>
      {option.cards.length > 0 && <p><strong>{priceText(option.bp)}</strong> · 합산 급여 {option.salary}</p>}
    </header>
    {option.cards.length === 0 && <p>{option.label}</p>}
    {option.cards.map(card => <div className={styles.lineupPlayer} key={`${card.sp_id}:${card.grade}`}>
      <div>{card.position && <small>{card.position}</small>} <strong>{card.name}</strong> <CardBadges card={card} /></div>
      {card.metrics.length > 0 && <dl>{card.metrics.map(stat => <div key={stat.label}><dt>{stat.label}</dt><dd>{stat.value}</dd></div>)}</dl>}
    </div>)}
    {option.conditions.length > 0 && <p className={styles.conditions}>{option.conditions.join(" · ")}</p>}
    {option.issues.length > 0 && <p className={styles.warning}>{option.issues.join(" · ")}</p>}
    {option.notes.map(note => <p className={styles.conditions} key={note}>{note}</p>)}
  </article>)}</div>;
}

export function ScoutGroupComparison({ result }: { result: GroupComparisonResult }) {
  const { options, preferred } = result;
  const pick = options.find(option => option.index === preferred);
  return <section aria-label={result.heading} className={styles.result}>
    <header className={styles.header}>
      <h3>{result.heading}</h3>
      <p>{[...result.scope, `${result.focus} 기준`].join(" · ")}</p>
    </header>
    {pick && <div className={styles.recommendation}>
      <span>{result.recommendation}</span>
      <strong>{pick.label}</strong>
      {!result.is_lineup && <p><b>{priceText(pick.bp)}</b> · 급여 {pick.salary}</p>}
    </div>}
    {result.notice && <p className={styles.notice}>{result.notice}</p>}
    {result.is_lineup
      ? <LineupOptions options={options} preferred={preferred} />
      : <PlayerTable options={options} preferred={preferred} />}
    {result.notes.length > 0 && <p className={styles.footnote}>{result.notes.join(" ")}</p>}
  </section>;
}
