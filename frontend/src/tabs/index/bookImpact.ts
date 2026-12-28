// The whole book before and after a new trade (C25, 28 Dec 2026): S&P exposure and margin, for the strip in Send to Stage.
// The hub sends the book and one lot (risk/impact.py); this multiplies by the lots he types. No React here, so `npm test` runs it.
import type { CheckLine } from "./stage";

export type View = { id: string; nav: number | null; excess: number | null; slope: number[]; pnl: number[]; left: string[] };
export type Impact = {
  moves: number[]; views: View[]; lot: { slope: number[]; pnl: number[]; beta: number; beta_guessed: boolean } | null; why: string | null;
  margin: { usd: number | null; how: string | null; why: string | null }; margin_note: string; waiting: number[];
};
/** `before`, `after`: US$; `x`: the same as a multiple (exposure) or share (margin) of net value. Null when not known. */
export type Row = { id: "now" | "down" | "margin"; label: string; before: number | null; after: number | null; x0: number | null; x1: number | null; why: string | null };

const share = (v: number | null, nav: number | null) => (v == null || !nav || nav <= 0 ? null : v / nav);

export function rows(d: Impact, v: View, lots: number): Row[] {
  const exp = (id: "now" | "down", label: string, m: number): Row => {
    const j = d.moves.indexOf(m), before = 100 * v.slope[j], after = d.lot ? before + 100 * lots * d.lot.slope[j] : null;
    return { id, label, before, after, x0: share(before, v.nav), x1: share(after, v.nav), why: after == null ? d.why : null };
  };
  const used = v.nav == null || v.excess == null ? null : v.nav - v.excess, more = d.margin.usd, after = used == null || more == null ? null : used + lots * more;
  return [exp("now", "S&P exposure now", 0), exp("down", "After S&P −5%", -5),
    { id: "margin", label: "Margin used", before: used, after, x0: share(used, v.nav), x1: share(after, v.nav), why: used == null ? "the account's margin has not been read" : after == null ? d.margin.why : null }];
}

/** The line that asks him to look when the order takes more margin than its account has spare. Nothing when it fits or can't be told: the strip says that. */
export function marginLine(d: Impact | null | undefined, lots: number): CheckLine | null {
  const own = d?.views[0];
  if (!d || own?.excess == null || d.margin.usd == null || lots * d.margin.usd <= own.excess) return null;
  return { id: "margin", label: "Margin", state: "warn", text: `it takes more margin than ${own.id} has spare, by the hub's estimate. TWS's preview has the real figure` };
}

/** The book's profit or loss at every move, before and after. */
export const curves = (d: Impact, v: View, lots: number) => ({ before: v.pnl, after: d.lot ? v.pnl.map((p, i) => p + lots * d.lot!.pnl[i]) : null });

/** What to know before trusting the picture, one line each. */
export function notes(d: Impact, v: View): string[] {
  return [
    ...(v.left.length ? [`Not in it, no price: ${v.left.join("; ")}`] : []),
    ...(d.waiting.length ? [`Ticket${d.waiting.length > 1 ? "s" : ""} ${d.waiting.map((i) => `#${i}`).join(", ")} on Stage or in TWS ${d.waiting.length > 1 ? "are" : "is"} not in "before"`] : []),
    ...(d.lot?.beta_guessed ? ["No year of prices for this ticker, so it counts one for one with the S&P"] : []),
  ];
}
