// The small sums behind the Leaders page (tested in tests/leaders.test.ts).
export type Light = "yes" | "no" | "mid" | "missing";
export const SK_NAMES = ["Over its average", "Beats the S&P 500", "Momentum"] as const;

/** The three tests of the SK template. Momentum: green over +25, red under −25, amber between its two lines. */
export function lights(sk: { avg: boolean | null; rs: boolean | null; cmo: number | null }): Light[] {
  const b = (x: boolean | null): Light => (x == null ? "missing" : x ? "yes" : "no");
  return [b(sk.avg), b(sk.rs), sk.cmo == null ? "missing" : sk.cmo > 25 ? "yes" : sk.cmo < -25 ? "no" : "mid"];
}

/** How complete the ranking is and when it was made, by this device's clock: "1,185 of 1,186 stocks · ranked 25 Dec, 06:12". */
export function rankedWords(d: { got?: number | null; asked?: number | null; at?: number | null }, zone?: string): string | null {
  const n = (x: number) => x.toLocaleString("en-US"), out: string[] = [];
  if (d.got != null && d.asked != null) out.push(`${n(d.got)} of ${n(d.asked)} stocks`);
  if (d.at != null) out.push(`ranked ${new Date(d.at * 1000).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: zone })}`);
  return out.join(" · ") || null;
}

/** 0.123 → "+12%"; missing stays a dash, never a zero. */
export function movePct(x: number | null | undefined): string {
  if (x == null || !Number.isFinite(x)) return "—";
  const v = Math.round(100 * x);
  return `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v)}%`;
}

/** Points for a 100 by 30 line; gaps are skipped. */
export function spark(c: (number | null)[]): string {
  const v = c.filter((x): x is number => x != null);
  if (v.length < 2) return "";
  const lo = Math.min(...v), hi = Math.max(...v), h = hi - lo || 1;
  return c.map((x, i) => (x == null ? null : `${((100 * i) / (c.length - 1)).toFixed(1)},${(28 - (26 * (x - lo)) / h).toFixed(1)}`)).filter(Boolean).join(" ");
}
