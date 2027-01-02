// Today › Go / no-go: the verdict, the checks it is built from, and three daily pictures (SPX with a one-week
// VIX band, the two ratio gates, the VIX curve). The verdict is worked out by the backend (session/check.py), never typed.
import type * as echarts from "echarts";
import { useMemo } from "react";
import { Chart } from "../../ui/Chart";
import { EnginePill, Info, Missing, Pill, Tag } from "../../ui/components";
import type { Tone } from "../../ui/components";
import { num } from "../../ui/fmt";
import { refreshSteps, summary } from "../../shell/line";
import { viewOf } from "../../shell/nav";
import { startRefresh } from "../../shell/Refresh";
import { useLine } from "../../shell/useLine";
import { useHub } from "../../shell/context";
import { go } from "../../ui/route";
import { tok, type J } from "../market/data";
import { Foot } from "./ctx";
import { useStepKeys } from "./keys";

const MARK: Record<string, { s: string; c: string }> = { ok: { s: "✓", c: "up" }, warn: { s: "!", c: "wa" }, fail: { s: "✕", c: "dn" }, missing: { s: "?", c: "muted" } };
const sizeTone = (s: string | null | undefined): Tone => (!s ? "n" : s === "Watch only" ? "n" : s === "Full size" ? "g" : s === "Stand aside" ? "r" : s.startsWith("Unknown") ? "n" : "a");

function FamPill({ f, v, sym }: { f: J; v: J; sym?: string }) {
  const txt = f.size == null ? "unknown" : v.state === "closed" ? `${f.size} · plan` : v.state === "go" ? f.size : f.state === "fail" ? "stopped" : "no entries";
  return <Pill tone={f.state === "missing" ? "n" : v.state === "go" || v.state === "closed" ? sizeTone(f.size) : "r"}>{sym ? <><b style={{ fontWeight: 700 }}>{sym}</b> {SHORT[txt] ?? txt}</> : txt}</Pill>;
}

/** 11 Dec (guardrails): one account over its limit blocks that account only: "SMSF over limit · Borg, MGN open". */
const limitsValue = (c: J) => (c.id === "limits" && c.blocked?.length && c.open?.length
  ? <>{c.unsure?.length ? c.value : `${c.blocked.join(", ")} over limit`} <span style={{ fontSize: 13.5, fontWeight: 600, color: "var(--green)" }}>· {c.open.join(", ")} open</span></>
  : c.value);
const SHORT: Record<string, string> = { "Full size": "Full", "Half size": "Half", "Quarter size": "Quarter", "Stand aside": "Aside" };

