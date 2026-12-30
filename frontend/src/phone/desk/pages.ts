// The phone's Book in the new layout (C32 step 2): the four pages the PC has, each with the older pages it is made of one tap behind it.
// An address is where the first layout remembers it (sub-tab of Book, and of What-if), so a link or a switch of layout keeps the page.
import { et } from "../asof.ts";
import { arr, isNum } from "../h.ts";
import { tradeLine } from "./logic.ts";
import type { J } from "../data";
import type { Made } from "../Stress";

type More = { at: string; label: string };
export const PAGES: { id: string; label: string; at: string; more: More[] }[] = [
  { id: "now", label: "Now", at: "now", more: [{ at: "greeks", label: "By ticker" }, { at: "stocks", label: "Stocks" }, { at: "trades", label: "All trades" }] },
  { id: "if", label: "What if", at: "whatif/stress", more: [{ at: "whatif/move", label: "Next day" }, { at: "whatif/likely", label: "Likely" }, { at: "whatif/past", label: "Past days" }] },
  { id: "limits", label: "Limits", at: "limits", more: [] },
  { id: "hedge", label: "Hedge", at: "whatif/find", more: [{ at: "whatif/hedge", label: "Exposure" }] },
];
export const pageOf = (at: string) => PAGES.find((p) => p.at === at || p.more.some((m) => m.at === at)) ?? PAGES[0];
/** The address from the two remembered sub-tabs. Nothing remembered: Now. */
export const addressOf = (book: string | null, whatif: string | null): string => {
  const at = book === "whatif" ? `whatif/${whatif ?? "stress"}` : book ?? "now";
  return PAGES.some((p) => p.at === at || p.more.some((m) => m.at === at)) ? at : book === "whatif" ? "whatif/stress" : "now";
};

const big = (xs: Made[]) => xs.sort((a, b) => Math.abs(b.v) - Math.abs(a.v));
/** Every account together at the hub's own model, as on the PC (BUG-208). An older copy hasn't got it. */
export const bookView = (d: J): J | null => arr(d.greeks?.views).find((v) => v.id === "All") ?? null;
/** What each name makes when the S&P 500 rises 1%, and the trades without a price, which are left out and named. */
export const carries = (d: J): { rows: Made[]; missing: string[] } => { const v = bookView(d); return { rows: big(arr(v?.names).filter((x) => isNum(x.delta) && x.delta !== 0).map((x) => ({ id: x.name, name: x.name, v: x.delta }))), missing: arr(v?.left) }; };
/** Made and lost today, a row per account: their currencies can differ. */
export function madeNow(d: J): { rows: Made[]; missing: string[] } {
  const as = arr(d.pnl?.accounts), all = as.flatMap((a) => arr(a.by_ticker).map((x) => ({ id: `${a.alias}|${x.t}`, name: as.length > 1 ? `${x.t} ${a.alias}` : x.t, v: x.pnl })));
  return { rows: big(all.filter((x) => isNum(x.v) && Math.abs(x.v) >= 0.5)), missing: all.filter((x) => !isNum(x.v)).map((x) => x.name) };
}
export type Ends = { id: string; name: string; rest: string; date: string; dte: number | null; tone: string; say: string };
/** The open trades by the date their first option ends, the nearest first. Days are counted from the copy's own New York date. */
export function endsWhen(d: J): Ends[] {
  const built = Date.parse(d.built ?? ""), from = Number.isNaN(built) ? NaN : Date.parse(et(built).day);
  return arr(d.trades).flatMap((t) => {
    const date = t.whole?.first ?? t.first_exp ?? arr(t.legs).map((l: J) => String(l.expiry ?? "")).filter(Boolean).sort()[0], l = tradeLine(t), dte = Math.round((Date.parse(date) - from) / 86_400_000);
    return date ? [{ id: String(t.id), name: l.name, rest: l.rest, date, dte: Number.isNaN(dte) ? null : dte, tone: l.tag.tone, say: l.tag.text }] : [];
  }).sort((a, b) => a.date.localeCompare(b.date) || a.name.localeCompare(b.name));
}
