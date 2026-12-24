// Best and worst so far (I9, 24 Dec 2026): the sums behind the page and the phone's line. No React here, so `npm test` runs it.
import { num, pnl0 } from "../../ui/fmt.ts";

export type Edge = { usd: number; date: string; at: string | null; src: "seen" | "close" | "model" | "now" };
export type Range = { best: Edge; worst: Edge; up: number; days: number };
export type RangeRow = { id: string; pnl: number | null; target: number | null; stop: number | null; range: Range | null };
export type Tone = "g" | "a" | "r" | "n";
/** Under this many dollars nothing is worth a word. */
const SMALL = 25;

/** What it gave back from its best, when its best was a profit. */
export const gaveBack = (r: RangeRow) => (r.range && r.pnl != null && r.range.best.usd > 0 ? Math.max(0, r.range.best.usd - r.pnl) : null);

/** "≈ " before anything that rests on a day the hub only worked out. */
const about = (e: Edge) => (e.src === "model" ? "≈ " : ""), how = (e: Edge) => (e.src === "model" ? " That day is worked out, not read." : "");
/** The one thing worth knowing about this trade's range, or null. It says what happened, never what to do. */
export function finding(r: RangeRow): { tone: Tone; label: string; tip: string } | null {
  const x = r.range, back = gaveBack(r);
  if (!x || r.pnl == null) return null;
  if (r.target != null && r.target > 0 && x.best.usd >= r.target && r.pnl < r.target) return { tone: "a", label: `${about(x.best)}Was at target`, tip: `Its best, ${pnl0(x.best.usd)}, was at or over your target of ${pnl0(r.target)}. It is at ${pnl0(r.pnl)} now.${how(x.best)}` };
  if (r.stop != null && x.worst.usd <= r.stop && r.pnl > r.stop) return { tone: "a", label: `${about(x.worst)}Was past stop`, tip: `Its worst, ${pnl0(x.worst.usd)}, was past your stop of ${pnl0(r.stop)}. It is at ${pnl0(r.pnl)} now.${how(x.worst)}` };
  if (x.best.src === "now" && r.pnl > SMALL) return { tone: "g", label: "Best right now", tip: "It has never been higher than now." };
  if (x.worst.src === "now" && r.pnl < -SMALL) return { tone: "r", label: "Worst right now", tip: "It has never been lower than now." };
  if (back != null && x.best.usd > SMALL && r.pnl < 0) return { tone: "r", label: `${about(x.best)}Was in profit`, tip: `It was up ${pnl0(x.best.usd)} and is now at a loss.` };
  if (back != null && x.best.usd > SMALL && back >= 0.5 * x.best.usd) return { tone: "a", label: `${about(x.best)}Gave back half`, tip: `It kept ${pnl0(r.pnl)} of its best, ${pnl0(x.best.usd)}.` };
  if (x.worst.usd < -SMALL && r.pnl >= 0) return { tone: "g", label: `${about(x.worst)}Came back`, tip: `It was down ${pnl0(x.worst.usd)} and is no longer at a loss.` };
  return null;
}

/** Places on a line (0 to 1) with zero in the middle, each side stretched to what it has to hold: the worst and the stop left, the best and the target right. */
export function rail(r: RangeRow): ((v: number) => number) | null {
  if (!r.range) return null;
  // the P&L now can stand outside them: a price read overnight is shown and never counted as a best or a worst
  const lo = Math.min(r.range.worst.usd, r.stop ?? 0, r.pnl ?? 0, 0), hi = Math.max(r.range.best.usd, r.target ?? 0, r.pnl ?? 0, 0), span = Math.max(-lo, hi);
  if (span < 1) return null;
  // one side with nothing on it still gets the scale of the other, so a small loss never looks like a large one
  const l = Math.min(lo, -0.15 * span), h = Math.max(hi, 0.15 * span);
  return (v) => (v - l) / (h - l);
}

export const SRC: Record<Edge["src"], string> = { seen: "read from TWS that day", close: "that day's close", model: "worked out from that day's price of the underlying: the hub kept no reading then", now: "right now" };
export const SORTS = [{ id: "back", label: "Gave back most" }, { id: "best", label: "Best" }, { id: "worst", label: "Worst" }] as const;
export type SortId = (typeof SORTS)[number]["id"];
/** Trades without a range go last. */
export function sorted<T extends RangeRow>(rows: T[], by: SortId): T[] {
  const v = (r: T) => (!r.range ? -Infinity : by === "back" ? gaveBack(r) ?? -1 : by === "best" ? r.range.best.usd : -r.range.worst.usd);
  return [...rows].sort((a, b) => v(b) - v(a));
}
/** "3 Dec" beside an amount, "now" when it is. */
export const edgeText = (e: Edge, sh: (d: string) => string) => `${e.src === "model" ? "≈" : ""}${pnl0(e.usd)} ${e.src === "now" ? "now" : `· ${sh(e.date)}`}`;
export const upDays = (x: Range) => (x.days ? `in profit ${num(x.up)} of ${num(x.days)} days` : "");
