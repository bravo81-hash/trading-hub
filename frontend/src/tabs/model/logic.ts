// The plain rules behind the Modeler: editing legs, which figure is best, and how a modeled trade becomes tickets.
// No React here, so `npm test` runs it (tests/model.test.ts). Types follow backend api/modeler.py.
import type { Combo, StageCheck } from "../index/stage";
import type { TradeGraph } from "../risk/trades/data";
import type { LegView } from "../manage/logic";

export type Leg = { qty: number; right: "C" | "P"; strike: number; expiry: string };
export type Quoted = Leg & { dte: number; cls: string; bid: number | null; ask: number | null; mid: number | null; delta: number | null; iv: number };
/** One column of the comparison. `legs` are for one lot. */
export type Scenario = { id: string; name: string; shape: string | null; lots: number; legs: Leg[] };
export type MenuItem = { key: string; name: string; say: string; card: boolean; ok: boolean; why: string | null };
export type Expiry = { expiry: string; dte: number; monthly: boolean; iv: number | null; read: boolean };
export type Head = {
  ticker: string; index: boolean; spot: number; live: boolean; source: "tws" | "yahoo" | "demo"; why_not_tws: string | null; fetched_at: string; iv: number | null; open_market: boolean;
  expiries: Expiry[]; strikes: Record<string, string | number[]>; classes: Record<string, number[]>;
  events: { earnings: string | null; earnings_unknown: boolean; dividend: { date?: string; amount?: number } | null };
};
export type Held = { id: string; name: string; account: string; strategy: string | null };
export type Opened = { status: "ok"; demo: boolean; head: Head; menu: MenuItem[]; held: Held[] };
export type Facts = {
  max_gain: number | null; max_loss: number | null; breakevens: number[]; estimated: boolean; pop: number; p_worst: number | null; end: string; dte: number; iv: number; em: number; flat: number;
  capital: number | null; capital_how: string; roc: number | null; roc_month: number | null; fill?: { mid: number; natural: number | null; slip: number | null };
  greeks: { delta: number; gamma: number; theta: number; vega: number; dollar_delta_1pct: number; wvega?: number };
};
export type Order = { mode: "new" | "close" | "roll" | "two"; off: Leg[]; on: Leg[]; why: string | null };
export type PnlTable = { moves: number[]; prices: number[]; dates: string[]; days: (number | null)[]; cells: number[][] };
export type Result = {
  id: string; name: string; shape: string | null; lots: number; status: "ok" | "missing"; why?: string; unquoted?: Contract[]; legs: Quoted[]; graph: TradeGraph; figures: Facts; table: PnlTable;
  events: { earnings: string | null; dividend: string | null; unknown: boolean }; strategy: string; order: Order;
  stage: { account: string; warning: { level: string; text: string } | null; nav: number | null; fits: NonNullable<StageCheck["fits"]> } | null;
  combined?: { graph: TradeGraph; figures: Facts };
};
export type Base = { id: string; name: string; status: "ok" | "missing"; why?: string; account: string; legs: LegView[]; graph: TradeGraph; figures: Facts };
export type Figures = { status: "ok"; demo: boolean; head: Head; range: number | null; scenarios: Result[]; base: Base | null };

/** The ticker's chart, where it stands and what fits it (api/modeler.py /look). `fits`: {structure: its place, 1 first}. */
export type Look = {
  ticker: string; spot: number; bars: [string, number, number, number, number][]; ma: Record<string, (number | null)[]>; why?: string; state: string | null; basis: string | null;
  facts: { id: string; label: string; value: string; tone: string; tip: string }[]; fits: Record<string, number>; unsure?: string | null; marks?: Record<string, { state: string; short: string; why: string }>;
};
/** One idea for an open trade (/repairs). `net`: US$ in (+) or out (−) today. */
export type Idea = { key: string; name: string; say: string; when: string; legs: Leg[]; net: number | null; tag: string };
export const FIX = "fix:";

export const SLOTS = ["A", "B", "C", "D"];
export const COLOR = ["--blue", "--violet", "--teal", "--amber"];
export const MAX = SLOTS.length;

