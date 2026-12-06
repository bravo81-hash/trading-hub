// Stocks → Macro: commodity, rates, currency and EM ETFs on the weekly rules (docs/research/MACRO.md, 5 Dec 2026).
// Light on text: one line per decision, the reasoning sits in tooltips and in Session → Brief → Rules → Macro. Advice only.
import { useEffect, useMemo, useState } from "react";
import { postJSON } from "../../ui/api";
import { Chart } from "../../ui/Chart";
import { Info, Missing, Pill, Tag, Tile, type Tone } from "../../ui/components";
import { num } from "../../ui/fmt";
import { useGet } from "./data";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
const nn = (x: number | null | undefined, d = 0) => num(x, d) ?? "—";
const px = (x: number | null | undefined, d = 2) => (x == null || !Number.isFinite(x) ? null : nn(x, d));
const STATUS: Record<string, Tone> = { trend: "g", support: "a", down: "r", neutral: "n", missing: "n" };
const ROLE: Record<string, Tone> = { diversifier: "g", "partly overlaps": "a", "adds to the book": "r" };
const perPage = () => Math.max(6, Math.min(14, Math.floor((window.innerHeight - 320) / 36)));
const GROUP_ORDER = ["all", "precious", "industrial", "energy", "broad", "rates", "usd", "fx", "em", "rate_eq"];

export function useMacro(bump: unknown = 0) {
  return useGet<J>("/api/stocks/macro", bump);
}

export function MacroView() {
  const [bump, setBump] = useState(0);
  const g = useMacro(bump);
  const d = g.data;
  const [grp, setGrp] = useState("all");
  const [sel, setSel] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const [per, setPer] = useState(perPage);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => { const h = () => setPer(perPage()); window.addEventListener("resize", h); return () => window.removeEventListener("resize", h); }, []);
  const rows: J[] = useMemo(() => (d?.rows ?? []).filter((r: J) => grp === "all" || r.group === grp), [d, grp]);
  useEffect(() => { setPage(0); }, [grp]);
  useEffect(() => { if (rows.length && !rows.some((r) => r.ticker === sel)) setSel(rows[0].ticker); }, [rows]);
  const refresh = async () => {
    setBusy(true); setMsg("Downloading weekly history from Yahoo…");
    try { const r = await postJSON<J>("/api/stocks/macro/refresh"); setMsg(`Got ${r.got} tickers${Object.keys(r.failed ?? {}).length ? `, ${Object.keys(r.failed).length} failed` : ""}.`); setBump((b) => b + 1); }
    catch (e) { setMsg(String((e as Error)?.message ?? e)); } finally { setBusy(false); }
  };
  if (!d) return <p className="muted">{g.err ?? "Loading…"}</p>;
  const all: J[] = d.rows ?? [];
  const n = (s: string) => all.filter((r) => r.status === s).length;
  const div = all.filter((r) => r.status === "trend" && r.role === "diversifier").map((r) => r.ticker);
  const pages = Math.max(1, Math.ceil(rows.length / per));
  const shown = rows.slice(page * per, (page + 1) * per);
  const cur = all.find((r) => r.ticker === sel) ?? null;
  const conc = d.concentration ?? {};
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10, height: "calc(100vh - 190px)", minHeight: 520 }}>
      <div className="tiles compact" style={{ gridTemplateColumns: "repeat(5, minmax(0, 1fr))" }}>
        <Tile label="Trend on" info={d.rules?.trend?.rule + " " + d.rules?.trend?.evidence} value={String(n("trend"))} sub={<>40-week rule <Tag kind="validated" /></>} />
        <Tile label="At support" info={d.rules?.support?.rule + " " + d.rules?.support?.evidence} value={String(n("support"))} sub={<>starter only, no edge alone <Tag kind="heuristic" /></>} />
        <Tile label="Diversifiers with trend on" info="Trend on and daily correlation to your book under 0.3 (last year, today's deltas)." value={div.length ? div.join(" ") : "none"} />
        <Tile label="Book vs S&P" info={conc.basis ?? conc.why ?? ""} value={conc.status === "ok" ? `${nn(conc.spy_equiv_x_nav ?? NaN, 2)}× NAV` : null} why={conc.why ?? "no risk book"}
          sub={conc.status === "ok" ? `S&P explains ${nn(100 * (conc.r2_spy ?? NaN), 0)}% of daily swings` : undefined} />
        <Tile label="Data" info={d.evidence} value={d.missing?.length ? `${d.missing.length} missing` : "weekly"} sub={<button className="chip" disabled={busy} onClick={refresh}>{busy ? "Refreshing…" : "Refresh data"}</button>} />
      </div>
      {msg && <div className="muted" style={{ fontSize: 12 }}>{msg}</div>}
      <div style={{ flex: 1, minHeight: 0, display: "grid", gridTemplateColumns: "minmax(0, 1.25fr) minmax(0, 1fr)", gap: 10 }}>
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0, overflow: "hidden" }}>
          <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
            {GROUP_ORDER.map((k) => <button key={k} className={`chip ${grp === k ? "on" : ""}`} onClick={() => setGrp(k)} title={d.groups?.[k]?.why}>{k === "all" ? "All" : d.groups?.[k]?.label ?? k}</button>)}
          </div>
          <table style={{ fontSize: 12.5 }}>
            <thead><tr><th>ETF</th><th>Status</th><th className="r">Close</th><th className="r" title="Distance from the 40-week average">vs 40w</th><th className="r" title="Long-term support the price is testing (200-week or prior major low)">Support</th><th title="Daily correlation to your book over the last year">Vs book</th></tr></thead>
            <tbody>{shown.map((r) => (
              <tr key={r.ticker} className={`click ${sel === r.ticker ? "sel" : ""}`} onClick={() => setSel(r.ticker)} title={r.why ?? `${r.name}: ${d.groups?.[r.group]?.label ?? ""}`}>
                <td><b>{r.ticker}</b> <span className="muted">{r.name}</span>{r.held && <> <Pill tone="b">held</Pill></>}</td>
                <td>{r.status === "missing" ? <Missing why={r.why} /> : <Pill tone={STATUS[r.status]}>{r.label}</Pill>}</td>
                <td className="r">{px(r.close) ?? "—"}</td>
                <td className="r">{r.to_ma40_pct == null ? "—" : `${r.to_ma40_pct > 0 ? "+" : ""}${nn(r.to_ma40_pct, 1)}%`}</td>
                <td className="r">{px(r.support) ?? "—"}</td>
                <td>{r.role ? <Pill tone={ROLE[r.role]}>{nn(r.corr_book, 2)}</Pill> : <span className="muted">—</span>}</td>
              </tr>))}
            </tbody>
          </table>
          <div className="muted" style={{ marginTop: "auto", display: "flex", gap: 6, alignItems: "center", fontSize: 12 }}>
            <button className="chip" disabled={page === 0} onClick={() => setPage(page - 1)}>‹</button>
            <span>Page {page + 1} of {pages}</span>
            <button className="chip" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>›</button>
            <span style={{ marginLeft: "auto" }}>Weekly closes <Info text={d.evidence} /></span>
          </div>
        </div>
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0, overflow: "hidden" }}>
          {cur ? <Detail r={cur} grp={d.groups?.[cur.group]} rules={d.rules} /> : <p className="muted">Pick a row.</p>}
        </div>
      </div>
    </div>
  );
}

