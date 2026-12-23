// Small shared pieces of the Stocks tab: sparkline, price chart, payoff chart, form controls.
import { CSSProperties, ReactNode, useMemo } from "react";
import { Chart } from "../../ui/Chart";
import { FitChart } from "../../ui/fit";
import { Banner } from "../../ui/components";
import { ok, tok } from "./data";
import type { Bar } from "./types";

export const grid = (cols: string, gap = 12): CSSProperties => ({ display: "grid", gridTemplateColumns: cols, gap, alignItems: "start", minWidth: 0 });

export function Err({ e, title }: { e: string | null | undefined; title?: string }) {
  return e ? <Banner tone="a" title={title ?? "Not available"}>{e}</Banner> : null;
}

/** 60-day close sparkline (ECharts, no axes). Green when the window rose, red when it fell. */
export function Spark({ vals }: { vals: number[] | null | undefined }) {
  const option = useMemo(() => {
    const v = (vals ?? []).filter(ok);
    const c = v.length > 1 && v[v.length - 1] < v[0] ? tok("--red") : tok("--green");
    return {
      animation: false, grid: { left: 0, right: 0, top: 2, bottom: 2 },
      xAxis: { type: "category" as const, show: false, data: v.map((_, i) => i) },
      yAxis: { type: "value" as const, show: false, scale: true },
      series: [{ type: "line" as const, data: v, showSymbol: false, lineStyle: { width: 1.3, color: c }, areaStyle: { color: c, opacity: 0.1 } }],
    };
  }, [vals]);
  if (!vals || vals.length < 2) return <span className="missing" title="Missing: no bars for the sparkline">—</span>;
  return <Chart style={{ height: 24, width: 86 }} option={option} />;
}

const sma = (v: number[], n: number): (number | null)[] => v.map((_, i) => (i + 1 < n ? null : v.slice(i + 1 - n, i + 1).reduce((a, b) => a + b, 0) / n));

/** A share volume for people: 12.3M, 845K, 9,120. */
export function volText(v: unknown): string {
  if (!ok(v)) return "—";
  const a = Math.abs(v);
  return a >= 1e9 ? `${(v / 1e9).toFixed(2)}B` : a >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : a >= 1e4 ? `${Math.round(v / 1e3)}K` : Math.round(v).toLocaleString("en-US");
}

/** Daily candles + volume + 50-day average, with the invalidation level drawn as a line. */
export function PriceChart({ bars, invalidation, height = 300 }: { bars: Bar[]; invalidation?: number | null; height?: number }) {
  const option = useMemo(() => {
    const dates = bars.map((b) => (b.live ? `${b.date.slice(0, 10)} · TWS` : b.date.slice(0, 10)));
    const close = bars.map((b) => b.close);
    const up = tok("--green"), dn = tok("--red");
    return {
      animation: false,
      tooltip: { trigger: "axis" as const, axisPointer: { type: "cross" as const } },
      axisPointer: { link: [{ xAxisIndex: "all" as const }] },
      grid: [{ left: 48, right: 56, top: 10, height: height - 100 }, { left: 48, right: 56, top: height - 78, height: 44 }],
      xAxis: [
        { type: "category" as const, data: dates, boundaryGap: true, axisLabel: { show: false } },
        { type: "category" as const, data: dates, gridIndex: 1, axisLabel: { hideOverlap: true } },
      ],
      yAxis: [
        { type: "value" as const, scale: true, position: "right" as const },
        { type: "value" as const, gridIndex: 1, splitNumber: 2, axisLabel: { show: false }, splitLine: { show: false } },
      ],
      series: [
        {
          name: "Price", type: "candlestick" as const, data: bars.map((b) => b.live
            // 11 Dec: TWS's newer bar (not in the scan yet): same colours, hollow-ish and dashed so it reads as provisional
            ? { value: [b.open, b.close, b.low, b.high], itemStyle: { opacity: 0.6, borderType: "dashed" as const, borderWidth: 1.5, color: "transparent", color0: "transparent" } }
            : [b.open, b.close, b.low, b.high]),
          itemStyle: { color: up, color0: dn, borderColor: up, borderColor0: dn },
          markLine: ok(invalidation) ? {
            silent: true, symbol: "none", label: { formatter: `Invalidation ${invalidation.toFixed(2)}`, position: "insideEndTop" as const, color: tok("--amber") },
            lineStyle: { color: tok("--amber"), type: "dashed" as const }, data: [{ yAxis: invalidation }],
          } : undefined,
        },
        { name: "50-day average", type: "line" as const, data: sma(close, 50), showSymbol: false, lineStyle: { width: 1.2, color: tok("--blue") },
          tooltip: { valueFormatter: (v: unknown) => (ok(v) ? v.toFixed(2) : "—") } },
        {
          // 11 Dec: Yahoo's adjusted volumes are fractional; the tooltip printed them with many decimals
          name: "Volume", type: "bar" as const, tooltip: { valueFormatter: (v: unknown) => volText(v) }, xAxisIndex: 1, yAxisIndex: 1, data: bars.map((b) => ({ value: b.volume, itemStyle: { color: b.close >= b.open ? up : dn, opacity: 0.55 } })),
        },
      ],
    };
  }, [bars, invalidation, height]);
  return <Chart style={{ height }} option={option} />;
}