export const strikesOf = (h: Head, e: string): number[] => { const s = h.strikes[e]; return Array.isArray(s) ? s : s ? h.classes[s] ?? [] : []; };

const DAY = 86_400_000, iso = (t: number) => new Date(t).toISOString().slice(0, 10);
/** The weekdays drawn after the last bar: to the last expiry, at least six weeks and at most four months. */
export function axisDays(last: string, ends: string | null): string[] {
  const t0 = Date.parse(last), n = Math.min(120, Math.max(45, ends ? (Date.parse(ends) - t0) / DAY + 2 : 0)), out: string[] = [];
  for (let i = 1; i <= n; i += 1) { const d = new Date(t0 + i * DAY).getUTCDay(); if (d && d !== 6) out.push(iso(t0 + i * DAY)); }
  return out;
}
/** [low, high] the options expect two times in three, today first and then for each of those days. */
export function cone(spot: number, iv: number | null, last: string, days: string[]): [number, number][] {
  if (!iv) return [];
  return [last, ...days].map((d) => { const m = spot * iv * Math.sqrt((Date.parse(d) - Date.parse(last)) / DAY / 365); return [spot - m, spot + m]; });
}
/** A strike is drawn when it doesn't squash the candles: within half the drawn height outside them. */
export const inSight = (k: number, low: number, high: number) => k >= low - 0.5 * (high - low) && k <= high + 0.5 * (high - low);

/** Two sets of legs as one position: what he holds with a change on top. A leg bought in one and sold in the other is gone. */
export const netLegs = (a: Leg[], b: Leg[]) => b.reduce((all, l) => addLeg(all, l), a);

/** A diagonal turns when the short call moves more than the long one: from there a rise costs money. "over", "near" or null. */
export function deltaFlip(legs: { qty: number; right: string; expiry: string; delta: number | null }[]): { state: "over" | "near"; short: number; long: number } | null {
  const calls = legs.filter((l) => l.right === "C" && l.delta != null), s = calls.filter((l) => l.qty < 0), l = calls.filter((x) => x.qty > 0);
  if (s.length !== 1 || l.length !== 1 || legs.length !== 2 || l[0].expiry <= s[0].expiry || Math.abs(s[0].qty) !== l[0].qty) return null;
  const a = s[0].delta!, b = l[0].delta!;
  return a >= b ? { state: "over", short: a, long: b } : a >= b - 0.05 ? { state: "near", short: a, long: b } : null;
}
export const flipText = (f: NonNullable<ReturnType<typeof deltaFlip>>) => f.state === "over"
  ? `The short call now moves more than your long one (delta ${f.short.toFixed(2)} against ${f.long.toFixed(2)}): from here a rise costs you money. Roll the short call up and out.`
  : `The short call's delta (${f.short.toFixed(2)}) is close to the long call's (${f.long.toFixed(2)}). If it passes it, a rise starts to cost you money: roll the short call up and out first.`;

/** The next listed strike up (+1) or down (−1) from `k`, or `k` when there is none. */
export function stepStrike(list: number[], k: number, by: 1 | -1): number {
  const next = by > 0 ? list.filter((x) => x > k + 1e-9) : list.filter((x) => x < k - 1e-9);
  return next.length ? (by > 0 ? Math.min(...next) : Math.max(...next)) : k;
}

/** The listed strike nearest to a wanted one: another expiry may not have it. */
export const nearestStrike = (list: number[], k: number): number => (list.length ? list.reduce((a, b) => (Math.abs(b - k) < Math.abs(a - k) ? b : a)) : k);

export type Contract = { expiry: string; strike: number; right: string };
/** The strikes a leg can be dragged to, for its expiry and kind. */
export type Listed = (expiry: string, right: string) => number[];
export const contractKey = (c: Contract) => `${c.expiry}|${+c.strike.toFixed(4)}|${c.right}`;
/** A strike found without a bid and ask is passed over for five minutes, then tried again: a quote can come back. */
export const recent = (at: number | undefined, now: number) => at != null && now - at < 5 * 60_000;
/** After a drag: the legs to go back to when the new ones can't be priced, or null. `was`: the last legs that had prices.
 *  Without this the graph, and the flags on it, would be gone and the leg could not be dragged back (BUG-114). */
