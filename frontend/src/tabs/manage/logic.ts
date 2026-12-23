// The plain rules behind the Manage screen: which figure a cell shows, how it is coloured, and the order a roll becomes.
// No React here, so `npm test` runs it (tests/manage.test.ts). Types follow backend stocks/roll.py and api/manage.py.
import type { Combo } from "../index/stage";

export type Kind = "diagonal" | "short_put" | "put_spread" | "zebra" | "call_spread" | "other" | "index";
export type Do = { tone: "g" | "a" | "r" | "b" | "n"; label: string; why: string; rank: number };
export type Row = { id: string; name: string; account: string; underlying: string; strategy: string | null; shape: string; kind: Kind; key: string | null; expiry: string; expiries: string[]; dte: number; pnl: number | null; pnl_pct: number | null; why_no_pnl: string | null; do: Do };
export type Note = { id: "earnings" | "dividend" | "wide" | "locks_loss" | "debit"; bad: boolean; text: string };
export type LegRef = { qty: number; strike: number; right: string; expiry: string };
export type Cell = {
  strike: number; expiry: string; dte: number; ok: boolean; why?: string; net: number; natural: number; cash: number; delta: number | null; short_strike: number; sold: number; time_value: number; tv_day: number; live: boolean; room: number;
  pct_month: number | null; pays: boolean | null; gate: string | null; notes: Note[]; order: { lots: number; legs: LegRef[] };
  after_breakeven: number[] | null; after_breakeven_none: { short: string; text: string } | null; after_flat: number | null; after_at_short: number | null; after_worst: number | null; after_theta: number | null; after_delta: number | null;
};
export type Outcome = { why: string | null; breakeven: number[] | null; breakeven_none: { short: string; text: string } | null; flat: number | null; at_short: number | null; worst: number | null; theta: number | null; delta: number | null };
export type LegView = LegRef & { dte: number; open_price: number | null; mid: number | null; bid: number | null; ask: number | null; src: string | null; iv: number | null; delta: number | null; intrinsic: number | null; extrinsic: number | null };
export type Pick = { id: string; label: string; strike: number; expiry: string; why: string };
export type Board = {
  id: string; name: string; account: string; underlying: string; strategy: string | null; expiry: string; dte: number; pnl: number | null; pnl_pct: number | null; why_no_pnl: string | null;
  kind: Kind; rollable: boolean; spot: number | null; legs: LegView[]; hold: Outcome; close: { pnl: number | null; cash: number | null };
  events: { earnings: string | null; earnings_unknown: boolean; dividend: { status?: string; date?: string; amount?: number } | null };
  chain: { source: "tws" | "yahoo" | "demo"; fetched_at: string; expiries: { expiry: string; dte: number }[]; strikes: number[] } | null;
  cells: Cell[]; picks: Pick[]; advice: { action: "hold" | "roll" | "close" | "look"; title: string; why: string; tag: string };
  stand: { checks: { id: string; state: "fired" | "soon" | "ok" | "missing"; text: string }[] };
  plan?: { key: string; tp: number | null; decide: number | null; stop: number | null; dte: number; time_dte: number | null; how: string; custom: boolean };
  stock_status: string | null; demo: boolean; as_of: string | null; read_due: boolean; age_min: number | null;
};

export type Measure = { id: string; label: string; tip: string; of: (c: Cell) => number | null; digits: number; usd?: boolean; signed?: boolean; /** what is good: more, less, or neither */ good: "up" | "down" | "none" };
const M: Record<string, Measure> = {
  net: { id: "net", label: "Cash", tip: "What the roll pays you per share at the mid: + is cash in, − is cash out", of: (c) => c.net, digits: 2, signed: true, good: "up" },
  day: { id: "day", label: "Per day", tip: "Time value you sell, per share and day to its expiry: how fast it pays if the stock sits still", of: (c) => c.tv_day, digits: 2, good: "up" },
  delta: { id: "delta", label: "Delta", tip: "Delta of the option you pick here: about how often it ends in the money", of: (c) => (c.delta == null ? null : Math.abs(c.delta)), digits: 2, good: "none" },
  be: { id: "be", label: "Breakeven", tip: "The stock price where the whole trade breaks even at that expiry, past rolls counted", of: (c) => c.after_breakeven?.[0] ?? null, digits: 1, good: "down" },
  at: { id: "at", label: "At strike", tip: "What the whole trade has made if the stock ends right at the strike you sell", of: (c) => c.after_at_short, digits: 0, usd: true, signed: true, good: "up" },
  month: { id: "month", label: "% a month", tip: "Credit against the capital at risk, per month added. The rule asks for at least 1%", of: (c) => c.pct_month, digits: 1, signed: true, good: "up" },
  worst: { id: "worst", label: "Worst", tip: "The most the whole trade can lose by that expiry", of: (c) => c.after_worst, digits: 0, usd: true, signed: true, good: "up" },
};
export const measuresFor = (k: Kind): Measure[] => (k === "diagonal" ? [M.net, M.day, M.delta, M.be, M.at] : k === "short_put" || k === "put_spread" ? [M.net, M.month, M.day, M.delta, M.be] : [M.net, M.delta, M.be, M.at, M.worst]);

