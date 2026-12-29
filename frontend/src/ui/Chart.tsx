// The only chart component (style checklist item 9): ECharts with the shared theme.
import * as echarts from "echarts";
import { CSSProperties, useEffect, useRef, useState } from "react";
import { Drawn, Zoom, draw, wire } from "./zoom";
import { ZoomBits } from "./ZoomBits";

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** Theme built from the CSS tokens, so dark and light both follow theme.css. */
export function chartTheme() {
  const text = cssVar("--muted"), line = cssVar("--line"), dim = cssVar("--dim");
  return {
    color: [cssVar("--blue"), cssVar("--green"), cssVar("--amber"), cssVar("--violet"), cssVar("--teal"), cssVar("--red")],
    backgroundColor: "transparent",
    textStyle: { fontFamily: "Inter, Segoe UI, system-ui, sans-serif", fontSize: 11, color: text },
    grid: { left: 44, right: 12, top: 16, bottom: 24, containLabel: false },
    categoryAxis: { axisLine: { lineStyle: { color: line } }, axisTick: { show: false }, axisLabel: { color: dim }, splitLine: { show: false } },
    valueAxis: { axisLine: { show: false }, axisLabel: { color: dim }, splitLine: { lineStyle: { color: line, type: "dashed" } } },
    timeAxis: { axisLine: { lineStyle: { color: line } }, axisLabel: { color: dim }, splitLine: { show: false } },
    tooltip: { backgroundColor: cssVar("--panel2"), borderColor: line, textStyle: { color: cssVar("--text"), fontSize: 12 } },
    legend: { textStyle: { color: text } },
    line: { symbol: "none", lineStyle: { width: 1.6 } },
  };
}

let registered = "";
function ensureTheme(): string {
  const key = document.documentElement.dataset.theme ?? "dark";
  const name = `hub-${key}`;
  if (registered !== name) {
    echarts.registerTheme(name, chartTheme());
    registered = name;
  }
  return name;
}

/** The current theme, updated when <html data-theme> changes (the toggle sets it after render). */
function useThemeKey(): string {
  const read = () => document.documentElement.dataset.theme ?? "dark";
  const [key, setKey] = useState(read);
  useEffect(() => {
    const mo = new MutationObserver(() => setKey(read()));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => mo.disconnect();
  }, []);
  return key;
}

/** `zoom`: a graph with prices along the bottom that he can zoom and move (useZoom). */
export function Chart({ option, style, onClick, zoom, bare }: { option: echarts.EChartsOption; style?: CSSProperties; onClick?: (p: unknown) => void; zoom?: Zoom; /** It shares its zoom with the graph above, which has the buttons. */ bare?: boolean }) {
  const el = useRef<HTMLDivElement>(null);
  const inst = useRef<echarts.ECharts | null>(null);
  const tip = useRef<{ x: number; y: number } | null>(null);
  const themeKey = useThemeKey();

  useEffect(() => {
    if (!el.current) return;
    inst.current = echarts.init(el.current, ensureTheme(), { renderer: "canvas" });
    // where the pointer rests: a graph drawn again with new prices loses its figures, so they are put back there (C30)
    const zr = inst.current.getZr();
    zr.on("mousemove", (e) => { const m = e.event as unknown as MouseEvent; tip.current = m.buttons ? null : { x: e.offsetX, y: e.offsetY }; });
    zr.on("globalout", () => { tip.current = null; });
    const ro = new ResizeObserver(() => { inst.current?.resize(); if (inst.current && z.current) draw(inst.current, opt.current, z.current, drawn.current); });   // more room or less: the words stand elsewhere
    ro.observe(el.current);
    return () => { ro.disconnect(); tip.current = null; inst.current?.dispose(); inst.current = null; };
  }, [themeKey]);

  const z = useRef(zoom), opt = useRef(option), drawn = useRef<Drawn>({ inst: null, option: null }), [a, b] = zoom ? zoom.now() : [0, 0];
  z.current = zoom; opt.current = option;
  useEffect(() => {
    if (!inst.current) return;
    const again = drawn.current.inst === inst.current && drawn.current.option !== option;
    draw(inst.current, option, z.current, drawn.current);
    if (again && tip.current && option.tooltip) inst.current.dispatchAction({ type: "showTip", ...tip.current });
  }, [option, themeKey, a, b]);
  const can = !!zoom;
  useEffect(() => {
    if (!can || !el.current) return;
    const g = () => (opt.current.grid ?? {}) as { left?: number; right?: number };
    return wire(el.current, () => z.current, () => [g().left ?? 44, g().right ?? 12], () => inst.current?.dispatchAction({ type: "hideTip" }));
  }, [can]);

  useEffect(() => {
    if (!onClick || !inst.current) return;
    inst.current.on("click", onClick);
    return () => { inst.current?.off("click", onClick); };
  }, [onClick, themeKey]);

  if (zoom) return <div className="zm" style={{ height: 160, width: "100%", ...style }}><div ref={el} className="zm-c" />{!bare && <ZoomBits z={zoom} />}</div>;
  return <div ref={el} style={{ height: 160, width: "100%", ...style }} />;
}
