export function recapInk(ctx: CanvasRenderingContext2D, accent: string) {
  const box = (x: number, y: number, w: number, h: number, fill: string | CanvasGradient = "#071525a8", radius = 24) => {
    ctx.beginPath(); ctx.roundRect(x, y, w, h, radius); ctx.fillStyle = fill; ctx.fill();
  };
  const text = (value: string, x: number, y: number, size = 40, color = "#f5f8ff", max = 936,
                weight = 750, align: CanvasTextAlign = "left") => {
    const font = (px: number) => `${weight} ${px}px "Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans KR", sans-serif`;
    ctx.font = font(size);
    ctx.font = font(Math.floor(size * Math.min(1, max / Math.max(1, ctx.measureText(value).width))));
    ctx.textAlign = align; ctx.fillStyle = color; ctx.fillText(value, x, y); ctx.textAlign = "left";
  };
  const line = (x: number, y: number, end: number, finish: number, color = accent, width = 2) => {
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(end, finish); ctx.strokeStyle = color; ctx.lineWidth = width; ctx.stroke();
  };
  const image = (img: HTMLImageElement, x: number, y: number, w: number, h: number) => {
    const scale = Math.min(w / img.naturalWidth, h / img.naturalHeight);
    ctx.drawImage(img, x + (w - img.naturalWidth * scale) / 2, y + (h - img.naturalHeight * scale) / 2,
      img.naturalWidth * scale, img.naturalHeight * scale);
  };
  return { box, text, line, image };
}
