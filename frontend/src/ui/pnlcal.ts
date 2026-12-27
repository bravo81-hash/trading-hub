// The P&L calendar's sums, one copy for the PC and the phone (B11). Input is `calendar` of GET /api/pnl
// (backend pnl/history.calendar). A day the hub has no reading for is "missing", never 0.
export type Rec = { p?: number | null; n?: number | null; b?: number | null; f?: number | null; s?: string | null;
  /** The P&L runs from IBKR's statement to the hub's own reading: the two can differ by thousands. */ x?: number };
export type CalDay = { d: string; spx?: number | null; /** the S&P's close */ c?: number | null; a: Record<string, Rec>; t?: Record<string, [string, number | null][]> };
export type Cal = { today: string; currency: Record<string, string>; closed: string[]; days: CalDay[];
  /** Today while its session runs; the last day of IBKR's statement; when the PC read the accounts (phone only). */
  live?: string | null; statement?: string | null; at?: string | null };
export type Cell = {
  d: string; state: "day" | "first" | "closed" | "future" | "waiting" | "missing" | "before" | "out";
  p: number | null; pct: number | null; spx: number | null; partial: string[]; since: string | null; flow: number | null;
  /** Part of it is the gap between IBKR's statement and the hub's own reading (Rec.x), so it is no single day's record either. */ two: boolean;
};
export type Week = { cells: Cell[]; p: number | null; pct: number | null; partial: boolean };
export type Month = {
  key: string; weeks: Week[]; p: number | null; pct: number | null; up: number; down: number; best: Cell | null; worst: Cell | null;
  spx: { v: number; to: string } | null; missing: number; partial: boolean; /** a day of it is `two` */ two: boolean;
  /** P&L of readings dated on a weekend: in the sums, but there is no cell for them. */
  weekend: number | null;
};

const ok = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);
const total = (xs: (number | null | undefined)[]) => { const v = xs.filter(ok); return v.length ? v.reduce((a, b) => a + b, 0) : null; };
/** The date `n` days later. Dates are US trading dates: no time zone is involved. */
export const plus = (d: string, n: number) => new Date(Date.parse(d + "T00:00:00Z") + n * 864e5).toISOString().slice(0, 10);
const dow = (d: string) => (new Date(d + "T00:00:00Z").getUTCDay() + 6) % 7;   // Monday = 0
export const shift = (m: string, n: number) => { const i = +m.slice(0, 4) * 12 + +m.slice(5, 7) - 1 + n; return `${Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}`; };

export const accountsOf = (c: Cal): string[] => [...new Set(c.days.flatMap((x) => Object.keys(x.a)))].sort();
/** Accounts in two currencies can't be added up. */
export const mixed = (c: Cal, accts: string[]): boolean => new Set(accts.map((a) => c.currency[a]).filter(Boolean)).size > 1;

/** Accounts that should have a P&L on `d` and have none, so the day's sum leaves them out. */
function lacking(c: Cal, accts: string[], rec: CalDay | undefined, d: string): string[] {
  const end = c.days[c.days.length - 1]?.d ?? d;
  return accts.filter((a) => {
    if (ok(rec?.a[a]?.p)) return false;
    const own = c.days.filter((x) => x.a[a]);
    if (!own.length || own[0].d > d) return false;
    const last = own[own.length - 1].d;
    return d <= last || last >= plus(end, -7);   // an account closed long ago is not missing
  });
}

export function cellOf(c: Cal, accts: string[], d: string, byDay: Map<string, CalDay>): Cell {
  const rec = byDay.get(d), rs = accts.map((a) => rec?.a[a]).filter((r): r is Rec => !!r), known = rs.filter((r) => ok(r.p));
  const p = total(known.map((r) => r.p)), base = known.every((r) => ok(r.b)) ? total(known.map((r) => r.b)) : null;
  const starts = c.days.find((x) => accts.some((a) => x.a[a]))?.d;
  const state: Cell["state"] = c.closed.includes(d) ? "closed" : known.length ? "day" : rs.length ? "first" : d > c.today ? "future"
    : !starts || d < starts ? "before" : d === c.today ? "waiting" : "missing";
  return {
    d, state, p, pct: p != null && base && base > 0 ? (100 * p) / base : null, spx: rec?.spx ?? null, partial: known.length ? lacking(c, accts, rec, d) : [],
    since: known.map((r) => r.s).filter((s): s is string => !!s).sort()[0] ?? null, flow: total(rs.map((r) => r.f)) || null, two: known.some((r) => !!r.x),
  };
}

/** P&L of the cells as a share of what each account held before the first of them. */
function share(cells: Cell[], accts: string[], byDay: Map<string, CalDay>, p: number | null): number | null {
  if (p == null) return null;
  const base = total(accts.map((a) => { const x = cells.map((q) => byDay.get(q.d)?.a[a]).find((r) => ok(r?.p)); return x?.b; }));
  return base && base > 0 ? (100 * p) / base : null;
}

