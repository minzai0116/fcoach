import { allowedShareAsset } from "./shareAssetPolicy";
import { drawGoalNetwork, drawGoalTiming, drawShotAtlas } from "./seasonRecapVisuals";

type PlayerCard = { sp_id: number; name: string; class: string; season_image: string; grade: number | null };
type RoleLeader = PlayerCard & { role: string; matches: number; rating: number; goals: number; assists: number };
type TierPoint = { at: string; rank: number; name: string };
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

const matchDate = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
const dayLabel = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric" });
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

export function recapSlides(report: Recap): RecapSlide[] {
  const [wins, draws, losses] = report.results;
  const total = wins + draws + losses;
  const combo = report.goal_combo;
  const biggest = report.biggest_win;
  const topGoal = report.top_goal_types[0];
  const timeline = report.tier_timeline;
  const comeback = report.insights?.biggest_comeback;
  return [
    { id: "scope", name: "전적", title: ["나의", "월말 결산"], value: number.format(report.matches) + "경기",
      note: "공식경기 1대1", rows: [["전적", wins + "승 " + draws + "무 " + losses + "패"], ["승률", total ? (100 * wins / total).toFixed(1) + "%" : "확인 안 됨"]],
      accessibility: timeline.length ? "티어 흐름 " + timeline[0].name + "에서 " + timeline.at(-1)?.name : "티어 기록 없음",
      accent: "#68f0bc", shade: "#124c50" },
    { id: "run", name: "하이라이트", title: ["가장 뜨거웠던", "나의 순간"], value: report.longest_win_streak + "연승",
      note: comeback ? "최장 연승 · 역전승 " + report.insights!.comeback_wins + "회" : "최장 연승", rows: [["최고 티어", report.best_tier ?? "확인 안 됨"], ["마지막 티어", report.last_tier ?? "확인 안 됨"],
        ["최대 점수 차 승리", biggest ? biggest.for + " : " + biggest.against : "기록 없음", biggest ? matchDate.format(new Date(biggest.at)) : undefined]],
      accent: "#f6cb88", shade: "#604736" },
    { id: "players", name: "베스트 3", title: ["포지션별", "나의 베스트"],
      note: report.minimum_appearances + "경기 이상 출전 · 평균 평점 기준", rows: [],
      accessibility: report.role_leaders.map(player => player.role + " " + describeCard(player) + " 평점 " + player.rating.toFixed(2)).join(" · "),
      accent: "#bbaaff", shade: "#48457e", focus: "players" },
    { id: "combo", name: "골콤비", title: ["우리 팀의", "골콤비"], value: combo ? combo.goals + "골 합작" : "기록 없음",
      note: combo ? "최다 합작 · 도움 → 득점" : "확인된 도움과 득점 연결이 없어요.",
      accessibility: (report.goal_connections ?? (combo ? [combo] : [])).map(pair =>
        `${pair.cards.map(describeCard).join(" × ")} · ${pair.goals}골 합작 · ${pair.cards[0].name} 도움 ${pair.directions[0]}골 · ${pair.cards[1].name} 도움 ${pair.directions[1]}골`).join(" · "),
      rows: combo ? [[combo.cards[0].name + " 도움 → " + combo.cards[1].name + " 골", combo.directions[0] + "골"],
        [combo.cards[1].name + " 도움 → " + combo.cards[0].name + " 골", combo.directions[1] + "골"]] : [],
      accent: "#81b7ff", shade: "#234d85", focus: "combo" },
    { id: "goals", name: "득점 지도", title: ["골이 터진", "나만의 자리"], value: report.insights?.shots ? (100 * report.insights.goals / report.insights.shots).toFixed(1) + "%" : topGoal?.name ?? "기록 없음",
      note: report.insights?.shots ? "슈팅 " + report.insights.shots + "회 중 " + report.insights.goals + "골 · 득점 전환율" : topGoal ? "최다 득점 유형 · " + topGoal.count + "골" : undefined,
      rows: report.top_goal_types.map(item => [item.name, item.count + "골"]),
      accessibility: report.score_matches ? "득점 " + report.goals[0] + "골 · 실점 " + report.goals[1] + "골" : undefined,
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
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  canvas.width = 1080; canvas.height = 1920;
  const { accent } = slide;
  const bg = ctx.createLinearGradient(140, 0, 910, 1790);
  bg.addColorStop(0, "#0c1729"); bg.addColorStop(.54, slide.shade); bg.addColorStop(1, "#0b1426");
  ctx.fillStyle = bg; ctx.fillRect(0, 0, 1080, 1920);
  const glow = ctx.createRadialGradient(870, 520, 28, 870, 520, 610);
  glow.addColorStop(0, accent + "57"); glow.addColorStop(1, accent + "00");
  ctx.fillStyle = glow; ctx.fillRect(0, 0, 1080, 1920);
  const box = (x: number, y: number, w: number, h: number, r: number, fill: string | CanvasGradient) => {
    ctx.beginPath(); ctx.roundRect(x, y, w, h, r); ctx.fillStyle = fill; ctx.fill();
  };
  const text = (value: string, x: number, y: number, size: number, weight: number, tint: string, max = 900) => {
    const font = (px: number) => weight + " " + px + 'px "Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans KR", sans-serif';
    ctx.font = font(size);
    const scale = Math.min(1, max / Math.max(1, ctx.measureText(value).width));
    if (scale < 1) ctx.font = font(Math.floor(size * scale));
    ctx.fillStyle = tint; ctx.fillText(value, x, y);
  };
  const center = (value: string, x: number, y: number, size: number, color = "#ffffff", max = 900) => {
    ctx.textAlign = "center"; text(value, x, y, size, 780, color, max); ctx.textAlign = "left";
  };
  const right = (value: string, x: number, y: number, size: number, color = "#ffffff", max = 900) => {
    ctx.textAlign = "right"; text(value, x, y, size, 770, color, max); ctx.textAlign = "left";
  };
  const line = (x1: number, y1: number, x2: number, y2: number, color: string, width = 2) => {
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.strokeStyle = color; ctx.lineWidth = width; ctx.stroke();
  };
  const image = (img: HTMLImageElement, x: number, y: number, w: number, h: number) => {
    const scale = Math.min(w / img.naturalWidth, h / img.naturalHeight);
    ctx.drawImage(img, x + (w - img.naturalWidth * scale) / 2, y + (h - img.naturalHeight * scale) / 2, img.naturalWidth * scale, img.naturalHeight * scale);
  };
  const gradeBadge = (grade: number, x: number, y: number) => {
    const stops = grade >= 11 ? ["#b1d8ff", "#a1a8e9", "#effaff"] : grade >= 8 ? ["#fff6a1", "#ffcd52", "#c99813"] :
      grade >= 5 ? ["#e9edf3", "#b9c5d5", "#8c9aab"] : grade >= 2 ? ["#ffd29b", "#e9a36d", "#ad663c"] : ["#b0bbcc", "#818fa1", "#a2acb9"];
    const fill = ctx.createLinearGradient(x, y, x + 60, y + 33);
    fill.addColorStop(0, stops[0]); fill.addColorStop(.55, stops[1]); fill.addColorStop(1, stops[2]);
    box(x, y, 57, 37, 5, fill);
    center(String(grade), x + 28.5, y + 28, 29, "#2e2742");
  };
  const badges = (card: PlayerCard, x: number, y: number) => {
    const season = artworks.get(card.sp_id)?.season;
    if (season) image(season, x, y - 3, 83, 44);
    if (card.grade != null) gradeBadge(card.grade, x + (season ? 91 : 0), y);
  };
  const portrait = (card: PlayerCard, x: number, y: number, size: number) => {
    box(x, y, size, size, 21, accent + "26");
    const face = artworks.get(card.sp_id)?.portrait;
    if (face) image(face, x + 3, y + 3, size - 6, size - 6);
    else center(card.name.slice(0, 1), x + size / 2, y + size * .64, size * .4, accent);
  };

  ctx.save();
  ctx.translate(904, 647); ctx.rotate(-.36);
  ctx.globalAlpha = .22; ctx.lineWidth = 4; ctx.strokeStyle = accent;
  ctx.strokeRect(-232, -384, 464, 768);
  ctx.strokeRect(-134, -384, 268, 112); ctx.strokeRect(-134, 272, 268, 112);
  line(-232, 0, 232, 0, accent, 4);
  ctx.beginPath(); ctx.arc(0, 0, 80, 0, 2 * Math.PI); ctx.stroke();
  ctx.restore();

  box(72, 70, 66, 66, 18, accent);
  text("F", 92, 117, 43, 900, "#101b2c");
  text("FCOACH", 158, 118, 39, 850, "#ffffff");
  text(recapLabel(report), 72, 232, 43, 650, accent);
  if (staticProgress) {
    const step = (936 - 14 * (total - 1)) / total;
    for (let i = 0; i < total; i++) box(72 + i * (step + 14), 174, step, 7, 3, i <= index ? accent : "#ffffff35");
  }

  const titleSize = slide.id === "scope" || slide.id === "combo" ? 128 : 140;
  slide.title.forEach((title, i) => text(title, 69, 415 + i * 146, titleSize, 850, "#ffffff"));
  if (slide.value) text(slide.value, 70, slide.id === "scope" ? 742 : 811, slide.id === "scope" ? 125 : 139, 900, accent);
  if (slide.note) text(slide.note, 77, slide.id === "scope" ? 809 : slide.value ? 892 : 691, 41, 650, "#f2f6ff");

  if (slide.id === "run" && report.insights?.matches) {
    drawGoalTiming(ctx, report, accent);
  } else if (slide.id === "combo" && report.goal_connections?.length) {
    drawGoalNetwork(ctx, report, accent, artworks, badges);
  } else if (slide.id === "goals" && report.insights?.shot_cells.some(cell => cell[0])) {
    drawShotAtlas(ctx, report, accent);
  } else if (slide.id === "scope") {
    slide.rows.forEach(([label, value], i) => {
      const x = 72 + i * 475;
      box(x, 858, 461, 150, 25, "#07122480");
      text(label, x + 24, 907, 35, 650, "#dfeaf4");
      text(value, x + 24, 975, 54, 820, "#ffffff", 415);
    });
    box(72, 1040, 936, 586, 28, "#07122488");
    text("나의 티어 변화", 103, 1114, 48, 800, "#ffffff");
    const timeline = report.tier_timeline;
    if (!timeline.length) {
      text("확인된 티어 기록이 없어요.", 104, 1300, 40, 550, "#d6e4ee");
    } else {
      const ranked = [...new Map(timeline.map(point => [point.rank, point.name])).entries()].sort((a, b) => a[0] - b[0]);
      const top = ranked[0][0], bottom = ranked[ranked.length - 1][0];
      const start = Date.parse(timeline[0].at);
      const end = Date.parse(timeline[timeline.length - 1].at);
      const x = (at: number) => end === start ? 634 : 298 + (at - start) * 653 / (end - start);
      const y = (rank: number) => bottom === top ? 1349 : 1190 + (rank - top) * 292 / (bottom - top);
      const ticks = ranked.length <= 4 ? ranked : [ranked[0], ranked[Math.round((ranked.length - 1) / 2)], ranked[ranked.length - 1]];
      ticks.forEach(([rank, name]) => {
        line(286, y(rank), 966, y(rank), "#dcecf63b");
        text(name, 105, y(rank) + 11, 36, 650, "#e2edf8", 166);
      });
      ctx.beginPath();
      timeline.forEach((point, i) => {
        const location = x(Date.parse(point.at));
        if (i === 0) ctx.moveTo(location, y(point.rank));
        else {
          ctx.lineTo(location, y(timeline[i - 1].rank));
          ctx.lineTo(location, y(point.rank));
        }
      });
      ctx.strokeStyle = accent; ctx.lineWidth = 8; ctx.lineJoin = "round"; ctx.stroke();
      const points = [timeline[0], ...timeline.filter((point, i) => i && point.rank !== timeline[i - 1].rank), timeline[timeline.length - 1]];
      for (const point of points) {
        ctx.beginPath(); ctx.arc(x(Date.parse(point.at)), y(point.rank), 10, 0, 2 * Math.PI); ctx.fillStyle = accent; ctx.fill();
      }
      if (start === end) center(dayLabel.format(start), x(start), 1553, 34, "#d6e4ee");
      else {
        text(dayLabel.format(start), 294, 1553, 34, 650, "#d6e4ee");
        right(dayLabel.format(end), 964, 1553, 34, "#d6e4ee");
      }
    }
  } else if (slide.id === "players") {
    ["공격수", "미드필더", "수비수"].forEach((role, i) => {
      const y = 740 + i * 268;
      const card = report.role_leaders.find(item => item.role === role);
      box(72, y, 936, 238, 27, "#07122483");
      if (!card) {
        text(role, 112, y + 90, 43, 700, accent);
        text("기록 부족", 112, y + 161, 51, 750, "#ffffff");
        return;
      }
      portrait(card, 106, y + 36, 159);
      text(role, 295, y + 65, 36, 730, accent);
      text(card.name, 292, y + 128, 52, 850, "#ffffff", 540);
      badges(card, 804, y + 90);
      text(card.matches + "경기 · 평점 " + card.rating.toFixed(2) + " · " + card.goals + "골 " + card.assists + "도움",
        295, y + 194, 34, 620, "#e3ebf9", 675);
    });
  } else if (slide.id === "combo" && report.goal_combo) {
    report.goal_combo.cards.forEach((card, i) => {
      const x = 72 + i * 477;
      box(x, 882, 459, 393, 25, "#07122486");
      portrait(card, x + 147, 907, 164);
      center(card.name, x + 230, 1134, 52, "#ffffff", 415);
      badges(card, x + 155, 1180);
    });
    slide.rows.forEach(([label, value], i) => {
      const y = 1323 + i * 126;
      box(72, y, 936, 103, 23, "#07122483");
      text(label, 104, y + 66, 38, 650, "#e2eaf9", 700);
      right(value, 973, y + 68, 47, accent, 150);
    });
  } else if (slide.id === "goals") {
    const max = report.top_goal_types[0]?.count ?? 1;
    report.top_goal_types.forEach(({ name, count }, i) => {
      const y = 967 + i * 150;
      box(72, y, 936, 126, 23, "#07122483");
      text(name, 104, y + 57, 42, 700, "#ffffff");
      right(count + "골", 971, y + 60, 49, i === 0 ? accent : "#e3ebf9");
      box(106, y + 83, 863, 13, 6, "#ffffff23");
      box(106, y + 83, 863 * count / max, 13, 6, i === 0 ? accent : accent + "a5");
    });
    const [goals, conceded] = report.goals;
    ["득점", "실점"].forEach((label, i) => {
      const x = 72 + i * 477;
      box(x, 1455, 459, 151, 23, "#07122483");
      text(label, x + 32, 1514, 43, 630, "#e3ebf9");
      right(report.score_matches ? (i ? conceded : goals) + "골" : "—", x + 421, 1564, 66, "#ffffff");
    });
  } else {
    slide.rows.forEach(([label, value, detail], i) => {
      const y = 989 + i * 190;
      box(72, y, 936, detail ? 169 : 143, 24, "#07122488");
      text(label, 103, y + 80, 42, 650, "#e2eaf9", 530);
      right(value, 971, y + 81, 54, "#ffffff", 340);
      if (detail) text(detail, 104, y + 134, 36, 550, "#dfebfb");
    });
  }

  if (slide.focus) {
    if (nickname) right(nickname, 1008, 115, 39, "#eff5ff", 490);
    if (staticProgress) {
      const action = ctx.createLinearGradient(72, 1660, 1008, 1804);
      action.addColorStop(0, accent + "45"); action.addColorStop(1, "#13263e");
      box(72, 1650, 936, 156, 28, accent + "80");
      box(74, 1652, 932, 152, 26, "#112037");
      box(74, 1652, 932, 152, 26, action);
      text(recapFollowLabels[slide.focus], 106, 1745, 43, 790, "#f6fbff", 755);
      box(864, 1685, 105, 86, 27, accent + "33");
      center("→", 916.5, 1748, 53, accent);
    }
  } else {
    box(72, 1706, 936, 1, 1, "#ffffff80");
    if (nickname) text(nickname, 72, 1771, 44, 750, "#ffffff");
  }
  text("fcoach.fun", 72, 1850, 40, 750, accent);
  right(String(index + 1).padStart(2, "0") + " / " + String(total).padStart(2, "0"), 1008, 1850, 36, "#e4edfa");
}
