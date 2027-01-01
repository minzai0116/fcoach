"use client";

import { useId, useState } from "react";
import styles from "./SquadScoutPanel.module.css";

export type AbilitySummary = { label: string; value: number };
export const scoutFocusStats = {
  dribble: ["드리블", "민첩성", "볼 컨트롤", "가속력"],
  pass: ["짧은 패스", "시야", "긴 패스", "침착성"],
  shot: ["골 결정력", "슛 파워", "위치 선정", "침착성"],
  defence: ["태클", "가로채기", "대인 수비", "몸싸움"],
  keeper: ["GK 반응속도", "GK 다이빙", "GK 위치 선정", "GK 핸들링"],
};

export const scoutAttributeGroups: Record<string, string[]> = {
  스피드: ["속력", "가속력"],
  슛: ["골 결정력", "슛 파워", "중거리 슛", "위치 선정", "발리슛", "페널티 킥"],
  패스: ["짧은 패스", "시야", "크로스", "긴 패스", "프리킥", "커브"],
  드리블: ["드리블", "볼 컨트롤", "민첩성", "밸런스", "반응 속도", "침착성"],
  수비: ["대인 수비", "태클", "가로채기", "헤더", "슬라이딩 태클"],
  피지컬: ["몸싸움", "스태미너", "적극성", "점프"],
  다이빙: ["GK 다이빙"],
  핸들링: ["GK 핸들링"],
  킥: ["GK 킥"],
  반응속도: ["GK 반응속도"],
  위치선정: ["GK 위치 선정"],
};
const groups = scoutAttributeGroups;

const tiers = [170, 160, 150, 140, 130, 120, 110, 100, 90, 80, 70, 60];

export function ScoutRating({ value }: { value: number }) {
  return <strong className={styles.rating} data-tier={tiers.find(tier => value >= tier) ?? 0}>{value}</strong>;
}

export function ScoutAbilityBreakdown({ summary, attributes, focus }: {
  summary: AbilitySummary[];
  attributes: Record<string, number>;
  focus: readonly string[];
}) {
  const [chosen, setChosen] = useState<string>();
  const detailId = useId();
  const groupScores = summary ?? [];
  const bestGroup = groupScores.reduce<AbilitySummary | undefined>((best, group) => {
    const matches = (item: AbilitySummary) => (groups[item.label] ?? []).filter(label => focus.includes(label)).length;
    return !best || matches(group) > matches(best) ? group : best;
  }, undefined);
  const active = groupScores.find(group => group.label === chosen) ?? bestGroup;
  const groupStats = (active ? groups[active.label] ?? [] : Object.keys(attributes))
    .filter(label => attributes[label] != null);

  return <>
    {groupScores.length > 0 && <div className={styles.scoreGrid} aria-label="선수 능력치 6개 영역">
      {groupScores.map(group => <button type="button" key={group.label} aria-pressed={active?.label === group.label}
        aria-controls={detailId} onClick={() => setChosen(group.label)}>
        <span>{group.label}</span><ScoutRating value={group.value} />
      </button>)}
    </div>}
    <div className={styles.groupStats} id={detailId} aria-live="polite">
      <strong>{active ? `${active.label} 세부 능력치` : "세부 능력치"}</strong>
      <dl>{groupStats.map(label => <div key={label}>
        <dt>{label}</dt>
        <dd><ScoutRating value={attributes[label]} /></dd>
      </div>)}</dl>
      {!groupStats.length && <p className={styles.note}>이 영역의 세부 수치를 확인하지 못했습니다.</p>}
    </div>
  </>;
}
