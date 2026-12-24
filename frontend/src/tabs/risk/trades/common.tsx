// Small C3-only helpers built on the shared kit (no new styling, token colours only).
import { ReactNode } from "react";
import { Banner, FreshChip, Pill, Tag } from "../../../ui/components";
import { day, num } from "../../../ui/fmt";
import type { Meta, VolShift } from "./data";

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
export const SHIFT_TIP = "What if options got dearer or cheaper? In points of 30-day volatility. Options with more than 30 days left move less, by the square root of time: at 120 days, half. A rule of thumb, not measured.";
/** What the volatility slider really adds to each expiry of the trade drawn. */
export function ShiftNote({ s }: { s?: VolShift }) {
  if (!s?.length) return null;
  const each = s.map((x) => `${day(x.expiry)?.replace(/^\w+\s/, "")} ${num(x.pts, Number.isInteger(x.pts) ? 0 : 1, true)}`);
  return <span className="muted num clip1" style={{ fontSize: 12 }} title={`${each.join("\n")}\n${SHIFT_TIP}`}>{each.slice(0, 3).join(" · ")}{s.length > 3 ? " …" : ""}</span>;
}

export function Knob({ label, v, set, min, max, fmt, tip }: { tip?: string; label: string; v: number; set: (n: number) => void; min: number; max: number; fmt: (n: number) => string }) {
  return (
    <label style={{ display: "inline-flex", gap: 8, alignItems: "center" }} className="muted" title={tip}>
      {label}
      <input type="range" min={min} max={max} step={1} value={v} onChange={(e) => set(+e.target.value)} style={{ width: 140 }} />
      <b className="num" style={{ minWidth: 58, color: "var(--text)" }}>{fmt(v)}</b>
    </label>
  );
}

export { ITabs } from "../../../ui/components";

export { usePaged } from "../../../ui/paged";
