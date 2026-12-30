// The Limits page's arithmetic: what each limit uses now, against the values in force and the ones he is typing. The hub sends
// what every open trade adds (risk/badday.py) and judges the values in force; this only repeats its sums so that typing
// answers at once. No React here, so `npm test` runs it.
export type Each = { id: string; name: string; account: string; underlying: string; strategy: string | null; margin: number | null; bad: number | null; bad_how: string; lost?: number | null; by_share?: boolean; open_ended: boolean; worst: number | null; moves: { day: number[]; crash: number[] } | null; guessed: number; why?: string | null };
import type { BRow } from "./budgetSum";
export type Num = number | null;
export type Value = Num | Record<string, Num>;
/** Values he is trying: {"stress@MGN": 6, "bad:A14": 30, "id:A14@SMSF": null}. null switches a limit off. */
export type Draft = Record<string, Num>;
export type Part = { id: string; name: string; pct: number; how?: string };
/** `pct` null = not known; `short` = trades it leaves out; `none` = an open trade has no ceiling, so no figure can be under a limit. */
export type Use = { pct: Num; parts: Part[]; short: number; none?: boolean; side?: "fall" | "rise"; guessed?: number };
export type Row = { key: string; label: string; tip: string; per: boolean; unit: "%" | "ids" | "% of margin"; step: number };

export const MAIN: Row[] = [
  { key: "trade", label: "One trade goes badly", per: true, unit: "%", step: 0.5, tip: "The most a bad result on any one trade may cost. A bad result is what the strategy loses when it goes wrong, not the most it could ever lose: an A14 the share of its margin set below, a card with a stop 1.4 times that stop, a bare short put its stock 20% lower, anything else all it can lose. The A14 share is measured on your closed trades; the others are a judgement." },
  { key: "stress", label: "A bad day", per: true, unit: "%", step: 1, tip: "The most the whole account may lose if the index moves this much in one day, up or down, with volatility moving with it. Trades that offset each other do so here too." },
  { key: "crash", label: "A 10% crash or jump", per: true, unit: "%", step: 1, tip: "The same for a 10% gap: the day stops do not work, because the market opens past them." },
  { key: "budget", label: "Every bad result at once", per: true, unit: "%", step: 1, tip: "One risk budget over all strategies: options, stocks, dips, funds and hedges, each at its own bad result, added up. Book › Risk budget draws it by strategy. 25% is the hub's starting value, a judgement." },
];
export const OLD: Row[] = [
  { key: "id:A14", label: "One A14, worst at expiry", per: true, unit: "%", step: 0.5, tip: "The old 7.5% rule: what one A14 loses if the index finishes at its worst price and nothing was done." },
  { key: "cap:A14", label: "All A14, worst at expiry", per: true, unit: "%", step: 1, tip: "Every open A14 at its own worst price, added up. They can't all happen at once, so this reads far higher than any real loss." },
  { key: "cap:F49", label: "All F49, worst at expiry", per: true, unit: "%", step: 1, tip: "Every open F49 at its own worst price, added up." },
  { key: "cap:total", label: "All trades, worst at expiry", per: true, unit: "%", step: 1, tip: "Every open trade at its own worst price, added up. They can't all happen at once." },
  { key: "ids:A14", label: "A14 trades per ticker", per: false, unit: "ids", step: 1, tip: "How many A14 trades may be open on one ticker in one account. Empty = 4." },
  { key: "bad:A14", label: "A bad A14 loses", per: false, unit: "% of margin", step: 1, tip: "Used by the first limit: the share of its margin an A14 loses when it goes badly. 28% is how a bad one of your closed A14s ended." },
];
export const ROWS = [...MAIN, ...OLD];
export const PRESETS: { label: string; v: [number, number, number, number] }[] = [{ label: "Tighter", v: [2, 7, 15, 18] }, { label: "Suggested", v: [3, 10, 20, 25] }, { label: "Looser", v: [4, 13, 25, 33] }];

export const cellKey = (r: Row, acct: string) => (r.per ? `${r.key}@${acct}` : r.key);

/** The value of one limit in one account. */
export function valueOf(values: Record<string, Value>, key: string, acct: string): Num {
  const v = values[key];
  return v != null && typeof v === "object" ? (acct in v ? v[acct] : v["*"]) ?? null : v ?? null;
}

/** What he is trying in one cell, else what is in force. */
export function trying(values: Record<string, Value>, draft: Draft, r: Row, acct: string): Num {
  const k = cellKey(r, acct);
  return k in draft ? draft[k] : valueOf(values, r.key, acct);
}

