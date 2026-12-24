// The Greeks drawn under a risk graph (C18, 24 Dec 2026, an idea from OptionNet Explorer): what is asked, and how it is said. No React here.
import type { TradeGraph } from "./data";

export type GreekId = "delta" | "gamma" | "theta" | "vega";
export type GreekLine = { days: number } & Record<GreekId, number[]>;
export type Show = "off" | GreekId | "all";
export const GREEKS: { id: GreekId; label: string; per: string; say: string }[] = [
  { id: "delta", label: "Delta", per: "$ per point", say: "What one point up makes or costs at that price. Where it crosses zero, the direction it wants changes." },
  { id: "gamma", label: "Gamma", per: "$ per point, per point", say: "How fast delta changes. Below zero, a move either way works against you, faster and faster." },
  { id: "theta", label: "Theta", per: "$ per day", say: "What one day passing earns or costs at that price." },
  { id: "vega", label: "Vega", per: "$ per volatility point", say: "What one point more implied volatility makes or costs at that price." },
];

/** What the hub needs to draw them: the legs with the volatility the graph itself used, the prices, and the days of its lines but expiry, where nothing is left.
 *  Null when the graph doesn't carry its options' volatility. */
export function askFor(t: TradeGraph): { legs: { qty: number; strike: number; right: string; exp_at: string; vol: number }[]; levels: number[]; spot: number; days: number[] } | null {
  const days = (t.steps ?? []).slice(0, -1).map((s) => s.days), legs = (t.trade?.legs ?? []) as unknown as { qty: number; strike: number; right: string; expiry: string; exp_at?: string; vol?: number | null }[];
  if (t.status !== "ok" || !days.length || !legs.length || legs.some((l) => l.vol == null || !l.exp_at)) return null;
  const more = (e: string) => (t.vol_shift?.find((v) => v.expiry === e)?.pts ?? 0) / 100;
  return { legs: legs.map((l) => ({ qty: l.qty, strike: l.strike, right: l.right, exp_at: l.exp_at!, vol: Math.max(0.01, l.vol! + more(l.expiry)) })), levels: t.levels, spot: t.spot, days };
}

/** 0.0123, 4.5, 1.2k: a Greek in as few digits as tell it. */
export function greekText(v: number): string {
  const a = Math.abs(v), s = a >= 10000 ? `${(a / 1000).toFixed(0)}k` : a >= 1000 ? `${(a / 1000).toFixed(1)}k` : a >= 100 ? a.toFixed(0) : a >= 1 ? String(+a.toFixed(1)) : a < 5e-5 ? "0" : String(+a.toPrecision(2));
  return `${v < 0 && s !== "0" ? "−" : ""}${s}`;
}
