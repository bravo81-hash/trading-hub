// Ideas › Strategies: the shapes api/strategies.py sends and the small sums its drawings need. No React here, so `npm test` runs it.
import type { TradeGraph } from "../risk/trades/data";
import type { Plan, Rule } from "../plan/logic";
import type { Playbook } from "./Playbook";
import type { Plans } from "./plans";

export type Want = "up" | "flat" | "down";
export type Line = { text: string; video: boolean };
export type Edge = { value: number | null; lo?: number; hi?: number; mid?: number; of: string; label: string; how: string };
export type Strategy = {
  id: string; group: "index" | "stocks"; name: string; say: string; wants: Want[]; status: string; status_label: string; tone: "g" | "a" | "n"; edge: Edge;
  good: Line[]; bad: Line[]; wrong: string; fix: string; start: string | null; try: string; only?: string[]; playbook: Playbook | null;
  example: { ticker: string; legs: { qty: number; strike: number; right: "C" | "P"; expiry: string; delta: number | null; mid: number; dte: number }[]; graph: TradeGraph; plan: Plan;
    figures: { max_gain: number | null; max_loss: number | null; breakevens: number[]; estimated: boolean; pop: number; em: number; dte: number; capital: number | null; capital_how: string; fill: { mid: number }; greeks: { theta: number } } };
};
export type NotUsed = { name: string; result: "lost" | "untested"; label: string; number: string; say: string; why: string; shape: string };
export type Library = { status: "ok"; rows: Strategy[]; not_used: NotUsed[]; plans: Plans };

/** The payoff at expiry as two outlines for a `w` × `h` drawing: the part above zero and the part below it, and where zero is. */
export function spark(xs0: number[], ys0: number[], w: number, h: number): { up: string; down: string; line: string; zero: number } {
  const xs: number[] = [], ys: number[] = [];      // with the exact points where it crosses zero, so the two colours meet on the line
  ys0.forEach((y, i) => {
    const y1 = ys0[i - 1];
    if (i && y1 * y < 0) { xs.push(xs0[i - 1] + ((xs0[i] - xs0[i - 1]) * y1) / (y1 - y)); ys.push(0); }
    xs.push(xs0[i]); ys.push(y);
  });
  const hi = Math.max(0, ...ys), lo = Math.min(0, ...ys), span = hi - lo || 1, x0 = xs[0], x1 = xs[xs.length - 1];
  const X = (v: number) => ((v - x0) / (x1 - x0 || 1)) * w, Y = (v: number) => 1 + ((hi - v) / span) * (h - 2), r = (v: number) => +v.toFixed(1);
  const area = (keep: (v: number) => number) => `${xs.map((x, i) => `${r(X(x))},${r(Y(keep(ys[i])))}`).join(" ")} ${r(w)},${r(Y(0))} 0,${r(Y(0))}`;
  return { up: area((v) => Math.max(v, 0)), down: area((v) => Math.min(v, 0)), line: xs.map((x, i) => `${r(X(x))},${r(Y(ys[i]))}`).join(" "), zero: r(Y(0)) };
}

/** The scale of a group's test bars, wide enough for every number in it, in whole fives. */
export function edgeScale(rows: Strategy[]): [number, number] {
  const all = rows.flatMap((r) => [r.edge.value, r.edge.lo, r.edge.hi, r.edge.mid]).filter((v): v is number => v != null);
  return [Math.min(-5, Math.floor(Math.min(0, ...all) / 5) * 5), Math.max(5, Math.ceil(Math.max(0, ...all) / 5) * 5)];
}
/** Where a value sits on that scale, 0 to 100. */
export const at = ([lo, hi]: [number, number], v: number) => (100 * (Math.min(Math.max(v, lo), hi) - lo)) / (hi - lo);

const rule = (p: Plan, kinds: Rule["kind"][]) => kinds.map((k) => p.exits.find((r) => r.kind === k)).find(Boolean) ?? null;
const pc = (r: Rule) => r.title.match(/[+−-]?\d+(\.\d+)?%/)?.[0] ?? null;
/** The plan in three short words for the table: where profit is taken, what stops it, and when time is up. */
export function shortPlan(p: Plan): { target: string; stop: string; time: string } {
  const t = rule(p, ["target"]), s = rule(p, ["stop"]), c = rule(p, ["close"]), n = rule(p, ["none"]), d = rule(p, ["time"]);
  const signal = c?.id === "signal";
  return {
    target: signal ? "RSI(2) above 70" : !t || t.title === "No fixed target" ? "like shares" : pc(t) ?? "—",
    stop: s ? `${pc(s) ?? "—"}` : c && !signal ? "close below strike" : n ? "size is the stop" : "—",
    time: d ? (d.title.match(/(\d+) days? to expiry/)?.[1] ? `${d.title.match(/(\d+) days? to expiry/)![1]}d left` : /two thirds/.test(d.title) ? "⅔ of its days" : /day 10/.test(d.title) ? "day 10" : "—") : p.manage.some((r) => r.kind === "roll") ? "roll the short" : "—",
  };
}

/** Strikes and breakevens as upright lines on the big graph, one per price. */
export function strikeMarks(s: Strategy): { x: number; label: string; tone: string; top?: boolean }[] {
  const by = new Map<number, number>();
  for (const l of s.example.legs) by.set(l.strike, (by.get(l.strike) ?? 0) + l.qty);
  return [...by].sort((a, b) => a[0] - b[0]).map(([k, q], i) => ({ x: k, top: i % 2 === 1, label: `${q > 0 ? "+" : q < 0 ? "−" : "±"}${Math.abs(q) || ""} ${k}`, tone: q >= 0 ? "--green" : "--red" }));
}
