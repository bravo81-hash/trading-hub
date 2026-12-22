// Phone charts: ECharts (tree-shaken core) with the hub's theme tokens, so the phone and the PC look alike.
import { BarChart, GaugeChart, HeatmapChart, LineChart, ScatterChart } from "echarts/charts";
import { GridComponent, LegendComponent, MarkAreaComponent, MarkLineComponent, MarkPointComponent, TooltipComponent, VisualMapComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { CSSProperties, useEffect, useRef } from "react";

echarts.use([LineChart, BarChart, HeatmapChart, GaugeChart, ScatterChart, GridComponent, LegendComponent, TooltipComponent, MarkLineComponent,
  MarkAreaComponent, MarkPointComponent, VisualMapComponent, CanvasRenderer]);

export const css = (n: string) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
export type Opt = echarts.EChartsCoreOption;

let themed = false;
function theme(): string {
  if (!themed) {
    const line = css("--line"), dim = css("--dim");
    echarts.registerTheme("phone", {
      color: [css("--blue"), css("--green"), css("--amber"), css("--violet"), css("--teal"), css("--red")],
      backgroundColor: "transparent",
      textStyle: { fontFamily: "Inter, system-ui, sans-serif", fontSize: 10, color: css("--muted") },
      categoryAxis: { axisLine: { lineStyle: { color: line } }, axisTick: { show: false }, axisLabel: { color: dim, fontSize: 10 }, splitLine: { show: false } },
      valueAxis: { axisLine: { show: false }, axisLabel: { color: dim, fontSize: 10 }, splitLine: { lineStyle: { color: line, type: "dashed" } } },
      timeAxis: { axisLine: { lineStyle: { color: line } }, axisLabel: { color: dim, fontSize: 10 }, splitLine: { show: false } },
      tooltip: { backgroundColor: css("--panel2"), borderColor: line, textStyle: { color: css("--text"), fontSize: 12 }, confine: true },
      legend: { textStyle: { color: css("--muted"), fontSize: 10 }, inactiveColor: line },
      line: { symbol: "none", lineStyle: { width: 1.8 } },
    });
    themed = true;
  }
  return "phone";
}

export function Chart({ option, style, className }: { option: Opt; style?: CSSProperties; className?: string }) {
  const el = useRef<HTMLDivElement>(null);
  const inst = useRef<echarts.ECharts | null>(null);
  useEffect(() => {
    if (!el.current) return;
    inst.current = echarts.init(el.current, theme(), { renderer: "canvas" });
    const ro = new ResizeObserver(() => inst.current?.resize());
    ro.observe(el.current);
    return () => { ro.disconnect(); inst.current?.dispose(); inst.current = null; };
  }, []);
  useEffect(() => { inst.current?.setOption(option, true); }, [option]);
  return <div ref={el} className={className} style={{ width: "100%", height: "100%", minHeight: 60, ...style }} />;
}

/** A tiny inline sparkline (SVG, no ECharts): for list rows. */
export function Spark({ ys, w = 72, h = 22, color, zero = false }: { ys: (number | null)[]; w?: number; h?: number; color?: string; zero?: boolean }) {
  const v = ys.filter((y): y is number => typeof y === "number" && Number.isFinite(y));
  if (v.length < 2) return <svg width={w} height={h} />;
  let lo = Math.min(...v), hi = Math.max(...v);
  if (zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
  const span = hi - lo || 1;
  const pts = v.map((y, i) => `${(i / (v.length - 1)) * w},${h - 2 - ((y - lo) / span) * (h - 4)}`).join(" ");
  const c = color ?? (v[v.length - 1] >= v[0] ? "var(--green)" : "var(--red)");
  return (
    <svg width={w} height={h} className="spark">
      {zero && lo < 0 && hi > 0 && <line x1={0} x2={w} y1={h - 2 - ((0 - lo) / span) * (h - 4)} y2={h - 2 - ((0 - lo) / span) * (h - 4)} stroke="var(--line)" strokeDasharray="2 2" />}
      <polyline points={pts} fill="none" stroke={c} strokeWidth={1.6} strokeLinejoin="round" />
    </svg>
  );
}
