// Index tab shared bits: conflict / SMSF badges, check rows, risk-graph chart.
import { ReactNode } from "react";
import { Chart } from "../../ui/Chart";
import { Dot, Pill, Tone } from "../../ui/components";
import { ok, tok, type J } from "../market/data";

export type Conflict = { kind: "opposite" | "same" | "avoid"; blocking: boolean; text: string };
export type Cand = J & { conflicts?: Conflict[]; blocked?: boolean; conflict_check?: string; smsf?: { status: string; note: string } | null };

/** A13 + SMSF on one candidate: blocked (red), adds to a position (amber), not checked (grey), SMSF status. */
export function Flags({ c }: { c: Cand }) {
  const out: ReactNode[] = [];
  const cs: Conflict[] = c.conflicts ?? [];
  if (c.blocked) out.push(<span key="b" title={cs.filter((x) => x.blocking).map((x) => x.text).join("\n")}><Pill tone="r">conflict</Pill></span>);
  else if (cs.length) out.push(<span key="s" title={cs.map((x) => x.text).join("\n")}><Pill tone="a">adds to a position</Pill></span>);
  if (c.conflict_check && c.conflict_check !== "live") out.push(<span key="n" title="Positions were not read, so conflicts are unknown"><Pill tone="n">positions not checked</Pill></span>);
  if (c.smsf && c.smsf.status !== "Allowed") out.push(<span key="m" title={c.smsf.note}><Pill tone={c.smsf.status === "Blocked" ? "r" : "a"}>SMSF {c.smsf.status.toLowerCase()}</Pill></span>);
  return <>{out}</>;
}

const checkTone = (v: boolean | null | undefined): Tone => (v === true ? "g" : v === false ? "r" : "n");

/** One rule check: green pass, red fail, grey unknown (an input is missing: never shown as a pass). */
export function Check({ ok: v, children, value }: { ok: boolean | null | undefined; children: ReactNode; value?: ReactNode }) {
  return (
    <div className="check" style={{ display: "flex", gap: 6, alignItems: "baseline", fontSize: 12, margin: "3px 0" }}>
      <Dot tone={checkTone(v)} />
      <span>{children}{value != null && <span className="muted"> · {value}</span>}{v == null && <span className="muted"> (unknown)</span>}</span>
    </div>
  );
}

/** Filter set from FLY (F4): {name: {ok, value, rule}}. */
export function Filters({ f }: { f: Record<string, { ok: boolean | null; value: number | null; rule: string }> | undefined }) {
  if (!f) return null;
  return <>{Object.entries(f).map(([k, v]) => <Check key={k} ok={v.ok} value={ok(v.value) ? v.value.toFixed(k === "skew" ? 2 : 0) : "—"}>{k}: {v.rule}</Check>)}</>;
}

export const passCount = (f: Record<string, { ok: boolean | null }> | undefined) => {
  const vals = Object.values(f ?? {});
  return { n: vals.length, pass: vals.filter((v) => v.ok === true).length, unknown: vals.filter((v) => v.ok == null).length };
};

/** P&L curves vs index level ($ per lot), with the spot and strikes marked. */
export function Curve({ x, series, spot, strikes, height = 220 }: { x: number[]; series: { name: string; data: number[]; dash?: boolean; color?: string }[]; spot?: number; strikes?: number[]; height?: number }) {
  const marks = [...(ok(spot) ? [{ xAxis: spot, name: "spot" }] : []), ...(strikes ?? []).map((k) => ({ xAxis: k, name: String(k) }))];
  return (
    <Chart style={{ height }} option={{
      tooltip: { trigger: "axis", valueFormatter: (v: unknown) => (ok(v) ? `$${Math.round(v).toLocaleString()}` : "—") },
      legend: { top: 0, right: 0, itemWidth: 14, itemHeight: 6 },
      grid: { left: 52, right: 12, top: 24, bottom: 24 },
      xAxis: { type: "value", min: Math.min(...x), max: Math.max(...x), axisLabel: { hideOverlap: true } },
      yAxis: { type: "value", scale: true },
      series: series.map((s, i) => ({
        name: s.name, type: "line", showSymbol: false, data: x.map((v, j) => [v, s.data[j]]),
        lineStyle: { width: i === 0 ? 1.8 : 1.2, type: s.dash ? "dashed" : "solid", color: s.color },
        markLine: i === 0 ? { silent: true, symbol: "none", label: { show: false }, lineStyle: { color: tok("--dim"), type: "dashed" },
          data: [{ yAxis: 0 }, ...marks] } : undefined,
      })),
    }} />
  );
}

export const exp8 = (e: string | null | undefined) => (e && e.length === 8 ? `${e.slice(6, 8)}/${e.slice(4, 6)}/${e.slice(2, 4)}` : e ?? "—");
