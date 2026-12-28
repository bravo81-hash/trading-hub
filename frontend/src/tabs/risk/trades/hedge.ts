// Exposure and hedge sums (C19, 25 Dec 2026), shared by the PC and the phone. No React here, so `npm test` runs it.
// A "slope" is US$ made or lost per 1% of the S&P; times 100 it is the US$ of S&P the book acts like.
export type Item = { id: string; name: string; account: string; underlying: string; beta: number; corr: number | null; soft?: string | null; pnl: number[]; slope: number[]; /** P&L `later_days` on */ later?: number[] };
export type Acct = { id: string; smsf: boolean; nav: number | null; excess: number | null };
export type Put = { strike: number; expiry: string; iv: number; iv_day?: string | null; iv_expiry?: string; cost: number; pnl: number[]; slope: number[]; later?: number[] };
export type Trend = { why?: string; on?: boolean; since?: string; avg?: number; line?: number; back?: number; px?: number; asof?: string; hist?: [string, number, number][] };
export type Curve = { why?: string; on?: boolean; term?: number; asof?: string | null; src?: string | null };
export type Exposure = {
  status: "ok" | "missing"; why?: string; moves: number[]; later_days?: number; spx: number | null; spy: number | null; items: Item[]; accounts: Acct[]; put: Put | null; put_why: string | null;
  margin: { MES: number; asof: string }; share_margin: number; skipped: { name: string; account: string; why: string; size?: boolean }[]; beta_guessed: string[]; triggers: { trend: Trend; curve: Curve }; level: { value: number; own: boolean };
};
export type Tool = "MES" | "ES" | "SPY" | "PUT" | "SH";
export const TOOL: Record<Tool, { label: string; one: string; many: string; tip: string }> = {
  MES: { label: "MES", one: "MES future", many: "MES futures", tip: "Micro E-mini S&P 500: $5 a point, a tenth of an ES. Trades nearly around the clock." },
  ES: { label: "ES", one: "ES future", many: "ES futures", tip: "E-mini S&P 500: $50 a point. Too big a step for a small book: use MES to get close." },
  SPY: { label: "SPY shares", one: "SPY share", many: "SPY shares", tip: "Selling SPY short needs a margin account, borrowed shares, and you pay its dividends." },
  PUT: { label: "SPY puts", one: "SPY put", many: "SPY puts", tip: "Costs money up front and can lose no more than that. It grows as the market falls, as your short puts do." },
  SH: { label: "SH shares", one: "$1,000 of SH", many: "× $1,000 of SH", tip: "A fund that moves against the S&P each day. You buy it, so no short selling. Over weeks it drifts from the exact opposite, so it suits a short hedge." },
};

const add = (rows: number[][], n: number) => Array.from({ length: n }, (_, j) => rows.reduce((s, r) => s + r[j], 0));
export const inView = <T extends { account: string }>(rows: T[], account: string) => rows.filter((r) => account === "All" || r.account === account);
export const book = (items: Item[], n: number) => ({ slope: add(items.map((i) => i.slope), n), pnl: add(items.map((i) => i.pnl), n), later: items.every((i) => i.later) ? add(items.map((i) => i.later!), n) : null });

/** Where a hedge for this view would sit: the account itself, or for all together the largest one that may sell short. */
export function placeOf(accounts: Acct[], account: string): Acct | null {
  if (account !== "All") return accounts.find((a) => a.id === account) ?? null;
  return [...accounts].sort((a, b) => Number(a.smsf) - Number(b.smsf) || (b.nav ?? 0) - (a.nav ?? 0))[0] ?? null;
}

/** What may be used there. An SMSF at IBKR is a cash account: nothing sold short, and no futures here. `long`: the book is long, so the hedge is short. */
export const toolsFor = (a: Acct | null, long: boolean): Tool[] => (a?.smsf ? (long ? ["PUT", "SH"] : ["SPY"]) : long ? ["MES", "ES", "SPY", "PUT"] : ["MES", "ES", "SPY"]);

