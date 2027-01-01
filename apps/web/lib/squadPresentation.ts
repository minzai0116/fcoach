import type { SquadPlayer } from "../components/coaching/ScoutSquadPitch";

const statSets = {
  attack: ["속력", "골 결정력", "위치 선정"],
  wing: ["속력", "드리블", "크로스"],
  middle: ["짧은 패스", "가로채기", "태클"],
  defence: ["속력", "태클", "몸싸움"],
  keeper: ["GK 반응속도", "GK 다이빙", "GK 위치 선정"],
};

export function squadCoreStats(player: SquadPlayer) {
  const role = player.position === "GK" ? "keeper" : /^(?:L|R)?CB$|SW/.test(player.position) ? "defence"
    : /^(?:L|R)?B$|WB/.test(player.position) ? "defence" : /^(?:LS|RS|ST|CF)$/.test(player.position) ? "attack"
    : /^(?:L|R)(?:M|AM|W)$/.test(player.position) || player.position === "CAM" ? "wing" : "middle";
  const stats = statSets[role].flatMap(label => {
    const value = player.attributes?.[label] ?? player.style_stats.find(stat => stat.label === label)?.value;
    return value == null ? [] : [{ label, value }];
  });
  return stats.length ? stats : player.style_stats.slice(0, 3);
}

export function squadTraits(player: SquadPlayer) {
  return [...(player.new_traits?.intrinsic ?? []).map(label => ({ label, source: "고유" })),
    ...(player.new_traits?.additional ? [{ label: player.new_traits.additional, source: "장착 추천" }] : [])]
    .map(trait => ({ ...trait, icon: player.new_traits?.icons?.find(icon => icon.label === trait.label)?.icon_url }));
}

export function squadCardCost(bp: string) {
  const value = Number(bp);
  return value >= 100_000_000 ? `${+(value / 100_000_000).toFixed(1)}억` : `${Math.round(value / 10_000).toLocaleString("ko-KR")}만`;
}
