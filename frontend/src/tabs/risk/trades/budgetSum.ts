// One risk budget over every strategy (C24, 28 Dec 2026): the sums behind the Risk budget page. No React here, so `npm test` runs it.
export type BRow = { id: string; name: string; account: string; sleeve: string; usd: number | null; how: string };
export type BAcct = { id: string; nav: number | null; limit: number | null; trial: number | null; usd: number; unknown: number };
export type Budget = { status: "ok" | "missing"; why?: string; sleeves: { key: string; label: string }[]; rows: BRow[]; accounts: BAcct[]; left_out: { name: string; account: string; why: string }[] };
export type Slice = { key: string; label: string; usd: number; pct: number | null; n: number; unknown: number };

/** One account's slices in the order the hub lists them. A slice below zero offsets the others. */
export function slices(d: Budget, a: BAcct): Slice[] {
  return d.sleeves.map((s) => {
    const mine = d.rows.filter((r) => r.account === a.id && r.sleeve === s.key), usd = mine.reduce((t, r) => t + (r.usd ?? 0), 0);
    return { ...s, usd, pct: a.nav ? (100 * usd) / a.nav : null, n: mine.length, unknown: mine.filter((r) => r.usd == null).length };
  }).filter((s) => s.n > 0);
}

export type Stand = "over" | "near" | "ok" | "unknown" | "off";
/** Over is over even with something missing; inside is said only when everything has a figure. */
export function stand(a: BAcct): Stand {
  const pct = a.nav ? (100 * a.usd) / a.nav : null;
  if (a.limit == null) return "off";
  if (pct == null) return "unknown";
  return pct > a.limit ? "over" : a.unknown ? "unknown" : pct > 0.85 * a.limit ? "near" : "ok";
}

export function sayStand(a: BAcct): string {
  const s = stand(a), pct = a.nav ? (100 * a.usd) / a.nav : null, one = a.unknown === 1;
  if (s === "off") return "No line set";
  if (pct == null) return "The account's value isn't known";
  if (s === "over") return `Over your ${a.limit}%`;
  if (s === "unknown") return `${a.unknown} holding${one ? " has" : "s have"} no figure`;
  return `${(a.limit! - pct).toFixed(1)}% left`;
}
