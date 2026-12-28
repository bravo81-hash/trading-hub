// The whole book before and after a new trade (C25, 28 Dec 2026): S&P exposure and margin, for the strip in Send to Stage.
// The hub sends the book and one lot (risk/impact.py); this multiplies by the lots he types. No React here, so `npm test` runs it.
import type { CheckLine } from "./stage";

export type View = { id: string; nav: number | null; excess: number | null; slope: number[]; pnl: number[]; left: string[]; smsf?: boolean; /** holdings on a stand-in volatility */ soft?: string[]; /** tickers without a beta */ guessed?: string[] };
export type Impact = {
  moves: number[]; views: View[]; lot: { slope: number[]; pnl: number[]; beta: number; beta_guessed: boolean } | null; why: string | null;
  margin: { usd: number | null; how: string | null; why: string | null; /** lots his shares cover, null when no call leans on them */ lots?: number | null }; margin_note: string; waiting: number[]; /** US$ of margin those tickets will take */ waiting_usd?: number; /** orders the ticket goes out in */ orders?: number;
};
/** `before`, `after`: US$; `x`: the same as a multiple (exposure) or share (margin) of net value. Null when not known. */
export type Row = { id: "now" | "down" | "margin"; label: string; before: number | null; after: number | null; x0: number | null; x1: number | null; why: string | null };

const share = (v: number | null, nav: number | null) => (v == null || !nav || nav <= 0 ? null : v / nav);

/** The margin the typed lots add, and why it isn't known. Shares cover only so many calls: past that the figure for one lot says nothing. */
export function margin(d: Impact, lots: number): { usd: number | null; why: string | null } {
  const { usd, why, lots: cover } = d.margin;
  if (usd != null && cover != null && lots > cover) return { usd: null, why: `your shares cover ${cover} lot${cover === 1 ? "" : "s"}, and nothing caps the rest` };
  return { usd: usd == null ? null : lots * usd, why };
}

export function rows(d: Impact, v: View, lots: number): Row[] {
  const exp = (id: "now" | "down", label: string, m: number): Row => {
    const j = d.moves.indexOf(m), before = 100 * v.slope[j], after = d.lot ? before + 100 * lots * d.lot.slope[j] : null;
    return { id, label, before, after, x0: share(before, v.nav), x1: share(after, v.nav), why: after == null ? d.why : null };
  };
  const used = v.nav == null || v.excess == null ? null : v.nav - v.excess, more = margin(d, lots), after = used == null || more.usd == null ? null : used + more.usd;
  return [exp("now", "S&P exposure now", 0), exp("down", "After S&P −5%", -5),
    { id: "margin", label: v.smsf ? "Cash tied up" : "Margin used", before: used, after, x0: share(used, v.nav), x1: share(after, v.nav), why: used == null ? "the account's margin has not been read" : after == null ? more.why : null }];
}

/** The line that asks him to look when the order, with the tickets already on their way, takes more margin than its account has spare, or when his
 *  shares don't cover every call. Nothing when it fits or can't be told: the strip says that. */
export function marginLine(d: Impact | null | undefined, lots: number): CheckLine | null {
  const own = d?.views[0], line = (text: string): CheckLine => ({ id: "margin", label: "Margin", state: "warn", text });
  if (!d || !own) return null;
  const m = margin(d, lots), sent = d.waiting_usd ?? 0;
  if (m.usd == null) return d.margin.usd == null ? null : line(`${m.why}. TWS's preview has the margin`);
  if (own.excess == null || m.usd <= 0 || m.usd + sent <= own.excess) return null;
  return line(`${m.usd > own.excess ? "it takes" : `with ${d.waiting.map((i) => `#${i}`).join(", ")} on the way it takes`} more margin than ${own.id} has spare, by the hub's estimate. TWS's preview has the real figure`);
}

/** The book's profit or loss at every move, before and after. */
export const curves = (d: Impact, v: View, lots: number) => ({ before: v.pnl, after: d.lot ? v.pnl.map((p, i) => p + lots * d.lot!.pnl[i]) : null });

/** What to know before trusting the picture, one line each. */
export function notes(d: Impact, v: View): string[] {
  return [
    ...((d.orders ?? 1) > 1 ? [`Drawn with all ${d.orders} orders filled: one can fill without the others`] : []),
    ...(v.left.length ? [`Not in it: ${v.left.join("; ")}`] : []),
    ...(d.waiting.length ? [`Ticket${d.waiting.length > 1 ? "s" : ""} ${d.waiting.map((i) => `#${i}`).join(", ")} on Stage or in TWS ${d.waiting.length > 1 ? "are" : "is"} not in "before"`] : []),
    ...(v.soft?.length ? [`Rough volatility: ${v.soft.join("; ")}`] : []),
    ...(v.guessed?.length ? [`No year of prices for ${v.guessed.join(", ")} in your book: counted one for one with the S&P`] : []),
    ...(d.lot?.beta_guessed ? ["No year of prices for this ticker, so it counts one for one with the S&P"] : []),
  ];
}
