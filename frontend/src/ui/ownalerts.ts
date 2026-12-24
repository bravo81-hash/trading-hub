// His own alerts (N17, 24 Dec 2026): the shape api/own_alerts.py sends, where a condition stands on its line, and the odds of a price being
// touched. Shared by the PC and the phone. No React here: tests/ownalerts.test.ts.
export type Kind = "price" | "pnl" | "delta" | "leg" | "dte" | "date" | "time";
export type LegRef = { expiry: string; strike: number; right: "C" | "P" };
export type Clause = { kind: Kind; op?: "above" | "below"; value: number | string; leg?: LegRef };
export type CondRow = Clause & { say: string; state: "yes" | "no" | "missing"; text: string; now?: number | string | null };
export type Mark = { price: number; label: string; kind: "short" | "long" | "be" };
export type PlanLeg = LegRef & { qty: number };
export type Planned = { name: string; lots: number; legs: PlanLeg[]; changed?: boolean };
export type OwnAlert = {
  id: number; symbol: string; account: string | null; trade: string | null; trade_name: string | null; gone: boolean; clauses: Clause[]; say: string; rows: CondRow[]; hold: number; any_time: boolean; note: string | null;
  status: "on" | "off" | "met" | "done"; since: string | null; met_at: string | null; met: string[] | null; plan: Planned | null; spot: number | null; iv: number | null; marks: Mark[];
};
export type OwnAlerts = { status: "ok"; alerts: OwnAlert[]; demo: boolean; today: string; session: boolean; look: { last_look: string | null; why: string | null }; phone: { state: "on" | "off" | "none" | "muted"; from: string; to: string }; saved?: number };

export const KIND: Record<Kind, { label: string; icon: string; tone: string }> = {
  price: { label: "Price", icon: "$", tone: "--blue" }, pnl: { label: "Trade P&L", icon: "±", tone: "--green" }, delta: { label: "Trade delta", icon: "Δ", tone: "--violet" }, leg: { label: "An option's delta", icon: "δ", tone: "--violet" },
  dte: { label: "Days left", icon: "◷", tone: "--amber" }, date: { label: "Date", icon: "▦", tone: "--amber" }, time: { label: "Time, New York", icon: "◔", tone: "--teal" } };

const mins = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
/** Where a condition stands: the ends of its line, the value it waits for, the value now, and on which side it is true. */
export type Rail = { lo: number; hi: number; line: number; now: number | null; side: "below" | "above"; at: (v: number) => number };
export function railOf(c: Clause, now: number | string | null | undefined, near: number[] = []): Rail {
  const side = c.kind === "dte" ? "below" : c.kind === "date" || c.kind === "time" ? "above" : c.op ?? "below";
  const build = (lo: number, hi: number, line: number, n: number | null): Rail => ({ lo, hi, line, now: n, side, at: (v) => Math.min(1, Math.max(0, (v - lo) / (hi - lo || 1))) });
  if (c.kind === "time") { const t = mins(String(c.value)), n = typeof now === "string" ? mins(now) : null; return build(Math.min(570, t - 30), Math.max(960, t + 30), t, n); }
  // a date's own value is a day: `now` is how many days are left to it
  if (c.kind === "date") { const left = typeof now === "number" ? now : 0; return build(0, Math.max(left * 1.25, 2), Math.max(left, 0), 0); }
  const line = Number(c.value), n = typeof now === "number" && Number.isFinite(now) ? now : null;
  if (c.kind === "dte") return build(0, Math.max(line, n ?? 0, 1) * 1.15, line, n);
  if (c.kind === "leg") return build(0, Math.min(100, Math.max(line, n ?? 0, 10) * 1.4), line, n);
  const all = [line, ...(n == null ? [] : [n]), ...(c.kind === "price" ? [] : [0])];
  let lo = Math.min(...all), hi = Math.max(...all);
  const room = Math.max(hi - lo, Math.abs(line) * (c.kind === "price" ? 0.02 : 0.25), 1e-6);
  for (const m of near) if (m > lo - 1.5 * room && m < hi + 1.5 * room) { lo = Math.min(lo, m); hi = Math.max(hi, m); }     // strikes close by are worth seeing, far ones would squash the line
  const pad = 0.14 * Math.max(hi - lo, room);
  return build(lo - pad, hi + pad, line, n);
}

/** How far a price or a number still has to go, in words; null when it is true or not known. */
export function away(c: Clause, now: number | string | null | undefined): string | null {
  if (typeof now !== "number" || typeof c.value !== "number") return null;
  const up = c.kind !== "dte" && c.op === "above", gap = up ? c.value - now : now - c.value;
  if (gap < 0 || (gap === 0 && c.kind === "dte")) return null;
  if (c.kind === "price") return `${((100 * gap) / now).toFixed(gap / now < 0.1 ? 1 : 0)}% away`;
  if (c.kind === "pnl") return `$${Math.round(gap).toLocaleString("en-US")} away`;
  if (c.kind === "dte") return `in ${Math.round(gap)} day${Math.round(gap) === 1 ? "" : "s"}`;
  return `${gap < 10 ? +gap.toFixed(1) : Math.round(gap)} away`;
}

