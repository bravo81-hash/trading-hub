// One risk budget over every strategy (C24, 28 Dec 2026): the sums behind the Risk budget page. No React here, so `npm test` runs it.
export type BRow = { id: string; name: string; account: string; sleeve: string; usd: number | null; how: string };
export type BAcct = { id: string; nav: number | null; limit: number | null; trial: number | null; usd: number; unknown: number };
export type Budget = { status: "ok" | "missing"; why?: string; sleeves: { key: string; label: string }[]; rows: BRow[]; accounts: BAcct[]; left_out: LeftOut[]; waiting?: Waiting[] };
export type LeftOut = { name: string; account: string; why: string };
/** A ticket on Stage or in TWS that isn't held yet; `usd` null when nothing caps it. */
export type Waiting = { id: number; account: string; usd: number | null };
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

/** What the account would stand at once the tickets on their way fill: the budget counts what is held, Send to Stage counts these too. */
export function withWaiting(xs: Waiting[] | undefined, acct: string, pct: number | null, nav: number | null, limit: number | null): { text: string; over: boolean } | null {
  const mine = (xs ?? []).filter((x) => x.account === acct);
  if (!mine.length) return null;
  const who = `${mine.map((x) => `#${x.id}`).join(", ")} on the way`, open = mine.some((x) => x.usd == null);
  const at = pct == null || !nav || open ? null : pct + (100 * mine.reduce((t, x) => t + x.usd!, 0)) / nav, over = limit != null && (open || (at != null && at > limit));
  return { over, text: open ? `with ${who}: no limit to its loss` : at == null ? `without ${who}` : `with ${who}: ${at.toFixed(1)}%${over ? `, over your ${limit}%` : ""}` };
}