export function Check({ q }: { q: { data: J | null; err: string | null; loading: boolean; reload: () => void } }) {
  const d: J = q.data;
  const { line, now } = useLine();
  const { account } = useHub();
  // Checking again only means something on fresh quotes: read what is old first, then the page reloads by itself.
  const { steps, fixes } = refreshSteps(line, viewOf("today/check")!.needs);
  const again = () => (fixes ? void startRefresh({ steps, account }) : q.reload());
  const sum = summary(line, viewOf("today/check")!.needs, now);
  useStepKeys({ R: again }, [fixes, steps.join(), account, q.reload]);
  if (!d) return <div className="panel"><Missing why={q.err ?? "loading"} /> {q.err ?? "Running the checks…"}</div>;
  const v = d.verdict;
  return (
    <div className="td-body" style={{ gridTemplateColumns: "minmax(270px, 330px) minmax(0, 1fr)", gridTemplateRows: "minmax(0, 1fr) auto" }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 10, minHeight: 0 }}>
        <div className={`sx-verdict ${v.tone}`}>
          <div className="l">Today's verdict</div>
          <div className="v">{v.label}</div>
          <div style={{ marginTop: 6 }}>{v.why}</div>
        </div>
        <div className="panel" style={{ flex: 1, display: "flex", flexDirection: "column", gap: 6, minHeight: 0, overflow: "hidden" }}>
          <div className="ph"><h3>What it allows today<Info text="Readiness's size, then each structure's own gates. Hover a row for what lifts it. No data never counts as a pass. In market hours, stale IBKR positions, option marks or chain block new entries; daily signals (regime, big-move, readiness) are meant to use the last close and say so." /></h3><Tag kind="heuristic" /></div>
          <div className="sx-row" title="Manage: open trades whose plan says act today"><b>Manage</b><span className="sx-pills"><Pill tone="r">first</Pill></span></div>
          {(d.families ?? []).map((f: J) => (
            <div key={f.family} className="sx-row" title={[f.engine?.text, f.warn, f.why, f.flips ? `Lifts at ${f.flips}` : null].filter(Boolean).join("\n")}>
              <b>{f.label}</b>
              {f.by_sym ? (
                // 11 Dec (guardrails): A14 and calendars are sized per index; RUT has its own steps (its trend, RVX)
                <span className="sx-pills">
                  <EnginePill e={f.engine} />
                  {(["SPX", "RUT"] as const).map((sym) => f.by_sym[sym] && (
                    <span key={sym} title={`${sym}: ${f.by_sym[sym].why}`}><FamPill f={f.by_sym[sym]} v={v} sym={sym} /></span>
                  ))}
                </span>
              ) : <span className="sx-pills">{f.warn && <Pill tone={f.warn_tone === "r" ? "r" : "a"}>{f.warn_tone === "r" ? "not now" : "warning"}</Pill>}<EnginePill e={f.engine} /><FamPill f={f} v={v} /></span>}
            </div>
          ))}
          {!d.families?.length && <div className="muted"><Missing why="readiness not computed" /> No size per strategy yet: the readings behind it are missing.</div>}
        </div>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gridTemplateRows: "auto auto auto minmax(0, 1fr)", gap: 10, minHeight: 0 }}>
        {d.checks.map((c: J) => (
          <div key={c.id} className={`panel sx-ck ${c.state}`} onClick={() => c.link && go(...(c.link.split("/") as [string, string?]))} title={c.sub ?? ""}>
            <div className="h">{c.label}{c.tag && <span className="tag">{c.tag}</span>}<span className={`st ${MARK[c.state].c}`}>{MARK[c.state].s}</span></div>
            <div className={`v ${c.state === "fail" ? "dn" : c.state === "warn" ? "wa" : ""}`}>{limitsValue(c) ?? <Missing why={c.sub ?? "no data"} />}</div>
            <div className="x">{c.sub ?? ""}</div>
            {c.id === "conn" && c.state === "ok" && line ? <div className={`note${sum.bad.length ? " wa" : ""}`} style={{ marginTop: "auto" }} title={sum.detail}>{sum.bad.length ? "not current: " + sum.text.split(": ").slice(1).join(": ") : sum.tone === "g" ? sum.detail : sum.text}</div>
              : c.asof && <div className="note" style={{ marginTop: "auto", color: c.asof === "live" || String(c.asof).includes("live") || c.asof === "now" ? "var(--dim)" : "var(--muted)" }}>as of {c.asof}</div>}
          </div>
        ))}
        <Pictures c={d.charts} />
      </div>
      <div style={{ gridColumn: "1 / 3" }}><Foot>
        <button className={fixes ? "go grn" : "btn"} onClick={again} title={fixes ? "Some of these checks stand on old readings. This reads them again, then checks." : "Every reading is current: work the checks out again."}>{fixes ? "⟳ Refresh what's old, then check again" : q.loading ? "Checking…" : "Check again"}</button>
        <span className="note">Click a check to open its page</span>
      </Foot></div>
    </div>
  );
}

