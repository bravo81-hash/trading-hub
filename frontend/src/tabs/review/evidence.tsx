// Evidence (I2): closed TimeEdge / TimeZone / Flyagonal trades against the market at entry.
import { useState } from "react";
import { Column, Missing, Panel, Pill, SubTabs, Tag, Tile } from "../../ui/components";
import { FitChart, FitTable } from "../../ui/fit";
import { Chart } from "../../ui/Chart";
import { day, num, pnl, signClass } from "../../ui/fmt";
import { Explain, Grid, MissingBanner, Obj, SourceChips, tok, useFresh, useReview, rate } from "./common";

export default function Evidence({ demo, setDemo, tick }: { demo: boolean; setDemo: (d: boolean) => void; tick: number }) {
  const { data: p, err } = useReview<Obj>("evidence", demo, tick);
  const fresh = useFresh(tick);
  const [entry, setEntry] = useState<"close" | "next">("close");
  const [sel, setSel] = useState<string | null>(null);
  const [part, setPart] = useState<"entry" | "trades">("entry");
  const E: Obj | null = p?.status === "ok" ? p.evidence : null;
  const view: Obj | null = E ? (entry === "next" && E.next_day ? E.next_day : E) : null;
  const feats: Obj[] = view?.features ?? [];
  const key = sel ?? feats[0]?.key ?? null;
  const f = feats.find((x) => x.key === key);
  const wins: Obj[] = (view?.trades ?? []).filter((t: Obj) => t.win), losses: Obj[] = (view?.trades ?? []).filter((t: Obj) => !t.win);
  const pts = (rows: Obj[]) => rows.filter((t) => t[key as string] != null).map((t) => [t.date, t[key as string], t.name, t.pnl]);

  const cols: Column<Obj>[] = [
    { key: "l", label: "Condition at entry", render: (r) => <>{r.label}<span className="dim" style={{ display: "block", fontSize: 11 }}>{r.hint}</span></> },
    { key: "n", label: "Trades", align: "r", render: (r) => <span className="num">{r.n}</span> },
    { key: "w", label: "Winners (median)", align: "r", render: (r) => r.win_median == null ? <Missing why="no winners with this value" /> : <span className="num up">{num(r.win_median, 2)}</span> },
    { key: "x", label: "Losers (median)", align: "r", render: (r) => r.loss_median == null ? <Missing why="no losers with this value" /> : <span className="num dn">{num(r.loss_median, 2)}</span> },
    { key: "b", label: "Best skip rule", title: "If you had skipped trades on this side of the threshold", render: (r) => r.best_rule ? <span className="num">{r.best_rule.side} {num(r.best_rule.threshold, 2)}: <span className="dn">{r.best_rule.skipped_losers}</span> losers / <span className="up">{r.best_rule.skipped_winners}</span> winners skipped</span> : <Missing why="too few trades for a rule" /> },
    { key: "k", label: "P&L kept vs skipped", align: "r", render: (r) => r.best_rule ? <span className="num">{pnl(r.best_rule.pnl_kept)} <span className="dim">/ {pnl(r.best_rule.pnl_skipped)}</span></span> : <Missing why="no rule" /> },
  ];

  return (
    <>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        {view && <SubTabs<"entry" | "trades"> items={[{ id: "entry", label: "What was true at entry" }, { id: "trades", label: `Trades (${view.trades.length})` }]} value={part} onChange={setPart} />}
        <span className="spacer" />
        <SourceChips p={p} fresh={fresh("one_report")} label="ONE + OptionStrat history" />
        <Tag kind="heuristic" />
        <div className="subtabs" role="tablist">
          <button className={entry === "close" ? "on" : ""} onClick={() => setEntry("close")} title="Conditions measured at the close of the entry day">Entry-day close</button>
          <button className={entry === "next" ? "on" : ""} disabled={!E?.next_day} onClick={() => setEntry("next")} title="Conditions as they stood at the previous close, which is all you knew when you entered">Previous close (no look-ahead)</button>
        </div>
      </div>
      <MissingBanner p={p} err={err} demo={demo} onDemo={() => setDemo(true)} />
      {E && view && (
        <>
          <div className="tiles">
            <Tile label="Closed trades" info="TimeEdge, TimeZone and Flyagonal trades that have closed. OptionStrat before June, ONE after." value={num(view.n)} sub={`${wins.length} won · ${losses.length} lost`} />
            <Tile label="Win rate" value={view.n ? rate(wins.length / view.n) : null} why="no closed trades" />
            {(E.by_strategy as Obj[]).map((s) => <Tile key={s.strategy} label={s.strategy} value={pnl(s.pnl)} valueClass={signClass(s.pnl)} sub={`${s.n} trades · ${s.wins} won`} />)}
          </div>
          {part === "entry" && <Grid cols="minmax(0,1.6fr) minmax(0,1fr)">
            <Panel title="What was true at entry" info="For each market condition, the median value on winning trades against losing trades. Click a row to plot every trade.">
              <FitTable rowKey={(r: Obj) => r.key} rows={feats} columns={cols} selected={key} onRowClick={(r) => setSel(r.key)} empty="Not enough closed trades yet." />
            </Panel>
            <Panel title={f ? `${f.label}: every trade` : "Every trade"} info="Each dot is one closed trade at its entry date. Green = won, red = lost.">
              <FitChart height={400} option={{
                tooltip: { formatter: (a: Obj) => `${a.data[2]}<br/>${day(a.data[0])}: ${num(a.data[1], 2)}<br/>${pnl(a.data[3])}` },
                grid: { left: 46, right: 12, top: 14, bottom: 26 }, xAxis: { type: "time" }, yAxis: { type: "value", scale: true },
                series: [
                  { name: "Won", type: "scatter", symbolSize: 8, itemStyle: { color: tok("green") }, data: pts(wins) },
                  { name: "Lost", type: "scatter", symbolSize: 8, itemStyle: { color: tok("red") }, data: pts(losses) },
                ],
              }} />
            </Panel>
          </Grid>}
          {part === "trades" && <Panel title="Trades behind the numbers">
            <FitTable rowKey={(t: Obj) => `${t.name}${t.date}${t.closed}`} rows={view.trades} columns={[
              { key: "d", label: "Entry", render: (t: Obj) => <span className="num">{day(t.date)}</span> },
              { key: "n", label: "Trade", render: (t: Obj) => t.name },
              { key: "s", label: "Strategy", render: (t: Obj) => t.strategy },
              { key: "src", label: "Source", render: (t: Obj) => <Pill tone={t.source === "ONE" ? "b" : "n"}>{t.source}</Pill> },
              { key: "v", label: "VIX", align: "r", render: (t: Obj) => <span className="num">{num(t.vix, 1) ?? <Missing why="no VIX that day" />}</span> },
              { key: "p", label: "P&L", align: "r", render: (t: Obj) => <span className={`num ${signClass(t.pnl)}`}>{pnl(t.pnl) ?? <Missing why="no P&L" />}</span> },
            ]} />
          </Panel>}
          <Explain title="How to read this">
            {E.note} A "skip rule" asks: if you had stayed out whenever the condition was on that side of the threshold, how many losers and winners would you have missed?
            With few trades a rule can look good by luck, so treat it as a question to test, not a signal.Pre-June trades come from a one-time OptionStrat import; there is no live OptionStrat link.
          </Explain>
        </>
      )}
    </>
  );
}