/** The draft with one cell typed; a value equal to the one in force is no longer a trial. */
export function typed(values: Record<string, Value>, draft: Draft, r: Row, acct: string, v: Num): Draft {
  const k = cellKey(r, acct), { [k]: _, ...rest } = draft;
  return v === valueOf(values, r.key, acct) ? rest : { ...rest, [k]: v };
}

/** Text in a cell as a limit: null when emptied (off), undefined when it isn't one. The hub refuses the same ones. */
export function readCell(s: string, r: Row): Num | undefined {
  const t = s.trim().replace(/%$/, "").trim();
  if (!t) return r.key === "bad:A14" ? undefined : null;
  if (!/^(\d+(\.\d*)?|\.\d+)$/.test(t)) return undefined;
  const n = Number(t);
  return n > 0 && n <= 100 && (r.unit !== "ids" || Number.isInteger(n)) ? n : undefined;
}

/** An A14 follows the share he is typing, unless it has a stop of its own. */
const byShare = (t: Each) => t.strategy === "A14" && t.by_share !== false && t.margin != null && t.margin > 0;

/** US$ this trade loses when it goes badly, with the A14 share he is typing: never less than it has lost already, nor more than it can lose. */
export const badOf = (t: Each, share: number): Num => (byShare(t) ? Math.min(Math.max((share / 100) * t.margin!, t.lost ?? 0), t.worst ?? Infinity) : t.bad);
const howOf = (t: Each, share: number) => (!byShare(t) || t.bad_how === "all it can lose" ? t.bad_how : (t.lost ?? 0) > (share / 100) * t.margin! ? "lost already" : `${share}% of its margin${t.lost === null ? "; its loss so far isn't known" : ""}`);

/** How much of one limit one account uses now, and which trades use it, largest first. A trade that offsets the others counts below zero. */
export function using(key: string, all: Each[], acct: string, nav: Num, share: number, held: BRow[] = []): Use {
  const mine = all.filter((t) => t.account === acct);
  if (key === "bad:A14") return { pct: null, parts: [], short: 0 };
  if (key === "ids:A14") {
    const n: Record<string, number> = {};
    for (const t of mine) if (t.strategy === "A14") n[t.underlying] = (n[t.underlying] ?? 0) + 1;
    const parts = Object.entries(n).map(([k, v]) => ({ id: k, name: k, pct: v })).sort((a, b) => b.pct - a.pct);
    return { pct: parts[0]?.pct ?? 0, parts, short: 0 };
  }
  if (!nav || !(nav > 0)) return { pct: null, parts: [], short: mine.length };
  const share_ = (usd: number) => (100 * usd) / nav;
  const sorted = (xs: Part[]) => xs.sort((a, b) => b.pct - a.pct);
  if (key === "budget") {      // everything held, not only trades; an A14 follows the share he is typing
    const by = new Map(mine.filter((t) => t.strategy === "A14").map((t) => [t.id, t])), rows = held.filter((r) => r.account === acct);
    const cost = (r: BRow) => { const t = by.get(r.id); return r.usd != null && t && (r.how.includes("% of its margin") || r.how === "lost already") ? badOf(t, share) : r.usd; };      // shares that cover its calls, or all it can lose: the hub's own figure
    const parts = sorted(rows.flatMap((r) => { const b = cost(r); return b == null ? [] : [{ id: r.id, name: r.name, pct: share_(b), how: r.how }]; }));
    return { pct: parts.length ? Math.max(0, parts.reduce((s, p) => s + p.pct, 0)) : rows.length ? null : 0, parts, short: rows.length - parts.length };
  }
  if (key === "stress" || key === "crash") {
    const cell = key === "stress" ? "day" : "crash", known = mine.filter((t) => t.moves);
    if (!known.length) return { pct: mine.length ? null : 0, parts: [], short: mine.length };
    const sum = (i: number) => known.reduce((s, t) => s + t.moves![cell][i], 0), i = sum(1) < sum(0) ? 1 : 0;
    return { pct: share_(Math.max(0, -sum(i))), side: i ? "rise" : "fall", short: mine.length - known.length, guessed: known.reduce((s, t) => s + t.guessed, 0),
      parts: sorted(known.map((t) => ({ id: t.id, name: t.name, pct: share_(-t.moves![cell][i]) }))) };
  }
  if (key === "trade") {
    const parts = sorted(mine.flatMap((t) => { const b = badOf(t, share); return b == null ? [] : [{ id: t.id, name: t.name, pct: share_(b), how: howOf(t, share) }]; }));
    return { pct: parts[0]?.pct ?? (mine.length ? null : 0), parts, short: mine.length - parts.length };
  }
  const of = key === "cap:total" ? mine : mine.filter((t) => t.strategy === (key === "cap:F49" ? "F49" : "A14"));
  const parts = sorted(of.flatMap((t) => (t.worst == null ? [] : [{ id: t.id, name: t.name, pct: share_(t.worst) }])));
  const open = of.some((t) => t.open_ended), one = key === "id:A14";
  return { pct: parts.length ? (one ? parts[0].pct : parts.reduce((s, p) => s + p.pct, 0)) : of.length ? null : 0, parts, short: of.length - parts.length, none: open };
}