function Detail({ r, grp, rules }: { r: J; grp: J; rules: J }) {
  const [part, setPart] = useState<"chart" | "drivers">("chart");
  const opt = useMemo(() => {
    const c = r.chart;
    if (!c) return null;
    const line = (name: string, data: (number | null)[], dash = false) => ({ name, type: "line" as const, data, showSymbol: false, lineStyle: { width: name === "Close" ? 1.8 : 1.2, type: dash ? "dashed" as const : "solid" as const } });
    return {
      tooltip: { trigger: "axis" as const }, legend: { top: 0, data: ["Close", "20w", "40w", "200w"] }, grid: { left: 44, right: 10, top: 26, bottom: 22 },
      xAxis: { type: "category" as const, data: c.t, axisLabel: { formatter: (v: string) => v.slice(0, 7) } },
      yAxis: { type: "value" as const, scale: true },
      series: [line("Close", c.c), line("20w", c.ma20, true), line("40w", c.ma40), line("200w", c.ma200, true),
        ...(r.support ? [{ name: "Support", type: "line" as const, data: [], markLine: { symbol: "none", data: [{ yAxis: r.support }], label: { formatter: "support" } } }] : [])],
    };
  }, [r]);
  const p = r.plan;
  return (
    <>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
        <h2 style={{ fontSize: 16, margin: 0 }}>{r.ticker}</h2>
        <span className="muted" style={{ fontSize: 12 }}>{r.name} · {grp?.label}{r.partial_week ? " · week not closed yet" : ""}</span>
        <span style={{ marginLeft: "auto", display: "flex", gap: 4 }}>
          <button className={`chip ${part === "chart" ? "on" : ""}`} onClick={() => setPart("chart")}>Chart & plan</button>
          <button className={`chip ${part === "drivers" ? "on" : ""}`} onClick={() => setPart("drivers")}>Drivers</button>
        </span>
      </div>
      {r.status === "missing" ? <p className="muted"><Missing why={r.why} /> {r.why}</p> : part === "chart" ? <>
        {opt && <Chart option={opt} style={{ flex: 1, minHeight: 150 }} />}
        {p?.kind === "trend" && <div className="tiles compact" style={{ gridTemplateColumns: "repeat(3, minmax(0, 1fr))" }}>
          <Tile label="Exit line" info={rules?.trend?.rule} value={px(p.exit)} sub={<>{p.exit_basis} <Tag kind="validated" /></>} />
          <Tile label="Risk to line" value={`${nn(p.risk_pct, 1)}%`} sub={p.per_1k ? `${p.per_1k} sh per $1,000 at risk` : undefined} info={rules?.size?.rule} />
          <Tile label="Trend age" value={r.label.replace("Trend on · ", "")} info={rules?.trend?.evidence} />
        </div>}
        {p?.kind === "support" && <div className="tiles compact" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
          <Tile label="Stop" info={rules?.support?.evidence} value={px(p.stop)} sub={<>{nn(p.risk_pct, 1)}% · {p.per_1k} sh/$1k <Tag kind="heuristic" /></>} />
          <Tile label="Half off" value={px(p.half_at)} sub={p.half_basis} info={`${p.half_basis}, ${p.trail_basis}.`} />
          <Tile label="Full size when" value={px(p.full_size_when)} sub="weekly close above, 40w rising" info={rules?.support?.rule} />
          <Tile label="Size" value="⅓" sub="starter" info={rules?.size?.rule} />
        </div>}
        {!p && <div className="tiles compact" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
          <Tile label="40-week" value={px(r.ma40)} sub={r.rising40 ? "rising" : "falling"} info="A weekly close above a rising 40-week turns the trend rule on." />
          <Tile label="200-week" value={px(r.ma200)} />
          <Tile label="Prior major low" value={px(r.prior_low)} info="Lowest weekly low 6 months to 3 years ago." />
          <Tile label="Off 52-week high" value={r.off_high_pct == null ? null : `${nn(r.off_high_pct, 1)}%`} why="no high" />
        </div>}
        <div className="muted" style={{ fontSize: 12 }}>
          {r.status === "trend" ? "Trend trade: no target, out on a weekly close below the 40-week." : r.status === "support" ? "Support test: a starter bet on a turn, no edge on its own." : r.status === "down" ? "Downtrend: wait for the 40-week to turn." : "No setup now."}
          {r.corr_book != null && <> · vs your book {nn(r.corr_book, 2)} ({r.role})</>}
        </div>
      </> : <Drivers grp={grp} />}
    </>
  );
}

