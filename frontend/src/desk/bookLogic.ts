// The plain rules of the new layout's Book (C32 step 2): four pages made of the seventeen it had, and which page the details of each are on.
// No React here, so `npm test` runs it (tests/book.test.ts).
import { VIEWS } from "../shell/nav.ts";   // the extension lets `npm test` run this file as it is
import { split } from "./logic.ts";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
export type BookId = "now" | "if" | "limits" | "hedge" | "trades";
export type More = { at: string; label: string };
/** `at`: the page itself. `more`: what it is made of, each still a page with everything on it. */
export const BOOK: PageOf<BookId>[] = [
  { id: "now", label: "Now", say: "What you hold, by account and by name, what today did to it, what ends when and how near each limit is.", at: "risk/book",
    more: [{ at: "risk/greeks", label: "By ticker" }, { at: "risk/expiry", label: "Expiries" }, { at: "risk/margin", label: "Margin" }, { at: "risk/today", label: "P&L today" }, { at: "risk/book?v=full", label: "All totals" }] },
  { id: "if", label: "What if", say: "What the whole book makes or loses if the market moves.", at: "risk/stress",
    more: [{ at: "risk/outcomes", label: "Likely results" }, { at: "risk/stress?v=past", label: "Past market days" }, { at: "risk/gap", label: "Overnight gap" }, { at: "risk/bookmove", label: "Market moves" }, { at: "risk/stress?v=full", label: "Every move" }] },
  { id: "limits", label: "Limits", say: "How much room is left under each limit. Going over one is a warning, never a stop.", at: "risk/limits",
    more: [{ at: "risk/budget", label: "Risk budget" }, { at: "risk/capital", label: "Capital use" }, { at: "risk/concentration", label: "Concentration" }, { at: "risk/limits?v=full", label: "All limits and history" }] },
  { id: "hedge", label: "Hedge", say: "What would make a bad month smaller, and what it costs.", at: "risk/hedges",
    more: [{ at: "risk/exposure", label: "Exposure" }, { at: "risk/hedges?v=full", label: "Compare hedges" }] },
  { id: "trades", label: "Each trade", say: "The pages about one open trade at a time. The Desk has the same for the trade you are on.", at: "risk/manage",
    more: VIEWS.filter((v) => ["risk/calendar", "risk/graph", "risk/plans", "risk/exits", "risk/alerts", "risk/range", "risk/spreads", "stocks/held"].includes(v.at)).map((v) => ({ at: v.at, label: v.at === "stocks/held" ? "Stock exits" : v.label })) },
];

export type PageOf<T extends string> = { id: T; label: string; say: string; at: string; more: More[] };
/** The page an address belongs to, and which of its details is open (null: the page itself). `v` is the address's own ?v=. */
export function pageAt<T extends string>(pages: PageOf<T>[], at: string, v?: string): { page: PageOf<T>; more: string | null } | null {
  const full = v ? `${at}?v=${v}` : at;
  for (const page of pages) {
    const m = page.more.find((x) => x.at === full) ?? page.more.find((x) => x.at === at);
    if (page.at === at && !v) return { page, more: null };
    if (m) return { page, more: m.at };
    if (page.at === at) return { page, more: null };
  }
  return null;
}
export const bookAt = (at: string, v?: string) => pageAt(BOOK, at, v);
/** Drawn by the new layout itself; everything else in Book is the page it always was. */
export const isNewPage = (at: string, v?: string): boolean => { const b = bookAt(at, v); return !!b && b.more == null && b.page.id !== "trades"; };

export type Bar = { id: string; name: string; sub?: string; v: number; tip?: string; at?: string };
/** Biggest first, whichever way it goes. */
export const bySize = (xs: Bar[]): Bar[] => [...xs].sort((a, b) => Math.abs(b.v) - Math.abs(a.v));

export type View = { id: string; now: { delta: number; theta: number; vega: number }; names: { name: string; delta: number }[]; left: string[] };
/** Which names carry the risk: what each makes when the S&P 500 rises 1%. They add up to the account's own figure and to the one in the bottom strip (BUG-208). */
export const names = (v: View): Bar[] => bySize(v.names.filter((x) => x.delta !== 0).map((x) => ({ id: x.name, name: x.name, v: x.delta })));

