// Signal log (I6): what the hub suggested, what you were filled at, and what became of both. Forward evidence only, look-only.
import { useState } from "react";
import { Banner, Column, Missing, Panel, Pill, SubTabs, Table, Tag, Tile, Tone } from "../../ui/components";
import { day, money, num, pct, pnl, signClass } from "../../ui/fmt";
import { FitChart, FitTable } from "../../ui/fit";
import { Grid, MissingBanner, Obj, SourceChips, tok, useFresh, useReview } from "./common";

type Part = "rules" | "ideas" | "fills";
const STATE_TONE: Record<string, Tone> = { passes: "g", take: "g", smaller: "a", watch: "a", fails: "r", blocked: "r" };
const whole = (x: number) => (pnl(Math.round(x)) ?? "").replace(/\.00$/, "");
const low = (x: string) => x.charAt(0).toLowerCase() + x.slice(1);
const n0 = (x: number) => <span className="num">{num(x)}</span>;

/** A US$ or % figure coloured by sign, or why it is missing. */
function Fig({ v, why, as = pnl }: { v: number | null | undefined; why: string; as?: (x: number) => string | null }) {
  return v == null ? <Missing why={why} /> : <span className={`num ${signClass(v)}`}>{as(v)}</span>;
}
/** Paid more than the reference reads as a cost, whatever the structure: red above zero. */
const Slip = ({ v, why }: { v: number | null | undefined; why: string }) => v == null ? <Missing why={why} /> : <span className={`num ${signClass(-v)}`}>{pnl(v)}</span>;
const JUDGE: Record<string, string> = { "enough to read": "readable", "too few to judge": "too few", "no forward evidence yet": "none yet" };
const NONE = "no paper trade has finished yet";
const TWO = { whiteSpace: "normal" } as const, ONE = { whiteSpace: "nowrap" } as const;   // a second figure drops to its own line when the window is narrow
const BARS = 8;   // rules in the bar chart: more than this and the names run into each other
/** How many finished paper trades are missing from an average. Said beside it, so a kind average can't hide the ones that dropped out. */
function Unscored({ g }: { g: Obj }) {
  if (g.unscored_pct == null) return <Missing why={NONE} />;
  return g.unscored ? <span className="num wa">{g.unscored_pct}% ({g.unscored})</span> : <span className="num muted">none</span>;
}

function exitText(x: Obj): string {
  return [x.tp != null && `target +${x.tp}%`, x.tp_of_max_profit != null && `${x.tp_of_max_profit}% of max profit`,
    x.stop != null && `stop ${x.stop}%${x.stop_term != null ? ` when VIX/VIX3M is ${x.stop_term} or higher` : ""}`, x.exit_term != null && `VIX/VIX3M ${x.exit_term} or higher`,
    x.below_shorts && "below the shorts", x.below != null && `below ${money(x.below)}`, x.rsi_out != null && `RSI(2) above ${x.rsi_out}`,
    x.max_hold != null && `${x.max_hold} sessions`, x.time_dte != null && `${x.time_dte} days to expiry`, x.time_frac != null && "2/3 of the time gone", x.max_days != null && `day ${x.max_days} in the trade`].filter(Boolean).join(" · ");
}

