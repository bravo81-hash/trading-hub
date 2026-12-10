// Session step 1: the go / no-go verdict, the checks it is built from, and three daily pictures (SPX with a one-week
// VIX band, the two ratio gates, the VIX curve). The verdict is worked out by the backend (session/check.py), never typed.
import type * as echarts from "echarts";
import { useMemo } from "react";
import { Chart } from "../../ui/Chart";
import { Missing, Pill, Tag } from "../../ui/components";
import type { Tone } from "../../ui/components";
import { num } from "../../ui/fmt";
import { go } from "../../ui/route";
import { tok, type J } from "../market/data";
import { next, useStepKeys } from "./common";

const MARK: Record<string, { s: string; c: string }> = { ok: { s: "✓", c: "up" }, warn: { s: "!", c: "wa" }, fail: { s: "✕", c: "dn" }, missing: { s: "?", c: "muted" } };
const sizeTone = (s: string | null | undefined): Tone => (!s ? "n" : s === "Full size" ? "g" : s === "Stand aside" ? "r" : s.startsWith("Unknown") ? "n" : "a");

export function Check({ q }: { q: { data: J | null; err: string | null; loading: boolean; reload: () => void } }) {
  const d: J = q.data;
  useStepKeys({ Enter: () => next("check"), R: q.reload }, [q.reload]);
  if (!d) return <div className="panel"><Missing why={q.err ?? "loading"} /> {q.err ?? "Running the checks…"}</div>;
  const v = d.verdict;
  return (
    <div className="sx-body" style={{ gridTemplateColumns: "380px minmax(0, 1fr)", gridTemplateRows: "minmax(0, 1fr) auto" }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 10, minHeight: 0 }}>
        <div className={`sx-verdict ${v.tone}`}>
          <div className="l">Today's verdict</div>
          <div className="v">{v.label}</div>
          <div style={{ marginTop: 6 }}>{v.why}</div>
        </div>
        <div className="panel" style={{ flex: 1, display: "flex", flexDirection: "column", gap: 6, minHeight: 0, overflow: "hidden" }}>
          <div className="ph"><h3>What it allows today</h3><Tag kind="heuristic" /></div>
          <div className="sx-row"><b>Manage</b><span>open trades whose plan says act today</span><Pill tone="r">first</Pill></div>
          {(d.families ?? []).map((f: J) => (
            <div key={f.family} className="sx-row" title={[f.why, f.flips ? `Lifts at ${f.flips}` : null].filter(Boolean).join("\n")}>
              <b>{f.label}</b><span className="muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{f.flips ? `lifts at ${f.flips}` : f.why}</span>
              <Pill tone={f.state === "missing" ? "n" : v.state === "go" || v.state === "closed" ? sizeTone(f.size) : "r"}>{f.size == null ? "unknown" : v.state === "closed" ? `${f.size} · plan` : v.state === "go" ? f.size : f.state === "fail" ? "stopped" : "no entries"}</Pill>
            </div>
          ))}
          {!d.families?.length && <div className="muted"><Missing why="readiness not computed" /> No per-structure sizes (Market readiness).</div>}
          <div className="note" style={{ marginTop: "auto" }}>Per structure: Readiness's size, then its own gates (A14 and calendars stop at VIX/VIX3M 0.90; F49, put BWB, fly one size down to 1.00). Hover a row for what lifts it. A check with no data counts as not passed, so it can only make the verdict stricter. In market hours, stale IBKR positions, option marks or chain block new entries; daily signals (regime, big-move, readiness) are meant to use the last close and say so. Hover a row for its notes.</div>
        </div>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gridTemplateRows: "auto auto auto minmax(0, 1fr)", gap: 10, minHeight: 0 }}>
        {d.checks.map((c: J) => (
          <div key={c.id} className={`panel sx-ck ${c.state}`} onClick={() => c.link && go(...(c.link.split("/") as [string, string?]))} title={c.sub ?? ""}>
            <div className="h">{c.label}{c.tag && <span className="tag">{c.tag}</span>}<span className={`st ${MARK[c.state].c}`}>{MARK[c.state].s}</span></div>
            <div className={`v ${c.state === "fail" ? "dn" : c.state === "warn" ? "wa" : ""}`}>{c.value ?? <Missing why={c.sub ?? "no data"} />}</div>
            <div className="x">{c.sub ?? ""}</div>
            {c.asof && <div className="note" style={{ marginTop: "auto", color: c.asof === "live" || String(c.asof).includes("live") || c.asof === "now" ? "var(--dim)" : "var(--muted)" }}>as of {c.asof}</div>}
          </div>
        ))}
        <Pictures c={d.charts} />
      </div>
      <div className="sx-next" style={{ gridColumn: "1 / 3" }}>
        <span className="keys"><span className="k">Enter</span> next · <span className="k">1</span>–<span className="k">4</span> jump to a step · <span className="k">R</span> re-check · click a check to open its tab</span>
        <span style={{ flex: 1 }} />
        <button className="btn" onClick={q.reload}>{q.loading ? "Checking…" : "Re-check now"}</button>
        <button className="go" onClick={() => next("check")}>Next: manage open trades →</button>
      </div>
    </div>
  );
}

