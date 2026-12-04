// Data hooks and tone helpers for the Stocks tab. GETs refetch when the shell's "r" key bumps refreshTick.
import { useCallback, useContext, useEffect, useState, createContext, createElement } from "react";
import { getJSON } from "../../ui/api";
import { FreshChip, FreshState, Tone } from "../../ui/components";
import { useHub } from "../../shell/context";
import type { Pick, Side } from "./types";

/** Last good answer per URL for this page load: a revisited panel shows it at once while the fresh one loads. */
const memo = new Map<string, unknown>();

export function useGet<J = unknown>(url: string | null, bump: unknown = 0) {
  const { refreshTick } = useHub();
  const [data, setData] = useState<J | null>(() => (url ? (memo.get(url) as J) ?? null : null));
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!url) { setData(null); setErr(null); return; }
    let live = true;
    if (memo.has(url)) setData(memo.get(url) as J);
    setLoading(true);
    getJSON<J>(url)
      .then((d) => { if (live) { memo.set(url, d); setData(d); setErr(null); } })
      .catch((e) => { if (live) { setData(null); setErr(String(e.message ?? e)); } })
      .finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [url, refreshTick, n, bump]);
  const reload = useCallback(() => setN((x) => x + 1), []);
  return { data, err, loading, reload };
}

/** A CSS token's computed value, for ECharts (canvas cannot read CSS variables). */
export function tok(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export const ok = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

// Freshness of every source (GET /api/freshness) for the panel header chips.
export const FreshCtx = createContext<Record<string, FreshState>>({});
export function useFreshMap(bump: unknown = 0): Record<string, FreshState> {
  const { data } = useGet<(FreshState & { source: string })[]>("/api/freshness", bump);
  return Object.fromEntries((data ?? []).map((f) => [f.source, f]));
}
export function Fresh({ src, label }: { src: string; label?: string }) {
  const m = useContext(FreshCtx);
  return createElement(FreshChip, { f: m[src], label });
}

export const regimeTone = (label: string | null | undefined): Tone => (label === "Risk-on" ? "g" : label === "Risk-off" ? "r" : label ? "a" : "n");
export const liqTone = (l: string): Tone => (l === "PASS" ? "g" : l === "CHECK" ? "a" : l === "FAIL" ? "r" : "n");
export const smsfTone = (s: string): Tone => (/^allow/i.test(s) ? "g" : /block|not/i.test(s) ? "r" : "a");
export const ivTone = (r: string): Tone => (/cheap/i.test(r) ? "g" : /rich|high/i.test(r) ? "a" : "n");

/** What the scanner shows for one pick: a tone + a short label (plain English, sentence case). */
export function signal(p: Pick): { tone: Tone; label: string; kind: "long" | "bear" | "dc" | "wash" | "wk" | "index" | "none" } {
  const side: Side = p.side;
  if (side === "LONG") return { tone: "g", label: p.setup_name || "Long setup", kind: "long" };
  if (side === "SHORT") return { tone: "r", label: p.setup_name || "Short setup", kind: "bear" };
  if (side === "BEAR") return { tone: "r", label: p.setup_name || "No new longs", kind: "bear" };
  if (side === "INDEX") return { tone: "b", label: "Index context", kind: "index" };
  if (p.dont_chase) return { tone: "a", label: "Don't chase", kind: "dc" };
  if (p.washout_watch) return { tone: "b", label: "Washout watch", kind: "wash" };
  if (p.weekly_watch) return { tone: "b", label: "Weekly watch", kind: "wk" };
  return { tone: "n", label: "No setup", kind: "none" };
}

export const LISTS = [
  { id: "long", label: "Longs", info: "Heavy-volume breakouts, 50-day reclaims, washout reversals and heavy up weeks. Shorts, when enabled, sit here too.", pick: (p: Pick) => p.side === "LONG" || p.side === "SHORT" },
  { id: "bear", label: "No new longs", info: "Quiet slides to 26-week lows and failed light-volume rallies. A reason to stay out of longs, not a short signal.", pick: (p: Pick) => p.side === "BEAR" },
  { id: "dc", label: "Don't chase", info: "Light-volume breakouts and rallies (rule 2): distrust them, they are not shorts.", pick: (p: Pick) => !!p.dont_chase },
  { id: "wash", label: "Washout watch", info: "Heavy selling into 26-week lows (rule 3): never a short. Wait for an up close in the top 40% of the day.", pick: (p: Pick) => !!p.washout_watch },
  { id: "wk", label: "Weekly", info: "Heavy-volume weekly bars worth a look.", pick: (p: Pick) => !!p.weekly_watch },
  { id: "all", label: "All", info: "Every ticker in the scan.", pick: () => true },
] as const;
export type ListId = (typeof LISTS)[number]["id"];

/** Position of the close inside its 26-week range, 0..1, from the pct-from-high / pct-from-low fields. */
export function rangePos(p: Pick): number | null {
  if (!ok(p.close) || !ok(p.pct_from_hi) || !ok(p.pct_from_lo)) return null;
  const hi = p.close / (1 + p.pct_from_hi / 100), lo = p.close / (1 + p.pct_from_lo / 100);
  return hi > lo ? Math.max(0, Math.min(1, (p.close - lo) / (hi - lo))) : null;
}

export const stateTone = (s: string): Tone =>
  /downtrend|avoid|broke/i.test(s) ? "r" : /pullback|reclaim|breakout/i.test(s) ? "g" : /jumped|extended|hedge/i.test(s) ? "a" : /range|chop/i.test(s) ? "b" : "n";
export const rollTone = (s: string | undefined): Tone => (s === "ROLL NOW" ? "r" : s === "ROLL SOON" ? "a" : s === "HOLD" ? "g" : "n");
