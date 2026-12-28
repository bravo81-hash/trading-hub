// A hedge he picked, as the ticket Stage can take (C27, 29 Dec 2026). No React here, so `npm test` runs it.
// SPX from ten XSP up, else SPY: Stage has no route for XSP. Futures and shares go as one plain order (backend hedge_ticket.py).
import { TOOL, type Exposure, type Tool } from "./hedge.ts";
import { howMany, type HTool } from "./hedgeFind.ts";

type AskLeg = { qty: number; strike: number; right: string; expiry: string };
/** `n`: lots, contracts or shares. With `usd` the shares are that much money at the live price, so `n` waits for it. */
export type HedgeAsk = { source: "index" | "stocks" | "hedge"; symbol: string; side?: 1 | -1; legs?: AskLeg[]; n: number; usd?: number; name: string };

/** A pick of the Hedge finder. */
export function askOf(o: { t: HTool; n: number }, smsf: boolean): HedgeAsk {
  const { t, n } = o, h = howMany(o, smsf), name = `Hedge: ${t.name}`;
  if (/^mes/.test(t.id)) return { source: "hedge", symbol: "MES", side: t.id === "mes" ? -1 : 1, n, name };
  if (t.id === "sh") return { source: "hedge", symbol: "SH", side: 1, n: 0, usd: h.n, name };
  return { source: h.per === 1 ? "index" : "stocks", symbol: h.per === 1 ? "SPX" : "SPY", n: h.n, name,
    legs: (t.legs ?? []).map((l) => ({ qty: l.qty, strike: l.strike / h.per, right: l.right, expiry: l.expiry })) };
}

/** A pick of Exposure & hedge. */
export function askTool(d: Pick<Exposure, "put">, t: Tool, n: number, long: boolean): HedgeAsk | null {
  const name = `Hedge: ${TOOL[t].label}`;
  if (t === "PUT") return d.put ? { source: "stocks", symbol: "SPY", n, name, legs: [{ qty: 1, strike: d.put.strike, right: "P", expiry: d.put.expiry }] } : null;
  if (t === "SH") return { source: "hedge", symbol: "SH", side: 1, n: 0, usd: 1000 * n, name };
  return { source: "hedge", symbol: t, side: long ? -1 : 1, n, name };
}

/** The size to start with, once the price is known: null when shares have to be counted and there is none. `most`: what one ticket takes. */
export function startSize(a: HedgeAsk, mid: number | null | undefined, most: number): { n: number; want: number } | null {
  const want = a.usd == null ? a.n : mid ? Math.max(1, Math.round(a.usd / mid)) : null;
  return want == null ? null : { n: Math.min(want, most), want };
}
