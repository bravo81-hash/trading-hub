// The Greeks drawn under a risk graph (C18, 24 Dec 2026, an idea from OptionNet Explorer), and since 26 Dec 2026 (C20) the second degree
// ones and weighted vega: what is asked, and how it is said. No React here.
import type { TradeGraph } from "./data";

export type GreekId = "delta" | "gamma" | "theta" | "vega" | "vanna" | "charm" | "vomma";
/** What the hub sends for each date. The ones with a w are per point of 30-day volatility, each expiry by its own weight. */
export type LineKey = GreekId | "wvega" | "wvanna" | "wvomma";
export type GreekLine = { days: number } & Record<LineKey, number[]>;
export type Show = "off" | GreekId | "first" | "second";
type About = { id: GreekId; label: string; short: string; per: string; say: string; /** The same Greek in points of 30-day volatility. */ w?: "wvega" | "wvanna" | "wvomma" };
export const GREEKS: About[] = [
  { id: "delta", label: "Delta", short: "Δ", per: "$ per point", say: "What one point up makes or costs at that price. Where it crosses zero, the direction it wants changes." },
  { id: "gamma", label: "Gamma", short: "Γ", per: "$ per point, per point", say: "How fast delta changes. Below zero, a move either way works against you, faster and faster." },
  { id: "theta", label: "Theta", short: "Θ", per: "$ per day", say: "What one day passing earns or costs at that price." },
  { id: "vega", label: "Vega", short: "V", per: "$ per volatility point", say: "What one point more implied volatility makes or costs at that price.", w: "wvega" },
  { id: "vanna", label: "Vanna", short: "Vanna", per: "delta per volatility point", say: "How much delta changes when volatility rises one point. It tells you which way you lean after a volatility jump.", w: "wvanna" },
  { id: "charm", label: "Charm", short: "Charm", per: "delta per day", say: "How much delta changes by tomorrow if the price stays put. It tells you the lean you wake up with." },
  { id: "vomma", label: "Vomma", short: "Vomma", per: "vega per volatility point", say: "How much vega changes when volatility rises one point. Below zero, each further point of volatility hurts more.", w: "wvomma" },
];
export const FIRST: GreekId[] = ["delta", "gamma", "theta", "vega"], SECOND: GreekId[] = ["vega", "vanna", "charm", "vomma"];
export const greekOf = (id: GreekId) => GREEKS.find((g) => g.id === id)!;
export const WEIGHTED = "Weighted vega: volatility does not move by the same amount in every expiry. Near ones jump, far ones barely follow. So each option's vega counts for its expiry's weight before they are added up, and the figure is $ per point of 30-day volatility. The weight is √(30 ÷ days left), Ron Bertino's rule. Under 30 days that rule gives too much, so there it is the cube root, which fits the hub's own 51 recorded days (SPX, October to December 2026). A rule of thumb, not a forecast.";

/** Which of the hub's lines a pane draws. */
export const lineKey = (id: GreekId, weighted: boolean): LineKey => (weighted && greekOf(id).w) || id;
export const greekName = (id: GreekId, weighted: boolean) => (weighted && greekOf(id).w ? `Weighted ${greekOf(id).label.toLowerCase()}` : greekOf(id).label);
export const perOf = (id: GreekId, weighted: boolean) => { const g = greekOf(id); return weighted && g.w ? g.per.replace("volatility point", "point of 30-day volatility") : g.per; };
/** Options without a volatility from TWS: the hub took their expiry's average, or 20%. */
export const guessedOf = (legs: { iv_src?: string | null }[]) => legs.filter((l) => l.iv_src === "expiry average" || l.iv_src === "default 20%").length;
export const idsOf = (s: Show): GreekId[] => (s === "off" ? [] : s === "first" ? FIRST : s === "second" ? SECOND : [s]);
/** His choice as it was kept, `first` when he never made one. "all" is what the four were called before. */
export const showOf = (kept: string | null): Show => (kept === "all" ? "first" : kept === "off" || kept === "second" || GREEKS.some((g) => g.id === kept) ? (kept as Show) : "first");

/** What the hub needs to draw them: the legs with the volatility the graph itself used, the prices, and the days of its lines but expiry, where nothing is left.
 *  Null when the graph doesn't carry its options' volatility. */
export function askFor(t: TradeGraph): { legs: { qty: number; strike: number; right: string; exp_at: string; vol: number }[]; levels: number[]; spot: number; days: number[]; follow: boolean } | null {
  const days = (t.steps ?? []).slice(0, -1).map((s) => s.days), legs = (t.trade?.legs ?? []) as unknown as { qty: number; strike: number; right: string; expiry: string; exp_at?: string; vol?: number | null }[];
  if (t.status !== "ok" || !days.length || !legs.length || legs.some((l) => l.vol == null || !l.exp_at)) return null;
  const more = (e: string) => (t.vol_shift?.find((v) => v.expiry === e)?.pts ?? 0) / 100;
  return { legs: legs.map((l) => ({ qty: l.qty, strike: l.strike, right: l.right, exp_at: l.exp_at!, vol: Math.max(0.01, l.vol! + more(l.expiry)) })), levels: t.levels, spot: t.spot, days, follow: !!t.follow };
}

/** A line's figure at any price, between its own points; null outside them. */
export function atPrice(levels: number[], ys: number[], x: number): number | null {
  if (!levels.length || x < levels[0] || x > levels[levels.length - 1]) return null;
  const i = levels.findIndex((l) => l >= x);
  if (i <= 0) return ys[0] ?? null;
  const a = levels[i - 1], b = levels[i];
  return ys[i - 1] + ((ys[i] - ys[i - 1]) * (x - a)) / (b - a || 1);
}

/** 0.0123, 4.5, 1.2k: a Greek in as few digits as tell it. */
export function greekText(v: number): string {
  const a = Math.abs(v), s = a >= 10000 ? `${(a / 1000).toFixed(0)}k` : a >= 1000 ? `${(a / 1000).toFixed(1)}k` : a >= 100 ? a.toFixed(0) : a >= 1 ? String(+a.toFixed(1)) : a < 5e-5 ? "0" : String(+a.toPrecision(2));
  return `${v < 0 && s !== "0" ? "−" : ""}${s}`;
}
