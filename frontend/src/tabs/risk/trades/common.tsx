// Small C3-only helpers built on the shared kit (no new styling, token colours only).
import { ReactNode } from "react";
import { Banner, FreshChip, Tag } from "../../../ui/components";
import { pnl, signClass } from "../../../ui/fmt";
import type { Meta } from "./data";

/** Panel header right side: source freshness + model badge (+ demo label). */
export function Head({ m, extra }: { m: Meta | null; extra?: ReactNode }) {
  return (
    <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
      {extra}
      {m?.demo && <span className="tag" title={m.source ?? "demo"}>demo data</span>}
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

/** A P&L cell tinted green/red by size (token colours mixed with transparency). */
export function HeatCell({ v, full, title }: { v: number; full: number; title?: string }) {
  const w = Math.round(Math.min(Math.abs(v) / (full || 1), 1) * 40);
  const bg = `color-mix(in srgb, var(${v >= 0 ? "--green" : "--red"}) ${w}%, transparent)`;
  return <td className={`r num ${signClass(v)}`} style={{ background: bg }} title={title}>{pnl(v)}</td>;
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
