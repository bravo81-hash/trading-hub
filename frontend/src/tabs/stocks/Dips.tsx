// Ideas → Stocks → Bounce → Every dip (G30, 25 Dec 2026, docs/research/DIPS.md): SPY, QQQ and IWM shares, bought and sold at the
// US open after a finished day says so. One card per ETF: what to do, the picture, and how many shares per account. Advice only.
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useHub } from "../../shell/context";
import { Chart } from "../../ui/Chart";
import { Info, Missing, Pill, Tag, Tile } from "../../ui/components";
import { day, money, num, pct } from "../../ui/fmt";
import { tok } from "./data";
import { dipAt, dipLine, dipLoad, dipPill, dipsDue, opensAt, type DipRow, type Dips } from "./dipwords";

const SHORT: Record<string, string> = { trend: "Over 200-day", rising50: "50-day rising", rsi2: "RSI(2) under 10" };

export function DipsView({ d: raw, toggle, msg, busy, refresh }: { d: Dips | undefined; toggle: ReactNode; msg: string; busy: boolean; refresh: () => void }) {
  const [at, setAt] = useState(() => Date.now());      // the page can stay open over the open the orders are for
  useEffect(() => { const t = setInterval(() => setAt(Date.now()), 30_000); return () => clearInterval(t); }, []);
  const d = useMemo(() => raw && { ...raw, rows: raw.rows.map((r) => dipAt(r, at)) }, [raw, at]);
  if (!d) return <div>{toggle}<p className="muted">The hub sent no dips. Restart it to pick up the new version.</p></div>;
  const due = dipsDue({ dips: d }, at), load = dipLoad(d), passed = d.rows.some((r) => r.due && r.passed), over = d.rows.some((r) => r.over), ok = d.rows.filter((r) => r.status === "ok"), k = d.size.half ? 0.5 : 1;
  const names = (a: string[]) => due.filter((r) => a.includes(r.action!)).map((r) => r.ticker).join(" ");
  const buy = names(["buy", "add"]), sell = names(["sell"]);
  return (
    <div className="fit" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div className="tiles compact" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
        <Tile label="To do at the next open" info="From the last finished US day. A forming day decides nothing. Place market orders in TWS while the market is shut."
          value={!ok.length ? null : [buy && `Buy ${buy}`, sell && `Sell ${sell}`].filter(Boolean).join(" · ") || "Nothing"} why="no finished bars to judge"
          sub={ok.length < d.rows.length && ok.length ? <span className="wa">{d.rows.length - ok.length} of {d.rows.length} has no answer</span> : <>tested, picked from about 35 rules <Tag kind="heuristic" /></>} />
        <Tile label={passed ? "This open has passed" : "Orders in before"} info="The US open the orders are for, in Melbourne time." value={d.due ? opensAt(d.due) : null} why="no finished bars to judge" sub={over ? <span className="wa">a newer day has closed: open the page again</span> : d.due ? d.due.et : undefined} />
        <Tile label="Size per ETF" info={`Share of the account in each ETF, and the size when the strict signal fires too. ${d.size.half ? "Halved for your first 20 trades." : ""} Switch: System › Settings › Index dips at half size.`}
          value={`${num(d.size.size_pct * k)}% · strict ${num(d.size.strict_pct * k)}%`} sub={load ? <span className={load.over ? "wa" : undefined}>{load.text}</span> : d.size.half ? "half size, first 20 trades" : "full size"} />
        <Tile label="Since 2018" info={d.evidence} value="73% won" sub="+0.45% a trade, 21 a year" />
      </div>
      {msg && <div className="muted" style={{ fontSize: 12 }}>{msg}</div>}
      <div style={{ flex: 1, minHeight: 0, display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 10 }}>{d.rows.map((r) => <DipCard key={r.ticker} r={r} />)}</div>
      <div style={{ display: "flex", gap: 10, alignItems: "baseline" }}>{toggle}
        <span className="muted" style={{ fontSize: 12 }}>On a strict signal take the double-size shares or the call spread, never both.</span>
        <button className="chip" style={{ marginLeft: "auto" }} disabled={busy} onClick={refresh}>{busy ? "Refreshing…" : "Refresh data"}</button></div>
    </div>
  );
}

