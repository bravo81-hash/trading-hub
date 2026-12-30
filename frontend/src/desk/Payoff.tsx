// The one picture of the new Desk (C32): what a trade, or several together, makes at every price. White is now (or the day on the slider),
// the coloured lines are the days on the way, amber is expiry with its green and red ground. Zoom and drag as on every risk graph.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { Chart } from "../ui/Chart";
import { fade, halves } from "../ui/riskDraw";
import { num, pct, pnl0, signClass } from "../ui/fmt";
import { useZoom } from "../ui/ZoomBits";
import { V } from "../ui/components";
import { tok, type J } from "../tabs/market/data";
import { interp, stepName } from "./logic";

export type Curve = { label: string; days: number; ys: number[] };
const COLORS = ["--text", "--blue", "--violet", "--teal"], EXP = "--amber";
const colour = (i: number, n: number) => (i === n - 1 ? EXP : COLORS[Math.min(i, COLORS.length - 1)]);

export function Payoff({ id, levels, spot, steps, main, mainLabel, view, now, ghost, share }: { id: string; levels: number[]; spot: number; /** Today to expiry, the last one is expiry. */ steps: Curve[];
  /** The day on the slider, drawn instead of today's line. */ main?: number[] | null; mainLabel?: string; view?: number[] | null; /** The P&L now: the dot. */ now: number | null;
  /** The trade as it is, beside the one after a roll. */ ghost?: { levels: number[]; ys: number[] } | null; /** The bottom is the market's move in %, not a price. */ share?: boolean }) {
  const [off, setOff] = useState<ReadonlySet<number>>(new Set()), zoom = useZoom(id, levels, view, spot), last = steps.length - 1;
  const x = (v: number) => (share ? `${v > 0 ? "+" : ""}${+v.toFixed(1)}%`.replace("-", "−") : num(v, spot < 100 ? 1 : 0) ?? "");
  const option = useMemo<echarts.EChartsOption>(() => {
    const line = (name: string, ys: number[], c: string, width: number, z: number, more: J = {}) => ({ name, type: "line", showSymbol: false, data: levels.map((l, i) => [l, ys[i]]), z, lineStyle: { color: tok(c), width, ...more }, itemStyle: { color: tok(c) } });
    const h = off.has(last) ? null : halves(levels, steps[last].ys), ground = (data: [number, number | null][], c: string) => ({ name: "\u200b", type: "line", silent: true, showSymbol: false, connectNulls: false, data, z: 1, lineStyle: { width: 0 }, areaStyle: { color: fade(tok(c), 0.16), origin: 0 }, tooltip: { show: false } });
    const dot = main ? interp(levels, main, spot) : now;
    return {
      animation: false, grid: { left: 64, right: 14, top: 24, bottom: 34 },
      tooltip: { trigger: "axis", formatter: (ps: J) => { const rows = (Array.isArray(ps) ? ps : [ps]).filter((p: J) => p.seriesName !== "\u200b" && p.value?.[1] != null), at = rows[0]?.value?.[0]; return at == null ? "" : `<b>${share ? `Market ${x(at)}` : `${x(at)}</b> <span style="color:var(--muted)">${pct(100 * (at / spot - 1), true)} from now</span><b>`}</b><br>${rows.map((r: J) => `${r.marker} ${r.seriesName} <b>${pnl0(r.value[1])}</b>`).join("<br>")}`; } },
      xAxis: { type: "value", ...(share && { unit: "%" }), min: "dataMin", max: "dataMax", splitLine: { show: false }, axisLabel: { formatter: x, fontSize: 12, color: tok("--muted") } },
      yAxis: { type: "value", splitLine: { lineStyle: { color: tok("--line2"), type: "solid" } }, axisLabel: { fontSize: 12, color: tok("--muted"), formatter: (v: number) => `${v < 0 ? "−" : ""}$${Math.abs(v).toLocaleString("en-US")}` } },
      series: [
        ...(h ? [ground(h.up, "--green"), ground(h.down, "--red")] : []),
        ...steps.flatMap((s, i) => (off.has(i) || (i === 0 && main) ? [] : [line(stepName(s), s.ys, colour(i, steps.length), i === 0 ? 2.6 : i === last ? 2 : 1.6, i === 0 ? 6 : 3)])),
        ...(main ? [line(mainLabel ?? "Then", main, "--text", 2.8, 7)] : []),
        ...(ghost ? [{ ...line("The trade you have, at expiry", [], "--muted", 1.8, 4, { type: "dashed" }), data: ghost.levels.map((l, i) => [l, ghost.ys[i]]) }] : []),
        { name: "\u200b", type: "line", data: [], silent: true, z: 8,
          markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, lineStyle: { color: tok("--muted"), width: 1.2, type: "solid" }, label: { show: false } },
            { xAxis: spot, lineStyle: { color: tok("--amber"), width: 1.4, type: "dotted" }, label: { position: "end", distance: 4, formatter: share ? "now 0%" : `now ${num(spot, spot < 1000 ? 2 : 0)}`, color: tok("--amber"), fontWeight: 700, fontSize: 12 } }] },
          ...(dot != null && { markPoint: { silent: true, animation: false, symbol: "circle", symbolSize: 10, itemStyle: { color: tok("--amber"), borderColor: tok("--panel"), borderWidth: 1.5 }, label: { show: false }, data: [{ coord: [spot, dot] }] } }) },
      ],
    } as unknown as echarts.EChartsOption;
  }, [levels, spot, steps, main, mainLabel, now, ghost, off, share]);   // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = (i: number) => setOff((o) => { const n = new Set(o); if (n.has(i)) n.delete(i); else n.add(i); return n; });
  return (
    <div className="dk-pay">
      <div className="dk-lines">{steps.map((s, i) => <button key={i} className={off.has(i) ? "off" : ""} aria-pressed={!off.has(i)} onClick={() => toggle(i)} title={off.has(i) ? "Show this line" : "Hide this line"}><i style={{ background: `var(${colour(i, steps.length)})` }} />{i === 0 && main ? mainLabel : stepName(s)}</button>)}</div>
      <Chart option={option} zoom={zoom} style={{ flex: "1 1 0", height: "auto", minHeight: 120 }} />
    </div>
  );
}

/** Days on and volatility, and what the trade makes at today's price with both. */
export function Sliders({ days, setDays, most, dv, setDv, here, label = "at this price" }: { days: number; setDays: (n: number) => void; most: number; dv: number; setDv: (n: number) => void; here: number | null; label?: string }) {
  return (
    <div className="dk-sl">
      <label>Days on <input type="range" min={0} max={Math.max(1, Math.floor(most))} value={days} onChange={(e) => setDays(+e.target.value)} aria-label="Days on" /><b>{days ? `+${days} day${days > 1 ? "s" : ""}` : "today"}</b></label>
      <label title="Options dearer or cheaper, in points of 30-day volatility. A guide, not a forecast">Volatility <input type="range" min={-10} max={20} value={dv} onChange={(e) => setDv(+e.target.value)} aria-label="Volatility" /><b>{dv ? `${dv > 0 ? "+" : "−"}${Math.abs(dv)} point${Math.abs(dv) > 1 ? "s" : ""}` : "as now"}</b></label>
      {(days > 0 || dv !== 0) && <button className="link" onClick={() => { setDays(0); setDv(0); }}>Back to now</button>}
      <span className="r">{label} <V v={pnl0(here)} why="not priced" className={signClass(here)} /></span>
    </div>
  );
}
