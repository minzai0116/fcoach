import type { Recap, RecapArt, RecapSlide } from "./seasonRecapImage";
import { recapInk } from "./seasonRecapCanvas";
import { drawGoalNetwork, drawGoalTiming, drawShotAtlas } from "./seasonRecapVisuals";

type Player = Recap["role_leaders"][number];
type Card = Player | NonNullable<Recap["goal_combo"]>["cards"][number];
type Story = { period: string; follow?: string; featured?: Player };
const dayLabel = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric" });

export function paintRecapSlide(canvas: HTMLCanvasElement, slide: RecapSlide, report: Recap, nickname: string,
                                index: number, total: number, art: RecapArt, staticProgress: boolean, story: Story) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  canvas.width = 1080; canvas.height = 1920;
  const { accent } = slide;
  const { box, text, line, image } = recapInk(ctx, accent);
  const bg = ctx.createLinearGradient(0, 0, 1080, 1900);
  bg.addColorStop(0, "#0c1729"); bg.addColorStop(.58, slide.shade); bg.addColorStop(1, "#0b1426");
  ctx.fillStyle = bg; ctx.fillRect(0, 0, 1080, 1920);
  const glow = ctx.createRadialGradient(930, 530, 0, 930, 530, 760);
  glow.addColorStop(0, accent + "32"); glow.addColorStop(1, accent + "00");
  ctx.fillStyle = glow; ctx.fillRect(0, 0, 1080, 1920);
  box(72, 70, 58, 58, accent, 16);
  text("F", 90, 112, 39, "#101b2c", 60, 900);
  text("FCOACH", 149, 113, 36);
  if (nickname) text(nickname, 1008, 113, 34, "#e7effb", 490, 650, "right");
  text(story.period, 72, 237, 36, accent, 850, 650);
  if (staticProgress) {
    const step = (936 - 14 * (total - 1)) / total;
    for (let i = 0; i < total; i++) box(72 + i * (step + 14), 174, step, 7, i <= index ? accent : "#ffffff35", 3);
  }

  const badges = (card: Card, x: number, y: number) => {
    const season = art.get(card.sp_id)?.season;
    if (season) image(season, x, y - 3, 83, 44);
    else text(card.class.split(" (")[0], x, y + 30, 28, accent, 83);
    if (card.grade == null) return;
    const left = x + 95;
    const fill = ctx.createLinearGradient(left, y, left + 60, y + 37);
    const stops = card.grade >= 11 ? ["#b1d8ff", "#a1a8e9", "#effaff"] : card.grade >= 8 ?
      ["#fff6a1", "#ffcd52", "#c99813"] : card.grade >= 5 ? ["#e9edf3", "#b9c5d5", "#8c9aab"] :
      card.grade >= 2 ? ["#ffd29b", "#e9a36d", "#ad663c"] : ["#b0bbcc", "#818fa1", "#a2acb9"];
    stops.forEach((color, i) => fill.addColorStop(i / 2, color));
    box(left, y, 58, 37, fill, 5);
    text(String(card.grade), left + 29, y + 28, 29, "#2e2742", 50, 850, "center");
  };
  const portrait = (card: Card, x: number, y: number, size: number) => {
    box(x, y, size, size, accent + "22", size * .16);
    const face = art.get(card.sp_id)?.portrait;
    if (face) image(face, x + 3, y + 3, size - 6, size - 6);
    else text(card.name.slice(0, 1), x + size / 2, y + size * .65, size * .42, accent, size, 800, "center");
  };
  const headline = () => {
    text(slide.title.join(" "), 72, 357, 82);
    text(slide.value ?? "", 66, 542, 170, accent);
    if (slide.note) text(slide.note, 77, 612, 40, "#e4edf8", 930, 650);
  };

  if (slide.id === "scope") {
    headline();
    text("승률", 990, 531, 40, "#cce7df", 150, 650, "right");
    const labels = ["승리", "무승부", "패배"];
    report.results.forEach((count, i) => {
      const x = 72 + i * 318;
      box(x, 669, 300, 150);
      text(labels[i], x + 24, 715, 32, "#bdcedc");
      text(String(count), x + 24, 788, 68, i === 0 ? accent : "#f3f8ff");
    });
    drawTierTimeline(ctx, report, accent);
  } else if (slide.id === "run") {
    headline();
    drawGoalTiming(ctx, report, accent);
  } else if (slide.id === "players") {
    const featured = story.featured;
    if (featured) {
      text("나의 베스트 · " + featured.role, 72, 322, 37, accent);
      text(featured.name, 72, 426, 94, "#ffffff", 550);
      badges(featured, 76, 465);
      text(`${featured.matches}경기 출전`, 76, 571, 43, "#e7e8fb");
      portrait(featured, 665, 325, 330);
      [["득점", featured.goals + "골"], ["도움", featured.assists + "도움"]].forEach(([label, value], i) => {
        const x = 72 + i * 477;
        box(x, 710, 459, 233);
        text(label, x + 28, 769, 36, "#d1cdee");
        text(value, x + 27, 885, 108, accent, 405);
      });
      text("평균 평점", 76, 1023, 39, "#ddd7f5");
      text(featured.rating.toFixed(2), 995, 1028, 64, accent, 350, 800, "right");
      line(76, 1064, 1002, 1064, "#ffffff30");
    } else {
      headline();
      box(72, 710, 936, 354);
      text("선수 기록이 쌓이면 보여드려요.", 110, 895, 49, "#e4dcf9");
    }
    const others = ["공격수", "미드필더", "수비수"].filter(role => role !== (featured?.role ?? "공격수"));
    others.forEach((role, i) => {
      const card = report.role_leaders.find(player => player.role === role);
      const y = 1105 + i * 222;
      box(72, y, 936, 199);
      if (!card) { text(role + " · 기록 부족", 107, y + 112, 42, "#c8c5de"); return; }
      portrait(card, 98, y + 26, 145);
      text(role, 269, y + 48, 31, accent);
      text(card.name, 268, y + 102, 47, "#ffffff", 535);
      badges(card, 812, y + 62);
      text(`${card.matches}경기 · ${card.goals}골 ${card.assists}도움 · 평점 ${card.rating.toFixed(2)}`,
        270, y + 157, 32, "#e3ddf6", 695, 650);
    });
    text(`${report.minimum_appearances}경기 이상 출전 · 포지션별 평균 평점 기준`, 76, 1587, 31, "#ccc5e3", 930, 550);
  } else if (slide.id === "combo") {
    headline();
    if (report.goal_combo) drawGoalNetwork(ctx, report, accent, art, badges);
    else {
      box(72, 760, 936, 660);
      text("도움과 득점이 연결되면", 110, 1044, 53, "#d3e2f3");
      text("우리 팀의 조합을 보여드려요.", 110, 1131, 49, "#d3e2f3");
    }
  } else if (slide.id === "goals") {
    const top = report.top_goal_types[0];
    text(slide.title.join(" "), 72, 357, 89, "#ffffff", 590);
    text(slide.value ?? "", 66, 542, 170, accent, 590);
    if (slide.note) text(slide.note, 77, 612, 37, "#f1dfe4", 600, 650);
    if (top?.count && report.insights?.shots) {
      box(691, 324, 317, 258);
      text("득점 전환율", 716, 385, 31, "#ead4db", 265);
      text((100 * report.insights.goals / report.insights.shots).toFixed(1) + "%", 716, 471, 71, accent, 270);
      text(`${report.insights.shots}슈팅 · ${report.insights.goals}골`, 716, 534, 28, "#ecdbe0", 270, 650);
    }
    drawShotAtlas(ctx, report, accent);
  }

  if (staticProgress && story.follow) {
    box(72, 1650, 936, 156, accent + "55", 28);
    box(74, 1652, 932, 152, "#102338", 26);
    text(story.follow, 106, 1745, 43, "#f6fbff", 755);
    box(864, 1685, 105, 86, accent + "25", 27);
    text("→", 916, 1749, 54, accent, 90, 750, "center");
  } else if (!story.follow) {
    line(72, 1706, 1008, 1706, "#ffffff40");
    text("나의 30일, 기록으로 남기기", 72, 1767, 35, "#d3e1ee", 900, 550);
  }
  text("fcoach.fun", 72, 1850, 38, accent);
  text(`${String(index + 1).padStart(2, "0")} / ${String(total).padStart(2, "0")}`, 1008, 1850, 34,
    "#e4edfa", 180, 750, "right");
}

