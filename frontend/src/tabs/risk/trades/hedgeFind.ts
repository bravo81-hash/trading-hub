// The sums of Likely results (C22) and the Hedge finder (C23), 27 Dec 2026, shared by the PC and the phone. No React here, so `npm test` runs it.
import { quarter } from "./hedge.ts";
export type Span = "day" | "week" | "month";
/** `real`: the line is drawn past the worst twentieth, but in the walk-forward test of the S&P it was passed this often: 1 in 16 days, 17 weeks,
 *  14 months (docs/research/LIKELY_RESULTS.md). The page says the tested number, not the drawn one. */
export const SPAN: Record<Span, { label: string; one: string; next: string; many: string; real: number }> = {
  day: { label: "Next day", one: "day", next: "the next day", many: "days", real: 16 }, week: { label: "Next week", one: "week", next: "the next week", many: "weeks", real: 17 }, month: { label: "Next month", one: "month", next: "the next month", many: "months", real: 14 } };
export type View = { in20: number; low: number; mid: number; high: number; top: number; bad: number; full: number; won: number; hist: { edges: number[]; count: number[] };
  by: Record<string, [number, number]>; parts: { price: number; time: number; vol: number }; market: { move: number; vix: number; down: number } };
export type Holding = { id: string; name: string; account: string; underlying: string; strategy: string | null; soft?: string | null; ends?: boolean };
export type Outcomes = { ends?: string[]; status: "ok" | "missing"; why?: string; span: Span; n: number; from: string; to: string; vix: number; views: Record<string, View>; items: Holding[]; navs: Record<string, number>;
  skipped: { name: string; account: string; why: string }[]; beta_guessed: string[] };

export type By = "trade" | "ticker" | "strategy";
export type Maker = { id: string; name: string; v: number; n: number };
/** Who makes the bad end: each trade's own average in those cases, or added up by ticker or strategy. The worst first; what helps comes last. */
export function makersOf(o: Pick<Outcomes, "items">, v: View, by: By, most = 99): Maker[] {
  const m = new Map<string, Maker>();
  for (const i of o.items) {
    const got = v.by[i.id];
    if (!got) continue;
    const id = by === "trade" ? i.id : by === "ticker" ? i.underlying : i.strategy ?? (/shares|future/i.test(i.name) ? "Shares and futures" : "No strategy");
    const r = m.get(id) ?? { id, name: by === "trade" ? i.name : id, v: 0, n: 0 };
    r.v += got[0]; r.n++; m.set(id, r);
  }
  const all = [...m.values()].filter((r) => Math.abs(r.v) >= 1).sort((a, b) => a.v - b.v);
  if (all.length <= most) return all;
  const small = [...all].sort((a, b) => Math.abs(a.v) - Math.abs(b.v)).slice(0, all.length - most + 1), rest = new Set(small);
  return [...all.filter((r) => !rest.has(r)), { id: "rest", name: `${small.length} others`, v: small.reduce((s, r) => s + r.v, 0), n: small.length }];
}

/** One plain line about the market behind the bad end. */
export function marketSay(v: View, span: Span): string {
  const m = v.market, move = `S&P ${m.move < 0 ? "down" : "up"} ${Math.abs(m.move).toFixed(1)}% in a ${SPAN[span].one}, VIX near ${m.vix.toFixed(0)}`;
  return m.down >= 0.85 ? `It comes from a falling market: on average ${move}.` : m.down <= 0.15 ? `It comes from a rising market: on average ${move}.` : `It comes from both sides: ${Math.round(100 * m.down)}% of these cases are falls, the rest rises.`;
}

export type HLeg = { qty: number; strike: number; right: string; expiry: string; iv: number; price: number };
export type HTool = { id: string; name: string; say: string; why?: string; legs?: HLeg[]; iv_expiry?: string; price?: number; idle?: number; margin?: number; need?: number; curve?: number[]; /** one unit at every move of `risk_moves`, a row for each of `risk_days` */ risk?: number[][] };
export type HAcct = { place: string; smsf: boolean; bad: number; mid: number; theta: number; nav: number | null; excess: number | null; budget: number | null; down: number; curve: number[]; full?: number; tight?: string[]; ends?: string[]; soft?: number; guessed?: string[]; risk?: number[][]; sizes: Record<string, [number, number, number, number?][]> };
export type Hedges = { status: "ok" | "missing"; why?: string; span: Span; n: number; moves: number[]; spx: number | null; iv_day: string | null; margin_asof: string; accounts: Record<string, HAcct>; tools: HTool[];
  skipped: { name: string; account: string; why: string }[]; beta_guessed: string[]; soft: number; risk_moves?: number[]; risk_days?: number[] };
export type Offer = { t: HTool; n: number; bad: number; mid: number; full?: number; day: number; /** how much smaller the bad end gets, by the lesser of the two readings */ cut: number; free: boolean };