/** What each ticker made or lost today, one row per account: accounts can have different currencies, so nothing is added across them. */
export function madeToday(accounts: Record<string, J> | undefined, accts: string[]): { bars: (Bar & { ccy: string | null })[]; missing: string[] } {
  const bars: (Bar & { ccy: string | null })[] = [], missing: string[] = [];
  for (const a of accts) for (const [sym, r] of Object.entries((accounts?.[a]?.by_ticker ?? {}) as Record<string, J>)) {
    if (r.daily == null) missing.push(accts.length > 1 ? `${sym} in ${a}` : sym);
    else if (Math.abs(r.daily) >= 0.5) bars.push({ id: `${a}|${sym}`, name: sym, sub: accts.length > 1 ? a : undefined, v: r.daily, ccy: accounts![a].currency ?? null });
  }
  return { bars: bySize(bars) as typeof bars, missing };
}

export type End = { date: string; dte: number | null; later?: number; trades: { id: string; name: string; rest: string; tone: string; tip: string }[] };
/** What ends when: a column per expiry, the nearest first, and one last column for everything after it. */
export function endings(rows: J[], most = 7): End[] {
  const by = new Map<string, End>();
  for (const r of rows) {
    if (r.expired || !r.expiry) continue;
    const e: End = by.get(r.expiry) ?? { date: r.expiry, dte: r.dte ?? null, trades: [] }, s = split(String(r.name)), act = (r.do?.rank ?? 9) <= 1 || r.do?.tone === "r";
    e.trades.push({ id: r.id, name: s.name, rest: s.rest, tone: act ? r.do.tone : "n", tip: `${r.name}, ${r.account}\n${r.do?.label ?? ""}: ${r.do?.why ?? ""}` });
    by.set(r.expiry, e);
  }
  const all = [...by.values()].sort((a, b) => a.date.localeCompare(b.date));
  for (const e of all) e.trades.sort((a, b) => Number(a.tone === "n") - Number(b.tone === "n") || a.name.localeCompare(b.name));
  if (all.length <= most) return all;
  const rest = all.slice(most - 1);
  return [...all.slice(0, most - 1), { ...rest[0], later: rest.length, trades: rest.flatMap((e) => e.trades) }];
}

/** The rows and columns of What if: the moves he meets, volatility as it was measured to go, in a crash, and held at a few levels. */
export function gridOf(moves: number[], rows: { key: string; iv?: number }[]): { cols: number[]; rows: number[] } {
  const iv = (n: number) => rows.findIndex((r) => r.key === "iv" && r.iv === n);
  return { cols: moves.map((m, i) => (m >= -10 && m <= 5 ? i : -1)).filter((i) => i >= 0), rows: [rows.findIndex((r) => r.key === "usual"), rows.findIndex((r) => r.key === "crash"), iv(10), iv(5), iv(0), iv(-5)].filter((i) => i >= 0) };
}

/** What a strategy earns on the money it ties up: time's pay a day at today's pace, as % of its margin over 30 days. */
export const earns = (rows: { key: string; margin: number; theta_day: number | null }[]): { key: string; pct: number }[] =>
  rows.filter((r) => r.margin > 0 && r.theta_day != null).map((r) => ({ key: r.key, pct: (100 * 30 * r.theta_day!) / r.margin })).sort((a, b) => b.pct - a.pct);

/** How much room is left under a limit, in words. */
export const roomWords = (pct: number | null, limit: number | null): string => (limit == null ? "no limit" : pct == null ? "not known" : pct > limit ? `${(pct - limit).toFixed(1)} over` : `${(limit - pct).toFixed(1)} left`);
/** The account that has the least room left, so Limits opens on it. */
export function tightest(accts: { label: string }[], use: (label: string) => { pct: number | null; limit: number | null }[]): string | null {
  const full = (l: string) => Math.max(-1, ...use(l).map((x) => (x.pct == null || !x.limit ? -1 : x.pct / x.limit)));
  return [...accts].sort((a, b) => full(b.label) - full(a.label))[0]?.label ?? null;
}
