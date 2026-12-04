// Market tab data helpers: one GET per panel, re-fetched on "r" (refreshTick) or after a POST.
import { createContext, createElement, useCallback, useContext, useEffect, useState } from "react";
import { FreshChip, FreshState } from "../../ui/components";
import { getJSON } from "../../ui/api";
import { useHub } from "../../shell/context";
import type { Tone } from "../../ui/components";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type J = any;

/** Last good answer per URL for this page load: a revisited panel shows it at once while the fresh one loads. */
const memo = new Map<string, J>();

export function useGet(url: string | null, bump = 0): { data: J | null; err: string | null; loading: boolean; reload: () => void } {
  const { refreshTick } = useHub();
  const [n, setN] = useState(0);
  const [data, setData] = useState<J | null>(() => (url ? memo.get(url) ?? null : null));
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!url) return;
    let live = true;
    if (memo.has(url)) setData(memo.get(url));
    setLoading(true);
    getJSON<J>(url)
      .then((d) => { if (!live) return; if (d && d.missing === true) { memo.delete(url); setData(null); setErr(d.error ?? "no data yet"); } else { memo.set(url, d); setData(d); setErr(d?.error ?? null); } })
      .catch((e) => { if (live) { setData(null); setErr(String(e.message ?? e)); } })
      .finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [url, refreshTick, n, bump]);
  const reload = useCallback(() => setN((x) => x + 1), []);
  return { data, err, loading, reload };
}

/** A CSS token's computed value, for ECharts (canvas can't read CSS variables). */
export function tok(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export const ok = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
export const toneOf = (t: string | null | undefined): Tone => (t === "green" ? "g" : t === "red" ? "r" : t === "amber" ? "a" : "n");
export const kindTone = (k: string): Tone => (k === "sitout" ? "r" : k === "caution" ? "a" : k === "take" ? "g" : "n");
export const sizeTone = (s: string | null | undefined): Tone =>
  !s ? "n" : s.startsWith("Full") ? "g" : s.startsWith("Stand") ? "r" : "a";
/** "Unknown: N condition(s) can't be checked" = a size input is missing: shown amber, never as a size. */
export const unknownSize = (s: string | null | undefined): boolean => !!s && s.startsWith("Unknown");
export const sizeLabel = (s: string | null | undefined): string | null => (s == null ? null : unknownSize(s) ? "Unknown" : s);
export const bandTone = (b: string | null | undefined): Tone =>
  b === "backwardation" ? "r" : b === "flat" ? "a" : b === "steep" || b === "normal" ? "g" : "n";

export function lineOption(dates: string[], series: { name: string; data: (number | null)[]; color?: string; dash?: boolean; area?: boolean }[],
  opts: { yMin?: number; yMax?: number; marks?: number[]; digits?: number } = {}) {
  return {
    tooltip: { trigger: "axis" as const, valueFormatter: (v: unknown) => (ok(v) ? v.toFixed(opts.digits ?? 2) : "—") },
    legend: series.length > 1 ? { top: 0, right: 0, itemWidth: 14, itemHeight: 6 } : undefined,
    grid: { left: 42, right: 10, top: series.length > 1 ? 22 : 10, bottom: 22 },
    xAxis: { type: "category" as const, data: dates, axisLabel: { hideOverlap: true } },
    yAxis: { type: "value" as const, scale: true, min: opts.yMin, max: opts.yMax },
    series: series.map((s, i) => ({
      name: s.name, type: "line" as const, data: s.data, showSymbol: false, connectNulls: false,
      lineStyle: { width: i === 0 ? 1.8 : 1.2, type: s.dash ? ("dashed" as const) : ("solid" as const), color: s.color },
      itemStyle: s.color ? { color: s.color } : undefined,
      areaStyle: s.area ? { opacity: 0.08 } : undefined,
      markLine: i === 0 && opts.marks ? { silent: true, symbol: "none", lineStyle: { color: tok("--dim"), type: "dashed" as const }, label: { show: false }, data: opts.marks.map((y) => ({ yAxis: y })) } : undefined,
    })),
  };
}

// Freshness of each source (GET /api/freshness), shared by every Market panel's header chip.
export const FreshCtx = createContext<Record<string, FreshState>>({});
export function useFreshMap(bump = 0): Record<string, FreshState> {
  const { data } = useGet("/api/freshness", bump);
  return Object.fromEntries(((data as (FreshState & { source: string })[]) ?? []).map((f) => [f.source, f]));
}
export function Fresh({ src, label }: { src: string; label?: string }) {
  const m = useContext(FreshCtx);
  return createElement(FreshChip, { f: m[src], label });
}
