"use client";

import { useState } from "react";
import { squadTraits } from "../../lib/squadPresentation";
import type { SquadPlayer } from "./ScoutSquadPitch";
import styles from "./ScoutSquadPitch.module.css";

function TraitLogo({ trait }: { trait: ReturnType<typeof squadTraits>[number] }) {
  const [failed, setFailed] = useState(false);
  return <span className={styles.traitLogo} data-added={trait.source === "장착 추천"}
    title={`${trait.source} · ${trait.label}`} aria-label={`${trait.source} ${trait.label}`}>
    {trait.icon && !failed ? <img src={trait.icon} alt={trait.label} width="24" height="24" onError={() => setFailed(true)} />
      : <span>{trait.label}</span>}
  </span>;
}

export function SquadTraitMarks({ player, source }: { player: SquadPlayer; source?: string }) {
  return <span className={styles.pitchTraits}>{squadTraits(player).filter(trait => !source || trait.source === source)
    .map(trait => <TraitLogo key={`${trait.source}-${trait.label}`} trait={trait} />)}</span>;
}

export function SquadSalaryBadge({ value }: { value: number }) {
  return <span className={styles.salaryBadge} role="img" aria-label={`급여 ${value}`} title={`급여 ${value}`}>
    <svg viewBox="0 0 34 34" aria-hidden="true"><path d="M17 33 1 26V8L17 1 33 8v18Z" /></svg>
    <b aria-hidden="true">{value}</b>
  </span>;
}
