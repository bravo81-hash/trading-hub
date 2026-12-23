// Track records (G10a–d): what the Stocks tab's calls and the Options structurer's cards did afterwards.
import { useMemo, useState } from "react";
import { Column, Missing, ITabs, Panel, Pill, SubTabs, Tag, Tile } from "../../ui/components";
import { FitChart, FitTable } from "../../ui/fit";
import { day, money, num, pct, signClass } from "../../ui/fmt";
import { Explain, Grid, MissingBanner, Obj, SourceChips, tok, useReview } from "./common";

type Part = "calls" | "entries" | "structurer" | "income";
const p1 = (x: number | null | undefined) => pct(x, true);

export default function Track({ demo, setDemo, tick }: { demo: boolean; setDemo: (d: boolean) => void; tick: number }) {
  const [h, setH] = useState<5 | 10 | 20>(20);
  const [part, setPart] = useState<Part>("calls");
  const [cards, setCards] = useState<"structure" | "state" | "cards">("structure");
  const [side, setSide] = useState("All");
  const [grade, setGrade] = useState("All");
  const { data: p, err } = useReview<Obj>(`track?horizon=${h}`, demo, tick);
  const T: Obj | null = p?.status === "ok" ? p.track : null;
  const entries: Obj[] = useMemo(() => ((T?.entries as Obj[]) ?? []).filter((e) => (side === "All" || e.side === side) && (grade === "All" || e.grade === grade)), [T, side, grade]);
  const grades = ["All", ...Array.from(new Set(((T?.entries as Obj[]) ?? []).map((e) => e.grade as string)))];
  const sides = ["All", ...Array.from(new Set(((T?.entries as Obj[]) ?? []).map((e) => e.side as string)))];
  const ret = (e: Obj) => e[`ret${h}`] as number | null;

  const sumCols: Column<Obj>[] = [
    { key: "k", label: "Group", render: (r) => <>{r.key}<span className="dim" style={{ marginLeft: 6 }}>{r.by}</span></> },
    { key: "n", label: "Finished calls", align: "r", render: (r) => <span className="num">{r.n}</span> },
    { key: "hit", label: "Beat normal", align: "r", title: "Share of calls that did better than the average stock over the same days", render: (r) => <span className="num">{num(r.hit, 0)}%</span> },
    { key: "up", label: "Went up", align: "r", render: (r) => <span className="num">{num(r.up, 0)}%</span> },
    { key: "e", label: "Edge vs normal", align: "r", render: (r) => <span className={`num ${signClass(r.edge)}`}>{p1(r.edge)}</span> },
    { key: "s", label: "Edge vs SPY", align: "r", render: (r) => r.vs_spy == null ? <Missing why="no SPY close on those dates" /> : <span className={`num ${signClass(r.vs_spy)}`}>{p1(r.vs_spy)}</span> },
    { key: "j", label: "", render: (r) => r.note ? <Pill tone="n">{r.note}</Pill> : <Pill tone="b">enough to read</Pill> },
  ];
  const entCols: Column<Obj>[] = [
    { key: "d", label: "Scan date", render: (e) => <span className="num">{day(e.scan_date)}</span> },
    { key: "t", label: "Ticker", render: (e) => <b>{e.ticker}</b> },
    { key: "s", label: "Setup", render: (e) => e.setup },
    { key: "si", label: "Side", render: (e) => <Pill tone={e.side === "LONG" ? "g" : "r"}>{e.side}</Pill> },
    { key: "g", label: "Grade", render: (e) => e.grade },
    { key: "c", label: "Close", align: "r", render: (e) => <span className="num">{money(e.close)}</span> },
    { key: "r", label: `${h}-day`, align: "r", render: (e) => ret(e) == null ? <Missing why={`${h} trading days have not passed yet`} /> : <span className={`num ${signClass(ret(e))}`}>{p1(ret(e))}</span> },
    { key: "n", label: "Normal", align: "r", render: (e) => e[`normal${h}`] == null ? <Missing why="not scored yet" /> : <span className="num">{p1(e[`normal${h}`])}</span> },
    { key: "sp", label: "SPY", align: "r", render: (e) => e[`spy${h}`] == null ? <Missing why="no SPY close" /> : <span className="num">{p1(e[`spy${h}`])}</span> },
  ];
  const cardCols: Column<Obj>[] = [
    { key: "d", label: "Date", render: (c) => <span className="num">{day(c.date)}</span> },
    { key: "t", label: "Ticker", render: (c) => <b>{c.ticker}</b> },
    { key: "n", label: "Structure", render: (c) => c.name },
    { key: "l", label: "Liquidity", render: (c) => <Pill tone={c.liquidity === "PASS" ? "g" : "a"}>{c.liquidity}</Pill> },
    { key: "ml", label: "Max loss", align: "r", render: (c) => <span className="num">{money(c.max_loss)}</span> },
    { key: "st", label: "Status", render: (c) => <Pill tone={c.status === "open" ? "b" : "n"}>{c.status}</Pill> },
    { key: "p", label: "P&L at expiry", align: "r", render: (c) => c.pnl_pct == null ? <Missing why="not expired yet, or a calendar (not scored)" /> : <span className={`num ${signClass(c.pnl_pct)}`}>{p1(c.pnl_pct)} of max loss</span> },
    { key: "r", label: "20-day move", align: "r", render: (c) => c.ret20 == null ? <Missing why="20 trading days have not passed" /> : <span className={`num ${signClass(c.ret20)}`}>{p1(c.ret20)}</span> },
  ];

  const calls: Obj | null = T?.calls ?? null;
  const grp = (calls?.rows as Obj[] | undefined)?.filter((r) => r.by === "group") ?? [];
  return (
    <>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <SourceChips p={p} label="Track records" />
        <Tag kind="read-only" />
        <span className="spacer" />
        <div className="subtabs">{([5, 10, 20] as const).map((x) => <button key={x} className={x === h ? "on" : ""} onClick={() => setH(x)}>{x}-day</button>)}</div>
      </div>
      <MissingBanner p={p} err={err} demo={demo} onDemo={() => setDemo(true)} />
      {T && calls && (
        <>
          <div className="tiles">
            <Tile label="Calls logged" info="Every long call and no-new-longs filter the scanner logged, once per day." value={num(calls.total)} sub={`${day(calls.first)} → ${day(calls.last)}`} />
            <Tile label="Still pending" info={`Calls whose ${h}-day outcome is not known yet.`} value={num(calls.pending)} />
            <Tile label="Grade letters" info="A, B and W grades only show once each has 30 finished calls. Before that they are not trustworthy." value={T.grades.ready ? "Ready" : "Hidden"} sub={`A ${T.grades.counts.A} · B ${T.grades.counts.B} · W ${T.grades.counts.W} of ${T.grades.min_n}`} />
            <Tile label="Structurer cards" value={num(T.structurer.n)} sub={`${T.structurer.n_one_sided} one-sided · ${T.structurer.n_repeats} repeats`} />
            <Tile label="Income cards" value={num((T.income as Obj[]).length)} sub="ITM diagonal log" />
          </div>
          <SubTabs<Part> value={part} onChange={setPart} items={[{ id: "calls", label: "Stock calls (G10a)" }, { id: "entries", label: "Entries (G10c)" }, { id: "structurer", label: "Structurer record (G10b)" }, { id: "income", label: "Income log (G10d)" }]} />
          {part === "calls" && (
            <Grid cols="minmax(0,1.5fr) minmax(0,1fr)">
              <Panel title={`Stock calls after ${h} days`} info="Finished calls only, by group. Edge = the call's return minus the average stock over the same days. Under 30 finished calls is 'too few to judge'.">
                <FitTable rowKey={(r: Obj) => `${r.by}${r.key}`} rows={calls.rows} columns={sumCols} empty="No finished calls yet." />
              </Panel>
              <Panel title="Edge by group" info="Average % better (or worse) than the average stock.">
                <FitChart height={300} option={{ tooltip: { trigger: "axis" }, grid: { left: 110, right: 16, top: 8, bottom: 22 }, yAxis: { type: "category", data: grp.map((r) => r.key) }, xAxis: { type: "value", axisLabel: { formatter: "{value}%" } },
                  series: [{ type: "bar", data: grp.map((r) => ({ value: r.edge, itemStyle: { color: r.edge >= 0 ? tok("green") : tok("red") } })) }] }} />
              </Panel>
            </Grid>
          )}
          {part === "entries" && (
            <Panel title={`Entries (${entries.length})`} info="Every logged call, newest first." right={
              <span style={{ display: "inline-flex", gap: 6 }}>
                <select className="chip" value={side} onChange={(e) => setSide(e.target.value)} aria-label="side">{sides.map((s) => <option key={s}>{s}</option>)}</select>
                <select className="chip" value={grade} onChange={(e) => setGrade(e.target.value)} aria-label="grade">{grades.map((s) => <option key={s}>{s}</option>)}</select>
              </span>}>
              <FitTable rowKey={(e: Obj) => `${e.scan_date}${e.ticker}${e.setup}${e.side}`} rows={entries} columns={entCols} />
            </Panel>
          )}
          {part === "structurer" && (
            <>
                <ITabs items={[{ id: "structure", label: "By structure" }, { id: "state", label: "By stock state" }, { id: "cards", label: `Every card (${(T.cards as Obj[]).length})` }]} value={cards} onChange={setCards} />
                {cards === "structure" && <Panel title="By structure · held to expiry, at the bid/ask" info="Paper-scored at expiry using the natural price (the worse side of the bid/ask), no commission. Not the same measure as the Signal log or the line on the card, which close by the card's exit rule. Calendars and diagonals are not scored.">
                  <FitTable rowKey={(r: Obj) => r.structure + r.status} rows={T.structurer.by_structure} empty="No scored cards yet." columns={[
                    { key: "s", label: "Structure", render: (r: Obj) => r.structure }, { key: "st", label: "Liquidity", render: (r: Obj) => <Pill tone={r.status === "PASS" ? "g" : "a"}>{r.status}</Pill> },
                    { key: "c", label: "Cards", align: "r", render: (r: Obj) => <span className="num">{r.cards}</span> }, { key: "sc", label: "Scored", align: "r", render: (r: Obj) => <span className="num">{r.scored}</span> },
                    { key: "a", label: "Avg P&L", align: "r", render: (r: Obj) => <span className={`num ${signClass(r.avg_pnl_pct)}`}>{p1(r.avg_pnl_pct)}</span> },
                    { key: "w", label: "Win", align: "r", render: (r: Obj) => <span className="num">{num(r.win_rate, 0)}%</span> },
                    { key: "j", label: "", render: (r: Obj) => <Pill tone="n">{r.judge}</Pill> },
                  ]} />
                </Panel>}
                {cards === "state" && <Panel title="By stock state" info="What the stock did over the next 20 days, by the state it was in when the card was made.">
                  <FitTable rowKey={(r: Obj) => r.state} rows={T.structurer.by_state} empty="No cards yet." columns={[
                    { key: "s", label: "State", render: (r: Obj) => r.state }, { key: "c", label: "Cards", align: "r", render: (r: Obj) => <span className="num">{r.cards}</span> },
                    { key: "f", label: "Finished", align: "r", render: (r: Obj) => <span className="num">{r.finished}</span> },
                    { key: "r", label: "Avg 20-day", align: "r", render: (r: Obj) => <span className={`num ${signClass(r.avg_ret20)}`}>{p1(r.avg_ret20)}</span> },
                  ]} />
                </Panel>}
              {cards === "cards" && <Panel title="Cards" info={`Basis: ${T.structurer.basis}.`}><FitTable rowKey={(c: Obj) => `${c.date}${c.ticker}${c.key}${c.account}`} rows={T.cards} columns={cardCols} /></Panel>}
            </>
          )}
          {part === "income" && (
            <Panel title="Income log (ITM diagonal)" info="Cards from the income tool: a deep in-the-money long call against a short call.">
              <FitTable rowKey={(c: Obj) => `${c.date}${c.ticker}`} rows={T.income} empty="No income cards logged." columns={[
                { key: "d", label: "Date", render: (c: Obj) => <span className="num">{day(c.date)}</span> }, { key: "t", label: "Ticker", render: (c: Obj) => <b>{c.ticker}</b> },
                { key: "l", label: "Long strike", align: "r", render: (c: Obj) => <span className="num">{money(c.leaps_strike)}</span> }, { key: "ls", label: "Short strike", align: "r", render: (c: Obj) => <span className="num">{money(c.short_strike)}</span> },
                { key: "co", label: "Collected", align: "r", render: (c: Obj) => <span className="num">{money(c.collected)}</span> }, { key: "nd", label: "Net delta", align: "r", render: (c: Obj) => <span className="num">{num(c.net_delta, 2)}</span> },
                { key: "ul", label: "Upside loss", align: "r", render: (c: Obj) => <span className="num dn">{money(c.upside_loss)}</span> }, { key: "s", label: "Status", render: (c: Obj) => <Pill tone="b">{c.status}</Pill> },
              ]} />
            </Panel>
          )}
          <Explain title="How these records are kept">
            The Stocks scan and the structurer log a row each time they run live (never from demo mode). A call's outcome is filled in once enough trading days have passed.
            "Normal" is the average return of all stocks scanned over the same days; "edge" is the call minus normal. Grades stay hidden until each has 30 finished calls.
          </Explain>
        </>
      )}
    </>
  );
}
