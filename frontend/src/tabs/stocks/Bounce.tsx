// Ideas → Stocks → Bounce: dips in SPY, QQQ and IWM. "Every dip" is G30 (Dips.tsx, shares at the next open); this file draws the
// stricter one, the triple oversold bounce (docs/research/BOUNCE.md, 19 Dec 2026).
// One card per ETF: the four tests today, the open (virtual) trade, and a model-priced call debit spread. Advice only.
import { useMemo, useState } from "react";
import { postJSON } from "../../ui/api";
import { Chart } from "../../ui/Chart";
import { Info, Missing, Pill, Tag, Tile, type Tone } from "../../ui/components";
import { PlaybookView } from "../strategy/Playbook";
import { day, money, num } from "../../ui/fmt";
import { tok, useGet } from "./data";
import { DipsView } from "./Dips";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
const nn = (x: number | null | undefined, d = 0) => num(x, d) ?? "—";
const ACTION: Record<string, { tone: Tone; label: string }> = {
  enter: { tone: "g", label: "ENTER today" }, exit: { tone: "a", label: "EXIT today" },
  hold: { tone: "b", label: "Holding" }, none: { tone: "n", label: "No setup" },
};

export type BounceTab = "dips" | "strict" | "playbook";
const TABS: [BounceTab, string, string][] = [["dips", "Every dip · shares", "Bought and sold at the US open, from the last finished day. One look a day while the market is shut."],
  ["strict", "Strict signal · spread", "Four tests at once, decided in the last hour, traded as a call spread."], ["playbook", "Playbook", "The strict signal's rule next to the one it came from."]];

export function BounceView({ start = "dips" }: { start?: BounceTab }) {
  const [bump, setBump] = useState(0);
  const g = useGet<J>("/api/stocks/bounce", bump);
  const d = g.data;
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [view, setView] = useState<BounceTab>(start);
  const refresh = async () => {
    setBusy(true); setMsg("Downloading daily bars from Yahoo…");
    try { const r = await postJSON<J>("/api/stocks/macro/refresh"); setMsg(`Got ${r.got} tickers.`); setBump((b) => b + 1); }
    catch (e) { setMsg(String((e as Error)?.message ?? e)); } finally { setBusy(false); }
  };
  const toggle = <span style={{ display: "flex", gap: 4 }}>{TABS.map(([v, label, say]) =>
    <button key={v} className={`chip ${view === v ? "on" : ""}`} title={say} onClick={() => setView(v)}>{label}</button>)}</span>;
  if (view === "playbook") return <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>{toggle}<PlaybookView where="stocks" scope="bounce" /></div>;
  if (!d) return <p className="muted">{g.err ?? "Loading…"}</p>;
  if (view === "dips") return <DipsView d={d.dips} toggle={toggle} busy={busy} msg={[msg, ...(d.notes ?? []).filter((n: string) => !n.startsWith("TWS not connected"))].filter(Boolean).join(" · ")} refresh={refresh} />;
  const rows: J[] = d.rows ?? [];
  const ok = rows.filter((r) => r.status === "ok");
  const holding = ok.filter((r) => r.action === "hold" || r.action === "exit").map((r) => r.ticker);
  return (
    <div className="fit" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div className="tiles compact" style={{ gridTemplateColumns: "repeat(5, minmax(0, 1fr))" }}>
        <Tile label="Signal today" info="Strict rule: close above the 200-day, 50-day higher than 10 sessions ago, %B under 0.10, RSI(2) under 10 and Stochastic %K(14) under 20, on the forming daily bar."
          value={d.firing?.length ? d.firing.join(" ") : ok.length ? "none" : null} why="no bars yet" sub={<>strict rule <Tag kind="validated" /></>} />
        <Tile label="Open trades" info="One trade per ETF. Exit on the first close with RSI(2) above 70, or on the 10th trading day."
          value={ok.length ? (holding.length ? holding.join(" ") : "none") : null} why="no bars yet" />
        <Tile label="Risk per trade" info={`${d.cluster_note} Change it with stocks.bounce.risk_pct in settings.`}
          value={`${nn(d.risk_pct, 1)}% of NAV`} sub={d.nav_usd ? `${money(d.nav_usd * d.risk_pct / 100)} of ${money(d.nav_usd)}` : "NAV missing: no contract count"} />
        <Tile label="Cluster" info={d.cluster_note} value={d.cluster ? `${d.firing.length} together` : "no"}
          sub={d.cluster ? "one market bet: budget split" : "each ETF on its own"} />
        <Tile label="Evidence" info={d.evidence} value="PF 2.85" sub={<>140 trades since 2003 <Tag kind="model" /> <button className="chip" disabled={busy} onClick={refresh}>{busy ? "Refreshing…" : "Refresh data"}</button></>} />
      </div>
      {(msg || d.notes?.length > 0) && <div className="muted" style={{ fontSize: 12 }}>{[msg, ...(d.notes ?? [])].filter(Boolean).join(" · ")}</div>}
      <div style={{ flex: 1, minHeight: 0, display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 10 }}>
        {rows.map((r) => <Card key={r.ticker} r={r} />)}
      </div>
      <div style={{ display: "flex", gap: 10, alignItems: "baseline" }}>{toggle}<details className="muted" style={{ fontSize: 12 }}>
        <summary style={{ cursor: "pointer" }}>How to trade it (last hour) <Info text={d.evidence} /></summary>
        <ol style={{ margin: "4px 0 0 18px", padding: 0 }}><li>Take this spread or the double-size shares under "Every dip", never both: it is one signal.</li>{(d.how ?? []).map((h: string) => <li key={h}>{h}</li>)}</ol>
      </details></div>
    </div>
  );
}

