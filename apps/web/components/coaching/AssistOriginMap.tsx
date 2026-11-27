"use client";

import { useMemo, useState } from "react";
import type { ShotPoint } from "../../types/analysis";
import { SHOT_MAP_ZONES, groupAssistsByOrigin, shotZoneLabel } from "../../lib/shotZones";
import { shotTypeLabel } from "../../lib/shotTypes";
import { ShotPitchLines } from "./ShotPitchLines";
import { ShotMapScene } from "./ShotMapScene";

export function AssistOriginMap({ points }: { points: ShotPoint[] }) {
  const zones = useMemo(() => groupAssistsByOrigin(points), [points]);
  const [active, setActive] = useState<{ zone: string; index: number } | null>(null);
  const scenes = active ? zones.get(active.zone) : undefined;
  const selected = active ? scenes?.[active.index] : undefined;
  const counts = [...zones.values()].map(goals => goals.length);
  const total = counts.reduce((sum, count) => sum + count, 0);
  const highest = Math.max(1, ...counts);
  const choose = (zone: string) => setActive(current => current?.zone === zone ? current : { zone, index: 0 });
  return <section className="zone-card assist-origin-map" aria-label="도움 패스 출발 구역 분포">
    <h4 className="action-title">도움 패스 출발 구역 분포</h4>
    {total > 0 ? <>
      <p className="muted compact">출발 좌표가 있는 도움 {total}회 · 공격 방향 ↑</p>
      <svg viewBox="0 0 240 352" role="group" aria-label="도움 패스 출발 위치 지도. 구역을 선택하면 득점 장면을 볼 수 있습니다.">
        <ShotPitchLines fullPitch />
        {SHOT_MAP_ZONES.map(({ label, shape, x, y }) => {
          const count = zones.get(label)?.length;
          if (!count) return null;
          const isActive = active?.zone === label;
          return <g key={label} role="button" tabIndex={0} aria-label={`${label} 도움 ${count}회`} aria-pressed={isActive}
            className="assist-origin-zone" onClick={() => choose(label)} onKeyDown={event => {
              if (event.key === "Enter" || event.key === " ") { event.preventDefault(); choose(label); }
              if (event.key === "Escape") setActive(null);
            }}>
            <path d={shape} fill="#6942a2" fillOpacity={.14 + .66 * count / highest} stroke={isActive ? "#4a266f" : "none"} />
            <rect x={x - 10} y={y - 7} width="20" height="14" rx="5" fill={isActive ? "#4a266f" : "#61408d"} pointerEvents="none" />
            <text x={x} y={y} fill="#fff" textAnchor="middle" dominantBaseline="central" fontSize="8" fontWeight="700" pointerEvents="none">{count}</text>
          </g>;
        })}
        {selected && <ShotMapScene point={selected} showFullPitch occupied={zones} />}
      </svg>
      {selected && active && scenes ? <div className="shot-event-tooltip" role="region" aria-label="선택한 도움 장면">
        <div><strong>{selected.assist?.player_name ?? "도움"} → {selected.player_name ?? "득점"}</strong>
          <span>{active.zone} 출발 · {scenes.length}회 ({(scenes.length * 100 / total).toFixed(1)}%)</span>
          <span>{shotZoneLabel(selected)} 득점 · {shotTypeLabel(selected.type)}{selected.minute != null && ` · ${Math.floor(selected.minute)}분`}</span>
          {scenes.length > 1 && <nav className="shot-group-nav" aria-label="구역 내 도움 장면">
            <button type="button" aria-label="이전 도움 장면" disabled={active.index === 0} onClick={() => setActive({ ...active, index: active.index - 1 })}>‹</button>
            <span aria-live="polite">{active.index + 1} / {scenes.length}</span>
            <button type="button" aria-label="다음 도움 장면" disabled={active.index === scenes.length - 1} onClick={() => setActive({ ...active, index: active.index + 1 })}>›</button>
          </nav>}
        </div>
        <button type="button" aria-label="도움 장면 닫기" onClick={() => setActive(null)}>×</button>
      </div> : <p className="shot-group-hint">구역을 누르면 도움과 득점 위치를 볼 수 있습니다.</p>}
    </> : <p className="muted compact">확인된 도움 좌표가 없습니다.</p>}
  </section>;
}