function Drivers({ grp }: { grp: J }) {
  const rows: J[] = grp?.drivers ?? [];
  return (
    <>
      <div style={{ fontSize: 12.5 }}>{grp?.why}</div>
      <table style={{ fontSize: 12.5 }}>
        <thead><tr><th>Driver</th><th className="r">Change</th><th>Helps when</th><th>Now</th></tr></thead>
        <tbody>{rows.map((x) => (
          <tr key={x.key} title={x.why ?? `${x.window}`}>
            <td>{x.label}</td>
            <td className="r">{x.status !== "ok" ? <Missing why={x.why} /> : `${x.chg > 0 ? "+" : ""}${nn(x.chg, 2)}${x.unit === "%" ? "%" : " pts"}`} <span className="muted">{x.window}</span></td>
            <td>{x.helps_when ?? "—"}</td>
            <td>{x.effect ? <Pill tone={x.effect === "tailwind" ? "g" : "r"}>{x.effect}</Pill> : "—"}</td>
          </tr>))}
        </tbody>
      </table>
      <div className="muted" style={{ fontSize: 12, display: "flex", gap: 6, alignItems: "center" }}>
        Context only: drivers did not time trades in the test <Info text="Driver agreement did not separate winning trades from losing ones in both halves (2006-15, 2016-26). They never set size or exits." /> <Tag kind="heuristic" />
      </div>
    </>
  );
}
