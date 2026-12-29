import { allowedShareAsset } from "./shareAssetPolicy";
import { paintRecapSlide } from "./seasonRecapCards";

type PlayerCard = { sp_id: number; name: string; class: string; season_image: string; grade: number | null };
type RoleLeader = PlayerCard & { role: string; matches: number; rating: number; goals: number; assists: number };
type TierPoint = { at: string; rank: number; name: string; source?: "achievement" };
export type Recap = {
  season: string; finished: boolean; current: boolean; partial_coverage?: boolean; matches: number; results: [number, number, number];
  period?: { kind: "recent_30_days"; start: string; end: string };
  best_tier: string | null; last_tier: string | null; goals: [number, number]; score_matches: number;
  longest_win_streak: number; biggest_win: { at: string; for: number; against: number } | null;
  role_leaders: RoleLeader[]; minimum_appearances: number; tier_timeline: TierPoint[];
  goal_combo: { cards: [PlayerCard, PlayerCard]; goals: number; directions: [number, number] } | null;
  goal_connections?: { cards: [PlayerCard, PlayerCard]; goals: number; directions: [number, number] }[];
  insights?: { matches: number; shots: number; goals: number; shot_cells: [number, number][];
    timing: [number, number][]; timeline_matches: number; comeback_wins: number;
    biggest_comeback: { at: string; deficit: number; for: number; against: number } | null };
  top_goal_types: { name: string; count: number }[];
};

export type RecapFocus = "players" | "combo" | "goals";

export const recapFollowLabels: Record<RecapFocus, string> = {
  players: "선수 성과 확인해보기",
  combo: "골 찬스 콤비 확인해보기",
  goals: "득점 슈팅 유형 확인해보기",
};

export type RecapSlide = {
  id: string; name: string; title: string[]; value?: string; note?: string; accessibility?: string;
  rows: [label: string, value: string, detail?: string][]; accent: string; shade: string; focus?: RecapFocus;
};

export type RecapArt = Map<number, { portrait?: HTMLImageElement; season?: HTMLImageElement }>;

const number = new Intl.NumberFormat("ko-KR");
const cdn = "https://fco.dn.nexoncdn.co.kr/live/externalAssets/common";

export function monthLabel(id: string) {
  return id.slice(0, 4) + "년 " + Number(id.slice(5)) + "월";
}

export function recapLabel(report: Recap) {
  if (!report.period) return monthLabel(report.season);
  const date = (value: string) => value.slice(5).replace("-", ".");
  return `최근 30일 · ${date(report.period.start)}–${date(report.period.end)}`;
}

function describeCard(card: PlayerCard) {
  return [card.name, card.class.split(" (")[0], card.grade && card.grade + "강"].filter(Boolean).join(" · ");
}

export function featuredRecapPlayer(report: Recap) {
  return report.role_leaders.find(player => player.role === "공격수") ?? report.role_leaders[0];
}

