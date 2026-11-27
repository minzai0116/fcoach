import { useId } from "react";
import type { ShotPoint } from "../../types/analysis";
import { shotPosition } from "../../lib/footballDisplay";
import { placeShotMapLabels } from "../../lib/shotMapLabels";
import { SHOT_MAP_ZONES } from "../../lib/shotZones";

export function ShotMapScene({ point, showFullPitch, occupied }: {
  point: ShotPoint; showFullPitch: boolean; occupied: ReadonlyMap<string, unknown>;
}) {
  const arrowId = useId();
  const goal = point.is_goal || point.result === 3;
  const assist = goal ? point.assist : undefined;
  const target = shotPosition(point, showFullPitch);
  const origin = assist ? shotPosition(assist, showFullPitch) : null;
  const color = goal ? "#177452" : point.result === 2 ? "#fff7e6" : "#2563eb";
  const labels = placeShotMapLabels([
    ...(point.player_name ? [{ point: target, role: goal ? "득점" : "슈팅", name: point.player_name }] : []),
    ...(origin && assist?.player_name ? [{ point: origin, role: "도움", name: assist.player_name }] : []),
  ], showFullPitch ? 334 : 176, SHOT_MAP_ZONES.filter(({ y }) => y < 176 || showFullPitch)
    .map(({ x, y, label }) => occupied.has(label)
      ? { x: x - 11, y: y - 8, width: 22, height: 16 }
      : { x: x - 4, y: y - 5, width: 8, height: 10 }));
  return <g pointerEvents="none">
    {origin && <g aria-label="도움 출발 위치와 득점 슈팅 위치">
      <defs><marker id={arrowId} markerWidth="4" markerHeight="4" refX="4" refY="2" orient="auto"><path d="M0 0 L4 2 L0 4 Z" fill="#693cb1" /></marker></defs>
      <line x1={origin.x} y1={origin.y} x2={target.x} y2={target.y} stroke="#fff" strokeWidth="3" />
      <line x1={origin.x} y1={origin.y} x2={target.x} y2={target.y} stroke="#693cb1" strokeWidth="1.5" strokeDasharray="3 3" strokeLinecap="round" markerEnd={`url(#${arrowId})`} />
      <circle cx={origin.x} cy={origin.y} r="6" fill="#693cb1" opacity=".18" />
      <circle cx={origin.x} cy={origin.y} r="3.5" fill="#693cb1" stroke="#fff" strokeWidth="1.2" />
    </g>}
    <circle cx={target.x} cy={target.y} r="7" fill={color} opacity=".22" />
    <circle cx={target.x} cy={target.y} r="4.5" fill={color} stroke="#fff" strokeWidth="1.4" />
    {labels.map(({ role, name, point: marker, x, y, width, height }) => {
      const variant = role === "도움" ? "assist" : role === "득점" ? "goal" : "shot";
      return <g key={role} aria-label={`${role} ${name}`}>
        <line x1={marker.x} y1={marker.y} x2={Math.max(x, Math.min(x + width, marker.x))}
          y2={Math.max(y, Math.min(y + height, marker.y))} stroke={variant === "assist" ? "#693cb1" : variant === "goal" ? "#177452" : "#174a78"} strokeWidth=".8" />
        <foreignObject x={x} y={y} width={width} height={height}>
          <div className={`shot-field-player ${variant}`}>
            <span className="shot-field-icon" aria-hidden="true">{variant === "assist" ? "↗" : ""}</span>
            <div className="shot-field-identity"><span>{role}</span><strong>{name}</strong></div>
          </div>
        </foreignObject>
      </g>;
    })}
  </g>;
}