export const undrag = (r: Pick<Result, "status" | "unquoted"> | undefined, dragged: boolean, was: Leg[] | null, now: Leg[]): Leg[] | null =>
  dragged && was && r?.status === "missing" && r.unquoted?.length && JSON.stringify(was) !== JSON.stringify(now) ? was : null;

/** Leg `i` dragged to the listed strike nearest `k`; with `all`, every leg by the same distance. A strike that another leg of the
 *  same kind stands on is passed over (two legs would become one); null when moving all of them would fold the shape. */
export function slide(legs: Leg[], i: number, k: number, listed: Listed, all = false, stays: (l: Leg) => boolean = () => false): Leg[] | null {
  const taken = (x: number) => legs.some((m, n) => n !== i && same(m, { ...legs[i], strike: x }));
  const to = nearestStrike(all ? listed(legs[i].expiry, legs[i].right) : listed(legs[i].expiry, legs[i].right).filter((x) => !taken(x)), k), by = to - legs[i].strike;
  const out = legs.map((l, n) => (n === i ? { ...l, strike: to } : all && !stays(l) ? { ...l, strike: nearestStrike(listed(l.expiry, l.right), l.strike + by) } : l));
  const twice = out.some((l, n) => out.some((m, o) => o > n && same(l, m)));
  return twice ? null : out;
}

/** A leg that closes (part of) what he holds: the same contract, the other way round. */
export const closes = (held: Leg[], l: Leg) => held.some((h) => same(h, l) && h.qty * l.qty < 0);

/** Which row each flag stands on so none covers another: `at` are their places from 0 to 1. */
export function rowsOf(at: number[], wide = 0.13): number[] {
  const order = at.map((x, i) => ({ x, i })).sort((p, q) => p.x - q.x), ends: number[] = [], out = at.map(() => 0);
  for (const { x, i } of order) { let r = ends.findIndex((e) => x - e >= wide); if (r < 0) { r = ends.length; ends.push(x); } else ends[r] = x; out[i] = r; }
  return out;
}

/** The whole structure one strike up or down, or null when a leg can't move (it would change shape). */
export function shiftStrikes(h: Head, legs: Leg[], by: 1 | -1): Leg[] | null {
  const out = legs.map((l) => ({ ...l, strike: stepStrike(strikesOf(h, l.expiry), l.strike, by) }));
  return out.some((l, i) => l.strike === legs[i].strike) ? null : out;
}

/** The whole structure one listed expiry later or sooner. Every leg moves the same number of steps, so a diagonal stays one. */
export function shiftExpiry(h: Head, legs: Leg[], by: 1 | -1): Leg[] | null {
  const es = h.expiries.map((x) => x.expiry), next = legs.map((l) => es[es.indexOf(l.expiry) + by]);
  if (!legs.length || legs.some((l) => !es.includes(l.expiry)) || next.some((e) => !e)) return null;
  return legs.map((l, i) => ({ ...l, expiry: next[i], strike: nearestStrike(strikesOf(h, next[i]), l.strike) }));
}

const same = (a: Leg, b: Leg) => a.expiry === b.expiry && a.right === b.right && Math.abs(a.strike - b.strike) < 1e-9;
/** One more contract bought (+) or sold (−). The same contract is one leg, and one that nets to nothing is gone. */
export function addLeg(legs: Leg[], l: Leg): Leg[] {
  const i = legs.findIndex((x) => same(x, l));
  if (i < 0) return [...legs, l];
  const qty = legs[i].qty + l.qty;
  return qty === 0 ? legs.filter((_, k) => k !== i) : legs.map((x, k) => (k === i ? { ...x, qty } : x));
}

const nk = (k: number) => String(+k.toFixed(2));
/** "+2 195C / −1 217.5C": the legs in few words. */
export const legWords = (legs: Leg[]) => legs.map((l) => `${l.qty > 0 ? "+" : "−"}${Math.abs(l.qty)} ${nk(l.strike)}${l.right}`).join(" / ");

