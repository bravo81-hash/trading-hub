// Exit orders (C17, 24 Dec 2026): the shape api/exits.py sends, and the words and places of an order on the line from stop to target. No React here.
import type { Tone } from "../../../ui/components";
import { num, pnl0 } from "../../../ui/fmt.ts";

export type Order = { side: "BUY" | "SELL"; type: string; price: number | null; trigger: number | null; units: number; tif: string; until: string | null; working: boolean; when: string[];
  role: "target" | "stop" | "condition" | "market"; opens: boolean; full: boolean; closes: number; usd: number | null; also: string[]; other?: boolean };
export type CloseAt = { side: string; px: number; units?: number; ratio: string; lots: number | null; total: number };
/** The order that takes the target and stands in TWS: `limit` for all of it (+ debit, − credit), `why`: none is offered. */
export type Stand = { limit: number; usd: number | null; why: string | null; legs: { qty: number; strike: number; right: string; expiry: string; root?: string | null; mid: number | null }[] };
export type ExitRow = { id: string; name: string; account: string; underlying: string; strategy: string | null; shape: string | null; expiry: string; expiries: string[]; dte: number; pnl: number | null; why_no_pnl: string | null;
  do: { tone: Tone; label: string; why: string; rank: number }; target: number | null; stop: number | null; max_loss: number | null; order: CloseAt | null; stand: Stand | null; orders: Order[]; cover: "both" | "target" | "stop" | "part" | "none" | null };
export type Exits = { status: string; why?: string; trades: ExitRow[]; loose: { account: string; symbol: string; side: string; type: string; price: number | null; units: number; tif: string; working: boolean }[];
  read: { status: string; why: string | null; read_at: string | null; old: boolean }; demo: boolean };

/** One order in a few words: what it is, the result it leaves, how long it stands. */
export function words(o: Order): string {
  const what = o.other ? "Covers another trade" : o.opens ? "Roll or too many" : o.role === "stop" ? "Stop" : o.role === "condition" ? "On a condition" : o.role === "market" ? "At market" : "Take profit";
  const size = o.full || o.opens ? null : `${Math.round(100 * o.closes)}% of it`, at = o.role === "stop" ? o.trigger : o.price;
  return [what, size, o.usd != null ? pnl0(o.usd) : at != null ? `${o.side === "SELL" ? "sell" : "buy"} at ${num(at, 2)}` : null, o.tif === "GTC" ? null : o.tif === "DAY" ? "today only" : o.tif, o.working ? null : "not working yet"].filter(Boolean).join(" · ");
}

export function detail(o: Order): string {
  const at = [o.price != null ? `${num(o.price, 2)} ${o.type === "LMT" ? "limit" : o.type}` : o.type, o.trigger != null ? `trigger ${num(o.trigger, 2)}` : null].filter(Boolean).join(", ");
  return [`${o.side === "SELL" ? "Sell" : "Buy"} ${num(o.units)} at ${at}`, o.tif === "GTC" ? "Stands until you cancel it" : o.tif === "DAY" ? "Ends with today's session" : o.until ? `Until ${o.until}` : o.tif,
    o.when.length ? `When: ${o.when.join(", ")}` : null, o.usd != null ? `The whole trade would end at ${pnl0(o.usd)}, commissions in` : null, o.opens ? "It also opens something: a roll, or more than you hold" : null, o.working ? null : "TWS holds it, but it isn't working at the exchange",
    o.also.length ? `The same contracts are also in ${o.also.join(", ")}${o.other ? ": this order is only big enough for that one" : ""}` : null].filter(Boolean).join("\n");
}

/** The ends of a trade's money line and a place on it (0 to 1). Zero is always in the middle, the loss to its stop (or the most it can lose) on the left half and
 *  the gain to its target on the right, each stretched for a result or an order beyond it: a short put's small target stays readable beside its large loss. */
export function line(r: Pick<ExitRow, "stop" | "max_loss" | "target" | "pnl" | "orders">): { lo: number; hi: number; at: (v: number) => number } | null {
  const low = r.stop ?? r.max_loss, seen = [r.pnl, ...r.orders.map((o) => o.usd)].filter((v): v is number => v != null);
  if (low == null && r.target == null && !seen.length) return null;
  const lo = Math.min(low ?? 0, 0, ...seen), hi = Math.max(r.target ?? 0, 0, ...seen);
  if (hi - lo < 1) return null;
  return { lo, hi, at: (v) => (v >= 0 ? 0.5 + (hi ? 0.5 * v / hi : 0) : 0.5 - 0.5 * v / lo) };
}

/** The reason there is no target order, for a table row: "short 6900 call in the money". The whole sentence is in its tooltip. */
export const shortWhy = (why: string) => why.split(/[,:]/)[0].replace(/^(it is|its) /, "").replace(" is in ", " in ");
/** Its target order as the one combo Stage gets. The hub has turned the legs round already. */
export const standCombos = (r: Pick<ExitRow, "stand">) => [{ name: "Target", legs: (r.stand?.legs ?? []).map(({ root, ...l }) => ({ ...l, tradingClass: root ?? undefined })) }];
/** The closing order to type when none is waiting. */
export const toType = (r: Pick<ExitRow, "underlying" | "order">) => (r.order ? `${r.underlying} ${r.order.ratio}\n${r.order.side.toUpperCase()} ${r.order.units ?? r.order.lots ?? ""} LMT ${r.order.px.toFixed(2)} GTC` : null);
