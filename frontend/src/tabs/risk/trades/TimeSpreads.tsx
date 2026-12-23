// Risk → Trades & plans → Time spreads (8 Dec 2026, Bhavik): the front/back IV ratio of every held calendar, diagonal and
// fly + calendar, from entry to now. A long calendar is short the front month, so a falling ratio helps and a rising
// one hurts, whatever overall IV does. History is the 15:40 ET surface the hub records for SPX and RUT; "now" is the
// live leg marks. Heuristic reading of the position, not a backtested signal. Missing stays missing.
import type * as echarts from "echarts";
import { useEffect, useMemo, useState } from "react";
import { Chart } from "../../../ui/Chart";
import { Banner, Missing, Pill, Tag, Tile, type Tone } from "../../../ui/components";
import { num } from "../../../ui/fmt";
import { usePick } from "../../../ui/pickbar";
import { useHub } from "../../../shell/context";
import { State, tok } from "./common";
import { Meta, useRisk } from "./data";

type Pt = { date: string | null; front: number; back: number; ratio: number; live?: boolean };
export type IvRatio = {
  id: string; name: string; account: string; underlying: string; kind: "long" | "short"; opened: string | null;
  front: { expiry: string; strike: number; rights: string[] }; back: { expiry: string; strike: number; rights: string[] };
  now: Pt | null; entry: Pt | null; change: number | null; state: "helping" | "hurting" | "flat" | null;
  points: Pt[]; skipped: number; why: string | null; reading: string;
};
type Resp = Meta & { trades: IvRatio[]; flat: number };

const TONE: Record<string, Tone> = { helping: "g", hurting: "r", flat: "n" };
const exp = (e: string) => `${e.slice(4, 6)}/${e.slice(6)}`;

export function RatioPill({ r }: { r: IvRatio }) {
  if (!r.state) return <span className="muted" title={r.why ?? ""}>—</span>;
  return <span title={r.reading}><Pill tone={TONE[r.state]}>{r.state} {r.change != null ? `${r.change > 0 ? "+" : ""}${num(r.change, 3)}` : ""}</Pill></span>;
}

export function RatioChart({ r, height = "100%" }: { r: IvRatio; height?: number | string }) {
  const opt = useMemo<echarts.EChartsOption>(() => {
    const pts = [...r.points, ...(r.now?.live ? [{ ...r.now, date: "now" }] : [])];
    const xs = pts.map((p) => p.date ?? "");
    return {
      tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? v.toFixed(v < 5 ? 3 : 1) : String(v)) },
      legend: { data: ["Front IV", "Back IV", "Ratio"], top: 0, textStyle: { color: tok("--muted"), fontSize: 13 } },
      grid: { left: 46, right: 56, top: 34, bottom: 28 },
      xAxis: { type: "category", data: xs, axisLabel: { color: tok("--muted"), formatter: (v: string) => (v === "now" ? "now (live)" : v.slice(5, 10)) } },
      yAxis: [
        { type: "value", name: "IV", scale: true, axisLabel: { color: tok("--muted") }, splitLine: { lineStyle: { color: tok("--line2") } } },
        { type: "value", name: "front ÷ back", scale: true, axisLabel: { color: tok("--muted"), formatter: (v: number) => v.toFixed(2) }, splitLine: { show: false } },
      ],
      series: [
        { name: "Front IV", type: "line", data: pts.map((p) => p.front), symbolSize: 6, lineStyle: { color: tok("--blue"), width: 2 }, itemStyle: { color: tok("--blue") } },
        { name: "Back IV", type: "line", data: pts.map((p) => p.back), symbolSize: 6, lineStyle: { color: tok("--green"), width: 2 }, itemStyle: { color: tok("--green") } },
        { name: "Ratio", type: "line", yAxisIndex: 1, data: pts.map((p) => p.ratio), symbolSize: 8, lineStyle: { color: tok("--amber"), width: 3 }, itemStyle: { color: tok("--amber") },
          markLine: r.entry ? { symbol: "none", label: { formatter: `entry ratio ${r.entry.ratio.toFixed(3)}`, position: "insideStartTop", color: tok("--muted"), fontSize: 12 }, lineStyle: { type: "dashed", color: tok("--dim") }, data: [{ yAxis: r.entry.ratio }] } : undefined },
      ],
    };
  }, [r]);
  if (!r.points.length && !r.now) return <p className="muted"><Missing why={r.why ?? "no IV yet"} /> {r.why}</p>;
  return <Chart option={opt} style={{ height }} />;
}