/** Profit and loss per structure ($) across the price range, with breakevens and spot marked. */
/** `fit`: gives up height before the page scrolls. */
export function PayoffChart({ x, y, now, spot, breakevens, height = 200, fit }: { x: number[]; y: number[]; now?: number[]; spot: number; breakevens: number[]; height?: number; fit?: boolean }) {
  const option = useMemo(() => {
    const g = tok("--green"), r = tok("--red");
    return {
      animation: false,
      tooltip: { trigger: "axis" as const, valueFormatter: (v: unknown) => (ok(v) ? `${v < 0 ? "−" : "+"}$${Math.abs(v).toFixed(0)}` : "—") },
      grid: { left: 52, right: 12, top: 32, bottom: 22 },   // two label rows on top: the price now, then the breakevens
      xAxis: { type: "category" as const, data: x, axisLabel: { hideOverlap: true, formatter: (v: string) => Number(v).toFixed(0) } },
      yAxis: { type: "value" as const, axisLabel: { formatter: (v: number) => `$${v}` } },
      series: [
        { name: "Profit", type: "line" as const, data: y.map((v) => Math.max(v, 0)), showSymbol: false, lineStyle: { width: 0 }, areaStyle: { color: g, opacity: 0.18 }, silent: true, tooltip: { show: false } },
        { name: "Loss", type: "line" as const, data: y.map((v) => Math.min(v, 0)), showSymbol: false, lineStyle: { width: 0 }, areaStyle: { color: r, opacity: 0.18 }, silent: true, tooltip: { show: false } },
        {
        name: now ? "At expiry" : "P&L", type: "line" as const, data: y, showSymbol: false, lineStyle: { width: 1.8, color: tok("--text") }, itemStyle: { color: tok("--text") },
        markLine: {
          silent: true, symbol: "none", label: { color: tok("--muted"), fontSize: 11 }, lineStyle: { color: tok("--dim"), type: "dashed" as const },
          data: [
            { xAxis: String(nearest(x, spot)), label: { formatter: `Now ${spot.toFixed(2)}`, distance: 16 } },
            ...breakevens.map((b) => ({ xAxis: String(nearest(x, b)), label: { formatter: `BE ${b.toFixed(2)}`, distance: 3 } })),
          ],
        },
        },
        ...(now ? [{ name: "Today", type: "line" as const, data: now, showSymbol: false, lineStyle: { width: 1.5, color: tok("--teal") }, itemStyle: { color: tok("--teal") } }] : []),
      ],
    };
  }, [x, y, now, spot, breakevens]);
  return fit ? <FitChart height={height} option={option} /> : <Chart style={{ height }} option={option} />;
}

function nearest(xs: number[], v: number): number {
  return xs.reduce((best, c) => (Math.abs(c - v) < Math.abs(best - v) ? c : best), xs[0]);
}

// ---- form controls (tokens only; there is no shared input component yet)
const box: CSSProperties = { background: "var(--panel2)", color: "var(--text)", border: "1px solid var(--line)", borderRadius: 6, padding: "4px 8px", font: "inherit", fontSize: 12 };

export function TextBox(p: { value: string; onChange: (v: string) => void; placeholder?: string; width?: number; label: string }) {
  return <input aria-label={p.label} style={{ ...box, width: p.width ?? 160 }} value={p.value} placeholder={p.placeholder} onChange={(e) => p.onChange(e.target.value)} />;
}

export function Check({ checked, onChange, children, title }: { checked: boolean; onChange: (v: boolean) => void; children: ReactNode; title?: string }) {
  return (
    <label title={title} style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer", color: checked ? "var(--text)" : "var(--muted)", fontSize: 12 }}>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />{children}
    </label>
  );
}

/** Segmented choice (pills). */
export function Seg<T extends string>({ items, value, onChange }: { items: { id: T; label: string; title?: string }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="subtabs" role="radiogroup">
      {items.map((i) => (
        <button key={i.id} role="radio" aria-checked={i.id === value} title={i.title} className={i.id === value ? "on" : ""} onClick={() => onChange(i.id)}>{i.label}</button>
      ))}
    </div>
  );
}

export function Row({ children, gap = 10 }: { children: ReactNode; gap?: number }) {
  return <div style={{ display: "flex", alignItems: "center", gap, flexWrap: "wrap" }}>{children}</div>;
}