export type Unit = { slope: number[]; pnl: number[]; later: number[] | null; value: number };
/** One unit of the hedge at every move: long the S&P when the book is short, else against it. Null with the prices missing. */
export function unit(d: Exposure, t: Tool, long: boolean): Unit | null {
  if (t === "PUT") return long && d.put ? { slope: d.put.slope, pnl: d.put.pnl, later: d.put.later ?? null, value: d.put.cost } : null;
  const spy = d.spy ?? (d.spx == null ? null : d.spx / 10);      // SPY sits within about 1% of a tenth of the index
  const value = t === "SH" ? 1000 : t === "SPY" ? spy : d.spx == null ? null : d.spx * (t === "ES" ? 50 : 5);
  if (value == null) return null;
  const per = (long ? -1 : 1) * value * 0.01;
  const pnl = d.moves.map((m) => m * per);
  return { slope: d.moves.map(() => per), pnl, later: pnl, value };
}

/** Units that take away `share` (0 to 1) of the exposure at move `j`. Whole units, the nearest. */
export const sizeFor = (slope: number, u: Unit | null, j: number, share: number): number => (!u || Math.abs(u.slope[j]) < 1e-6 ? 0 : Math.max(0, Math.round((-slope * share) / u.slope[j])));

export const withHedge = (b: { slope: number[]; pnl: number[]; later?: number[] | null }, u: Unit | null, n: number) => ({ later: b.later && (!u || u.later) ? b.later.map((v, j) => v + n * (u?.later?.[j] ?? 0)) : null, slope: b.slope.map((v, j) => v + n * (u?.slope[j] ?? 0)), pnl: b.pnl.map((v, j) => v + n * (u?.pnl[j] ?? 0)) });

/** How much of the exposure at move `j` the hedge takes away: 1 is all of it, over 1 turns the book round. Null when there is hardly any. */
export const cover = (slope: number, u: Unit | null, n: number, j: number): number | null => (!u || Math.abs(slope) < 1 ? null : (-n * u.slope[j]) / slope);

/** US$ it ties up there: futures and short shares a deposit, a put or a fund its price. */
export const needs = (d: Exposure, t: Tool, u: Unit, n: number, long: boolean): number =>
  t === "MES" ? n * d.margin.MES : t === "ES" ? n * 10 * d.margin.MES : t === "SPY" && long ? n * u.value * d.share_margin : n * u.value;

export type Check = { text: string; more?: string; stop?: boolean };
/** What to know before trusting a hedge size, the most serious first. `stop`: part of the book isn't in the figures, so the size is wrong. */
export function checks(d: Exposure, account: string, t: Tool, n: number, long: boolean): Check[] {
  const items = inView(d.items, account), left = inView(d.skipped, account), place = placeOf(d.accounts, account), u = unit(d, t, long), b = book(items, d.moves.length), out: Check[] = [];
  const names = (r: { name: string; account: string; why: string }[]) => r.map((s) => `${s.name} (${s.account}): ${s.why}`).join("\n"), j = d.moves.indexOf(0);
  const gone = left.filter((s) => s.size), other = left.filter((s) => !s.size), soft = items.filter((i) => i.soft), guessed = d.beta_guessed.filter((x) => items.some((i) => i.underlying === x));
  if (gone.length) out.push({ stop: true, text: `${gone.length} ${gone.length === 1 ? "holding has" : "holdings have"} no price and ${gone.length === 1 ? "is" : "are"} left out, so a size would be wrong`, more: names(gone) });
  if (n && u) {
    const need = needs(d, t, u, n, long), c = cover(b.slope[j], u, n, j);
    if (place && place.excess == null) out.push({ text: `Spare money in ${place.id} isn't known` });
    else if (place && need > place.excess!) out.push({ text: `Needs more than ${place.id} has spare` });
    if (c != null && c > 1.1) out.push({ text: `More than the book needs now: it turns you ${long ? "short" : "long"}` });
    if (place && account === "All") { const rest = [...new Set(items.map((i) => i.account))].filter((a) => a !== place.id); if (rest.length) out.push({ text: `Sits in ${place.id}: a gain there can't cover a loss in ${rest.join(" or ")}` }); }
    if (t === "PUT" && d.put) out.push({ text: "Put price is the model's, not a quote", more: `Volatility from the SPX options${d.put.iv_day ? ` recorded ${d.put.iv_day}` : ""}${d.put.iv_expiry ? `, expiry ${d.put.iv_expiry}` : ""}. Look at the bid and ask in TWS first.` });
  }
  if (soft.length) out.push({ text: `${soft.length} partly guessed`, more: soft.map((i) => `${i.name}: ${i.soft}`).join("\n") });
  if (guessed.length) out.push({ text: `Moves one for one with the S&P assumed for ${guessed.join(", ")}`, more: "No year of daily prices for them." });
  if (other.length) out.push({ text: `${other.length} not counted: ${other.map((s) => s.name).join(", ")}`, more: names(other) });
  return out;
}