export default function TimeSpreadsView() {
  const { account, refreshTick } = useHub();
  const { data, err } = useRisk<Resp>("/api/risk/ivratio", { account: account === "All" ? undefined : account }, refreshTick);
  const all = data?.status === "ok" ? data.trades : [];
  const pick = usePick(data?.status === "ok" ? data.trades : null, (x) => ({ name: x.name, ticker: x.underlying, expiries: [x.front.expiry, x.back.expiry] }), true), rows = pick.rows ?? [];
  const [sel, setSel] = useState<string | null>(null);
  useEffect(() => { if (rows.length && !rows.some((r) => r.id === sel)) setSel(rows[0].id); }, [rows]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!data || data.status !== "ok") return <State m={data} err={err} />;
  if (!all.length) return <Banner tone="n" title="No time spreads held">No open trade has short options in a nearer expiry and long options in a later one{account !== "All" ? ` in ${account}` : ""}.</Banner>;
  const r = rows.find((x) => x.id === sel) ?? rows[0] ?? all[0];
  return (
    <div className="ivr fit">
      <div className="panel ivr-list">
        <div className="ph"><h3>Held time spreads</h3><Tag kind="heuristic" /></div>
        {pick.bar}{!rows.length && <p className="muted">No time spread matches the filter.</p>}
        {rows.map((x) => (
          <button key={x.id} className={`ivr-row ${x.id === r.id ? "on" : ""}`} onClick={() => setSel(x.id)}>
            <span className="ivr-n"><b>{x.name}</b><span className="muted">{x.account} · {x.underlying} · {exp(x.front.expiry)}/{exp(x.back.expiry)}</span></span>
            <span className="ivr-v"><b>{x.now ? num(x.now.ratio, 3) : "—"}</b><RatioPill r={x} /></span>
          </button>
        ))}
      </div>
      <div className="ivr-main">
        <div className="tiles compact" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
          <Tile label={`Front IV · ${exp(r.front.expiry)} ${num(r.front.strike, 0)}${r.front.rights.join("")}`} value={r.now ? `${num(r.now.front, 1)}` : null} why={r.why ?? "no mark"}
            sub={r.entry ? `entry ${num(r.entry.front, 1)} · ${r.kind === "long" ? "you sold this" : "you own this"}` : undefined} />
          <Tile label={`Back IV · ${exp(r.back.expiry)} ${num(r.back.strike, 0)}${r.back.rights.join("")}`} value={r.now ? `${num(r.now.back, 1)}` : null} why={r.why ?? "no mark"}
            sub={r.entry ? `entry ${num(r.entry.back, 1)} · ${r.kind === "long" ? "you own this" : "you sold this"}` : undefined} />
          <Tile label="Ratio front ÷ back" value={r.now ? num(r.now.ratio, 3) : null} why={r.why ?? "no mark"}
            info={`${r.now?.live ? "Now from the live leg marks." : "Now = the last recorded session (no live mark on every leg)."} Entry = the first recorded session on or after ${r.opened ?? "the open"}.`}
            sub={r.entry ? `entry ${num(r.entry.ratio, 3)} · ${r.change != null ? `${r.change > 0 ? "+" : ""}${num(r.change, 3)}` : "—"}` : "no entry reading"} />
          <Tile label="For this trade" info={r.reading} value={r.state ? r.state[0].toUpperCase() + r.state.slice(1) : null} why={r.why ?? "no entry reading"}
            valueClass={r.state === "helping" ? "up" : r.state === "hurting" ? "dn" : ""}
            sub={r.state === "flat" ? `moved less than ${data.flat}` : r.kind === "long" ? "long calendar: falling ratio helps" : "reverse calendar: rising ratio helps"} />
        </div>
        <div className="panel" style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
          <div className="ph"><h3>{r.name}: front and back IV since entry</h3>
            <span className="muted" style={{ fontSize: 12 }}>{r.points.length} recorded session{r.points.length === 1 ? "" : "s"}{r.skipped ? ` · ${r.skipped} skipped (strikes or expiry not on that day's surface)` : ""}</span></div>
          {r.why && <div className="note">{r.why}</div>}
          <div style={{ flex: 1, minHeight: 0 }}><RatioChart r={r} /></div>
        </div>
      </div>
    </div>
  );
}
