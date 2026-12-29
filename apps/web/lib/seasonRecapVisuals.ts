import type { Recap, RecapArt } from "./seasonRecapImage";
import { recapInk } from "./seasonRecapCanvas";

export function drawGoalTiming(ctx: CanvasRenderingContext2D, report: Recap, accent: string) {
  const { text, box, line } = recapInk(ctx, accent);
  const values = report.insights?.timing ?? [];
  const labels = ["0–15", "15–30", "30–45", "45–60", "60–75", "75–90", "90+"];
  const max = Math.max(1, ...values.flat());
  box(72, 743, 936, 590);
  text("언제 골을 넣고, 내줬을까", 105, 819, 44);
  text("↑ 득점", 106, 887, 32, accent);
  text("↓ 실점", 975, 887, 32, "#c4cfdf", 160, 700, "right");
  line(114, 1080, 968, 1080, "#ffffff4a");
  values.forEach(([goals, against], i) => {
    const x = 116 + i * 122;
    if (goals) box(x + 24, 1080 - goals / max * 141, 66, goals / max * 141, accent, 7);
    if (against) box(x + 24, 1085, 66, against / max * 141, "#b5c7df", 7);
    text(String(goals), x + 57, 1063 - goals / max * 141, 34, accent, 100, 750, "center");
    text(String(against), x + 57, 1122 + against / max * 141, 34, "#cbd9ea", 100, 750, "center");
    text(labels[i], x + 57, 1294, 30, "#eef5ff", 116, 650, "center");
  });
  if (!values.length) text("확인된 득점 시간 기록이 없어요.", 114, 1080, 43, "#cad8e8");
  const comeback = report.insights?.biggest_comeback;
  const win = report.biggest_win;
  [
    ["역전승", report.insights?.timeline_matches ? `${report.insights.comeback_wins}회` : "기록 없음",
      comeback ? `${comeback.deficit}골 열세에서 ${comeback.for}:${comeback.against} 승리` : "확인된 경기 흐름 기준"],
    ["최대 점수 차 승리", win ? `${win.for} : ${win.against}` : "기록 없음", win ? `${win.for - win.against}골 차 승리` : "승리 기록이 쌓이면 보여드려요."],
  ].forEach(([label, value, detail], i) => {
    const x = 72 + i * 477;
    box(x, 1371, 459, 233);
    text(label, x + 28, 1424, 33, "#d4e4f4", 403);
    text(value, x + 28, 1518, 78, accent, 400);
    text(detail, x + 28, 1576, 29, "#d4e4f4", 400, 550);
  });
}

type NetworkCard = NonNullable<Recap["goal_combo"]>["cards"][number];
export function drawGoalNetwork(ctx: CanvasRenderingContext2D, report: Recap, accent: string, art: RecapArt,
                                badges: (card: NetworkCard, x: number, y: number) => void) {
  const { text, box, image, line } = recapInk(ctx, accent);
  const pair = report.goal_combo!;
  const names = (cards: NetworkCard[]) => cards.map(card => card.name.split(" ").at(-1) ?? card.name);
  pair.cards.forEach((card, side) => {
    const x = side ? 695 : 145;
    box(x, 657, 240, 220, accent + "20", 32);
    const face = art.get(card.sp_id)?.portrait;
    if (face) image(face, x + 4, 648, 232, 229);
    else text(card.name.slice(0, 1), x + 120, 808, 92, accent, 200, 800, "center");
    text(card.name, x + 120, 930, 45, "#ffffff", 430, 800, "center");
    badges(card, x + 42, 954);
  });
  text("×", 540, 802, 68, accent, 150, 550, "center");
  box(72, 1030, 936, 208);
  const labels = names(pair.cards);
  pair.directions.forEach((count, i) => {
    const y = 1101 + i * 89;
    text(labels[i] + " 도움", 104, y, 43, "#c4d6ea", 325);
    text("→", 464, y, 43, accent, 75, 650, "center");
    text(labels[1 - i] + " 득점", 502, y, 43, "#f0f6ff", 300);
    text(count + "골", 974, y + 2, 57, accent, 145, 800, "right");
  });
  line(105, 1132, 974, 1132, "#ffffff1f", 1);
  const others = (report.goal_connections ?? []).filter(item =>
    item.cards[0].sp_id !== pair.cards[0].sp_id || item.cards[1].sp_id !== pair.cards[1].sp_id).slice(0, 2);
  others.forEach((item, i) => {
    const y = 1270 + i * 178;
    box(72, y, 936, 156);
    const labels = names(item.cards);
    text(labels.join(" × "), 105, y + 47, 38, "#eef5ff", 685);
    text(item.goals + "골", 974, y + 51, 46, accent, 170, 800, "right");
    item.directions.forEach((count, direction) => text(
      `${labels[direction]} 도움 → ${labels[1 - direction]} 득점 ${count}골`, 107, y + 94 + direction * 40,
      31, "#c9daed", 860, 600));
  });
}

export function drawShotAtlas(ctx: CanvasRenderingContext2D, report: Recap, accent: string) {
  const { text, box, line } = recapInk(ctx, accent);
  const cells = report.insights?.shot_cells ?? [];
  const max = Math.max(1, ...cells.slice(12).map(cell => cell[0]));
  const x = 72, y = 756, w = 936, h = 636;
  box(x, y, w, h, "#092332");
  text("어디서 골을 넣었을까", 76, 708, 39, "#f0e4e4");
  if (cells.some(cell => cell[0])) {
    cells.slice(12).forEach(([shots, goals], index) => {
      if (!shots) return;
      const cx = x + index % 4 * w / 4, cy = y + (2 - Math.floor(index / 4)) * h / 3;
      box(cx + 3, cy + 3, w / 4 - 6, h / 3 - 6, `rgba(255,167,150,${.13 + .54 * shots / max})`, 9);
      text(`${shots}슈팅`, cx + w / 8, cy + 64, 32, "#f6dcd7", 210, 650, "center");
      if (goals) text(`${goals}골`, cx + w / 8, cy + 155, 65, "#ffffff", 220, 800, "center");
    });
    ctx.beginPath(); ctx.roundRect(x + 1, y + 1, w - 2, h - 2, 24); ctx.strokeStyle = "#e4faff65"; ctx.lineWidth = 3; ctx.stroke();
    ctx.strokeRect(x + 185, y + 1, w - 370, 191);
    ctx.strokeRect(x + 345, y + 1, w - 690, 63);
    ctx.beginPath(); ctx.arc(x + w / 2, y + h, 105, Math.PI, 2 * Math.PI); ctx.stroke();
  } else text("슈팅 위치 기록이 없어요.", 112, 1087, 49, "#d3e2e9");
  const distant = cells.slice(0, 12).reduce((sum, cell) => sum + cell[0], 0);
  text(distant ? `하프라인 밖 ${distant}슈팅` : "상대 진영 · 진할수록 많은 슈팅", 76, 1443, 28, "#efdde0", 910, 550);
  const top = report.top_goal_types[0]?.count ?? 1;
  report.top_goal_types.slice(1, 3).forEach((item, i) => {
    const y = 1512 + i * 85;
    text(item.name, 76, y, 34, "#eedee4", 300);
    line(355, y - 11, 845, y - 11, "#ffffff1f", 10);
    line(355, y - 11, 355 + 490 * item.count / top, y - 11, accent + "b3", 10);
    text(item.count + "골", 999, y + 2, 38, accent, 140, 750, "right");
  });
}
