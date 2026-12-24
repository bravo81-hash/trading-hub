// Several risk profiles over the same prices: today, the chosen date and expiry of each one. With a single one on, the hub's own
// risk graph with its five dates takes over (TradeGraph.Graph).
import type * as echarts from "echarts";
import { useMemo } from "react";
import { Chart } from "../../ui/Chart";
import { useZoom } from "../../ui/ZoomBits";
import { day, num, pnl0 } from "../../ui/fmt";
import { tok } from "../risk/trades/common";
import { band, zeroLine } from "../risk/trades/TradeGraph";
import type { TradeGraph } from "../risk/trades/data";
import { Handles, type Drag } from "./Handles";
import type { PnlTable } from "./logic";

export type Curve = { id: string; label: string; color: string; graph: TradeGraph };
export type When = "today" | "dated" | "expiry";

/** `lines`: which dates are drawn. Expiry is solid and heavy, the chosen date dashed, today thin. */
export function Curves({ curves, lines, days, em, drag }: { drag?: Drag | null; curves: Curve[]; lines: When[]; days: number; em: number | null }) {
  const g = curves[0].graph, zoom = useZoom(g.trade.underlying, g.levels, g.view, g.spot);
  const option = useMemo<echarts.EChartsOption>(() => {
    const spot = curves[0].graph.spot, style = { today: { width: 1.2, type: "solid" as const, opacity: 0.75 }, dated: { width: 1.6, type: "dashed" as const, opacity: 1 }, expiry: { width: 2.6, type: "solid" as const, opacity: 1 } };
    const name = { today: "today", dated: `in ${days} day${days === 1 ? "" : "s"}`, expiry: "expiry" };
    return {
      animation: false,
      tooltip: { trigger: "axis", formatter: (ps: unknown) => {
        const arr = (Array.isArray(ps) ? ps : [ps]) as { value: [number, number]; marker: string; seriesName: string }[];
        if (!arr.length) return "";
        const x = arr[0].value[0], d = (100 * (x - spot)) / spot;
        return [`<b>${num(x, 2)}</b> <span style="opacity:.75">${d >= 0 ? "+" : "−"}${Math.abs(d).toFixed(1)}%</span>`, ...arr.map((p) => `${p.marker} ${p.seriesName} <b style="float:right;margin-left:14px">${pnl0(p.value[1])}</b>`)].join("<br/>");
      } },
      grid: { left: 54, right: 14, top: 24, bottom: 26 },
      xAxis: { type: "value", min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => num(v) ?? "" } },
      yAxis: { type: "value", axisLabel: { formatter: (v: number) => (Math.abs(v) >= 1000 ? `${+(v / 1000).toFixed(1)}k` : String(v)) } },
      series: [
        ...curves.flatMap((c) => lines.map((w) => ({ name: `${c.label}, ${name[w]}`, type: "line" as const, showSymbol: false, data: c.graph.levels.map((x, i) => [x, c.graph[w][i]]),
          lineStyle: { color: tok(c.color), ...style[w] }, itemStyle: { color: tok(c.color) } }))),
        { name: "spot", type: "line" as const, data: [], ...band(spot, em), markLine: { symbol: "none", silent: true, animation: false, lineStyle: { color: tok("--amber"), type: "dotted" as const },
          label: { formatter: num(spot, spot < 1000 ? 2 : 0) ?? "", color: tok("--amber") }, data: [{ xAxis: spot }, { yAxis: 0, ...zeroLine() }] } },
      ],
    };
  }, [curves, lines, days, em]);
  return <div className="hd-box"><Chart option={option} zoom={zoom} style={{ flex: 1, height: "auto", minHeight: 90 }} />{drag && <Handles d={drag} zoom={zoom} left={54} />}</div>;
}

/** P&L by price (down) and date (across), tinted from red to green. The row at today's price is marked. */
export function Heat({ t, on }: { t: PnlTable; on: string }) {
  const most = Math.max(1, ...t.cells.flat().map(Math.abs));
  return (
    <table className="md-heat num" aria-label={`Profit and loss of ${on} by price and date`}>
      <thead><tr><th>Price</th>{t.dates.map((d, i) => <th key={d + i}>{i === 0 ? "Today" : i === t.dates.length - 1 ? <>Expiry <i>{day(d)?.replace(/^\w+\s/, "")}</i></> : <>{day(d)?.replace(/^\w+\s/, "")} <i>+{t.days[i]}d</i></>}</th>)}</tr></thead>
      <tbody>{t.cells.map((row, i) => (
        <tr key={t.moves[i]} className={t.moves[i] === 0 ? "spot" : ""}>
          <th>{num(t.prices[i], t.prices[i] < 1000 ? 2 : 0)} <i>{t.moves[i] === 0 ? "now" : `${t.moves[i] > 0 ? "+" : "−"}${+(100 * Math.abs(t.moves[i])).toFixed(1)}%`}</i></th>
          {row.map((v, j) => <td key={j} style={{ background: `color-mix(in srgb, var(${v >= 0 ? "--green" : "--red"}) ${Math.round(8 + 52 * Math.sqrt(Math.abs(v) / most))}%, transparent)` }}>{pnl0(v)}</td>)}
        </tr>))}</tbody>
    </table>
  );
}
