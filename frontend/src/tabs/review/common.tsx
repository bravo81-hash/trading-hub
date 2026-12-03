// Review tab helpers: the one data hook, the demo switch, source/freshness chips and a few layout bits.
import { ReactNode, useCallback, useEffect, useState } from "react";
import { getJSON } from "../../ui/api";
import { Banner, FreshChip, FreshState, Info, Pill } from "../../ui/components";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Obj = Record<string, any>;

export type Payload<T = Obj> = { demo: boolean; as_of: string; source: Obj; status: "ok" | "missing" | "running"; why?: string; error?: string | null } & T;

const KEY = "hub.review.demo";
export const readDemo = () => { try { return localStorage.getItem(KEY) === "1"; } catch { return false; } };
export const writeDemo = (on: boolean) => { try { localStorage.setItem(KEY, on ? "1" : "0"); } catch { /* private window */ } };

/** GET /api/review/<path> with ?demo=true when the demo switch is on. Re-fetches on `deps` and on the "r" key tick. */
export function useReview<T = Obj>(path: string, demo: boolean, tick: number, deps: unknown[] = []) {
  const [data, setData] = useState<Payload<T> | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);
  const load = useCallback(() => {
    setBusy(true);
    const sep = path.includes("?") ? "&" : "?";
    getJSON<Payload<T>>(`/api/review/${path}${demo ? `${sep}demo=true` : ""}`)
      .then((d) => { setData(d); setErr(null); })
      .catch((e) => { setData(null); setErr(String(e.message ?? e)); })
      .finally(() => setBusy(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, demo, ...deps]);
  useEffect(() => { load(); }, [load, tick]);
  return { data, err, busy, reload: load };
}

/** Freshness list from /api/freshness, for the live sources (ONE report, backtest). */
export function useFresh(tick: number) {
  const [f, setF] = useState<FreshState[] | null>(null);
  useEffect(() => { getJSON<(FreshState & { source: string })[]>("/api/freshness").then(setF).catch(() => setF(null)); }, [tick]);
  return (source: string) => (f as (FreshState & { source: string })[] | null)?.find((x) => x.source === source) ?? null;
}

export const DemoPill = () => <Pill tone="a">Demo data</Pill>;

/** Source chip for a panel: demo badge, or the live source's freshness; always an as-of tip. */
export function SourceChips({ p, fresh, label }: { p: Payload | null; fresh?: FreshState | null; label: string }) {
  if (!p) return null;
  const asOf = p.as_of ? p.as_of.replace("T", " ").slice(0, 16) : "unknown";
  const demoState: FreshState = { label, state: "ok", age_min: 0, error: null, last_ok: `${asOf} ET (synthetic demo data)` };
  return (
    <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
      {p.demo && <DemoPill />}
      <FreshChip f={p.demo ? demoState : fresh} label={label} />
    </span>
  );
}

/** What to show when a view has no data: the backend's reason, and the demo switch if it is off. */
export function MissingBanner({ p, err, demo, onDemo }: { p: Payload | null; err: string | null; demo: boolean; onDemo: () => void }) {
  if (err) return <Banner tone="r" title="Could not load">{err}</Banner>;
  if (!p) return <span className="muted">Loading…</span>;
  if (p.status === "ok") return null;
  return (
    <Banner tone="n" title={p.status === "running" ? "Running…" : "Nothing to show yet"}>
      {p.why ?? p.error ?? "The source has not been read yet."}{" "}
      {!demo && <button className="link" style={{ color: "var(--blue)" }} onClick={onDemo}>Show demo data</button>}
    </Banner>
  );
}

/** Responsive panel grid. `min` is the narrowest a column may get before it wraps. */
export function Grid({ children, cols, min = 360 }: { children: ReactNode; cols?: string; min?: number }) {
  return <div style={{ display: "grid", gridTemplateColumns: cols ?? `repeat(auto-fit, minmax(${min}px, 1fr))`, gap: 12, alignItems: "start", minWidth: 0 }}>{children}</div>;
}

/** Plain-English explanation kept out of the way (style checklist item 10). */
export function Explain({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="panel" style={{ padding: "8px 12px" }}>
      <summary style={{ cursor: "pointer", color: "var(--muted)" }}>{title}</summary>
      <div className="muted" style={{ marginTop: 8, lineHeight: 1.5 }}>{children}</div>
    </details>
  );
}

export const Disclaimer = () => (
  <p className="note" style={{ padding: "4px 2px" }}>
    Research and education only, not investment advice. Past results (yours, the backtest, and the PV record) do not predict future results.
    Demo data is synthetic. Nothing on this tab can place an order.
  </p>
);

/** Fraction (0..1) as a percent string with no decimals for rates; null stays null. */
export const rate = (x: number | null | undefined, d = 0): string | null => (typeof x === "number" && Number.isFinite(x) ? `${(x * 100).toFixed(d)}%` : null);
export const rr = (x: number | null | undefined): string | null => (typeof x === "number" && Number.isFinite(x) ? `${x < 0 ? "−" : x > 0 ? "+" : ""}${Math.abs(x).toFixed(2)}R` : null);

/** A theme token's current value, for chart series that need an explicit colour (canvas can't read var()). */
export const tok = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