export function DipCard({ r }: { r: DipRow }) {
  const { account } = useHub();
  const [part, setPart] = useState<"chart" | "trades">("chart");
  const opt = useMemo(() => {
    const c = r.chart;
    if (!c) return null;
    const line = (name: string, data: (number | null)[], extra: object = {}) => ({ name, type: "line" as const, data, showSymbol: false, ...extra });
    const mark = (xs: [string, number][], color: string, name: string, down = false) => xs.map(([t, y]) => ({ name, coord: [t, y], itemStyle: { color: tok(color) }, symbol: "triangle", symbolRotate: down ? 180 : 0, symbolSize: 11 }));
    return {
      tooltip: { trigger: "axis" as const },
      grid: [{ left: 44, right: 8, top: 8, height: "58%" }, { left: 44, right: 8, top: "74%", bottom: 18 }],
      xAxis: [{ type: "category" as const, data: c.t, axisLabel: { show: false } }, { type: "category" as const, data: c.t, gridIndex: 1, axisLabel: { formatter: (v: string) => v.slice(5) } }],
      yAxis: [{ type: "value" as const, scale: true }, { type: "value" as const, min: 0, max: 100, gridIndex: 1, interval: 50 }],
      series: [
        line("Close", c.c, { lineStyle: { width: 1.8 }, markPoint: { data: [...mark(c.buys, "--green", "Bought"), ...mark(c.adds, "--teal", "Second half"), ...mark(c.sells, "--amber", "Sold", true)], label: { show: false } } }),
        line("50-day", c.sma50, { lineStyle: { width: 1, type: "dashed" } }), line("200-day", c.sma200, { lineStyle: { width: 1.4 } }),
        line("RSI(2)", c.rsi2, { xAxisIndex: 1, yAxisIndex: 1, lineStyle: { width: 1.2 }, markLine: { symbol: "none", silent: true, label: { show: false }, data: [{ yAxis: 10, lineStyle: { color: tok("--green") } }, { yAxis: 70, lineStyle: { color: tok("--amber") } }] } }),
      ],
    };
  }, [r]);
  const pill = dipPill(r);
  const head = <div style={{ display: "flex", alignItems: "baseline", gap: 6, flexWrap: "wrap" }}>
    <h2 style={{ fontSize: 15, margin: 0 }}>{r.ticker}</h2><Pill tone={pill.tone}>{pill.text}</Pill>
    {r.strict && <Pill tone="b">strict signal too</Pill>}
    <span className="muted" style={{ marginLeft: "auto", fontSize: 12 }}>{r.as_of ? `after ${day(r.as_of)}` : ""}</span></div>;
  if (r.status !== "ok") return <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 6 }}>{head}<p className="muted"><Missing why={r.why ?? "no bars"} /> {r.why}</p></div>;
  const t = r.trade, mine = (r.accounts ?? []).filter((a) => account === "All" || a.name === account), order = r.action === "buy" || r.action === "add";
  const nowSays = r.if_closed_now;
  return (
    <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 6, minHeight: 0, overflow: "hidden" }}>
      {head}
      <div style={{ fontSize: 12.5, minHeight: 34, color: (order || r.action === "sell") && !r.passed ? "var(--text)" : "var(--muted)" }}>{dipLine(r)}</div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 4, fontSize: 11.5 }}>
        {r.tests!.map((x) => <div key={x.key} title={`${x.label}: ${num(x.value, x.key === "rsi2" ? 1 : 2)} against ${num(x.limit, x.key === "rsi2" ? 0 : 2)}`} style={{ border: `1px solid ${x.pass ? "var(--green)" : "var(--line)"}`, borderRadius: 8, padding: "3px 6px" }}>
          <div className="muted" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{SHORT[x.key]}</div>
          <div className="num" style={{ color: x.pass ? "var(--green)" : "var(--text)" }}>{x.key === "rsi2" ? num(x.value, 1) : x.pass ? "yes" : "no"}</div></div>)}
      </div>
      <div style={{ display: "flex", gap: 4, alignItems: "baseline" }}>
        <button className={`chip ${part === "chart" ? "on" : ""}`} onClick={() => setPart("chart")}>Chart</button>
        <button className={`chip ${part === "trades" ? "on" : ""}`} onClick={() => setPart("trades")}>Past trades</button>
        {nowSays && <span className="muted" style={{ marginLeft: "auto", fontSize: 11.5 }} title="Today's day is still forming. It decides nothing until it has closed.">if it closed now: {dipPill({ ...r, action: nowSays.action, passed: false }).text.toLowerCase()}, RSI(2) {num(nowSays.rsi2, 0) ?? "—"}</span>}
      </div>
      {part === "chart" ? (opt && <Chart option={opt} style={{ flex: 1, minHeight: 130 }} />) : <Trades r={r} />}
      {order ? (mine.length ? <div className="tiles compact" style={{ gridTemplateColumns: `repeat(${Math.min(mine.length, 3)}, minmax(0, 1fr))` }}>
        {mine.slice(0, 3).map((a) => <Tile key={a.name} label={`${a.name} · ${num(r.size_pct, 0)}%`} info={`${num(r.size_pct, 0)}% of the account at the last close, ${money(r.price)}. The open will differ a little.`}
          value={a.n == null ? null : `${num(a.n)} shares`} why={a.why ?? "not known"} sub={a.n == null ? undefined : a.why ? <span className="wa">{a.why}</span> : `about ${money(a.usd)}`} />)}
      </div> : <div className="muted" style={{ fontSize: 12 }}><Missing why="no account value" /> Connect TWS to see how many shares: {num(r.size_pct, 0)}% of the account at {money(r.price)}.</div>)
        : <div className="tiles compact" style={{ gridTemplateColumns: "repeat(3, minmax(0, 1fr))" }}>
          {t ? <><Tile label="Bought" value={money(t.buy)} why="not filled yet" sub={day(t.buy_day) ?? undefined} />
            <Tile label="Since then" value={pct(t.move_pct, true)} why="not filled yet" sub="in the test" />
            <Tile label="Time left" value={r.action === "sell" ? "ends now" : `${t.days_left} day${t.days_left === 1 ? "" : "s"}`} sub="of 10 trading days" /></>
            : <><Tile label="Close" value={money(r.price)} /><Tile label="200-day" value={money(r.tests![0].limit)} sub={r.price && r.tests![0].limit ? `${pct(100 * (r.price / r.tests![0].limit! - 1), true)} from it` : undefined} />
              <Tile label="RSI(2)" value={num(r.tests![2].value, 1)} sub="buys below 10" /></>}
        </div>}
    </div>
  );
}

function Trades({ r }: { r: DipRow }) {
  const s = r.stats!;
  return (
    <div style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column", gap: 4, fontSize: 12, overflow: "hidden" }}>
      <div className="muted">{s.n} trades since {day(s.from, true) ?? "—"}: {num(s.win_pct) ?? "—"}% won, average {pct(s.avg_pct, true, 2) ?? "—"} <Info text="The rule replayed on the bars the hub holds, open to open, after 0.05% each way. ×2: the strict signal fired and the second half was bought." /></div>
      <table>
        <thead><tr><th>Bought</th><th>Sold</th><th className="r">Days</th><th>Why</th><th className="r">Result</th></tr></thead>
        <tbody>{[...(r.history ?? [])].reverse().slice(0, 5).map((h) => (
          <tr key={h.buy}><td>{day(h.buy, true)}{h.strict ? " ×2" : ""}</td><td>{day(h.sell)}</td><td className="r">{h.days}</td><td>{h.why === "rsi" ? "RSI > 70" : "10 days"}</td><td className={`r num ${h.pct > 0 ? "up" : "dn"}`}>{pct(h.pct, true, 2)}</td></tr>))}</tbody>
      </table>
    </div>
  );
}
