// Trade plan (24 Dec 2026): the shape api/plan.py sends, and where things go on the timeline and the money line. No React here.
export type State = "fired" | "soon" | "ok" | "missing" | "info";
export type Kind = "target" | "stop" | "close" | "market" | "time" | "chart" | "none" | "decide" | "adjust" | "roll" | "event" | "pace";
export type Rule = { id: string; kind: Kind; title: string; do: string; tag: string; hard: boolean; usd: number | null; price: number | null; date: string | null; start?: string | null; ratio: number | null; event?: string;
  at?: { dn: number | null; up: number | null }; close_at?: { side: "buy" | "sell"; price: number }; state?: State; now?: string; near?: number | null };
export type Mark = { date: string; kind: "enter" | "time" | "roll" | "event" | "macro" | "expiry"; label: string; hard: boolean; start?: string | null; event?: string | null; rule?: string };
export type Price = { price: number; kind: "spot" | "short" | "long" | "breakeven" | "chart" | "target" | "stop"; label: string };
export type Odds = { target: number | null; stop: number | null; left_out?: string[]; iv?: number; iv_far?: boolean; time_win: number; time_loss: number; win: number; days: number; avg: number; avg_win: number | null; avg_loss: number | null; end: string };
export type Own = { target_usd?: number | null; stop_usd?: number | null; time_dte?: number | null };
export type Plan = {
  ticker: string; name: string; key: string; basis: "card" | "general"; index: boolean; enter: { id: string; label: string; text: string }[]; manage: Rule[]; exits: Rule[]; marks: Mark[]; prices: Price[];
  entered: string; today: string; first: string; last: string; dte: number; cost: number | null; lots: number; margin: number | null; max_gain: number | null; max_loss: number | null; known: boolean; spot: number | null;
  legs: { qty: number; strike: number; right: string; expiry: string; price: number | null }[]; odds?: Odds | null; why_no_prices?: string | null; own: Own & Record<string, number>;
  next?: { date: string; days: number; label: string; kind: string } | null; saved?: { created: string; why: string | null; own: Own; entry: { target: number | null; stop: number | null; time: string | null; max_loss: number | null; spot: number | null } | null } | null;
};

export const TONE: Record<State, string> = { fired: "--red", soon: "--amber", ok: "--green", missing: "--dim", info: "--dim" };
export const ICON: Record<string, string> = { target: "◎", stop: "■", close: "▼", market: "≈", time: "◷", chart: "╱", none: "○", decide: "◆", adjust: "⇄", roll: "↻", event: "!", pace: "…", enter: "▶", macro: "·", expiry: "✕" };

/** A simulated share in words, to the nearest 5%: 2,000 random paths at today's volatility don't know it better. Null: the plan has no such exit. */
export const about = (v: number | null): string => (v == null ? "none" : v < 0.025 ? (v > 0 ? "under 5%" : "0%") : v > 0.975 ? "over 95%" : `${5 * Math.round(20 * v)}%`);
/** What the simulation didn't act on, or null. */
export const leftOut = (o: Odds): string | null => {
  const xs = [...(o.left_out?.length ? [`Not in it: ${o.left_out.join(", ")}`] : []), ...(o.iv_far ? ["the volatility comes from a strike far from the price, so the paths may be too wild"] : [])];
  return xs.length ? `${xs.join("; ")}.` : null;
};

export const days = (a: string, b: string) => Math.round((Date.parse(`${b}T12:00:00Z`) - Date.parse(`${a}T12:00:00Z`)) / 86_400_000);

/** The dates the timeline runs between. A long call months behind the short one would squeeze everything else into a corner: then the
 *  line ends a little after the first expiry and the long leg is named at its end. */
export function span(p: Pick<Plan, "entered" | "first" | "last">): { from: string; to: string; cut: boolean } {
  const cut = days(p.first, p.last) > 1.2 * Math.max(days(p.entered, p.first), 20);
  return { from: p.entered, to: cut ? p.first : p.last, cut };
}

export type Placed = Mark & { x: number; lane: number; dx: number };
/** Each mark's place on a line `width` px wide, with a lane for its label so no two overlap. Hard dates get their place first; a label that
 *  finds none keeps only its dot (lane -1). `dx`: how far the label is moved so it stays inside. */