function Card({ r }: { r: J }) {
  const [part, setPart] = useState<"chart" | "trades">("chart");
  const opt = useMemo(() => {
    const c = r.chart;
    if (!c) return null;
    const line = (name: string, data: (number | null)[], extra: object = {}) => ({ name, type: "line" as const, data, showSymbol: false, lineStyle: { width: 1.1 }, ...extra });
    const mark = (dates: string[], color: string, sym: string) => dates.filter((t) => c.t.includes(t)).map((t) => ({ coord: [t, c.c[c.t.indexOf(t)]], itemStyle: { color }, symbol: sym, symbolSize: 11 }));
    return {
      tooltip: { trigger: "axis" as const },
      grid: [{ left: 44, right: 8, top: 8, height: "56%" }, { left: 44, right: 8, top: "72%", bottom: 18 }],
      xAxis: [{ type: "category" as const, data: c.t, axisLabel: { show: false } },
        { type: "category" as const, data: c.t, gridIndex: 1, axisLabel: { formatter: (v: string) => v.slice(5) } }],
      yAxis: [{ type: "value" as const, scale: true }, { type: "value" as const, min: 0, max: 100, gridIndex: 1, splitNumber: 2 }],
      series: [
        line("Close", c.c, { lineStyle: { width: 1.8 }, markPoint: { data: [...mark(c.entries, tok("--green"), "triangle"), ...mark(c.exits, tok("--amber"), "pin")], label: { show: false } } }),
        line("Lower band", c.lo, { lineStyle: { width: 1, type: "dashed" } }), line("Mid band", c.mid, { lineStyle: { width: 0.8, type: "dotted" } }),
        line("Upper band", c.hi, { lineStyle: { width: 1, type: "dashed" } }), line("200-day", c.sma200, { lineStyle: { width: 1.4 } }),
        line("RSI(2)", c.rsi2, { xAxisIndex: 1, yAxisIndex: 1, markLine: { symbol: "none", silent: true, data: [{ yAxis: 10 }, { yAxis: 70 }], label: { show: false } } }),
        line("%K(14)", c.k14, { xAxisIndex: 1, yAxisIndex: 1 }),
      ],
    };
  }, [r]);
  if (r.status === "missing") return <div className="panel"><h2 style={{ fontSize: 15, margin: 0 }}>{r.ticker}</h2><p className="muted"><Missing why={r.why} /> {r.why}</p></div>;
  const a = ACTION[r.action] ?? ACTION.none;
  const s = r.state ?? {};
  const p = r.plan;
  const behind = r.sessions_behind ?? 0;
  return (
    <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 6, minHeight: 0, overflow: "hidden" }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 6, flexWrap: "wrap" }}>
        <h2 style={{ fontSize: 15, margin: 0 }}>{r.ticker}</h2>
        <Pill tone={a.tone}>{a.label}</Pill>
        {r.state?.repeat_setup && <Pill tone="n">setup again: already in trade</Pill>}
        {!r.setup_today && r.loose_today && <span className="muted" title="Gemini's looser rule fires today; the strict rule does not. Reference only: fewer winners, half the profit factor's edge.">loose only</span>}
        <span className="muted" style={{ marginLeft: "auto", fontSize: 12 }}>
          {day(r.as_of)}{r.live_bar ? " · forming bar (TWS)" : behind > 0 ? ` · ${behind} session${behind > 1 ? "s" : ""} behind` : ""}
        </span>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1.1fr) repeat(3, minmax(0, 1fr))", gap: 4, fontSize: 11.5 }}>
        {r.tests.map((t: J) => (
          <div key={t.key} title={t.label} style={{ border: "1px solid var(--line)", borderRadius: 8, padding: "3px 6px", borderColor: t.pass ? "var(--green)" : "var(--line)" }}>
            <div className="muted" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{t.key === "trend" ? "over the 200-day" : t.key === "rising50" ? "50d up" : t.key === "pctb" ? "%B<.10" : t.key === "rsi2" ? "RSI<10" : "%K<20"}</div>
            <div className="num" style={{ color: t.pass == null ? "var(--muted)" : t.pass ? "var(--green)" : "var(--text)" }}>
              {t.value == null ? <Missing why="not enough bars" /> : t.off ? "filter off" : t.key === "rising50" ? (t.pass ? "yes" : "no") : t.key === "trend" ? `${nn(t.value, 2)} vs ${nn(t.limit, 2)}` : nn(t.value, t.key === "pctb" ? 2 : 1)}
            </div>
          </div>))}
      </div>
      {s.status === "holding" && <div style={{ fontSize: 12 }}>
        In trade since {day(s.entry)} (day {s.day} of 10, {s.days_left} left) · ETF {s.move_pct > 0 ? "+" : ""}{nn(s.move_pct, 2)}% · exit on a close with RSI(2) above 70
      </div>}
      {s.status === "exit_today" && <div style={{ fontSize: 12, color: "var(--amber)" }}>Exit today: {s.why === "rsi" ? "RSI(2) closed above 70" : "10-day time stop"}. Close the spread in the last hour.</div>}
      <div style={{ display: "flex", gap: 4 }}>
        <button className={`chip ${part === "chart" ? "on" : ""}`} onClick={() => setPart("chart")}>Chart</button>
        <button className={`chip ${part === "trades" ? "on" : ""}`} onClick={() => setPart("trades")}>Past signals</button>
      </div>
      {part === "chart" ? (opt && <Chart option={opt} style={{ flex: 1, minHeight: 140 }} />) : <Trades r={r} />}
      <div className="tiles compact" style={{ gridTemplateColumns: "repeat(3, minmax(0, 1fr))" }}>
        {p ? <>
          <Tile label="Call debit spread" info={`About ${p.dte} days out. Buy the ${p.long_strike} call, sell the ${p.short_strike} call (delta ${nn(p.short_delta, 2)}). IV: ${p.iv_source}. Check the real mid in TWS.`}
            value={`${nn(p.long_strike, p.long_strike % 1 ? 1 : 0)} / ${nn(p.short_strike, p.short_strike % 1 ? 1 : 0)}`} sub={<>{p.dte} DTE <Tag kind="model" /></>} />
          <Tile label="Debit = max loss" info={`Model mid at IV ${nn(100 * p.iv, 1)}%. Max gain ${nn(p.max_gain, 2)} (${nn(p.reward_risk, 2)}x), break-even ${nn(p.breakeven, 2)}.`}
            value={`$${nn(p.debit * 100)}`} sub={`gain up to $${nn(p.max_gain * 100)} · BE ${nn(p.breakeven, 2)}`} />
          <Tile label="Spreads" info="Debit sized to the risk budget; ETFs firing together split one budget." value={r.size?.n == null ? null : String(r.size.n)}
            why={r.size?.why ?? "no NAV"} sub={r.size?.n != null ? (r.size.why ?? `risk ${money(r.size.risk_usd)}`) : undefined} />
        </> : <div className="muted" style={{ gridColumn: "1 / -1", fontSize: 12 }}><Missing why={r.iv_missing} /> {r.iv_missing}</div>}
      </div>
    </div>
  );
}

function Trades({ r }: { r: J }) {
  const st = r.stats ?? {};
  return (
    <div style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column", gap: 4, fontSize: 12, overflow: "hidden" }}>
      <div className="muted">ETF move per signal since {day(st.from, true) ?? "—"}: {st.n} trades, {nn(st.win_pct)}% up, average {nn(st.avg_move_pct, 2)}% <Info text="Close to close, the ETF itself (not the spread), from the bars the hub holds." /></div>
      <table>
        <thead><tr><th>Entry</th><th>Exit</th><th className="r">Days</th><th>Why</th><th className="r">ETF move</th></tr></thead>
        <tbody>{[...(r.history ?? [])].reverse().slice(0, 5).map((h: J) => (
          <tr key={h.entry}><td>{day(h.entry, true)}</td><td>{day(h.exit)}</td><td className="r">{h.days}</td><td>{h.why === "rsi" ? "RSI > 70" : "10 days"}</td>
            <td className={`r num ${h.move_pct > 0 ? "up" : "dn"}`}>{h.move_pct > 0 ? "+" : ""}{nn(h.move_pct, 2)}%</td></tr>))}
        </tbody>
      </table>
    </div>
  );
}
