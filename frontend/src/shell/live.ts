// Live prices (C30): what the hub answers once a second, and how a number says whether it is live or how old it is.
// No React here, so `npm test` runs it.
import { dayWord, etDay, etTime, readAt } from "./line.ts";

export type LiveRow = { pnl: number | null; pct: number | null; spot: number | null; delta?: number | null; gamma?: number | null; theta?: number | null; vega?: number | null; dollar_delta_1pct?: number | null; /** When the oldest price in it was read. */ at: string | null; live: boolean };
export type LiveQuote = { px: number; chg_pct: number | null; at: string; live: boolean };
export type Live = { on: boolean; why: string | null; now: string; quotes: Record<string, LiveQuote>; trades: Record<string, LiveRow>; lines: number; /** IBKR had no room for all of them. */ limited: string | null; /** Trades on screen that stream whole, and how many there are. */ on_screen?: [number, number]; /** SPX, RUT and VIX as last read, when they don't stream. */ last?: Record<string, LastQuote | null> };

/** The newest price the hub has of an index that doesn't stream. `close`: the session it is the last price of. */
export type LastQuote = { px: number; chg_pct: number | null; at: string; close: string | null; source: string };
/** "live", "40 s", "4 min", "2 h": counted from the hub's own clock. Null without a time: no time is never "live". */
export function liveWord(r: { at: string | null; live: boolean } | null | undefined, now: string): string | null {
  if (!r) return null;
  if (r.live) return "live";
  const s = r.at ? (Date.parse(now) - Date.parse(r.at)) / 1000 : NaN;
  if (!Number.isFinite(s)) return null;
  const n = Math.max(1, Math.round(s));
  return n < 60 ? `${n} s` : n < 3600 ? `${Math.floor(n / 60)} min` : `${Math.floor(n / 3600)} h`;
}
/** Green while it streams, grey for a price from the last round, amber once that is old. */
export const liveTone = (r: { at: string | null; live: boolean }, now: string): "g" | "n" | "a" => (r.live ? "g" : r.at && Date.parse(now) - Date.parse(r.at) < 6 * 60_000 ? "n" : "a");

type Trade = { pnl_now: number | null; total_pct: number | null };
type Priced = { trade: Trade; greeks?: { dollar_delta_1pct: number; theta: number } };
/** A row of a table with the live P&L and Greeks in it. A trade the feed can't price keeps what the book says. */
export function withLive<T extends Priced>(t: T, r: LiveRow | undefined): T {
  if (!r || r.pnl == null) return t;
  return { ...t, trade: { ...t.trade, pnl_now: r.pnl, total_pct: r.pct }, ...(t.greeks && r.dollar_delta_1pct != null && r.theta != null ? { greeks: { ...t.greeks, dollar_delta_1pct: r.dollar_delta_1pct, theta: r.theta } } : {}) };
}

/** The same for a trade's plan: the P&L as it streams. What to do about it stays what the hub judged on its last whole reading. */
export function livePlan<T extends { id?: string | null }>(p: T, d: Live | null): T {
  const x = d?.on && p.id != null ? d.trades[p.id] : undefined;
  return x?.pnl != null ? { ...p, pnl_now: x.pnl, total_pct: x.pct } : p;
}

/** Every trade on screen, from all the parts of the page that show one, each named once. */
export const allIds = (parts: Iterable<readonly string[]>): string[] => [...new Set([...parts].flat())].sort();
/** How long until the next question: a second while prices stream, longer when the hub says they don't. */
export const nextAsk = (d: Live | null): number => (d?.on ? 1000 : 10_000);

/** Worth drawing again every few seconds: its options stream, or did until a moment ago. */
export const moving = (d: Live | null, ids: readonly string[]): boolean => !!d?.on && ids.length > 0 && ids.every((i) => { const r = d.trades[i]; return !!r && (r.live || (!!r.at && Date.parse(d.now) - Date.parse(r.at) < 60_000)); });

export type IndexPrice = { s: string; px: number | null; chg: number | null; live: boolean; /** When it is from: "Wed close", "15:52", "Tue 15:52". Null while it streams, or without a price. */ when: string | null; tip: string };
/** The indexes on top of every page: the streamed price, else the newest one the hub read. A price that isn't live always says when it is from (BUG-212). */
export function indexPrices(d: Live | null, names: readonly string[]): IndexPrice[] {
  return names.map((s) => {
    const q = d?.on ? d.quotes[s] : undefined, l = d?.last?.[s];
    if (q?.live) return { s, px: q.px, chg: q.chg_pct, live: true, when: null, tip: "Live from TWS" };
    const at = q?.at ?? l?.at, now = d ? Date.parse(d.now) : NaN;
    if (!at || !Number.isFinite(now)) return { s, px: null, chg: null, live: false, when: null, tip: d ? "The hub has no price of it with a time" : "Asking the hub" };
    const today = etDay(now), when = !q && l?.close ? `${dayWord(l.close, today)} close` : etDay(Date.parse(at)) === today ? etTime(Date.parse(at)) : readAt(at, now);
    return { s, px: q?.px ?? l!.px, chg: q ? q.chg_pct : l!.chg_pct, live: false, when, tip: `${when}, New York time${q ? "" : `, from ${l!.source === "TWS" ? "TWS" : `the ${l!.source}`.replace("the your", "your")}`}${d?.why ? `. Not live: ${d.why}` : ""}` };
  });
}
/** One time for all of them when they share it, so the bar says it once. */
export const sameTime = (xs: readonly IndexPrice[]): string | null => { const w = xs.filter((x) => x.px != null).map((x) => x.when); return w.length && w[0] && w.every((x) => x === w[0]) ? w[0] : null; };
