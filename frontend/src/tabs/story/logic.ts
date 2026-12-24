// The story of a trade (24 Dec 2026): the shapes api/story.py sends and the sums behind the pictures. No React here, so `npm test` runs it.
import type { Range } from "./range.ts";
export type Leg = { qty: number; strike: number; right: string; expiry: string };
export type Parts = { time: number | null; price: number | null; vol: number | null; costs: number | null; other: number | null };
export type Row = Parts & { key: string; id: string | null; name: string; ticker: string; account: string; strategy: string; open: boolean; from: string | null; to: string | null; expiries: string[]; steps: number;
  ok: boolean; why: string | null; pnl: number | null; since: string | null };
export type Overview = { status: "ok" | "missing"; why?: string; demo: boolean; as_of: string; prices_at?: string | null; file: string | null; trades: Row[] };
export type Split = Partial<Parts> & { ok: boolean; why?: string | null; pnl?: number; from?: string; legs?: (Leg & Parts & { pnl: number; on: boolean })[] };
export type Step = { kind: "open" | "add" | "trim" | "roll" | "adjust" | "close" | "expire"; title: string; date: string; at: string; on: Leg[]; off: Leg[]; after: Leg[]; cash: number; comm: number; early: boolean };
export type Day = { d: string; s: number; pnl: number | null; src: "model" | "kept" | "real"; held: Leg[]; now: number[] | null; end: number[] | null };
export type StoryData = Row & { status: "ok" | "missing"; why_none?: string; demo: boolean; partial: boolean; split: Split; today: Split | null; off: number | null; margin: number | null;
  replay: { xs: number[]; view?: number[]; days: Day[] } | null; kept_days: number; steps: Step[]; range?: Range | null };

export const PARTS: { id: keyof Parts; label: string; color: string; say: string }[] = [
  { id: "time", label: "Time", color: "--teal", say: "What the passing days alone did: option value lost or earned while price and volatility stood still." },
  { id: "price", label: "Price move", color: "--blue", say: "What the move of the underlying did, delta and gamma together." },
  { id: "vol", label: "Volatility", color: "--violet", say: "What the change in the options' own implied volatility did. It is worked out from the prices paid, so a bad fill lands here too." },
  { id: "costs", label: "Costs", color: "--amber", say: "Commissions, from ONE's report." },
  { id: "other", label: "Not explained", color: "--dim", say: "What the model can't place: a fill away from the day's prices, or a price the options never settled at." },
];
export const STEP_ICON: Record<Step["kind"], string> = { open: "▶", add: "+", trim: "−", roll: "↻", adjust: "⇄", close: "■", expire: "✕" };
export const STEP_TONE: Record<Step["kind"], string> = { open: "--blue", add: "--violet", trim: "--amber", roll: "--violet", adjust: "--amber", close: "--green", expire: "--dim" };

/** Bars of a waterfall: each starts where the one before ended, the last is the whole. `Not explained` shows only when it is worth a look. */
export function fall(p: Partial<Parts>, total: number): { id: string; label: string; color: string; v: number; from: number; to: number }[] {
  const out: ReturnType<typeof fall> = [];
  let at = 0;
  for (const x of PARTS) {
    const v = p[x.id] ?? 0;
    if (x.id === "other" && Math.abs(v) < Math.max(1, 0.01 * Math.abs(total))) continue;
    out.push({ id: x.id, label: x.label, color: x.color, v, from: at, to: at + v });
    at += v;
  }
  out.push({ id: "total", label: "Result", color: total >= 0 ? "--green" : "--red", v: total, from: 0, to: total });
  return out;
}

/** The parts added up over the trades that could be split; `left` counts the ones that couldn't. */
export function sum(rows: Row[]): Parts & { pnl: number; n: number; left: number; wins: number } {
  const ok = rows.filter((r) => r.ok), add = (k: keyof Parts | "pnl") => ok.reduce((s, r) => s + (r[k] ?? 0), 0);
  return { time: add("time"), price: add("price"), vol: add("vol"), costs: add("costs"), other: add("other"), pnl: add("pnl"), n: ok.length, left: rows.length - ok.length, wins: ok.filter((r) => (r.pnl ?? 0) > 0).length };
}

/** One line in plain words: what helped most and what hurt most. */
export function plain(p: Partial<Parts>): string {
  const all = PARTS.map((x) => ({ ...x, v: p[x.id] ?? 0 })), odd = all.find((x) => x.id === "other")!;
  if (Math.abs(odd.v) >= 1 && all.every((x) => Math.abs(x.v) <= Math.abs(odd.v))) return `The biggest part (${odd.v >= 0 ? "+" : "−"}$${Math.abs(Math.round(odd.v)).toLocaleString("en-US")}) is one the model can't explain.`;
  const seen = all.filter((x) => x.id !== "other").filter((x) => Math.abs(x.v) >= 1).sort((a, b) => b.v - a.v);
  const best = seen[0]?.v > 0 ? seen[0] : null, worst = seen.length && seen[seen.length - 1].v < 0 ? seen[seen.length - 1] : null;
  const name = (x: { id: string }) => ({ time: "time passing", price: "the price move", vol: "volatility", costs: "costs" } as Record<string, string>)[x.id];
  const up = (s: string) => s[0].toUpperCase() + s.slice(1);
  return best && worst ? `${up(name(best))} helped most, ${name(worst)} hurt most.` : best ? `${up(name(best))} made it.` : worst ? `${up(name(worst))} cost it.` : "Nothing has moved it yet.";
}

/** Strikes held over time as flat lines: one per strike, side and stretch of days. */
export function strikes(days: Day[]): { strike: number; right: string; short: boolean; qty: number; from: number; to: number }[] {
  const live = new Map<string, { strike: number; right: string; short: boolean; qty: number; from: number; to: number }>(), out: ReturnType<typeof strikes> = [];
  days.forEach((d, i) => {
    const now = new Set<string>();
    for (const l of d.held) {
      const k = `${l.strike}|${l.right}|${l.qty < 0}`;
      now.add(k);
      const was = live.get(k);
      if (was) was.to = i; else live.set(k, { strike: l.strike, right: l.right, short: l.qty < 0, qty: l.qty, from: i, to: i });
    }
    for (const [k, v] of live) if (!now.has(k)) { v.to = i; out.push(v); live.delete(k); }
  });
  return [...out, ...live.values()];
}

/** The day on screen that a step belongs to: the last one shown on or before its date. */
export const dayOf = (days: Day[], date: string) => { let at = 0; days.forEach((d, i) => { if (d.d <= date) at = i; }); return at; };

export const legText = (l: Leg) => `${l.qty > 0 ? "+" : "−"}${Math.abs(l.qty)} ${l.strike.toLocaleString("en-US")}${l.right}`;
