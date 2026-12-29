// Several open trades on one ticker as one risk graph (C29, 29 Dec 2026, as OptionNet Explorer does it): which trades are on the graph, their
// colours, and what each adds. No React here. `npm test` runs it.
import type { Meta, TradeGraph } from "./data";

export type Part = { id: string; name: string; account: string; pnl_now: number; margin: number | null; first_exp: string; greeks: { delta: number; gamma: number; theta: number; vega: number; wvega: number; dollar_delta_1pct: number };
  /** Its own curve now and on the last date of the graph, over the graph's prices. */ today: number[]; expiry: number[] };
export type LeftOut = { id: string; name: string | null; account: string | null; why: string };
export type Together = TradeGraph & Meta & { ids: string[]; parts: Part[]; left_out: LeftOut[] };
type Row = { id: string; status: string; trade: { underlying: string } };

/** The trades on the graph after a click on a tick box. Another ticker starts afresh, and the last one can't be taken away. */
export function tick(shown: string[], id: string, rows: Row[]): string[] {
  const of = (x: string) => rows.find((r) => r.id === x)?.trade.underlying;
  if (shown.includes(id)) return shown.length > 1 ? shown.filter((x) => x !== id) : shown;
  const same = shown.filter((x) => of(x) === of(id));
  return same.length ? [...same, id] : [id];
}

/** The priced trades on a ticker, in the list's order. */
export const onTicker = (rows: Row[], ticker: string | undefined) => rows.filter((r) => r.status === "ok" && r.trade.underlying === ticker).map((r) => r.id);

/** Which of what he picked is still there and priced. */
export const still = (shown: string[], rows: Row[]) => shown.filter((x) => rows.some((r) => r.id === x && r.status === "ok"));

/** What he had ticked that has left the graph by itself: closed, or without a price now. Trades of an account he isn't looking at don't count. */
export type Seen = Record<string, { name: string; account: string }>;
export function lost(picked: string[], rows: Row[], seen: Seen, account: string): { name: string; why: string }[] {
  return picked.flatMap((id) => {
    const r = rows.find((x) => x.id === id), was = seen[id];
    if (r ? r.status === "ok" : !was || (account !== "All" && was.account !== account)) return [];
    return [{ name: was?.name ?? id, why: r ? "has no price now" : "is no longer open" }];
  });
}

export const COLOURS = 8;
/** A trade's colour goes by its place among the open trades on its ticker, so ticking another one never repaints it. Past eight they share the grey. */
export function colourOf(id: string, rows: Row[]): string {
  const u = rows.find((r) => r.id === id)?.trade.underlying, i = rows.filter((r) => r.trade.underlying === u).findIndex((r) => r.id === id);
  return i >= 0 && i < COLOURS ? `--s${i + 1}` : "--dim";
}

export type Share = { id: string; v: number; /** Where its piece starts and how wide it is, in % of the bar. */ x: number; w: number };
/** What each trade adds to a sum, on one bar around zero: losses to the left, gains to the right, the largest next to zero. */
export function shares(xs: { id: string; v: number }[]): { zero: number; total: number; parts: Share[] } {
  const sum = (ys: { v: number }[]) => ys.reduce((s, y) => s + Math.abs(y.v), 0), by = (a: { v: number }, b: { v: number }) => Math.abs(b.v) - Math.abs(a.v);
  const neg = xs.filter((x) => x.v < 0).sort(by), pos = xs.filter((x) => x.v > 0).sort(by), all = sum(neg) + sum(pos), zero = all ? (100 * sum(neg)) / all : 50;
  let l = zero, r = zero;
  const parts = [...neg.map((n) => { const w = (100 * -n.v) / all; l -= w; return { ...n, x: l, w }; }), ...pos.map((p) => { const w = (100 * p.v) / all; r += w; return { ...p, x: r - w, w }; })];
  return { zero, total: xs.reduce((s, x) => s + x.v, 0), parts };
}
