// Small C3-only helpers built on the shared kit (no new styling, token colours only).
import { ReactNode, useEffect, useState } from "react";
import { Banner, FreshChip, Pill, Tag } from "../../../ui/components";
import type { Meta } from "./data";

/** Panel header right side: source freshness + model badge (+ demo label). */
export function Head({ m, extra }: { m: Meta | null; extra?: ReactNode }) {
  return (
    <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
      {extra}
      {m?.demo && <span className="tag" title={m.source ?? "demo"}>demo data</span>}
      {(m?.unmatched_legs ?? 0) > 0 && <span title="ONE legs with no matching IBKR position: those trades are partly priced"><Pill tone="a">{m!.unmatched_legs} leg{m!.unmatched_legs! > 1 ? "s" : ""} without an IBKR mark</Pill></span>}
      {(m?.unclassified_trades ?? 0) > 0 && <span title="Their ONE name names no strategy (A14, F49, TE...): no card plan and no A14 rule check for them"><Pill tone="a">{m!.unclassified_trades} trade{m!.unclassified_trades! > 1 ? "s" : ""} with no strategy</Pill></span>}
      {(m?.unmapped_one_accounts?.length ?? 0) > 0 && <span title={`Add them to positions.one_accounts in settings: ${m!.unmapped_one_accounts!.join(", ")}`}><Pill tone="a">{m!.unmapped_one_accounts!.length} ONE account(s) not mapped</Pill></span>}
      <Tag kind="model" />
      <FreshChip f={m?.freshness} label="Option marks" />
    </span>
  );
}

/** Missing/error states shared by every C3 view. Returns null when the data can be shown. */
export function State({ m, err }: { m: Meta | null; err: string | null }) {
  if (err) return <Banner tone="r" title="Couldn't load the Risk figures">{err}</Banner>;
  if (!m) return <Banner tone="n" title="Loading…" />;
  if (m.status === "missing") return <Banner tone="n" title="No option marks yet">{m.why ?? "Nothing to price."} Nothing here is shown as zero until the marks arrive.</Banner>;
  return null;
}

/** Inline grid helper for dense layouts. */
export const grid = (cols: string, gap = 12) => ({ display: "grid", gridTemplateColumns: cols, gap, alignItems: "start" as const });

/** Read a CSS token (charts need colour strings). */
export const tok = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** Labelled range slider used by the graph controls. */
export function Knob({ label, v, set, min, max, fmt }: { label: string; v: number; set: (n: number) => void; min: number; max: number; fmt: (n: number) => string }) {
  return (
    <label style={{ display: "inline-flex", gap: 8, alignItems: "center" }} className="muted">
      {label}
      <input type="range" min={min} max={max} step={1} value={v} onChange={(e) => set(+e.target.value)} style={{ width: 140 }} />
      <b className="num" style={{ minWidth: 58, color: "var(--text)" }}>{fmt(v)}</b>
    </label>
  );
}

/** Second-level view switch inside a panel (same look as the Risk group views). */
export function ITabs<T extends string>({ items, value, onChange }: { items: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="itabs" role="tablist" style={{ borderBottom: "none" }}>
      {items.map((x) => <button key={x.id} role="tab" aria-selected={value === x.id} className={value === x.id ? "on" : ""} onClick={() => onChange(x.id)}>{x.label}</button>)}
    </div>
  );
}

/** Show `n` rows at a time so a table never makes the screen scroll; the pager says how many rows there are in all. */
export function usePaged<R>(rows: R[] | null | undefined, n: number): [R[] | null | undefined, ReactNode] {
  const [p, setP] = useState(0);
  const total = rows?.length ?? 0;
  const pages = Math.max(1, Math.ceil(total / n));
  useEffect(() => { if (p > pages - 1) setP(pages - 1); }, [p, pages]);
  const cur = Math.min(p, pages - 1);
  const slice = rows ? rows.slice(cur * n, cur * n + n) : rows;
  const pager = pages > 1 ? (
    <span style={{ display: "inline-flex", gap: 6, alignItems: "center", fontSize: 11.5 }} className="muted num">
      <button className="btn" style={{ padding: "1px 8px" }} disabled={cur === 0} onClick={() => setP(cur - 1)} aria-label="Previous page">‹</button>
      {cur * n + 1}–{Math.min(total, cur * n + n)} of {total}
      <button className="btn" style={{ padding: "1px 8px" }} disabled={cur >= pages - 1} onClick={() => setP(cur + 1)} aria-label="Next page">›</button>
    </span>
  ) : null;
  return [slice, pager];
}
