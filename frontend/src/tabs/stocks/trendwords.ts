// The shapes, wording and graphs of the six-fund monthly trend (G33), shared by the hub page and the phone. No React here, so `npm test` runs it.
import type * as echarts from "echarts";

export const FUNDS = ["SPY", "EFA", "IEF", "TLT", "GLD", "DBC"] as const;
export type FundRow = { ticker: string; say: string; on: boolean; ret_pct: number; hurdle_pct: number; vol_pct: number; weight_pct: number; price?: number | null; as_of: string };
export type Holds = { name: string; target_usd: number | null; need_usd: number | null; why: string | null; rows: { ticker: string; want: number; have: number }[] };
export type TrendFunds = {
  status: "ok" | "missing"; why: string | null; decided: string; trade_on: string; next: string; cfg: { fund_pct: number }; book: { as_of: string | null; old: string | null }; cash_pct: number | null;
  rows: FundRow[]; months: { decided: string; weights: number[] }[]; accounts: Holds[]; evidence?: string;
  test: { from: number; a_year: number; spy_a_year: number; worst_fall: number; spy_worst_fall: number; years: [number, number, number][] };
};
type Tok = (name: string) => string;
export const HUE: Record<string, string> = { SPY: "--blue", EFA: "--teal", IEF: "--violet", TLT: "--green", GLD: "--amber", DBC: "--red" };
const MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** The month a decision is held in: the one after the month end it was made on. */
export const heldIn = (decided: string): string => { const m = Number(decided.slice(5, 7)), y = Number(decided.slice(0, 4)); return `${MONTH[m % 12]} ${String(m === 12 ? y + 1 : y).slice(2)}`; };

export function headline(d: TrendFunds): string {
  const on = d.rows.filter((r) => r.on).map((r) => r.ticker);
  return on.length ? `Hold ${on.join(", ")}` : "Hold T-bills only";
}

/** One fund's line for an account: what to do, never as an order. A holding above the count may be there for another reason. */
export function step(r: { want: number; have: number }): "buy" | "over" | "ok" {
  return r.have < r.want && r.want - r.have > 0.05 * r.want ? "buy" : r.have > r.want && r.have - r.want > 0.05 * r.want ? "over" : "ok";
}

/** The mix of each month, stacked to 100% with T-bills on top. */
export function months(d: TrendFunds, tok: Tok): echarts.EChartsOption {
  const t = d.months.map((m) => heldIn(m.decided)), bar = (name: string, data: number[], color: string) => ({ name, type: "bar" as const, stack: "w", barCategoryGap: "18%", data, itemStyle: { color } });
  return { animation: false, grid: { left: 40, right: 8, top: 26, bottom: 20 }, legend: { top: 0, right: 0, itemHeight: 8, itemWidth: 12, itemGap: 8 }, tooltip: { trigger: "axis", valueFormatter: (v) => `${v}%` },
    xAxis: { type: "category", data: t }, yAxis: { type: "value", max: 100, interval: 25, axisLabel: { formatter: "{value}%" } },
    series: [...FUNDS.map((f, i) => bar(f, d.months.map((m) => m.weights[i]), tok(HUE[f]))), bar("T-bills", d.months.map((m) => Math.round(10 * Math.max(0, 100 - m.weights.reduce((a, b) => a + b, 0))) / 10), tok("--track"))] };
}

/** Every year of the test beside holding SPY. */
export function years(d: TrendFunds, tok: Tok): echarts.EChartsOption {
  const bar = (name: string, k: 1 | 2, color: string) => ({ name, type: "bar" as const, data: d.test.years.map((y) => y[k]), itemStyle: { color }, barGap: "10%" });
  return { animation: false, grid: { left: 40, right: 8, top: 26, bottom: 20 }, legend: { top: 0, right: 0, itemHeight: 8 }, tooltip: { trigger: "axis", valueFormatter: (v) => `${v}%` },
    xAxis: { type: "category", data: d.test.years.map((y) => String(y[0])), axisLine: { onZero: false } }, yAxis: { type: "value", splitNumber: 4, axisLabel: { formatter: "{value}%" } }, series: [bar("This rule", 1, tok("--blue")), bar("SPY held", 2, tok("--dim"))] };
}
export const NOTE = "A steadier side pocket, not a money-maker: it made less than half of SPY, and since 2017 its edge isn't proven.";