export const show = (m: Measure, v: number | null): string => {
  if (v == null || !Number.isFinite(v)) return "—";
  const a = Math.abs(v), s = m.usd ? (a >= 10_000 ? `${(a / 1000).toFixed(0)}k` : a >= 1000 ? `${(a / 1000).toFixed(1)}k` : a.toFixed(0)) : a.toFixed(m.digits);
  return `${v < 0 ? "−" : m.signed && v > 0 ? "+" : ""}${s}`;
};

/** How strongly a cell is tinted, −1 (worst here) to 1 (best here). A signed figure turns red below zero, whatever the rest do;
 *  an unsigned one runs from the poorest to the best cell on the screen, because only the comparison means something. */
export function tint(m: Measure, v: number | null, all: (number | null)[]): number {
  const xs = all.filter((x): x is number => x != null && Number.isFinite(x));
  if (v == null || !xs.length || m.good === "none") return 0;
  if (m.id === "net") return v < 0 ? -Math.min(1, -v / (Math.max(...xs.map((x) => Math.max(-x, 0))) || 1)) : 0.25;   // more cash means a deeper strike, not a better roll
  if (m.signed) { const full = Math.max(...xs.map(Math.abs)) || 1; return Math.max(-1, Math.min(1, v / full)); }
  const lo = Math.min(...xs), hi = Math.max(...xs);
  if (hi === lo) return 0;
  const f = (v - lo) / (hi - lo);
  return m.good === "up" ? f : 1 - f;
}

/** As many strikes as there is room for: the ones furthest from the picks and the stock price go first, from either end. */
export function nearest(strikes: number[], n: number, must: number[]): number[] {
  const out = [...strikes], lo = Math.min(...must), hi = Math.max(...must);
  while (out.length > n && out.length > 1) {
    const top = out[0], end = out[out.length - 1];   // highest first
    if (!must.length) { out.pop(); continue; }
    if (top - hi >= lo - end) out.shift(); else out.pop();
  }
  return out;
}

export const at = (cells: Cell[], k: number | null, e: string | null): Cell | null => cells.find((c) => c.strike === k && c.expiry === e) ?? null;
/** The letters in a cell's corner: what is wrong with this strike or expiry. */
export const MARKS: Record<Note["id"], string> = { earnings: "E", dividend: "D", wide: "W", locks_loss: "L", debit: "" };
export const flags = (c: Cell): string => c.notes.filter((n) => n.bad).map((n) => MARKS[n.id]).join("");

/** The roll as the one combo Stage gets: held legs turned round, then the new ones, in their smallest ratio. */
export const rollCombo = (c: Cell): { lots: number; combo: Combo } => ({ lots: c.order.lots, combo: { name: "Roll", legs: c.order.legs.map((l) => ({ ...l })) } });

const label = (l: LegRef) => `${Math.abs(l.qty)}× ${l.strike}${l.right}`;
/** "Buy back 2× 120C 4 Dec, sell 2× 125C 25 Dec": the order in words, for the whole position. */
export function inWords(c: Cell, day: (iso: string) => string | null): string {
  return c.order.legs.map((l, i) => { const n = { ...l, qty: l.qty * c.order.lots }; return `${n.qty > 0 ? (i === 0 ? "Buy back" : "buy") : (i === 0 ? "Sell" : "sell")} ${label(n)} ${day(l.expiry) ?? l.expiry}`; }).join(", ");
}

export const firstPick = (b: Board): { k: number; e: string } | null => (b.picks[0] ? { k: b.picks[0].strike, e: b.picks[0].expiry } : null);