/** What makes a size here less sure than it looks, the most serious first. */
export function unsure(a: HAcct, need: number): string | null {
  return a.excess == null ? `What ${a.place} has spare isn't known: check that it can carry this.` : need > a.excess ? `Needs more than ${a.place} has spare.` : null;
}
/** Whether time costs nothing on it. That is not free: futures and SH lose the other way, and one with a sold leg can lose what `takes` says. */
export const isFree = (t: HTool) => (t.idle ?? 0) <= 0.005;
const row = (t: HTool, a: HAcct, s: [number, number, number, number?]): Offer => ({ t, n: s[0], bad: s[1], mid: s[2], full: s[3], day: s[0] * (t.idle ?? 0), cut: Math.min(s[1] - a.bad, s[3] != null && a.full != null ? s[3] - a.full : Infinity), free: isFree(t) });
export const rowsOf = (t: HTool, a: HAcct): Offer[] => (a.sizes[t.id] ?? []).map((s) => row(t, a, s));

/** Each hedge at the size to compare: the ones that cost money at the largest size inside the budget, the free ones at the size that helps as
 *  much as the best of those (or takes a quarter off the bad end when nothing fits). The most helpful first; of two that help the same the cheaper. */
export function propose(d: { tools: HTool[] }, a: HAcct, budget: number): Offer[] {
  const paid = d.tools.filter((t) => t.price != null && !isFree(t)).map((t) => rowsOf(t, a).filter((r) => r.day <= budget + 1e-9).pop()).filter((r): r is Offer => !!r).sort(better);
  const goal = paid.length ? paid[0].cut : -0.25 * a.bad;
  const free = d.tools.filter((t) => t.price != null && isFree(t)).map((t) => { const rs = rowsOf(t, a); return rs.find((r) => r.cut >= goal) ?? rs[rs.length - 1]; }).filter((r): r is Offer => !!r).sort(better);
  return [...paid, ...free];
}
const better = (x: Offer, y: Offer) => y.cut - x.cut || x.day - y.day;
/** Hedges that help this account but whose smallest size costs more than the budget, with what that size costs a day. */
export const tooDear = (d: { tools: HTool[] }, a: HAcct, budget: number) => d.tools.filter((t) => t.price != null && !isFree(t)).map((t) => ({ t, first: rowsOf(t, a)[0] })).filter((x) => x.first && x.first.day > budget + 1e-9);

/** How many of what: sizes count tenths of an SPX option, so ten of them are one SPX. The rest, and all of the SMSF, is SPY: Stage has no route for XSP. */
export function howMany(p: { t: HTool; n: number }, smsf: boolean): { n: number; unit: string; per: number } {
  if (/^mes/.test(p.t.id)) return { n: p.n, unit: p.n === 1 ? "MES future" : "MES futures", per: 1 };
  if (p.t.id === "sh") return { n: p.n * 1000, unit: "US$ of SH", per: 1 };
  return !smsf && p.n % 10 === 0 ? { n: p.n / 10, unit: "SPX", per: 1 } : { n: p.n, unit: "SPY", per: 10 };
}
export const sells = (t: HTool) => !!t.legs?.some((l) => l.qty < 0);
/** What it takes from the account: the price of options and SH, a deposit for futures, and with a sold leg all it can lose. */
export const takes = (p: { t: HTool; n: number }) => (p.t.need != null ? p.n * p.t.need : p.t.margin ? p.n * p.t.margin : Math.max(0, p.n * (p.t.price ?? 0)));

const MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
/** The risk graph on day `k` of `risk_days`: the book, and the book with each of these hedges. Null when the copy is older than the graph. */
export function riskOn(d: Hedges, a: HAcct, k: number, offers: { t: HTool; n: number }[]): { moves: number[]; now: number[]; hedged: number[][] } | null {
  const now = a.risk?.[k];
  if (!d.risk_moves || !now || offers.some((o) => !o.t.risk?.[k])) return null;
  return { moves: d.risk_moves, now, hedged: offers.map((o) => now.map((v, i) => v + o.n * o.t.risk![k][i])) };
}

/** The order as he would type it in TWS, the same as Send to Stage makes. */
export function orderText(p: { t: HTool; n: number }, smsf: boolean, today: string): string {
  const h = howMany(p, smsf);
  if (/^mes/.test(p.t.id)) return `${p.t.id === "mes" ? "SELL" : "BUY"} ${h.n} MES ${quarter(today)}`;
  if (p.t.id === "sh") return `BUY $${h.n.toLocaleString("en-US")} of SH`;
  const legs = p.t.legs ?? [], net = legs.reduce((s, l) => s + l.qty * l.price, 0) / h.per, one = legs.length > 1 ? `\nAs ONE combo order, limit near ${Math.abs(net).toFixed(2)} ${net < 0 ? "credit" : "debit"}` : "";
  return legs.map((l) => { const [y, m, d] = l.expiry.split("-"); return `${l.qty > 0 ? "BUY" : "SELL"} ${h.n * Math.abs(l.qty)} ${h.unit} ${Number(d)} ${MON[Number(m) - 1]} ${y} ${l.strike / h.per} ${l.right === "P" ? "PUT" : "CALL"} (model about ${(l.price / h.per).toFixed(2)})`; }).join("\n") + one;
}
