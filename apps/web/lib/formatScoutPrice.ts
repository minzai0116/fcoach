export function priceText(bp: string | null | undefined) {
  if (!bp) return "시세 미확인";
  let amount = BigInt(bp);
  const parts: string[] = [];
  for (const [size, unit] of [[10000000000000000n, "경"], [1000000000000n, "조"], [100000000n, "억"], [10000n, "만"]] as const) {
    if (amount < size) continue;
    const count = amount / size;
    const digits = unit === "만" && count % 1000n === 0n ? `${count / 1000n}천` : count.toLocaleString("ko-KR");
    parts.push(`${digits}${unit}`);
    amount %= size;
  }
  if (amount || parts.length === 0) parts.push(amount.toLocaleString("ko-KR"));
  return `${parts.join(" ")} BP`;
}
