// Backtest (I3): your rules replayed on index history (model-priced, not live).
import { useState } from "react";
import { ApiError, postJSON } from "../../ui/api";
import { Banner, Column, ITabs, Missing, Panel, Pill, Table, Tag, Tile, Tone } from "../../ui/components";
import { FitChart, FitTable } from "../../ui/fit";
import { num, signClass } from "../../ui/fmt";
import { Explain, Grid, MissingBanner, Obj, SourceChips, rate, tok, useFresh, useReview } from "./common";

const pc = (x: number | null | undefined) => (typeof x === "number" ? `${x < 0 ? "−" : x > 0 ? "+" : ""}${Math.abs(x).toFixed(1)}%` : null);

export default function Backtest({ demo, setDemo, tick }: { demo: boolean; setDemo: (d: boolean) => void; tick: number }) {
  const [v, setV] = useState(0);
  const { data: p, err } = useReview<Obj>("backtest", demo, tick, [v]);
  const fresh = useFresh(tick + v);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: Tone; title: string; text?: string } | null>(null);
  const [view, setView] = useState<"dte" | "managed" | "now">("dte");
  const [und, setUnd] = useState<"SPX" | "RUT">("SPX");
  const [tpl, setTpl] = useState<"card" | "plan" | "nostop" | "hold">("plan");

  const run = () => {
    setBusy(true); setMsg(null);
    postJSON<Obj>("/api/review/backtest/run", { demo })
      .then(() => { setMsg({ tone: "g", title: "Backtest finished" }); setV((x) => x + 1); })
      .catch((e: ApiError) => setMsg(e.status === 409
        ? { tone: "a", title: "Backtest not run", text: `${e.message}. It needs index history (SPX and RUT closes, VIX, VIX3M, VIX6M, VIX1Y, RVX): C4 Market stores it. Demo data runs it on synthetic history.` }
        : { tone: "r", title: "Backtest failed", text: e.message }))
      .finally(() => setBusy(false));
  };

  const B: Obj | null = p?.status === "ok" ? p.backtest : null;
  const rules: Obj = B?.rules ?? {};
  const rows: Obj[] = B ? (B.a14[und] as Obj[]) : [];
  const stat = (r: Obj, k: string) => (r[k] as Obj) ?? {};
  const managed: Obj[] = B ? Object.entries(B.managed as Obj).flatMap(([k, m]) => Object.entries(m as Obj).map(([id, s]) => ({ id: `${k}/${id}`, book: k, ...(s as Obj) }))) : [];

  const cols: Column<Obj>[] = [
    { key: "dte", label: "Entry DTE", render: (r) => <span className="num">{r.dte}</span> },
    { key: "n", label: "Trades", align: "r", render: (r) => <span className="num">{stat(r, tpl).n}</span> },
    { key: "w", label: "Win", align: "r", render: (r) => <span className="num">{rate(stat(r, tpl).win)}</span> },
    { key: "a", label: "Avg % of risk", align: "r", render: (r) => <span className={`num ${signClass(stat(r, tpl).avg)}`}>{pc(stat(r, tpl).avg)}</span> },
    { key: "m", label: "Median", align: "r", render: (r) => <span className={`num ${signClass(stat(r, tpl).median)}`}>{pc(stat(r, tpl).median)}</span> },
    { key: "p5", label: "Bad 1 in 20", align: "r", title: "5th percentile outcome", render: (r) => <span className="num dn">{pc(stat(r, tpl).p5)}</span> },
    { key: "st", label: "Stopped", align: "r", render: (r) => <span className="num">{rate(stat(r, tpl).stop)}</span> },
    { key: "tg", label: "Hit target", align: "r", render: (r) => <span className="num">{rate(stat(r, tpl).target)}</span> },
    { key: "d", label: "Days held", align: "r", render: (r) => <span className="num">{num(stat(r, tpl).days, 1)}</span> },
    { key: "y", label: "Years positive", align: "r", render: (r) => stat(r, tpl).years ? <span className="num">{rate(stat(r, tpl).years_pos)} <span className="dim">of {stat(r, tpl).years}</span></span> : <Missing why="no full years" /> },
  ];
  const mcols: Column<Obj>[] = [
    { key: "b", label: "Book", render: (r) => r.book },
    { key: "l", label: "Rule", render: (r) => <span title={r.label}>{String(r.label).slice(0, 52)}</span> },
    { key: "n", label: "Trades", align: "r", render: (r) => <span className="num">{r.n}</span> },
    { key: "a", label: "Avg", align: "r", render: (r) => <span className={`num ${signClass(r.avg)}`}>{pc(r.avg)}</span> },
    { key: "w", label: "Win", align: "r", render: (r) => <span className="num">{rate(r.win)}</span> },
    { key: "p", label: "Bad 1 in 20", align: "r", render: (r) => <span className="num dn">{pc(r.p5)}</span> },
    { key: "adj", label: "Adjustments", align: "r", render: (r) => <span className="num">{num(r.adj, 1)}</span> },
  ];

  const now: Obj | null = B?.now ?? null;
  return (
    <>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <SourceChips p={p} fresh={fresh("review_backtest")} label="Backtest (model)" />
        <Tag kind="model" />
        {B && <span className="muted">{B.from} → {B.to} · built {B.built.slice(0, 16).replace("T", " ")}</span>}
        <span className="spacer" />
        <button className="btn" onClick={run} disabled={busy} title="Replay your rules on index history. Takes about ten seconds.">{busy ? "Running…" : B ? "Re-run backtest" : "Run backtest"}</button>
      </div>
      {msg && <Banner tone={msg.tone} title={msg.title}>{msg.text}</Banner>}
      <MissingBanner p={p} err={err} demo={demo} onDemo={() => setDemo(true)} />
      {B && (
        <>
          <ITabs items={[{ id: "dte", label: "By entry DTE" }, { id: "managed", label: "Managed (re-centring)" }, { id: "now", label: "Conditions today" }]} value={view} onChange={setView} />
          {view === "dte" && <><div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <div className="subtabs">{(["SPX", "RUT"] as const).map((u) => <button key={u} className={u === und ? "on" : ""} onClick={() => setUnd(u)}>{u}</button>)}</div>
            <div className="subtabs">{(["card", "plan", "nostop", "hold"] as const).map((k) => <button key={k} className={k === tpl ? "on" : ""} onClick={() => setTpl(k)}>{rules[k]}</button>)}</div>
          </div>
          <Grid cols="minmax(0,1.5fr) minmax(0,1fr)">
            <Panel title={`A14 on ${und} by entry DTE`} info="Each row replays an A14 entered every day since the start, exited by the rule chosen above. Percent is of the worst-case risk at entry. Priced with Black-76 on the CBOE curve, not live quotes.">
              <Table rowKey={(r: Obj) => String(r.dte)} rows={rows} columns={cols} />
            </Panel>
            <Panel title="Average result by entry DTE" info="Average % of risk for each exit rule.">
              <FitChart height={300} option={{
                tooltip: { trigger: "axis" }, legend: { top: 0, right: 0 }, grid: { left: 44, right: 12, top: 28, bottom: 24 },
                xAxis: { type: "category", data: rows.map((r) => `${r.dte} DTE`) }, yAxis: { type: "value", axisLabel: { formatter: "{value}%" } },
                series: (["card", "plan", "nostop", "hold"] as const).map((k, i) => ({ name: rules[k], type: "bar", data: rows.map((r) => stat(r, k).avg), color: [tok("blue"), tok("green"), tok("amber"), tok("violet")][i] })),
              }} />
            </Panel>
          </Grid></>}
          {view === "managed" && <Panel title="Managed A14 (re-centring)" info="A14 run with decide lines and re-centre rules, 45 DTE SPX / 60 DTE RUT.">
            <FitTable rowKey={(r: Obj) => r.id} rows={managed} columns={mcols} />
          </Panel>}
          {view === "now" && !now && <Panel title="Conditions today"><Missing why="the backtest did not record today's conditions" /></Panel>}
          {view === "now" && now && (
            <Panel title="Conditions today" info="Where the market sits on each backtest condition now, so you can look up the matching row.">
              <Table rowKey={(r: Obj) => r.k} rows={["SPX", "RUT"].map((u) => ({ k: u, ...(now[u] as Obj) }))} columns={[
                { key: "k", label: "", render: (r: Obj) => r.k },
                { key: "v", label: "VIX", render: (r: Obj) => <Pill tone="b">{r.vix_band}</Pill> },
                { key: "i", label: "VIX/VIX3M", render: (r: Obj) => <Pill tone="b">{r.ivts_band}</Pill> },
                { key: "f", label: "Front", render: (r: Obj) => <Pill tone="b">{r.front}</Pill> },
                { key: "s", label: "vs 200-day", render: (r: Obj) => <Pill tone="b">{r.spx200}</Pill> },
                { key: "t", label: "vs 20-day", render: (r: Obj) => <Pill tone="b">{r.trend}</Pill> },
                { key: "sk", label: "Skew", render: (r: Obj) => <Pill tone="b">{r.skew_b}</Pill> },
                { key: "se", label: "Season", render: (r: Obj) => r.season ? <Pill tone="b">{r.season}</Pill> : <Missing why="needs 10+ years of history" /> },
              ]} />
            </Panel>
          )}
          <Explain title="What this is, and what it is not">
            Your rules replayed on index history, priced by a model (Black-76 on the CBOE term structure with a fitted put skew). It shows which exit rules would have behaved better, not what you would have earned.
            Real fills, slippage and the days you did not trade are not in it. Every result here is model-priced and none is a forecast.
          </Explain>
        </>
      )}
    </>
  );
}
