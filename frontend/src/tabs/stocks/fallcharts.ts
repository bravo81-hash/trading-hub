// The two graphs of the Falling market page, drawn the same on the PC and the phone. `tok` reads a color of the theme it runs in.
import type * as echarts from "echarts";
import { day, num } from "../../ui/fmt";
import { usd, type Falling, type Plan } from "./fallwords";

type Tok = (name: string) => string;
const MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const COLORS = ["--green", "--teal", "--violet", "--blue"];

export function lines(c: NonNullable<Falling["slice"]["chart"]>, tok: Tok): echarts.EChartsOption {
  return { animation: false, grid: { left: 40, right: 12, top: 26, bottom: 20 }, legend: { top: 0, right: 0, itemHeight: 8 }, tooltip: { trigger: "axis", valueFormatter: (v) => num(v as number, 0) ?? "—" },
    xAxis: { type: "category", data: c.t, axisLabel: { formatter: (v: string) => `${MONTH[Number(v.slice(5, 7)) - 1]} ${v.slice(2, 4)}` } }, yAxis: { type: "value", scale: true, splitNumber: 4 },
    series: c.lines.map((l, i) => { const col = tok(l.name === "S&P 500" ? "--blue" : COLORS[i]); return { name: l.name, type: "line" as const, data: l.v, showSymbol: false, itemStyle: { color: col }, lineStyle: { width: l.name === "S&P 500" ? 2.4 : 1.6, color: col } }; }) };
}

export function payoff(p: Plan, tok: Tok): echarts.EChartsOption {
  const xy = (ys: number[]) => p.xs.map((x, i) => [x, ys[i]]), line = (x: number, name: string, col: string, position: "insideEndTop" | "insideStartTop") => ({ xAxis: x, name, label: { formatter: name, position, color: tok(col), fontSize: 11 }, lineStyle: { color: tok(col), type: "dotted" as const } });
  return { animation: false, grid: { left: 56, right: 14, top: 26, bottom: 22 }, legend: { top: 0, right: 0, itemHeight: 8 }, tooltip: { trigger: "axis", valueFormatter: (v) => usd(v as number) ?? "—" },
    xAxis: { type: "value", min: p.xs[0], max: p.xs[p.xs.length - 1], axisLabel: { showMinLabel: false, showMaxLabel: false, formatter: (v: number) => num(v) ?? "" } }, yAxis: { type: "value", splitNumber: 4, axisLabel: { formatter: (v: number) => usd(v) ?? "" } },
    series: [
      { name: `On ${day(p.exit_by)}, when you leave`, type: "line", data: xy(p.exit_pnl), showSymbol: false, itemStyle: { color: tok("--blue") }, lineStyle: { width: 2.6, color: tok("--blue") }, areaStyle: { color: tok("--blue"), opacity: 0.1 },
        markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, label: { show: false }, lineStyle: { color: tok("--dim"), type: "solid" as const, width: 1 } }, line(p.spot, `XSP now ${num(p.spot)}`, "--amber", "insideEndTop")] } },
      { name: `At expiry, ${day(p.expiry)}`, type: "line", data: xy(p.expiry_pnl), showSymbol: false, itemStyle: { color: tok("--violet") }, lineStyle: { width: 1.6, type: "dashed", color: tok("--violet") } },
    ] };
}
