// The plain rules behind the Trade finder (G28): his view, the chart's scales, and how a pick reaches the Modeler. No React here.
import { freeSlot, legWords, SLOTS, type Head, type Leg, type Scenario } from "./logic.ts";

export type Mode = "payoff" | "balanced" | "odds";
/** One structure that makes money if he is right. Dollars are for all `lots`; `curve` is the P&L over `xs` on his date, `expiry` at `end`. */
export type Found = {
  id: string; key: string; name: string; say: string; card: boolean; lots: number; legs: Leg[]; cost: number; slip: number; max_loss: number; at_risk?: number; max_gain: number | null;
  gain: number; right: number; flat: number; wrong: number; roc: number; pop: number; end: string; later: boolean; late?: string | null; curve: number[]; expiry: number[];
  aside?: string | null; events?: { earnings: string | null; dividend: string | null; unknown: boolean };
};
export type Finds = {
  status: "ok"; demo: boolean; head: Head; spot: number; target: number; by: string; on: string; risk: number; em: number; iv: number; near: string; later: string | null; band: [number, number];
  xs: number[]; rows: Record<string, Found>; best: Record<Mode, string[]>; tried: number; out: { risk: number; wide: number; wrong: number };
};
export type View = { target: number; by: string };

const DAY = 86_400_000, iso = (t: number) => new Date(t).toISOString().slice(0, 10);
export const addDays = (d: string, n: number) => iso(Date.parse(d) + n * DAY);
/** The weekday on or before a date. */
export const weekday = (d: string) => { const w = new Date(Date.parse(d)).getUTCDay(); return addDays(d, w === 6 ? -1 : w === 0 ? -2 : 0); };

/** A price as he would say it: 217.35 is 217.5, 6283 is 6285. */
export function tidy(p: number): number {
  const step = p < 20 ? 0.1 : p < 100 ? 0.5 : p < 400 ? 1 : p < 2000 ? 5 : 10;
  return +(Math.round(p / step) * step).toFixed(2);
}

/** Where the page starts before he has said anything: the price where it is now, about six weeks out. It is not a view of the hub's. */
export const firstView = (spot: number, today: string): View => ({ target: tidy(spot), by: weekday(addDays(today, 45)) });

/** What he looked at last for this ticker, or null when the date has passed or the price ran far away from it. */
export function keptView(x: unknown, spot: number, today: string): View | null {
  const v = x as View | null;
  return v && typeof v.target === "number" && /^\d{4}-\d{2}-\d{2}$/.test(v.by ?? "") && v.by > today && v.target > 0.5 * spot && v.target < 1.6 * spot ? { target: v.target, by: v.by } : null;
}

/** "up 6.2%", "down 3%" or "about where it is now". */
export function moveWords(target: number, spot: number): string {
  const p = (100 * (target - spot)) / spot;
  return Math.abs(p) < 0.25 ? "about where it is now" : `${p > 0 ? "up" : "down"} ${Math.abs(p).toFixed(1)}%`;
}

/** Runs of one sign along a curve, as [from, to, wins]: the prices that pay and the ones that cost. Ends sit where the P&L crosses zero. */
export function runs(xs: number[], ys: number[]): [number, number, boolean][] {
  const out: [number, number, boolean][] = [];
  let from = xs[0];
  for (let i = 1; i < xs.length; i += 1) {
    const a = ys[i - 1], b = ys[i];
    if ((a > 0) !== (b > 0)) { const x = xs[i - 1] + ((xs[i] - xs[i - 1]) * a) / (a - b || 1); out.push([from, x, a > 0]); from = x; }
  }
  if (xs.length) out.push([from, xs[xs.length - 1], ys[ys.length - 1] > 0]);
  return out;
}

/** "+190P −2×210P +230P": short enough for one row of the list. */
export const shortLegs = (legs: Leg[]) => legs.map((l) => `${l.qty > 0 ? "+" : "−"}${Math.abs(l.qty) > 1 ? `${Math.abs(l.qty)}×` : ""}${+l.strike.toFixed(2)}${l.right}`).join(" ");

/** P&L on a curve at one price, or null outside it. */
export function at(xs: number[], ys: number[], x: number): number | null {
  const i = xs.findIndex((v) => v >= x);
  if (i < 0 || (i === 0 && xs[0] > x)) return null;
  return i === 0 ? ys[0] : ys[i - 1] + ((ys[i] - ys[i - 1]) * (x - xs[i - 1])) / (xs[i] - xs[i - 1] || 1);
}

/** His pick next to what the Modeler already holds for this ticker: a free column, else the last one. The same trade isn't added twice. */
export function withPick(kept: Scenario[], r: { key: string | null; name: string; lots: number; legs: Leg[] }): { sc: Scenario[]; id: string } {
  const same = kept.find((s) => s.lots === r.lots && legWords(s.legs) === legWords(r.legs) && s.legs.every((l, i) => l.expiry === r.legs[i].expiry));
  if (same) return { sc: kept, id: same.id };
  const id = freeSlot(kept) ?? SLOTS[SLOTS.length - 1], legs = r.legs.map(({ qty, right, strike, expiry }) => ({ qty, right, strike, expiry }));
  return { sc: [...kept.filter((s) => s.id !== id), { id, name: r.name, shape: r.key, lots: r.lots, legs }].sort((a, b) => a.id.localeCompare(b.id)), id };
}

/** Why so many were left out, in one line. */
export function leftOut(x: Finds): string {
  const parts = [x.out.wrong && `${x.out.wrong} lose money if you're right`, x.out.risk && `${x.out.risk} risk more than $${x.risk.toLocaleString("en-US")} for one lot`, x.out.wide && `${x.out.wide} have too wide a gap between bid and ask`].filter(Boolean);
  return `${x.tried.toLocaleString("en-US")} trades tried${parts.length ? `: ${parts.join(", ")}` : ""}.`;
}
