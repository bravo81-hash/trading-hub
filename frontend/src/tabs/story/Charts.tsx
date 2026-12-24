// The pictures of a trade's story: price and P&L over its life, the risk graph of one day, and the bars of what made the result.
import type * as echarts from "echarts";
import { useMemo } from "react";
import { Chart } from "../../ui/Chart";
import { num, pnl0 } from "../../ui/fmt";
import { useZoom } from "../../ui/ZoomBits";
import { sh } from "../plan/Parts";
import { tok } from "../risk/trades/common";
import { zeroLine } from "../risk/trades/TradeGraph";
import { fall, legText, strikes, STEP_ICON, STEP_TONE, dayOf, type Day, type Parts, type StoryData } from "./logic";

const FULL = { flex: "1 1 0", height: "auto", minHeight: 0 } as const;
export const short = (v: number) => (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(Math.abs(v) >= 10000 ? 0 : 1)}k` : String(Math.round(v)));

/** Price with the strikes held on top, the P&L below, one axis of days. A click on a day goes there. */
export function LifeChart({ s, at, go }: { s: StoryData; at: number; go: (i: number) => void }) {
  const days = s.replay!.days;
  const base = useMemo<echarts.EChartsOption>(() => {
    const ks = strikes(days), prices = days.map((d) => d.s);
    // strikes far from the price would flatten it: the axis follows the price and the near strikes
    const lo = Math.min(...prices), hi = Math.max(...prices), pad = Math.max(hi - lo, hi * 0.03);
    const near = ks.map((k) => k.strike).filter((k) => k > lo - 1.6 * pad && k < hi + 1.6 * pad);
    const steps = s.steps.map((x) => ({ x, i: dayOf(days, x.date) }));
    const edges = !s.range || days.length < 3 ? [] : ([["best", "--green"], ["worst", "--red"]] as const).map(([k, col]) => { const e = s.range![k]; return { name: k, symbolSize: 9, coord: [dayOf(days, e.date), e.usd], itemStyle: { color: tok(col), borderColor: tok("--panel"), borderWidth: 1.5 } }; });
    return {
      animation: false,
      grid: [{ left: 52, right: 12, top: 24, height: "52%" }, { left: 52, right: 12, bottom: 22, height: "33%" }],
      axisPointer: { link: [{ xAxisIndex: "all" }] },
      tooltip: { trigger: "axis", formatter: (ps) => { const i = (Array.isArray(ps) ? ps[0] : ps).dataIndex, d = days[i], done = steps.filter((x) => x.i === i);
        return [`<b>${sh(d.d)}</b> ${s.ticker} ${num(d.s, d.s < 1000 ? 2 : 0)}`, `P&L <b>${pnl0(d.pnl) ?? "—"}</b> <span style="opacity:.7">${d.src === "model" ? "(model)" : d.src === "kept" ? "(recorded that day)" : ""}</span>`,
          d.held.map(legText).join(", ") || "nothing left on", ...done.map((x) => `${STEP_ICON[x.x.kind]} <b>${x.x.title}</b>`)].join("<br/>"); } },
      xAxis: [0, 1].map((g) => ({ type: "category" as const, gridIndex: g, data: days.map((d) => d.d), boundaryGap: false, axisLabel: { show: g === 1, hideOverlap: true, formatter: (v: string) => sh(v) }, axisTick: { show: false } })),
      yAxis: [{ type: "value", gridIndex: 0, min: Math.min(lo, ...near) - 0.12 * pad, max: Math.max(hi, ...near) + 0.12 * pad, axisLabel: { formatter: (v: number) => num(v) ?? "", showMinLabel: false, showMaxLabel: false }, splitNumber: 4 },
        { type: "value", gridIndex: 1, axisLabel: { formatter: short }, splitNumber: 3 }],
      series: [
        { name: "price", type: "line", data: prices, xAxisIndex: 0, yAxisIndex: 0, lineStyle: { color: tok("--text"), width: 2 }, itemStyle: { color: tok("--text") }, z: 5,
          markPoint: { symbol: "circle", symbolSize: 19, animation: false, data: steps.map(({ x, i }) => ({ name: x.title, coord: [i, days[i].s], itemStyle: { color: tok("--panel"), borderColor: tok(STEP_TONE[x.kind]), borderWidth: 2 },
            label: { formatter: STEP_ICON[x.kind], color: tok(STEP_TONE[x.kind]), fontSize: 11, fontWeight: 700 as const } })) } },
        ...ks.filter((k) => near.includes(k.strike)).map((k) => ({ name: `${k.strike}${k.right}`, type: "line" as const, xAxisIndex: 0, yAxisIndex: 0, silent: true, z: 2, data: days.map((_, i) => (i >= k.from && i <= k.to ? k.strike : null)),
          lineStyle: { color: tok(k.short ? "--red" : "--blue"), width: 1.6, type: k.short ? ("solid" as const) : ("dashed" as const), opacity: 0.85 },
          markPoint: { symbol: "circle", symbolSize: 1, animation: false, silent: true, data: [{ name: "strike", coord: [k.from, k.strike], label: { show: true, position: "insideBottomLeft" as const, offset: [4, -4] as [number, number], formatter: `${k.qty > 0 ? "+" : "−"}${Math.abs(k.qty)} ${num(k.strike)}${k.right}`, color: tok(k.short ? "--red" : "--blue"), backgroundColor: tok("--panel"), padding: [1, 3], borderRadius: 3, fontSize: 10.5 } }] } })),
        { name: "P&L", type: "line", xAxisIndex: 1, yAxisIndex: 1, data: days.map((d) => d.pnl), lineStyle: { color: tok("--violet"), width: 2 }, itemStyle: { color: tok("--violet") }, areaStyle: { color: tok("--violet"), opacity: 0.13 },
          markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, ...zeroLine() }] },
          markPoint: { symbol: "circle", symbolSize: 5, animation: false, silent: true, label: { show: false }, itemStyle: { color: tok("--green") }, data: [...days.flatMap((d, i) => (d.src === "kept" && d.pnl != null ? [{ name: "recorded", coord: [i, d.pnl] }] : [])), ...edges] } },
      ],
    };
  }, [s]);   // eslint-disable-line react-hooks/exhaustive-deps
  const option = useMemo<echarts.EChartsOption>(() => {
    const line = (g: number) => ({ name: "day", type: "line" as const, xAxisIndex: g, yAxisIndex: g, data: [], silent: true, markLine: { symbol: "none", silent: true, animation: false, label: { show: false }, lineStyle: { color: tok("--amber"), width: 2, type: "solid" as const }, data: [{ xAxis: at }] } });
    return { ...base, series: [...(base.series as echarts.SeriesOption[]), line(0), line(1)] };
  }, [base, at]);
  const box = (e: React.MouseEvent<HTMLDivElement>) => { const r = e.currentTarget.getBoundingClientRect(); go(Math.max(0, Math.min(days.length - 1, Math.round(((e.clientX - r.left - 52) / (r.width - 64)) * (days.length - 1))))); };
  return <div className="sy-life" onClick={box}><Chart option={option} style={FULL} /></div>;
}

/** The risk graph as it stood at one day's close. */
export function DayGraph({ xs, view, d, first }: { xs: number[]; view?: number[]; d: Day; first: string | null }) {
  const zoom = useZoom(`${xs[0]}|${first}`, xs, view, d.s);
  const option = useMemo<echarts.EChartsOption>(() => ({
    animation: false, grid: { left: 48, right: 12, top: 12, bottom: 22 },
    tooltip: { trigger: "axis", formatter: (ps) => { const a = (Array.isArray(ps) ? ps : [ps]) as unknown as { value: [number, number]; seriesName: string; marker: string }[]; return [`<b>${num(a[0].value[0])}</b>`, ...a.map((p) => `${p.marker} ${p.seriesName} <b>${pnl0(p.value[1])}</b>`)].join("<br/>"); } },
    xAxis: { type: "value", min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => num(v) ?? "", hideOverlap: true, showMinLabel: false, showMaxLabel: false } },
    yAxis: { type: "value", axisLabel: { formatter: short }, splitNumber: 4 },
    series: [
      ...(d.end ? [{ name: `At expiry${first ? `, ${sh(first)}` : ""}`, type: "line" as const, data: xs.map((x, i) => [x, d.end![i]]), lineStyle: { color: tok("--dim"), type: "dashed" as const, width: 1.6 }, itemStyle: { color: tok("--dim") }, areaStyle: { color: tok("--dim"), opacity: 0.07 } }] : []),
      ...(d.now ? [{ name: "That day", type: "line" as const, data: xs.map((x, i) => [x, d.now![i]]), lineStyle: { color: tok("--blue"), width: 2.4 }, itemStyle: { color: tok("--blue") } }] : []),
      { name: "spot", type: "line", data: [], markLine: { symbol: "none", silent: true, animation: false, label: { show: false }, data: [{ yAxis: 0, ...zeroLine() }, { xAxis: d.s, lineStyle: { color: tok("--amber"), type: "dotted" } }] },
        markPoint: d.pnl == null ? undefined : { symbol: "circle", symbolSize: 11, animation: false, itemStyle: { color: tok("--amber") }, label: { show: true, position: "top", formatter: pnl0(d.pnl) ?? "", color: tok("--text"), fontWeight: 700, fontSize: 12 }, data: [{ name: "now", coord: [d.s, d.pnl] }] } },
    ],
  }), [xs, d, first]);
  return <Chart option={option} zoom={zoom} style={FULL} />;
}

/** The result taken apart: bars that walk from nothing to the result. */
export function WhyBars({ p, total }: { p: Partial<Parts>; total: number }) {
  const bars = useMemo(() => fall(p, total), [p, total]);
  const option = useMemo<echarts.EChartsOption>(() => {
    const top = Math.max(0, ...bars.map((b) => Math.max(b.from, b.to))), bottom = Math.min(0, ...bars.map((b) => Math.min(b.from, b.to))), room = 0.16 * Math.max(top - bottom, 1);
    const under = bottom < 0 || bars.some((b) => b.v < 0 && Math.min(b.from, b.to) < bottom + room);     // a figure hangs below that bar: keep it off the names
    return {
      animation: false, grid: { left: 48, right: 10, top: 8, bottom: 22 }, tooltip: { trigger: "item", formatter: (x) => { const b = bars[(x as { dataIndex: number }).dataIndex]; return `${b.label} <b>${pnl0(b.v)}</b>`; } },
      xAxis: { type: "category", data: bars.map((b) => b.label), axisLabel: { interval: 0, fontSize: 11, color: tok("--muted") }, axisLine: { show: false } },
      yAxis: { type: "value", min: bottom - (under ? room : 0), max: top + room, axisLabel: { formatter: short, showMinLabel: !under, showMaxLabel: false }, splitNumber: 4 },
      series: [{ type: "custom", data: bars.map((b, i) => [i, b.from, b.to]), encode: { x: 0, y: [1, 2] },
        renderItem: (_: unknown, api: echarts.CustomSeriesRenderItemAPI) => {
          const i = api.value(0) as number, b = bars[i], a = api.coord([i, b.from]), z = api.coord([i, b.to]), w = Math.min((api.size!([1, 0]) as number[])[0] * 0.62, 74);
          const y = Math.min(a[1], z[1]), h = Math.max(Math.abs(a[1] - z[1]), 2), next = i < bars.length - 1 ? api.coord([i + 1, b.to]) : null;
          return { type: "group", children: [
            { type: "rect", shape: { x: a[0] - w / 2, y, width: w, height: h, r: 3 }, style: { fill: tok(b.color), opacity: b.id === "total" ? 1 : 0.85 } },
            ...(next && b.id !== "total" ? [{ type: "line" as const, shape: { x1: a[0] + w / 2, y1: z[1], x2: next[0] - w / 2, y2: z[1] }, style: { stroke: tok("--dim"), lineDash: [3, 3], lineWidth: 1 } }] : []),
            { type: "text", style: { text: pnl0(b.v) ?? "—", x: a[0], y: b.v >= 0 ? y - 4 : y + h + 4, textAlign: "center", textVerticalAlign: b.v >= 0 ? "bottom" : "top", fill: tok(b.id === "total" ? (b.v >= 0 ? "--green" : "--red") : "--text"), fontSize: 12, fontWeight: 700 } },
          ] } as echarts.CustomSeriesRenderItemReturn; } },
      { type: "line", data: [], markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, ...zeroLine() }] } }],
    };
  }, [bars]);
  return <Chart option={option} style={FULL} />;
}