function drawTierTimeline(ctx: CanvasRenderingContext2D, report: Recap, accent: string) {
  const { box, text, line } = recapInk(ctx, accent);
  box(72, 867, 936, 737);
  text("티어가 바뀐 순간들", 105, 941, 45, "#f5f8ff", 420);
  if (report.best_tier) text("최고 " + report.best_tier, 974, 941, 33, accent, 420, 750, "right");
  const points = report.tier_timeline;
  if (!points.length) { text("확인된 티어 기록이 없어요.", 105, 1250, 42, "#cbdce4"); return; }
  const ranks = [...new Map(points.map(point => [point.rank, point.name])).entries()].sort((a, b) => a[0] - b[0]);
  const top = ranks[0][0], bottom = ranks[ranks.length - 1][0];
  const start = Date.parse(points[0].at), end = Date.parse(points[points.length - 1].at);
  const x = (at: string) => start === end ? 637 : 310 + (Date.parse(at) - start) * 638 / (end - start);
  const y = (rank: number) => top === bottom ? 1228 : 1060 + (rank - top) * 390 / (bottom - top);
  const ticks = ranks.length <= 4 ? ranks : [ranks[0], ranks[Math.round((ranks.length - 1) / 2)], ranks[ranks.length - 1]];
  ticks.forEach(([rank, name]) => {
    line(296, y(rank), 966, y(rank), "#ffffff23");
    text(name, 104, y(rank) + 13, 34, "#d7e7ef", 170, 650);
  });
  ctx.beginPath();
  points.forEach((point, i) => {
    if (!i) ctx.moveTo(x(point.at), y(point.rank));
    else { ctx.lineTo(x(point.at), y(points[i - 1].rank)); ctx.lineTo(x(point.at), y(point.rank)); }
  });
  ctx.strokeStyle = accent; ctx.lineWidth = 8; ctx.lineJoin = "round"; ctx.stroke();
  points.forEach((point, i) => {
    if (i && i < points.length - 1 && point.rank === points[i - 1].rank) return;
    const achieved = point.source === "achievement";
    ctx.beginPath(); ctx.arc(x(point.at), y(point.rank), achieved ? 14 : 9, 0, Math.PI * 2);
    ctx.fillStyle = accent; ctx.fill();
    if (achieved) { ctx.strokeStyle = "#ffffff"; ctx.lineWidth = 4; ctx.stroke(); }
  });
  text(dayLabel.format(start), 307, 1538, 33, "#c7dbe8", 300, 650);
  if (start !== end) text(dayLabel.format(end), 962, 1538, 33, "#c7dbe8", 300, 650, "right");
}