/** How closely a name follows the S&P, so how far a hedge in it can be trusted. The steps are judgement. */
export const follows = (corr: number | null): "well" | "partly" | "hardly" | "unknown" => (corr == null ? "unknown" : Math.abs(corr) >= 0.7 ? "well" : Math.abs(corr) >= 0.4 ? "partly" : "hardly");
export type ByName = { u: string; v: number; corr: number | null; n: number };
/** Exposure at move `j` by ticker, biggest first; what doesn't fit goes in one last row. */
export function byName(items: Item[], j: number, most: number): ByName[] {
  const m = new Map<string, ByName>();
  for (const i of items) { const r = m.get(i.underlying) ?? { u: i.underlying, v: 0, corr: i.corr, n: 0 }; r.v += i.slope[j]; r.n++; m.set(i.underlying, r); }
  const all = [...m.values()].sort((a, b) => Math.abs(b.v) - Math.abs(a.v));
  if (all.length <= most) return all;
  const rest = all.slice(most - 1);
  return [...all.slice(0, most - 1), { u: `${rest.length} others`, v: rest.reduce((s, r) => s + r.v, 0), corr: null, n: rest.reduce((s, r) => s + r.n, 0) }];
}

/** The quarterly future to use on a day (YYYY-MM-DD): the front one, or the next in the week it expires. */
export function quarter(today: string): string {
  const [y0, m0, d0] = today.split("-").map(Number), t = Date.UTC(y0, m0 - 1, d0);
  for (let k = 0; ; k++) {
    const y = y0 + Math.floor((m0 - 1 + k) / 12), m = (m0 - 1 + k) % 12;
    if (m % 3 !== 2) continue;
    const third = 15 + ((5 - new Date(Date.UTC(y, m, 15)).getUTCDay() + 7) % 7);
    if (Date.UTC(y, m, third) - t > 7 * 86_400_000) return `${["MAR", "JUN", "SEP", "DEC"][(m - 2) / 3]} ${y}`;
  }
}

/** The order as he would type it in TWS, the same as Send to Stage makes. */
export function order(d: Exposure, t: Tool, n: number, long: boolean, today: string): string {
  if (t === "PUT") { const [y, m, dd] = (d.put?.expiry ?? "--").split("-"); return `BUY ${n} SPY ${Number(dd)} ${["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"][Number(m) - 1]} ${y} ${d.put?.strike} PUT (model about ${((d.put?.cost ?? 0) / 100).toFixed(2)} each, check the quote)`; }
  if (t === "SH") return `BUY $${(n * 1000).toLocaleString("en-US")} of SH`;
  return `${long ? "SELL" : "BUY"} ${n} ${t}${t === "SPY" ? "" : ` ${quarter(today)}`}`;
}