function Pictures({ c }: { c: J }) {
  const opts = useMemo(() => {
    if (!c || c.missing) return null;
    const blue = tok("--blue"), amber = tok("--amber"), dim = tok("--dim"), violet = tok("--violet"), red = tok("--red");
    const grid = { left: 52, right: 10, top: 22, bottom: 22 };
    const legend = { top: 0, right: 0, itemHeight: 2, textStyle: { fontSize: 10 } };
    const b = c.band;
    const last = c.spx?.length ? c.spx[c.spx.length - 1][0] : null;
    const spx: echarts.EChartsOption = {
      grid, tooltip: { trigger: "axis" }, xAxis: { type: "time" }, yAxis: { type: "value", scale: true },
      series: [{ type: "line", name: "SPX", data: c.spx, lineStyle: { color: blue, width: 1.8 }, areaStyle: { color: blue, opacity: 0.06 },
        markArea: b && last ? { silent: true, itemStyle: { color: amber, opacity: 0.08 }, label: { show: false }, data: [[{ yAxis: b.spot - b.sd_week, xAxis: c.spx[Math.max(0, c.spx.length - 6)][0] }, { yAxis: b.spot + b.sd_week, xAxis: last }]] } : undefined,
        markLine: b ? { symbol: "none", silent: true, lineStyle: { color: amber, type: "dashed" }, label: { color: amber, fontSize: 10, formatter: (p: J) => p.name }, data: [{ name: `+1σ wk ${num(b.spot + b.sd_week)}`, yAxis: b.spot + b.sd_week }, { name: `−1σ wk ${num(b.spot - b.sd_week)}`, yAxis: b.spot - b.sd_week }] } : undefined }],
    };
    const ratios: echarts.EChartsOption = {
      grid, legend, tooltip: { trigger: "axis" }, xAxis: { type: "time" }, yAxis: { type: "value", scale: true },
      series: [
        { type: "line", name: "VIX/VIX3M", data: c.ivts, lineStyle: { color: blue, width: 1.8 },
          markLine: { symbol: "none", silent: true, lineStyle: { color: red, type: "dashed" }, label: { color: red, fontSize: 10, formatter: `gate ${c.ts_max}` }, data: [{ yAxis: c.ts_max }] } },
        { type: "line", name: "VIX9D/VIX", data: c.front, lineStyle: { color: violet, width: 1.4 },
          markLine: { symbol: "none", silent: true, lineStyle: { color: violet, type: "dotted" }, label: { color: violet, fontSize: 10, formatter: `A14 ${c.front_max}` }, data: [{ yAxis: c.front_max }] } }],
    };
    const keys = Object.keys(c.curve ?? {});
    const curve: echarts.EChartsOption = {
      grid, legend, tooltip: { trigger: "axis" }, xAxis: { type: "category", data: keys }, yAxis: { type: "value", scale: true },
      series: [{ type: "line", name: "today", data: keys.map((k) => c.curve[k].now), lineStyle: { color: blue, width: 2 }, itemStyle: { color: blue }, symbol: "circle" },
        { type: "line", name: "5 sessions ago", data: keys.map((k) => c.curve[k].ago), lineStyle: { color: dim, type: "dashed" }, itemStyle: { color: dim }, symbol: "circle" }],
    };
    return { spx, ratios, curve };
  }, [c]);
  if (!opts) return <div className="panel" style={{ gridColumn: "1 / 4" }}><Missing why={c?.error ?? "no market history"} /> No market history for the pictures yet (Market → refresh).</div>;
  const box = (title: string, right: string, o: echarts.EChartsOption) => (
    <div className="panel" style={{ display: "flex", flexDirection: "column", minHeight: 0 }}>
      <div className="ph" style={{ marginBottom: 2 }}><h3>{title}</h3><span className="muted" style={{ fontSize: 11 }}>{right}</span></div>
      <Chart option={o} style={{ flex: 1, height: "auto", minHeight: 120 }} />
    </div>
  );
  return (
    <>
      {box("SPX, last 60 sessions", c.band ? `±1σ week ${num(c.band.sd_week)} pts (VIX ${num(c.band.vix, 1)})` : "", opts.spx)}
      {box("The two ratio gates", "daily closes", opts.ratios)}
      {box("VIX curve", "today vs 5 sessions ago", opts.curve)}
    </>
  );
}