export default function Signals({ demo, setDemo, tick }: { demo: boolean; setDemo: (d: boolean) => void; tick: number }) {
  const [part, setPart] = useState<Part>("rules");
  const { data: p, err } = useReview<Obj>("signals", demo, tick);
  const fresh = useFresh(tick)("signal_log");
  const L: Obj | null = p?.status === "ok" ? p.log : null;
  return (
    <>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <SourceChips p={p} fresh={fresh} label="Signal log" />
        <Tag kind="read-only" /><Tag kind="heuristic" />
        <span className="spacer" />
        {L && <SubTabs<Part> value={part} onChange={setPart} items={[{ id: "rules", label: "By rule" }, { id: "ideas", label: "Ideas" }, { id: "fills", label: "My fills" }]} />}
      </div>
      <MissingBanner p={p} err={err} demo={demo} onDemo={() => setDemo(true)} />
      {L && !L.chain.ok && <Banner tone="r" title="The log was changed after it was written">{L.chain.why}. Don't rely on the figures below. (This catches accidents and edits, not someone who rewrites the whole file.)</Banner>}
      {L && (
        <>
          <div className="tiles">
            <Tile label="Ideas logged" info="Each idea is written once a day, when it appears on live quotes. Nothing from before the first day is added." value={num(L.n)} sub={`since ${day(L.since, true)}`} />
            <Tile label="Followed on paper" info={`Not every idea. Index: ${low(L.sample.index)}. Stocks: ${low(L.sample.stocks)}. Bounce: ${low(L.sample.bounce)}. The others are logged, not followed. Quoted once a day in the last 15 minutes of the session, at live quotes only, until the exit rule fires.`} value={`${num(L.n_followed)} of ${num(L.n)}`} sub={`${num(L.n_open)} still open · a sample, see each rule`} />
            <Tile label="Your fills vs mid" info={`US$ per structure, fills on the day of the idea. Fills are matched up to ${L.lookback} sessions back; one made while the hub was off counts if TWS still lists it. Plus means you paid more, or took in less, than the mid when the idea appeared.`} value={pnl(L.slip.vs_mid)} why="no fill matched to an idea yet" sub={L.slip.n ? `average of ${L.slip.n}` : undefined} />
            <Tile label="Your fills vs bid/ask" info="US$ per structure. Minus means you did better than buying at the ask and selling at the bid." value={pnl(L.slip.vs_nat)} why="no fill matched to an idea yet" sub={L.slip.n ? `average of ${L.slip.n}` : undefined} />
          </div>
          {part === "rules" && <Rules L={L} />}
          {part === "ideas" && <Ideas L={L} />}
          {part === "fills" && <Fills L={L} />}
        </>
      )}
    </>
  );
}

function Rules({ L }: { L: Obj }) {
  const plain = (r: Obj) => `${r.label}${r.sym ? ` · ${r.sym}` : ""}`;
  const name = (r: Obj) => `${plain(r)}${r.current ? "" : ` (v${r.version})`}`;
  const cols: Column<Obj>[] = [
    { key: "r", label: "Rule", render: (r) => <span style={{ display: "flex", gap: 6 }} title={r.current ? plain(r) : `${plain(r)}. Logged under version ${r.version} of the entry and exit rules. Kept apart: the current rules start their own record.`}><b style={{ maxWidth: "clamp(120px, 28vw - 213px, 210px)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{plain(r)}</b>{!r.current && <span className="dim num">v{r.version}</span>}</span> },
    { key: "l", label: "Followed", align: "r", title: "Paper trades out of all ideas logged. Hover for which ones.", render: (r) => <span className="num" title={`${r.sample}.`}>{r.followed} of {r.logged}</span> },
    { key: "t", label: "You took", align: "r", title: "Ideas with a matching fill in your account", render: (r) => n0(r.taken) },
    { key: "d", label: "Finished (periods)", align: "r", title: "Paper trades that reached their exit, and how many separate market periods they cover.", render: (r) => <span className="num" title={`${r.yes.open} open`}>{r.yes.done}{r.yes.done > 0 && <span className="dim"> ({r.yes.episodes})</span>}</span> },
    { key: "z", label: "Not scored", align: "r", title: "Ended with no live quotes and no settlement price, so missing from every average in this row", render: (r) => <Unscored g={r.yes} /> },
    { key: "m", label: "At mid", align: "r", title: "Average paper result, % of max loss, filled at the mid", render: (r) => <Fig v={r.yes.avg_pct_mid} why={NONE} as={(x) => pct(x, true)} /> },
    { key: "n", label: "At bid/ask", align: "r", title: "Average paper result, % of max loss, filled at the bid and ask. In grey: the 95% range, drawn by market period; it needs five of them.", render: (r) => <span style={TWO}><Fig v={r.yes.avg_pct} why={NONE} as={(x) => pct(x, true)} />{r.yes.range && <> <span className="dim num" style={ONE}>{num(r.yes.range[0], 0)} to {num(r.yes.range[1], 0)}</span></>}</span> },
    { key: "u", label: "Average $", align: "r", title: "At the bid and ask, one structure", render: (r) => <Fig v={r.yes.avg} why={NONE} as={whole} /> },
    { key: "w", label: "Win", align: "r", render: (r) => r.yes.win == null ? <Missing why={NONE} /> : <span className="num">{r.yes.win}%</span> },
    { key: "x", label: "Worst", align: "r", render: (r) => <Fig v={r.yes.worst} why={NONE} as={whole} /> },
    { key: "g", label: "Refused ideas", align: "r", title: "Average result of the ideas the gates refused, at the bid and ask. Better than the accepted ones = the gate isn't helping.", render: (r) => <span style={TWO}><Fig v={r.no.avg_pct} why={r.source === "index" ? "no refused idea has finished yet" : "refused ideas are followed for Index rules only"} as={(x) => pct(x, true)} />{r.no.unscored > 0 && <> <span className="wa num" style={ONE} title={`${r.no.unscored} of ${r.no.done + r.no.unscored} finished with no price, so they are not in this average`}>{r.no.unscored} not scored</span></>}</span> },
    { key: "j", label: "", render: (r) => <span title={r.judge} style={ONE}><Pill tone={r.judge === "enough to read" ? "b" : "n"}>{JUDGE[r.judge] ?? r.judge}</Pill></span> },
  ];
  const shown = (L.rules as Obj[]).filter((r) => r.yes.done > 0).slice(0, BARS).reverse();   // the most finished first, as the hub sorts them
  const bar = (label: string, colour: string, get: (r: Obj) => number | null) => ({ name: label, type: "bar" as const, barMaxWidth: 9, itemStyle: { color: tok(colour) }, data: shown.map(get) });
  return (
    <Grid cols="minmax(0,2.75fr) minmax(0,1fr)">
      <Panel title="Does the edge hold up?" info={`Paper results of accepted ideas: bought at the ask and sold at the bid when the idea appeared, closed the same way at the first daily quote where the exit rule fires, less commission. Trades entered within a week of each other are one market period, not separate evidence. Under ${L.min_n} finished trades or ${L.min_periods} periods is too few to judge.`}>
        <FitTable min={3} start={9} rowKey={(r: Obj) => `${r.rule}|${r.version}`} rows={L.rules as Obj[]} columns={cols} />
        <p className="note" style={{ padding: "8px 12px" }}>These averages are a sample. {([["Index", "index"], ["Stocks", "stocks"], ["Bounce", "bounce"]] as const).map(([n, k]) => <span key={k}><b>{n}</b>: {low(L.sample[k])}. </span>)}</p>
      </Panel>
      <Panel title="Average result, % of max loss" info={`The gap between the first two bars is what the bid/ask spread costs you. The ${BARS} rules with the most finished paper trades.`}>
        {shown.length ? (
          <FitChart height={330} option={{ tooltip: { trigger: "axis", valueFormatter: (v: unknown) => (typeof v === "number" ? pct(v, true) ?? "" : "no result") }, legend: { top: 0, itemWidth: 12, itemHeight: 8, textStyle: { color: tok("muted"), fontSize: 11 } }, grid: { left: 8, right: 16, top: 40, bottom: 6, containLabel: true },
            yAxis: { type: "category", data: shown.map(name) }, xAxis: { type: "value", axisLabel: { formatter: "{value}%", hideOverlap: true } },
            series: [bar("At mid", "blue", (r) => r.yes.avg_pct_mid), bar("At bid/ask", "amber", (r) => r.yes.avg_pct), bar("Refused, at bid/ask", "dim", (r) => r.no.avg_pct)] }} />
        ) : <p className="note" style={{ padding: 12 }}>No forward evidence yet. The first bars appear when a paper trade reaches its exit.</p>}
      </Panel>
    </Grid>
  );
}

function Ideas({ L }: { L: Obj }) {
  const all = L.signals as Obj[];
  const [only, setOnly] = useState("All");
  const [sel, setSel] = useState<number | null>(null);
  const list = all.filter((s) => only === "All" || (only === "Open" ? s.track && !s.result : only === "Finished" ? !!s.result : s.taken.length > 0));
  const s = list.find((x) => x.id === sel) ?? list[0];
  const cols: Column<Obj>[] = [
    { key: "d", label: "Logged (ET)", render: (r) => <span className="num" style={ONE}>{day(r.day)} {r.ts.slice(11, 16)}</span> },
    { key: "n", label: "Idea", render: (r) => <b>{r.name}</b> },
    { key: "s", label: "Verdict", render: (r) => <Pill tone={STATE_TONE[r.state] ?? "n"}>{r.state}</Pill> },
    { key: "m", label: "Mid", align: "r", title: "US$ for one structure: plus = you pay, minus = you take in", render: (r) => r.entry.mid == null ? <Missing why="a leg had no two-sided quote" /> : <span className="num">{money(r.entry.mid)}</span> },
    { key: "b", label: "Bid/ask", align: "r", render: (r) => r.entry.nat == null ? <Missing why="a leg had no two-sided quote" /> : <span className="num">{money(r.entry.nat)}</span> },
    { key: "p", label: "Paper result", align: "r", render: (r) => r.result?.pnl != null ? <Fig v={r.result.pnl} why="" /> : r.result ? <Missing why={r.result.unscored} /> : !r.track ? <span className="dim" title={`Followed: ${low(L.sample[r.source] ?? "nothing with your own strikes")}, on quotes under 30 minutes old`}>not followed</span> : r.mark?.pnl != null ? <span className="muted num" title={`Open, last quoted ${day(r.mark.day)}`}>{pnl(r.mark.pnl)} open</span> : <span className="dim">{r.mark?.why ? "no quote" : "open"}</span> },
    { key: "t", label: "You", render: (r) => r.taken.length ? <span style={ONE}><Pill tone="b">{r.taken.join(", ")}</Pill></span> : null },
  ];
  return (
    <Grid cols="minmax(0,1.9fr) minmax(0,1fr)">
      <Panel title={`Ideas (${list.length})`} right={<span style={{ display: "inline-flex", gap: 8, alignItems: "center" }}>
        <select className="chip" value={only} onChange={(e) => setOnly(e.target.value)} aria-label="Which ideas">{["All", "Open", "Finished", "Taken by you"].map((x) => <option key={x}>{x}</option>)}</select></span>}>
        <FitTable start={11} rowKey={(r: Obj) => String(r.id)} rows={list} columns={cols} selected={s ? String(s.id) : null} onRowClick={(r) => setSel(r.id)} empty="None of these yet." />
      </Panel>
      {s && (
        <Panel title={s.name}>
          <Table rowKey={(l: Obj) => `${l.expiry}${l.right}${l.strike}${l.qty}`} rows={s.legs as Obj[]} columns={[
            { key: "q", label: "Leg", render: (l) => <span className="num">{num(l.qty, 0, true)} {l.strike}{l.right}</span> },
            { key: "e", label: "Expiry", render: (l) => <span className="num">{day(`${l.expiry.slice(0, 4)}-${l.expiry.slice(4, 6)}-${l.expiry.slice(6)}`)}</span> },
            { key: "b", label: "Bid", align: "r", render: (l) => l.bid == null ? <Missing why="no bid" /> : <span className="num">{l.bid.toFixed(2)}</span> },
            { key: "a", label: "Ask", align: "r", render: (l) => l.ask == null ? <Missing why="no ask" /> : <span className="num">{l.ask.toFixed(2)}</span> }]} />
          <div style={{ padding: "10px 12px", display: "grid", gap: 8, lineHeight: 1.45 }}>
            {s.inputs.gates && <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>{(s.inputs.gates as Obj[]).slice(0, 10).map((g) => <Pill key={g.name} tone={g.ok == null ? "n" : g.ok ? "g" : "r"}>{g.name}{g.value != null && ` ${typeof g.value === "number" ? num(g.value, 2) : g.value}`}</Pill>)}</div>}
            <span className="muted num">{[s.inputs.spot != null && `Spot ${money(s.inputs.spot)}`, s.inputs.vix != null && `VIX ${num(s.inputs.vix, 1)}`, s.inputs.term != null && `VIX/VIX3M ${num(s.inputs.term, 3)}`, s.inputs.chart, s.inputs.score != null && `score ${num(s.inputs.score)}`, s.inputs.size && `size ${s.inputs.size}`].filter(Boolean).join(" · ")}</span>
            {s.inputs.why?.length > 0 && <span className="muted">{s.inputs.why.join("; ")}</span>}
            {s.track && <span><span className="muted">Exit rule ({s.exits.card}):</span> {exitText(s.exits)}</span>}
            {s.result?.pnl != null && <span><span className="muted">Closed after {s.result.held} sessions, {s.result.why}:</span> <Fig v={s.result.pnl} why="" /> at bid/ask, <Fig v={s.result.pnl_mid} why="" /> at mid</span>}
            {s.result?.unscored && <span className="muted">Not scored: {s.result.unscored}.</span>}
            {!s.result && s.mark?.why && <span className="wa">No price on {day(s.mark.day)}: {s.mark.why}.</span>}
            {!s.result && s.mark?.unread && <span className="wa">{day(s.mark.day)}: {s.mark.unread.join(" and ")} couldn't be read, so that exit line wasn't checked.</span>}
          </div>
        </Panel>
      )}
    </Grid>
  );
}

function Fills({ L }: { L: Obj }) {
  const trades = L.trades as Obj[];
  const cols: Column<Obj>[] = [
    { key: "d", label: "Filled", render: (t) => <span className="num">{day(t.day)}</span> },
    { key: "a", label: "Account", render: (t) => t.account },
    { key: "n", label: "Idea", render: (t) => <><b>{t.name}</b> <span className="dim num">×{t.lots}</span></> },
    { key: "s", label: "Verdict", render: (t) => <Pill tone={STATE_TONE[t.state] ?? "n"}>{t.state}</Pill> },
    { key: "m", label: "Mid", align: "r", render: (t) => t.mid == null ? <Missing why="your own strikes: the hub had no quote for them" /> : <span className="num">{money(t.mid)}</span> },
    { key: "f", label: "Your fill", align: "r", title: "US$ for one structure: plus = paid, minus = taken in", render: (t) => <span className="num">{money(t.fill)}</span> },
    { key: "v", label: "vs mid", align: "r", render: (t) => <Slip v={t.vs_mid} why={t.mid == null ? "no mid for your own strikes" : "filled on a later day, so the gap is the market's move, not slippage"} /> },
    ...(trades.some((t) => t.limit != null) ? [{ key: "l", label: "vs limit", align: "r" as const, title: "Your own strikes: the fill against the ticket's limit", render: (t: Obj) => t.limit == null ? <span className="dim">–</span> : <Slip v={t.vs_limit} why="" /> }] : []),
    { key: "p", label: "Your result", align: "r", title: "All lots, after commission", render: (t) => <Fig v={t.pnl} why={t.closed < t.lots ? `${t.lots - t.closed} of ${t.lots} still open, or not closed with the same legs` : "IBKR has not sent the commission yet"} /> },
    { key: "q", label: "Paper", align: "r", title: "The same idea on paper at the bid and ask, times your lots", render: (t) => <Fig v={t.paper == null ? null : (t.paper * t.lots) / t.paper_units} why="the paper trade has not finished, or was not followed" /> },
  ];
  const pts = trades.filter((t) => t.vs_mid != null && t.nat != null && t.nat > t.mid).slice(0, 40).reverse();
  return (
    <Grid cols="minmax(0,2.1fr) minmax(0,1fr)">
      <Panel title={`Your fills (${trades.length})`} info={`IBKR fills whose legs match a logged idea exactly, up to ${L.lookback} sessions after it appeared, also from days the hub was off if TWS still lists them. A trade you adjusted or closed leg by leg stays open here.`}>
        <FitTable start={9} rowKey={(t: Obj) => `${t.id}${t.account}`} rows={trades} columns={cols} empty="No fill has matched a logged idea yet." />
      </Panel>
      <Panel title="How much of the spread you gave up" info="0% = filled at the mid when the idea appeared. 100% = bought at the ask and sold at the bid. The market can move in between, so single bars are noisy.">
        {pts.length ? (
          <FitChart height={330} option={{ tooltip: { trigger: "axis", valueFormatter: (v: unknown) => pct(v as number, false, 0) ?? "" }, grid: { left: 8, right: 12, top: 14, bottom: 6, containLabel: true },
            xAxis: { type: "category", data: pts.map((t) => day(t.day) ?? "") }, yAxis: { type: "value", axisLabel: { formatter: "{value}%" } },
            series: [{ name: "of the spread", type: "bar", barMaxWidth: 14, itemStyle: { color: tok("blue") }, data: pts.map((t) => Math.round((100 * t.vs_mid) / (t.nat - t.mid))),
              markLine: { symbol: "none", silent: true, lineStyle: { color: tok("amber") }, label: { formatter: "bid/ask", position: "insideEndTop" }, data: [{ yAxis: 100 }] } }] }} />
        ) : <p className="note" style={{ padding: 12 }}>Appears with your first fill on the day of an idea.</p>}
      </Panel>
    </Grid>
  );
}