export function recapSlides(report: Recap): RecapSlide[] {
  const [wins, draws, losses] = report.results;
  const total = wins + draws + losses;
  const combo = report.goal_combo;
  const topGoal = report.top_goal_types[0];
  const featured = featuredRecapPlayer(report);
  const rate = total ? (100 * wins / total).toFixed(1) + "%" : "기록 없음";
  const conversion = report.insights?.shots ? (100 * report.insights.goals / report.insights.shots).toFixed(1) + "%" : null;
  return [
    { id: "scope", name: "전적", title: [wins ? `${wins}승을 쌓은 한 달` : "나의 최근 경기"], value: rate,
      note: `${number.format(report.matches)}경기 · 공식경기 1대1`, rows: [["전적", `${wins}승 ${draws}무 ${losses}패`]],
      accessibility: [report.tier_timeline.length ? "티어 흐름 " + report.tier_timeline[0].name + "에서 " + report.tier_timeline.at(-1)?.name : "티어 기록 없음",
        report.best_tier && "기간 내 최고 " + report.best_tier].filter(Boolean).join(" · "),
      accent: "#68f0bc", shade: "#124c50" },
    { id: "run", name: "하이라이트", title: ["나의 최장 연승"], value: report.longest_win_streak + "연승",
      note: report.insights?.timeline_matches ? `역전승 ${report.insights.comeback_wins}회` : "경기에서 이어진 승리 기록",
      rows: [["최대 점수 차 승리", report.biggest_win ? `${report.biggest_win.for} : ${report.biggest_win.against}` : "기록 없음"]],
      accent: "#f6cb88", shade: "#604736" },
    { id: "players", name: "베스트 3", title: featured ? [featured.name] : ["나의 베스트 선수"],
      value: featured ? `${featured.goals}골 ${featured.assists}도움` : "기록 부족",
      note: featured ? `${featured.matches}경기 · ${describeCard(featured)} · 평점 ${featured.rating.toFixed(2)}` : "선수 기록이 쌓이면 보여드려요.",
      rows: [], accessibility: report.role_leaders.map(player => `${player.role} ${describeCard(player)} · ${player.matches}경기 ${player.goals}골 ${player.assists}도움 · 평점 ${player.rating.toFixed(2)}`).join(" · "),
      accent: "#bbaaff", shade: "#48457e", focus: "players" },
    { id: "combo", name: "골콤비", title: combo ? [combo.cards.map(card => card.name.split(" ").at(-1)).join(" × ")] : ["우리 팀의 골콤비"],
      value: combo ? combo.goals + "골 합작" : "기록 없음", note: combo ? "두 선수가 함께 만든 득점" : "확인된 도움과 득점 연결이 없어요.",
      accessibility: (report.goal_connections ?? (combo ? [combo] : [])).map(pair =>
        `${pair.cards.map(describeCard).join(" × ")} · ${pair.goals}골 합작 · ${pair.cards[0].name} 도움 ${pair.directions[0]}골 · ${pair.cards[1].name} 도움 ${pair.directions[1]}골`).join(" · "), rows: [],
      accent: "#81b7ff", shade: "#234d85", focus: "combo" },
    { id: "goals", name: "득점 지도", title: [topGoal?.count ? topGoal.name + "로" : "나의 슈팅 기록"],
      value: topGoal?.count ? topGoal.count + "골" : conversion ?? "기록 없음",
      note: topGoal?.count ? "가장 많이 들어간 슈팅" : "확인된 슈팅의 득점 전환율",
      rows: report.top_goal_types.map(item => [item.name, item.count + "골"]),
      accessibility: conversion ? `슈팅 ${report.insights!.shots}회 중 ${report.insights!.goals}골 · 득점 전환율 ${conversion}` : undefined,
      accent: "#ffab9f", shade: "#714452", focus: "goals" },
  ];
}

async function loadImage(url: string): Promise<HTMLImageElement | undefined> {
  if (!allowedShareAsset(url)) return undefined;
  try {
    const response = await fetch("/api/share-asset?url=" + encodeURIComponent(url), { signal: AbortSignal.timeout(6000) });
    if (!response.ok) return undefined;
    const source = URL.createObjectURL(await response.blob());
    try {
      const img = new Image();
      img.src = source;
      await img.decode();
      return img;
    } finally {
      URL.revokeObjectURL(source);
    }
  } catch { return undefined; }
}

export async function loadRecapArt(report: Recap): Promise<RecapArt> {
  const cards = [...report.role_leaders, ...(report.goal_combo?.cards ?? []), ...(report.goal_connections ?? []).flatMap(item => item.cards)];
  const unique = new Map(cards.map(card => [card.sp_id, card]));
  const images = new Map<string, Promise<HTMLImageElement | undefined>>();
  const load = (url: string) => {
    if (!images.has(url)) images.set(url, loadImage(url));
    return images.get(url)!;
  };
  return new Map(await Promise.all([...unique].map(async ([id, card]) => {
    const face = cdn + "/players/p" + id % 1000000 + ".png";
    const [portrait, season] = await Promise.all([load(face).then(result => result ?? load(cdn + "/players/p" + id + ".png")), load(card.season_image)]);
    return [id, { portrait, season }] as const;
  })));
}

export function drawRecapSlide(canvas: HTMLCanvasElement, slide: RecapSlide, report: Recap, nickname: string,
                               index: number, total: number, artworks: RecapArt, staticProgress = false) {
  paintRecapSlide(canvas, slide, report, nickname, index, total, artworks, staticProgress,
    { period: recapLabel(report), follow: slide.focus && recapFollowLabels[slide.focus], featured: featuredRecapPlayer(report) });
}