function cdf(x: number): number {
  const t = 1 / (1 + 0.2316419 * Math.abs(x)), d = 0.3989423 * Math.exp((-x * x) / 2);
  const p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))));
  return x > 0 ? 1 - p : p;
}
/** The chance a price touches a level at least once within some days, from the options' own volatility. A model's estimate: no trend, one volatility. */
export function touch(spot: number | null | undefined, level: number, iv: number | null | undefined, days: number): number | null {
  if (!spot || !iv || !(level > 0) || days <= 0) return null;
  return Math.min(1, 2 * cdf(-Math.abs(Math.log(level / spot)) / (iv * Math.sqrt(days / 365))));
}
/** "about 1 in 3", "about 70%": a chance as people say it. */
export function chance(p: number): string {
  if (p < 0.01) return "less than 1 in 100";
  if (p < 0.4) return `about 1 in ${Math.round(1 / p)}`;
  return `about ${Math.round(20 * p) * 5}%`;
}

/** Whether it waits, has started counting, came true, and in which colour. */
export function standing(a: Pick<OwnAlert, "status" | "gone" | "since" | "rows" | "hold">): { tone: "g" | "a" | "r" | "b" | "n"; text: string; tip: string } {
  if (a.status === "met") return { tone: "r", text: "Came true", tip: "Look at it, then put it away or watch it again" };
  if (a.status === "done") return { tone: "n", text: "Done", tip: "Put away" };
  if (a.gone) return { tone: "n", text: "Trade closed", tip: "The trade isn't open any more, so nothing is watched" };
  if (a.status === "off") return { tone: "n", text: "Paused", tip: "Not watched until you turn it on" };
  if (a.since) return { tone: "a", text: "Counting", tip: `Everything is true. It tells you after ${a.hold} minutes of that` };
  const blind = a.rows.find((r) => r.state === "missing");
  if (blind) return { tone: "a", text: "Can't see", tip: `${blind.say}: ${blind.text}` };
  return { tone: "b", text: "Watching", tip: "Looked at once a minute in the US session" };
}

/** The first conditions worth offering for a trade: its short strike nearest to the price, else a price 2% away. */
export function firstClause(spot: number | null, marks: Mark[]): Clause {
  const s = spot ?? 100, k = marks.filter((m) => m.kind === "short").sort((a, b) => Math.abs(a.price - s) - Math.abs(b.price - s))[0];
  const v = k?.price ?? Number((s * 0.98).toFixed(s < 1000 ? 2 : 0));
  return { kind: "price", op: v <= s ? "below" : "above", value: v };
}
/** A new condition of a kind, set a little beyond where it is now. */
export function fresh(kind: Kind, v: { spot: number | null; pnl: number | null; delta: number | null; dte: number | null; today: string; leg?: LegRef & { delta: number | null } }): Clause {
  const r = (x: number) => (Math.abs(x) >= 100 ? Math.round(x / 10) * 10 : Math.round(x));
  if (kind === "price") return firstClause(v.spot, []);
  if (kind === "pnl") return { kind, op: "below", value: r((v.pnl ?? 0) - Math.max(100, 0.25 * Math.abs(v.pnl ?? 0))) };
  if (kind === "delta") return { kind, op: "above", value: r((v.delta ?? 0) + Math.max(5, 0.25 * Math.abs(v.delta ?? 0))) };
  if (kind === "leg") return { kind, op: "above", value: Math.min(95, Math.round((v.leg?.delta ?? 20) + 10)), leg: v.leg && { expiry: v.leg.expiry, strike: v.leg.strike, right: v.leg.right } };
  if (kind === "dte") return { kind, value: Math.min(21, Math.max(0, (v.dte ?? 30) - 1)) };
  if (kind === "date") return { kind, value: new Date(Date.parse(v.today) + 7 * 86_400_000).toISOString().slice(0, 10) };
  return { kind, value: "15:00" };
}

/** Is it true now? The same rule as own_alerts/rules.judge, for the form before it is saved. */
export function holds(c: Clause, now: number | string | null | undefined): boolean | null {
  if (now == null) return null;
  if (c.kind === "date") return Number(now) <= 0;
  if (c.kind === "time") return String(now) >= String(c.value);
  if (c.kind === "dte") return Number(now) <= Number(c.value);
  return c.op === "above" ? Number(now) > Number(c.value) : Number(now) < Number(c.value);
}