export function place(marks: Mark[], from: string, to: string, width: number, lanes = 3, label = (m: Mark) => 48 + 6.4 * m.label.length): Placed[] {
  const whole = Math.max(days(from, to), 1), seen = marks.filter((m) => m.date >= from && m.date <= to).map((m) => ({ ...m, x: days(from, m.date) / whole, lane: -1, dx: 0 }));
  const taken: [number, number][][] = Array.from({ length: lanes }, () => []);
  const order = (m: Mark) => (m.hard ? 0 : m.kind === "roll" ? 1 : m.kind === "expiry" ? 2 : m.kind === "enter" ? 3 : m.kind === "event" ? 4 : 5);
  for (const m of [...seen].sort((a, b) => order(a) - order(b) || a.x - b.x)) {
    const w = label(m), mid = Math.min(Math.max(m.x * width, w / 2), width - w / 2), a = mid - w / 2, b = mid + w / 2;
    const lane = taken.findIndex((t) => t.every(([c, d]) => b < c || a > d));
    if (lane >= 0) { taken[lane].push([a, b]); m.lane = lane; m.dx = mid - m.x * width; }
  }
  return seen;
}

/** The ends of the money line and where each amount sits on it (0 to 1): zero in the middle, the stop (or the most it can lose) on the
 *  left, the target on the right. Each side has its own scale, so "half way to the target" looks like half way. */
export function moneyLine(p: Plan, pnl: number | null): { lo: number; hi: number; at: (v: number) => number; stop: number | null; target: number | null; decide: number | null } | null {
  const usd = (k: Kind) => [...p.exits, ...p.manage].find((r) => r.kind === k)?.usd ?? null;
  const stop = usd("stop"), target = usd("target"), decide = usd("decide");
  const lo = stop ?? p.max_loss ?? NaN, hi = target ?? p.max_gain ?? NaN;
  if (!(lo < 0) || !(hi > 0) || !Number.isFinite(lo) || !Number.isFinite(hi)) return null;
  return { lo, hi, stop, target, decide, at: (v) => (v >= 0 ? 0.5 + 0.5 * Math.min(v / hi, 1) : 0.5 - 0.5 * Math.min(v / lo, 1)) };
}

/** Prices worth a label, nearest to the price first, so the ladder never fills with twins: two within `gap` (a share of the price) are one. */
export function ladder(p: Plan, most: number, gap = 0.004): Price[] {
  if (p.spot == null) return [];
  const rank = { spot: 0, stop: 1, target: 1, short: 2, chart: 3, long: 4, breakeven: 5 }, out: Price[] = [];
  for (const x of [...p.prices].sort((a, b) => rank[a.kind] - rank[b.kind] || Math.abs(a.price - p.spot!) - Math.abs(b.price - p.spot!)))
    if (out.length < most && out.every((y) => Math.abs(y.price - x.price) > gap * p.spot!)) out.push(x);
  return out.sort((a, b) => b.price - a.price);
}

/** What he typed into the three boxes; an empty box is the hub's own value again. An error is words to show. */
export function readOwn(v: { target: string; stop: string; time: string }): Own | string {
  const n = (s: string) => (s.trim() === "" ? null : Number(s.replace(/[$,−-]/g, "")));
  const t = n(v.target), s = n(v.stop), d = n(v.time);
  if (t != null && !(t > 0)) return "The target is a profit above $0";
  if (s != null && !(s > 0)) return "The stop is a loss above $0";
  if (d != null && !(d >= 0 && Number.isInteger(d))) return "Days to expiry is a whole number";
  return { ...(t != null && { target_usd: t }), ...(s != null && { stop_usd: s }), ...(d != null && { time_dte: d }) };
}

/** Legs as the hub's routes read them: size, contract, nothing else. */
export const sentLegs = <L extends { qty: number; strike: number; right: string; expiry: string; tradingClass?: string }>(legs: L[]) => legs.map((l) => ({ qty: l.qty, strike: l.strike, right: l.right, expiry: l.expiry, tradingClass: l.tradingClass }));

export type Slim = Pick<Rule, "id" | "kind" | "title" | "do" | "hard" | "usd" | "price" | "date" | "start" | "ratio" | "state" | "now" | "near" | "event">;
export type Row = {
  id: string; name: string; account: string; underlying: string; strategy: string | null; shape: string; expiry: string; expiries: string[]; dte: number; pnl: number | null; why_no_pnl: string | null; do: { tone: "g" | "a" | "r" | "n" | "b"; label: string; why: string; rank: number };
  why_no_plan?: string; plan: { basis: string; name: string; marks: Mark[]; next: Plan["next"]; entered: string; first: string; last: string; saved: boolean; max_loss: number | null; rules: Slim[] } | null };
export type All = { status: string; why?: string; today: string; days: string[]; macro: { date: string; title: string }[]; trades: Row[]; demo: boolean };