export type State = "off" | "ok" | "near" | "over" | "unknown";
/** Where a use stands against a limit. Over is over even with a trade missing; inside needs every trade counted. A figure resting on
 *  stand-in volatilities is neither: the hub doesn't call it over, so this doesn't. */
export function stands(u: Use, limit: Num): State {
  if (limit == null) return "off";
  if ((u.guessed ?? 0) > 0) return "unknown";
  if (u.none || (u.pct != null && round1(u.pct) > limit)) return "over";
  if (u.pct == null || u.short > 0) return "unknown";
  return u.pct > 0.8 * limit ? "near" : "ok";
}
const round1 = (x: number) => Math.round(x * 10) / 10;

/** How many more trades like this one fit: null when the limit is off or it can't be known. */
export function moreLike(key: string, u: Use, p: Part, limit: Num): Num {
  if (limit == null || !["ok", "near"].includes(stands(u, limit)) || !(p.pct > 0) || u.pct == null) return null;
  if (key === "trade" || key === "id:A14") return null;       // a limit on size, not on how many
  return Math.floor((limit - u.pct) / p.pct + 1e-9);
}

/** The changed cells in reading order, each with when it would apply (the hub decides; this is the same rule). */
export function changes(values: Record<string, Value>, draft: Draft, accts: string[]): Change[] {
  // "Keep" sends everything he tried, so an account without a trade on this page is listed too (BUG-209)
  const all = [...new Set([...accts, ...Object.keys(draft).flatMap((k) => (k.includes("@") ? [k.slice(k.indexOf("@") + 1)] : []))])];
  return ROWS.flatMap((r) => (r.per ? all : [""]).flatMap((a) => {
    const k = cellKey(r, a);
    if (!(k in draft)) return [];
    const from = valueOf(values, r.key, a), to = draft[k];
    if (from === to) return [];
    const now = r.key === "bad:A14" ? (to ?? 0) > (from ?? 0) : to != null && (from == null || to < from);
    return [{ key: k, label: r.label, acct: r.per ? a : null, from, to, now }];
  }));
}

export type Change = { key: string; label: string; acct: string | null; from: Num; to: Num; now: boolean };
/** The number of A14 trades has 4 of its own when it is empty, and the share of a bad A14 28%: empty is the usual one there, not off. */
export const isOff = (c: Change) => c.to == null && !/^(ids|bad):/.test(c.key);
export const keepWords = (ch: Change[], one = "limit") => { const off = ch.filter(isOff).length, n = ch.length; return !n ? "Nothing to keep yet" : off === n ? (n === 1 ? `Switch this ${one} off` : `Switch these ${n} ${one}s off`) : `Keep ${n === 1 ? `this ${one}` : `these ${n} ${one}s`}${off ? `, ${off} switch${off === 1 ? "es" : ""} off` : ""}`; };
export const without = (d: Draft, key: string): Draft => Object.fromEntries(Object.entries(d).filter(([k]) => k !== key));

/** The main limits set to one preset in every account. */
export const preset = (values: Record<string, Value>, draft: Draft, accts: string[], v: readonly number[]): Draft =>
  MAIN.slice(0, v.length).reduce((d, r, i) => accts.reduce((x, a) => typed(values, x, r, a, v[i]), d), draft);

/** The old worst-case limits switched off in every account (the number of A14 trades stays). */
export const oldOff = (values: Record<string, Value>, draft: Draft, accts: string[]): Draft =>
  OLD.filter((r) => r.per).reduce((d, r) => accts.reduce((x, a) => typed(values, x, r, a, null), d), draft);
export const oldOn = (values: Record<string, Value>, draft: Draft, accts: string[]): boolean =>
  OLD.some((r) => r.per && accts.some((a) => trying(values, draft, r, a) != null));

/** A limit's own name for the log: "A bad day · MGN". */
export function sayKey(key: string): string {
  const [k, a] = key.split("@"), r = ROWS.find((x) => x.key === k);
  return `${r?.label ?? (k === "fall" ? "Fall from peak: stop and reassess" : k)}${a ? ` · ${a}` : r?.per ? " · every account" : ""}`;
}
