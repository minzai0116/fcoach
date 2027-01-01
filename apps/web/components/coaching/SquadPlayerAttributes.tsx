"use client";

import { useEffect, useState } from "react";
import { requestApi } from "../../lib/apiClient";
import { ScoutRating, scoutAttributeGroups } from "./ScoutAbilityBreakdown";
import type { SquadPlayer } from "./ScoutSquadPitch";
import styles from "./ScoutSquadPitch.module.css";

export function SquadPlayerAttributes({ player }: { player: SquadPlayer }) {
  const [attributes, setAttributes] = useState(player.attributes ?? {});
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (Object.keys(player.attributes ?? {}).length) { setAttributes(player.attributes!); return; }
    let alive = true;
    setAttributes({}); setError("");
    void requestApi<{ ability: { attributes: Record<string, number> } }>(`/scout-cards/${player.sp_id}?grade=${player.grade}`)
      .then(reply => { if (alive) setAttributes(reply.ability.attributes); })
      .catch(reason => { if (alive) setError(reason instanceof Error ? reason.message : "전체 능력치를 확인하지 못했어요."); });
    return () => { alive = false; };
  }, [player.sp_id, player.grade, player.attributes, retry]);
  const known = new Set(Object.values(scoutAttributeGroups).flat());
  const other = Object.keys(attributes).filter(label => !known.has(label));
  return <div className={styles.fullAttributes}>
    <p className={styles.abilityBasis}>강화 적용 기본 능력치 · 팀컬러·적응도 효과 미반영</p>
    {error ? <p role="alert">{error}<button type="button" onClick={() => setRetry(value => value + 1)}>다시 확인</button></p>
      : !Object.keys(attributes).length ? <p role="status">전체 능력치를 확인하고 있어요.</p>
      : Object.entries({ ...scoutAttributeGroups, ...(other.length ? { 기타: other } : {}) }).map(([group, labels]) => {
        const available = labels.filter(label => attributes[label] != null);
        return available.length ? <section key={group}><h5>{group}</h5><dl>{available.map(label =>
          <div key={label}><dt>{label}</dt><dd><ScoutRating value={attributes[label]} /></dd></div>)}</dl></section> : null;
      })}
  </div>;
}
