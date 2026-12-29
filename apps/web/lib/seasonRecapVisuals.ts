import type { Recap, RecapArt } from "./seasonRecapImage";

function ink(ctx: CanvasRenderingContext2D, accent: string) {
  const text = (value: string, x: number, y: number, size = 38, color = "#eef5ff", align: CanvasTextAlign = "left", max = 900) => {
    ctx.textAlign = align;
    const font = (s: number) => `700 ${s}px "Apple SD Gothic Neo", "Malgun Gothic", sans-serif`;
    ctx.font = font(size);
    ctx.font = font(Math.floor(size * Math.min(1, max / Math.max(1, ctx.measureText(value).width))));
    ctx.fillStyle = color; ctx.fillText(value, x, y); ctx.textAlign = "left";
  };
  const box = (x: number, y: number, w: number, h: number, fill = "#061525a8", radius = 22) => {
    ctx.beginPath(); ctx.roundRect(x, y, w, h, radius); ctx.fillStyle = fill; ctx.fill();
  };
  const line = (x: number, y: number, end: number, finish: number, color = accent, width = 3) => {
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(end, finish); ctx.strokeStyle = color; ctx.lineWidth = width; ctx.stroke();
  };
  return { text, box, line };
}

export function drawGoalTiming(ctx: CanvasRenderingContext2D, report: Recap, accent: string) {
  const { text, box, line } = ink(ctx, accent);
  const values = report.insights!.timing;
  const labels = ["0–15", "15–30", "30–45", "45–60", "60–75", "75–90", "90+"];
  const max = Math.max(1, ...values.flat());
  box(72, 951, 936, 459);
  text("언제 골을 넣고, 내줬을까", 105, 1018, 45);
  text("↑ 득점", 106, 1080, 33, accent);
  text("↓ 실점", 975, 1080, 33, "#c4cfdf", "right");
  line(114, 1215, 968, 1215, "#ffffff4a", 2);
  values.forEach(([goals, against], i) => {
    const x = 116 + i * 122;
    if (goals) box(x + 24, 1215 - goals / max * 100, 66, goals / max * 100, accent, 6);
    if (against) box(x + 24, 1219, 66, against / max * 100, "#b5c7df", 6);
    text(String(goals), x + 57, 1200 - goals / max * 100, 31, accent, "center");
    text(String(against), x + 57, 1250 + against / max * 100, 31, "#cbd9ea", "center");
    text(labels[i], x + 57, 1380, 29, "#eef5ff", "center");
  });
  const comeback = report.insights?.biggest_comeback;
  const win = report.biggest_win;
  [
    [comeback ? "최대 역전승" : "최고 티어", comeback ? `${comeback.for} : ${comeback.against}` : report.best_tier ?? "기록 없음"],
    ["최대 점수 차 승리", win ? `${win.for} : ${win.against}` : "기록 없음"],
  ].forEach(([label, value], i) => {
    const x = 72 + i * 477;
    box(x, 1450, 459, 161);
    text(label, x + 29, 1505, 32, "#d4e4f4");
    text(value, x + 29, 1580, 57, accent, "left", 400);
  });
}

type NetworkCard = NonNullable<Recap["goal_connections"]>[number]["cards"][number];
export function drawGoalNetwork(ctx: CanvasRenderingContext2D, report: Recap, accent: string, art: RecapArt,
                                badges: (card: NetworkCard, x: number, y: number) => void) {
  const { text, box, line } = ink(ctx, accent);
  const pairs = report.goal_connections!.slice(0, 3);
  pairs.forEach((pair, index) => {
    const y = 935 + index * 230;
    const names = pair.cards.map(card => card.name.split(" ").at(-1) ?? card.name);
    box(72, y, 936, 218);
    pair.cards.forEach((card, side) => {
      const x = side ? 450 : 100;
      const image = art.get(card.sp_id)?.portrait;
      box(x, y + 14, 78, 78, accent + "25", 39);
      if (image) {
        const scale = Math.min(74 / image.naturalWidth, 74 / image.naturalHeight);
        ctx.drawImage(image, x + 39 - image.naturalWidth * scale / 2, y + 53 - image.naturalHeight * scale / 2,
          image.naturalWidth * scale, image.naturalHeight * scale);
      } else text(card.name.slice(0, 1), x + 39, y + 66, 36, accent, "center");
      text(names[side], x + 94, y + 47, 38, "#f2f7ff", "left", side ? 255 : 210);
      ctx.save(); ctx.translate(x + 94, y + 59); ctx.scale(.48, .48); badges(card, 0, 0); ctx.restore();
    });
    text("×", 416, y + 64, 34, "#b8cde4", "center");
    text("합작", 970, y + 34, 33, "#b8cde4", "right");
    text(`${pair.goals}골`, 970, y + 86, 52, accent, "right", 150);
    pair.directions.forEach((count, direction) => {
      const baseline = y + 142 + direction * 55;
      text(`${names[direction]} 도움`, 105, baseline, 38, "#c5d6e9", "left", 325);
      text("→", 460, baseline, 38, accent, "center");
      text(`${names[1 - direction]} 득점`, 497, baseline, 38, "#f2f7ff", "left", 300);
      text(`${count}골`, 970, baseline, 45, accent, "right", 145);
    });
    line(102, y + 160, 978, y + 160, "#ffffff16", 1);
  });
}

export function drawShotAtlas(ctx: CanvasRenderingContext2D, report: Recap, accent: string) {
  const { text, box, line } = ink(ctx, accent);
  const cells = report.insights!.shot_cells;
  const max = Math.max(1, ...cells.map(cell => cell[0]));
  const x = 72, y = 985, w = 936, h = 524;
  box(x, y, w, h, "#092332", 24);
  cells.slice(12).forEach(([shots, goals], index) => {
    if (!shots) return;
    const cx = x + index % 4 * w / 4, cy = y + (2 - Math.floor(index / 4)) * h / 3;
    box(cx + 3, cy + 3, w / 4 - 6, h / 3 - 6, `rgba(255,167,150,${.15 + .57 * shots / max})`, 9);
    text(`${shots}회`, cx + w / 8, cy + 54, 35, "#fff4f2", "center");
    if (goals) text(`${goals}골`, cx + w / 8, cy + 125, 55, "#ffffff", "center");
  });
  ctx.beginPath(); ctx.roundRect(x + 1, y + 1, w - 2, h - 2, 24); ctx.strokeStyle = "#e4faff65"; ctx.lineWidth = 3; ctx.stroke();
  ctx.strokeRect(x + 185, y + 1, w - 370, 168);
  ctx.strokeRect(x + 345, y + 1, w - 690, 56);
  ctx.beginPath(); ctx.arc(x + w / 2, y + h, 105, Math.PI, 2 * Math.PI); ctx.stroke();
  text("상대 진영 · 진할수록 많은 슈팅", 105, 951, 32, "#f0e4e4");
  const distant = cells.slice(0, 12).reduce((sum, cell) => sum + cell[0], 0);
  if (distant) text(`하프라인 밖 ${distant}회`, 975, 951, 28, "#f0e4e4", "right");
  const top = report.top_goal_types[0];
  if (top) {
    text("최다 득점 유형", 103, 1571, 34, "#e1d9e1");
    text(`${top.name} ${top.count}골`, 974, 1571, 40, accent, "right", 570);
  }
}
