// Trade plans and flashcards (G34): the shapes api/strategies.py sends, the deck and its rules. No React here, so `npm test` runs it, and the
// phone uses the same functions on its own copy.
import type { Want } from "./logic";

export type Part = "when" | "avoid" | "entry" | "setup" | "manage" | "exit";
export type ExitKind = "target" | "stop" | "close" | "market" | "time" | "none";
export type Sketch = { price: string; line: string; label: string; marks: [number, number, "buy" | "sell" | "stop", string][]; bars?: number };
export type TradePlan = {
  id: string; group: string; open: string; name: string; say: string; wants: Want[]; status_label: string; tone: "g" | "a" | "n"; test: string; note: string | null; library: boolean;
  when: string[]; avoid: string[]; entry: string[]; setup: string[]; manage: string[]; exit: { kind: ExitKind; text: string }[];
  proof: [string, string]; gauge: { stop: number; decide: number | null; target: number; of: string } | null; sketch: Sketch | null; shape: string | null;
};
export type Plans = { groups: { id: string; label: string; say: string }[]; rows: TradePlan[] };

export const PARTS: { id: Part; title: string; ask: string; tone: string }[] = [
  { id: "when", title: "Trade it when", ask: "When do you trade it?", tone: "--green" },
  { id: "avoid", title: "Don't trade it when", ask: "When do you leave it alone?", tone: "--red" },
  { id: "entry", title: "Entry", ask: "How and when do you get in?", tone: "--blue" },
  { id: "setup", title: "Setup", ask: "What exactly do you buy and sell?", tone: "--teal" },
  { id: "manage", title: "While it's open", ask: "What do you do while it's open?", tone: "--amber" },
  { id: "exit", title: "Exit", ask: "How do you get out?", tone: "--violet" },
];
/** A plan in three steps, for a screen too small for all six parts. */
export const STEPS: { id: string; label: string; parts: Part[] }[] = [{ id: "when", label: "When", parts: ["when", "avoid"] }, { id: "in", label: "Getting in", parts: ["entry", "setup"] }, { id: "out", label: "Getting out", parts: ["manage", "exit"] }];
export const EXIT: Record<ExitKind, [string, string]> = { target: ["Profit", "--green"], stop: ["Stop", "--red"], close: ["Signal", "--blue"], market: ["Market", "--amber"], time: ["Time", "--violet"], none: ["Note", "--muted"] };

export type Card = { id: string; sid: string; part: Part | "name" | "plan" };
export type Mode = "plan" | "ask";
/** Every card of a deck: one per strategy with its whole plan, or seven short questions about each. `on`: a group, one strategy, or all. */
export function deck(rows: TradePlan[], mode: Mode, on: string): Card[] {
  const mine = rows.filter((r) => on === "all" || r.group === on || r.id === on);
  return mine.flatMap((r) => (mode === "plan" ? ["plan" as const] : ["name" as const, ...PARTS.map((p) => p.id)]).map((part) => ({ id: `${r.id}:${part}`, sid: r.id, part })));
}
/** The same mix for the same seed, so a card doesn't jump when the page is drawn again. */
export function mixed<T>(xs: T[], seed: number): T[] {
  if (!seed) return xs;
  const out = [...xs]; let s = seed >>> 0;
  for (let i = out.length - 1; i > 0; i--) { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; const j = Math.floor((s / 2 ** 32) * (i + 1)); [out[i], out[j]] = [out[j], out[i]]; }
  return out;
}

export type Known = Record<string, boolean>;
/** The cards still to do. One he knows is out until he starts again. */
export const left = (cards: Card[], known: Known): Card[] => cards.filter((c) => !known[c.id]);
/** "Again" puts the first card three places back, so it returns soon but not at once. */
export function again(queue: string[]): string[] {
  const [a, ...rest] = queue;
  return a === undefined ? queue : [...rest.slice(0, 3), a, ...rest.slice(3)];
}
export const skip = (queue: string[], n: 1 | -1): string[] => (queue.length < 2 ? queue : n > 0 ? [...queue.slice(1), queue[0]] : [queue[queue.length - 1], ...queue.slice(0, -1)]);
/** What was saved, whatever is in there: only cards marked as known count. */
export const knownOf = (x: unknown): Known => (x && typeof x === "object" && !Array.isArray(x) ? Object.fromEntries(Object.entries(x).filter(([, v]) => v === true)) as Known : {});

/** Where the stop, the review line and the target sit on one bar, 0 to 100. */
export function gauge(g: NonNullable<TradePlan["gauge"]>): { zero: number; decide: number | null } {
  const at = (v: number) => (100 * (v - g.stop)) / (g.target - g.stop);
  return { zero: at(0), decide: g.decide == null ? null : at(g.decide) };
}

/** What a picture is drawn from. An option trade: its result at every price at the first expiry, and its legs. */
export type Pic = { xs: number[]; ys: number[]; legs: { qty: number; strike: number; right: string }[]; spot: number | null };
export type Tag = { x: number; text: string; buy: boolean; row: number };
/** The part of the example that matters: the strikes and the price, with room either side. The far flat ends only squeeze the shape. */
export function near(p: Pic): Pic {
  const k = [...p.legs.map((l) => l.strike), ...(p.spot != null ? [p.spot] : [])];
  if (p.legs.length < 2) return p;
  const a = Math.min(...k), b = Math.max(...k), room = Math.max((b - a) * 0.6, 0.03 * b), at = p.xs.map((_, i) => i).filter((i) => p.xs[i] >= a - room && p.xs[i] <= b + room);
  return at.length < 8 ? p : { ...p, xs: at.map((i) => p.xs[i]), ys: at.map((i) => p.ys[i]) };
}

/** One tag per strike, "Sell 2 puts 5,850", moved to a lower row when it would cover the one before it. `wide`: how much of the width a tag takes, %. */
export function strikeTags(p: Pic, wide = 24): Tag[] {
  const lo = p.xs[0], hi = p.xs[p.xs.length - 1], by = new Map<string, { k: number; r: string; q: number }>();
  for (const l of p.legs) { const key = `${l.strike}${l.right}`, x = by.get(key) ?? { k: l.strike, r: l.right, q: 0 }; x.q += l.qty; by.set(key, x); }
  const ends: number[] = [], all = [...by.values()].sort((a, b) => a.k - b.k);
  return all.map(({ k, r, q }) => {
    const x = Math.min(100, Math.max(0, (100 * (k - lo)) / (hi - lo || 1))), from = Math.min(100 - wide, Math.max(0, x - wide / 2)), n = Math.abs(q) || 1, what = `${r === "C" ? "call" : "put"}${n > 1 ? "s" : ""}`;
    let row = ends.findIndex((e) => e <= from); if (row < 0) row = ends.length; ends[row] = from + wide;
    return { x, row, buy: q > 0, text: q === 0 ? `Buy and sell 1 ${what} ${k.toLocaleString("en-US")}` : `${q > 0 ? "Buy" : "Sell"} ${n} ${what} ${k.toLocaleString("en-US")}` };
  });
}
