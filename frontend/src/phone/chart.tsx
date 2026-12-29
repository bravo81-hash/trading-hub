// Phone charts: ECharts (tree-shaken core) with the hub's theme tokens, so the phone and the PC look alike.
import { BarChart, GaugeChart, HeatmapChart, LineChart, ScatterChart } from "echarts/charts";
import { GridComponent, LegendComponent, MarkAreaComponent, MarkLineComponent, MarkPointComponent, TooltipComponent, VisualMapComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { CSSProperties, useEffect, useRef } from "react";
import { Drawn, Zoom, draw, wire } from "../ui/zoom";
import { ZoomBits } from "../ui/ZoomBits";

echarts.use([LineChart, BarChart, HeatmapChart, GaugeChart, ScatterChart, GridComponent, LegendComponent, TooltipComponent, MarkLineComponent,
  MarkAreaComponent, MarkPointComponent, VisualMapComponent, CanvasRenderer]);

export const css = (n: string) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
export type Opt = echarts.EChartsCoreOption;

let themed = "";   // the colors the theme was made with: day or night
function theme(): string {
  const now = document.documentElement.dataset.theme ?? "dark";
  if (themed !== now) {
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
    themed = now;
  }
  return "phone";
}

/** `zoom`: pinch to zoom, drag to move (useZoom). */
export function Chart({ option, style, className, zoom, bare }: { option: Opt; style?: CSSProperties; className?: string; zoom?: Zoom; /** It shares its zoom with the graph above, which has the buttons. */ bare?: boolean }) {
  const el = useRef<HTMLDivElement>(null);
  const inst = useRef<echarts.ECharts | null>(null);
  useEffect(() => {
    if (!el.current) return;
    inst.current = echarts.init(el.current, theme(), { renderer: "canvas" });
    const ro = new ResizeObserver(() => { inst.current?.resize(); if (inst.current && z.current) draw(inst.current, opt.current, z.current, drawn.current); });   // more room or less: the words stand elsewhere
    ro.observe(el.current);
    return () => { ro.disconnect(); inst.current?.dispose(); inst.current = null; };
  }, []);
  const z = useRef(zoom), opt = useRef(option), drawn = useRef<Drawn>({ inst: null, option: null }), [a, b] = zoom ? zoom.now() : [0, 0], can = !!zoom;
  z.current = zoom; opt.current = option;
  useEffect(() => { if (inst.current) draw(inst.current, option, z.current, drawn.current); }, [option, a, b]);
  useEffect(() => {
    if (!can || !el.current) return;
    const g = () => (opt.current.grid ?? {}) as { left?: number; right?: number };
    return wire(el.current, () => z.current, () => [g().left ?? 0, g().right ?? 0], () => inst.current?.dispatchAction({ type: "hideTip" }));
  }, [can]);
  if (zoom) return <div className={`zm ${className ?? ""}`} style={{ width: "100%", height: "100%", minHeight: 60, ...style }}><div ref={el} className="zm-c" />{!bare && <ZoomBits z={zoom} />}</div>;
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
