// The only chart component (style checklist item 9): ECharts with the shared theme.
import * as echarts from "echarts";
import { CSSProperties, useEffect, useRef, useState } from "react";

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

export function Chart({ option, style, onClick }: { option: echarts.EChartsOption; style?: CSSProperties; onClick?: (p: unknown) => void }) {
  const el = useRef<HTMLDivElement>(null);
  const inst = useRef<echarts.ECharts | null>(null);
  const themeKey = useThemeKey();

  useEffect(() => {
    if (!el.current) return;
    inst.current = echarts.init(el.current, ensureTheme(), { renderer: "canvas" });
    const ro = new ResizeObserver(() => inst.current?.resize());
    ro.observe(el.current);
    return () => { ro.disconnect(); inst.current?.dispose(); inst.current = null; };
  }, [themeKey]);

  useEffect(() => { inst.current?.setOption(option, true); }, [option, themeKey]);

  useEffect(() => {
    if (!onClick || !inst.current) return;
    inst.current.on("click", onClick);
    return () => { inst.current?.off("click", onClick); };
  }, [onClick, themeKey]);

  return <div ref={el} style={{ height: 160, width: "100%", ...style }} />;
}