/** Which column wins a row: the highest or the lowest figure, never when only one has it or they tie. */
export function best(vals: (number | null | undefined)[], good: "up" | "down" | null): number | null {
  const known = vals.filter((v): v is number => v != null && Number.isFinite(v));
  if (!good || known.length < 2) return null;
  const b = good === "up" ? Math.max(...known) : Math.min(...known);
  return known.filter((v) => Math.abs(v - b) < 1e-9).length > 1 ? null : vals.findIndex((v) => v === b);
}

/** How many lots fit every limit in force, or null when none is set or one can't be checked. */
export function lotsThatFit(fits: NonNullable<StageCheck["fits"]> | undefined): number | null {
  const real = (fits ?? []).filter((f) => f.limit != null);
  if (!real.length || real.some((f) => !f.base || !f.lot)) return null;
  const cost = (f: (typeof real)[number], n: number) => Math.max(0, ...f.base!.map((b, i) => -(b + n * f.lot![i])));
  return Math.min(...real.map((f) => { let n = 0; while (n < 50 && cost(f, n + 1) <= f.limit! + 0.05) n += 1; return n; }));
}

const gcd = (a: number, b: number): number => (b ? gcd(b, a % b) : Math.abs(a));
/** The smallest ratio of some legs, and how many times it is: 2 and −2 is one spread, twice. */
export function reduce(legs: Leg[]): { lots: number; legs: Leg[] } {
  const g = legs.reduce((a, l) => gcd(a, l.qty), 0) || 1;
  return { lots: g, legs: legs.map((l) => ({ ...l, qty: l.qty / g })) };
}

export type Ticket = { kind: "new" | "close" | "roll"; title: string; lots: number; legs: (Leg & { tradingClass?: string; mid?: number | null; opens?: boolean })[]; maxLoss: number | null };
/** What the chosen trade sends to Stage: one ticket, or two for an index change that doesn't fit in one order. */
export function ticketsOf(r: Result): Ticket[] {
  const q = (legs: Leg[]) => legs.map((l) => { const x = r.legs.find((y) => same(y, l)); return { ...l, tradingClass: x?.cls, mid: x?.mid ?? null }; });
  const one = (kind: Ticket["kind"], title: string, legs: Leg[], loss: number | null = null): Ticket => {
    const s = kind === "new" && !r.combined ? { lots: r.lots, legs } : reduce(legs);
    return { kind, title, lots: s.lots, legs: q(s.legs), maxLoss: loss };
  };
  const o = r.order, loss = r.figures.max_loss == null || r.combined ? null : -r.figures.max_loss / r.lots;
  if (o.mode === "new") return [one("new", r.combined ? "Add to the trade" : "Send to Stage", o.on, loss)];
  if (o.mode === "close") return [one("close", "Close these legs", o.off)];
  if (o.mode === "roll") return [one("roll", "Change it in one order", [...o.off, ...o.on.map((l) => ({ ...l, opens: true }))])];
  return [one("close", "1. Close these legs", o.off), one("new", "2. Then open these", o.on)];
}

/** Clean saved work read back from the browser: anything odd is dropped, never drawn. */
export function restore(x: unknown): Scenario[] {
  const ok = (l: Leg) => Number.isInteger(l?.qty) && l.qty !== 0 && (l.right === "C" || l.right === "P") && l.strike > 0 && /^\d{4}-\d{2}-\d{2}$/.test(l.expiry);
  return (Array.isArray(x) ? x : []).filter((s) => s && typeof s.id === "string" && Array.isArray(s.legs) && s.legs.every(ok)).slice(0, MAX)
    .map((s) => ({ id: s.id, name: String(s.name ?? "My own"), shape: s.shape ?? null, lots: Number.isInteger(s.lots) && s.lots > 0 ? s.lots : 1, legs: s.legs }));
}

/** Legs whose expiry the ticker no longer lists (yesterday's work, reopened): that trade can't be modeled any more. */
export const alive = (h: Head, sc: Scenario[]) => sc.filter((s) => s.legs.every((l) => h.strikes[l.expiry] !== undefined));
export const freeSlot = (sc: Scenario[]) => SLOTS.find((x) => !sc.some((s) => s.id === x)) ?? null;