function Pictures({ c }: { c: J }) {
  const opts = useMemo(() => {
    if (!c || c.missing) return null;
    const blue = tok("--blue"), amber = tok("--amber"), dim = tok("--dim"), violet = tok("--violet"), red = tok("--red");
    // 13 Dec (sync audit #15): room on the right for the gate labels, thinned date ticks that never overlap, 11px text
    const grid = { left: 52, right: 58, top: 24, bottom: 24 };
    const legend = { top: 0, right: 0, itemHeight: 2, textStyle: { fontSize: 11 } };
    const tAxis = { type: "time" as const, splitNumber: 3, axisLabel: { hideOverlap: true, fontSize: 11 } };
    const yAx = { type: "value" as const, scale: true, splitNumber: 4, axisLabel: { fontSize: 11 } };
    const b = c.band;
    const last = c.spx?.length ? c.spx[c.spx.length - 1][0] : null;
    const spx: echarts.EChartsOption = {
      grid, tooltip: { trigger: "axis" }, xAxis: tAxis, yAxis: yAx,
      series: [{ type: "line", name: "SPX", data: c.spx, lineStyle: { color: blue, width: 1.8 }, areaStyle: { color: blue, opacity: 0.06 },
        markArea: b && last ? { silent: true, itemStyle: { color: amber, opacity: 0.08 }, label: { show: false }, data: [[{ yAxis: b.spot - b.sd_week, xAxis: c.spx[Math.max(0, c.spx.length - 6)][0] }, { yAxis: b.spot + b.sd_week, xAxis: last }]] } : undefined,
        markLine: b ? { symbol: "none", silent: true, lineStyle: { color: amber, type: "dashed" }, label: { color: amber, fontSize: 11, formatter: (p: J) => p.name.replace(/ wk /, "\n") }, data: [{ name: `+1σ wk ${num(b.spot + b.sd_week)}`, yAxis: b.spot + b.sd_week }, { name: `−1σ wk ${num(b.spot - b.sd_week)}`, yAxis: b.spot - b.sd_week }] } : undefined }],
    };
    const ratios: echarts.EChartsOption = {
      grid: { ...grid, right: 14 }, legend, tooltip: { trigger: "axis" }, xAxis: tAxis, yAxis: yAx,
      series: [
        { type: "line", name: "VIX/VIX3M", data: c.ivts, lineStyle: { color: blue, width: 1.8 },
          markLine: { symbol: "none", silent: true, lineStyle: { color: red, type: "dashed" }, label: { color: red, fontSize: 11, position: "insideEndBottom", formatter: `gate ${c.ts_max}` }, data: [{ yAxis: c.ts_max }] } },
        { type: "line", name: "VIX9D/VIX", data: c.front, lineStyle: { color: violet, width: 1.4 },
          markLine: { symbol: "none", silent: true, lineStyle: { color: violet, type: "dotted" }, label: { color: violet, fontSize: 11, position: "insideEndTop", formatter: `A14 ${c.front_max}` }, data: [{ yAxis: c.front_max }] } }],
    };
    const keys = Object.keys(c.curve ?? {});
    const curve: echarts.EChartsOption = {
      grid: { ...grid, right: 16 }, legend, tooltip: { trigger: "axis" }, xAxis: { type: "category", data: keys, axisLabel: { hideOverlap: true, fontSize: 11 } }, yAxis: yAx,
      series: [{ type: "line", name: "today", data: keys.map((k) => c.curve[k].now), lineStyle: { color: blue, width: 2 }, itemStyle: { color: blue }, symbol: "circle" },
        { type: "line", name: "5 sessions ago", data: keys.map((k) => c.curve[k].ago), lineStyle: { color: dim, type: "dashed" }, itemStyle: { color: dim }, symbol: "circle" }],
    };
    return { spx, ratios, curve };
  }, [c]);
  if (!opts) return <div className="panel" style={{ gridColumn: "1 / 4" }}><Missing why={c?.error ?? "no market history"} /> No market history for the pictures yet (press Refresh).</div>;
  const box = (title: string, right: string, o: echarts.EChartsOption) => (
    <div className="panel" style={{ display: "flex", flexDirection: "column", minHeight: 0 }}>
      <div className="ph" style={{ marginBottom: 2 }}><h3>{title}</h3><span className="muted" style={{ fontSize: 11.5 }}>{right}</span></div>
      <Chart option={o} style={{ flex: 1, height: "auto", minHeight: 96 }} />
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
