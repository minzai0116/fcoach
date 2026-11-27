export function revealSection(element: HTMLElement | null, block: ScrollLogicalPosition = "nearest", animate = true) {
  if (!element) return;
  const frame = requestAnimationFrame(() => {
    if (!element.getClientRects().length) return;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    element.scrollIntoView({ block, inline: "nearest", behavior: animate && !reducedMotion ? "smooth" : "instant" });
  });
  return () => cancelAnimationFrame(frame);
}