export function monthOf(c: Cal, accts: string[], key: string): Month {
  const byDay = new Map(c.days.map((x) => [x.d, x])), weeks: Week[] = [], all: Cell[] = [];
  const next = shift(key, 1) + "-01";
  for (let mon = plus(`${key}-01`, -dow(`${key}-01`)); mon < next; mon = plus(mon, 7)) {
    const seven = Array.from({ length: 7 }, (_, i) => plus(mon, i)).map((d): Cell => (d.slice(0, 7) === key ? cellOf(c, accts, d, byDay)
      : { d, state: "out", p: null, pct: null, spx: null, partial: [], since: null, flow: null, two: false }));
    const inside = seven.filter((x) => x.state !== "out");
    if (!inside.some((x) => dow(x.d) < 5)) { if (inside.length) all.push(...inside.filter((x) => x.p != null)); continue; }
    const p = total(inside.map((x) => x.p));   // a reading dated on a weekend still counts in its week
    weeks.push({ cells: seven.slice(0, 5), p, pct: share(inside, accts, byDay, p), partial: inside.some((x) => x.partial.length > 0) });
    all.push(...inside);
  }
  const days = all.filter((x) => x.p != null), p = total(days.map((x) => x.p)), work = all.filter((x) => dow(x.d) < 5);
  // today is no result while its session runs. IBKR's statement has a net value on a holiday too: it counts in the sums, but it is no trading day (BUG-136)
  const traded = days.filter((x) => x.state !== "closed" && dow(x.d) < 5 && x.d !== c.live), one = traded.filter((x) => !x.since && !x.two);   // a figure over several days or from two sources is no single day's record
  const sorted = [...one].sort((a, b) => a.p! - b.p!);
  return {
    key, weeks, p, pct: share(days, accts, byDay, p), up: traded.filter((x) => x.p! > 0).length, down: traded.filter((x) => x.p! < 0).length,
    best: sorted.length && sorted[sorted.length - 1].p! > 0 ? sorted[sorted.length - 1] : null, worst: sorted.length && sorted[0].p! < 0 ? sorted[0] : null,
    spx: index(work, byDay), missing: work.filter((x) => x.state === "missing").length, partial: days.some((x) => x.partial.length > 0), two: days.some((x) => x.two),
    weekend: total(days.filter((x) => dow(x.d) > 4).map((x) => x.p)),
  };
}

/** The S&P over the same days, up to the last one its close is known for: from the close before the first of them, so a missing one in between takes
 * nothing away. A copy from an older hub has no closes: there the days are chained, and null when one is missing.
 * A day after an uncaptured one carries the move of both, as its P&L does. */
function index(work: Cell[], byDay: Map<string, CalDay>): Month["spx"] {
  const open = work.filter((x) => x.state === "day");     // from the first day with a P&L: the day a reading began has none
  const c = (x: Cell) => byDay.get(x.d)?.c, first = open[0];
  const last = [...open].reverse().find((x) => ok(c(x)));
  if (last && ok(c(first)) && ok(first.spx)) return { v: 100 * ((c(last)! / c(first)!) * (1 + first.spx! / 100) - 1), to: last.d };
  while (open.length && !ok(open[open.length - 1].spx)) open.pop();
  if (!open.length || open.some((x) => !ok(x.spx))) return null;
  return { v: 100 * (open.reduce((m, x) => m * (1 + x.spx! / 100), 1) - 1), to: open[open.length - 1].d };
}

/** Months with a reading, oldest first, always up to the current one. */
export function monthKeys(c: Cal): string[] {
  const out: string[] = [];
  for (let m = (c.days[0]?.d ?? c.today).slice(0, 7); m <= c.today.slice(0, 7); m = shift(m, 1)) out.push(m);
  return out;
}

/** The day size (% of net value) that gets the full colour: nine days in ten of the last year are smaller, so one wild day doesn't grey out the rest. */
export function fullColour(c: Cal, accts: string[]): number {
  const byDay = new Map(c.days.map((x) => [x.d, x]));
  const xs = c.days.slice(-252).map((x) => cellOf(c, accts, x.d, byDay)).filter((x) => x.state === "day" && x.pct != null && !x.since && !x.two).map((x) => Math.abs(x.pct!)).sort((a, b) => a - b);
  return Math.max(0.1, xs[Math.floor(xs.length * 0.9)] ?? 0.1);
}

/** 0 to 1, how strong a cell's colour is. A day that moved at all is never without one. */
export const strength = (pct: number | null, full: number): number => (pct == null ? 0.35 : pct === 0 ? 0 : Math.min(1, Math.max(0.12, Math.abs(pct) / full)));

export type Moved = { rows: { s: string; p: number | null }[]; rest: number | null };
/** What moved the day, biggest first. `rest` is the day's P&L these tickers don't explain; null when that can't be said. */
export function moved(day: CalDay | undefined, accts: string[], p: number | null, most = 8): Moved | null {
  const lists = accts.map((a) => day?.t?.[a]).filter((x): x is [string, number | null][] => !!x);
  if (!lists.length) return null;
  const by = new Map<string, number | null>();
  for (const [s, v] of lists.flat()) { const was = by.get(s); by.set(s, was === null || v == null ? null : (was ?? 0) + v); }
  const rows = [...by].map(([s, v]) => ({ s, p: v })).sort((a, b) => (a.p == null ? -1 : b.p == null ? 1 : Math.abs(b.p) - Math.abs(a.p))).slice(0, most);
  const whole = accts.every((a) => !ok(day?.a[a]?.p) || day?.t?.[a]) && [...by.values()].every((v) => v != null);
  return { rows, rest: whole && p != null ? p - rows.reduce((x, r) => x + r.p!, 0) : null };
}

/** The day to open on: the last one of the month with a figure. */
export const lastDay = (m: Month): string | null => m.weeks.flatMap((w) => w.cells).filter((x) => x.p != null && x.state !== "closed").pop()?.d ?? null;

export const SAYS: Record<Cell["state"], string> = {
  day: "", first: "First reading: nothing earlier to compare with", closed: "US market closed", future: "", waiting: "Not read yet today",
  missing: "Not captured. The next day's figure includes it", before: "Before the hub's history", out: "",
};

/** What a cell that isn't an ordinary day says when it is opened. */
export const says = (x: Cell): string => (x.state === "closed" && x.p != null ? "US market closed. The net value in IBKR's statement still moved, by currency or interest for example" : SAYS[x.state]);
