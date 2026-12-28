// Ideas → Stocks → Fund trend (G33, 28 Dec 2026, docs/research/OUTSIDE_IDEAS.md): Gemini's six-fund rule, decided once a month. Advice only: nothing
// is staged from here, and shares he holds in these funds for another reason are shown, never told to be sold.
import { useHub } from "../../shell/context";
import { Chart } from "../../ui/Chart";
import { Banner, Missing, Panel, Pill, Tag, Tile } from "../../ui/components";
import { day, num, pct } from "../../ui/fmt";
import { tok, useGet } from "./data";
import { usd } from "./fallwords";
import { headline, HUE, months, NOTE, step, years, type FundRow, type Holds, type TrendFunds } from "./trendwords";

const FULL = { flex: "1 1 0", height: "auto", minHeight: 0 } as const;

export function TrendFundsView() {
  const { account, refreshTick } = useHub();
  const g = useGet<TrendFunds>("/api/stocks/trend-funds", refreshTick), d = g.data;
  if (!d) return <p className="muted">{g.err ?? "Loading…"}</p>;
  const ok = d.status === "ok", accts = d.accounts.filter((a) => account === "All" || a.name === account), most = Math.max(20, ...d.rows.map((r) => Math.max(Math.abs(r.ret_pct), r.hurdle_pct)));
  return (
    <div className="tf fit">
      <div className="tiles compact">
        <Tile label="This month" value={ok ? headline(d) : null} why={d.why ?? undefined} sub={ok ? `${pct(d.cash_pct)} in T-bills` : d.why} />
        <Tile label="Decided on" value={day(d.decided)} sub={`to buy at the open on ${day(d.trade_on)}`} />
        <Tile label="Next decision" value={day(d.next)} sub="after the close" />
        <Tile label="In the test, a year" info={d.evidence} value={pct(d.test.a_year, true)} sub={`SPY ${pct(d.test.spy_a_year, true)}, since ${d.test.from}`} />
        <Tile label="Worst fall" value={pct(d.test.worst_fall, true)} valueClass="dn" sub={`SPY ${pct(d.test.spy_worst_fall, true, 0)}`} />
      </div>
      <Panel title="The six funds" info="Held only where the last 210 sessions beat T-bills (the amber mark). The calmer the fund, the larger its share. Never over 100% in all, the rest stays in T-bills." right={<Tag kind="heuristic" />}>
        {!ok ? <Banner tone="a" title="No mix without every fund">{d.why}.</Banner> : <div className="tf-f"><div className="tf-h muted"><span /><span /><span>last 210 sessions</span><span /><span>share</span></div>{d.rows.map((r) => <Row key={r.ticker} r={r} most={most} />)}</div>}
      </Panel>
      <Panel title="The mix, month by month" info="What the rule held in each month, from the closes the hub has.">{d.months.length ? <Chart option={months(d, tok)} style={FULL} /> : <p className="muted">No months to show yet.</p>}</Panel>
      <Panel title={`A ${num(d.cfg.fund_pct)}% slice in your accounts`} info="What the slice would hold beside what you hold of these funds now. More than the count may be there for another reason, such as an index dip in SPY. Change the size in System › Settings › Stocks." right={d.book.old || !d.book.as_of ? <Pill tone="a">accounts not read</Pill> : undefined}>
        <div className="tf-a">{ok && accts.map((a) => <Account key={a.name} a={a} />)}{(!ok || !accts.length) && <p className="muted">{ok ? "Account values aren't known yet: connect TWS." : "Nothing to size without a mix."}</p>}</div>
      </Panel>
      <Panel title="Every year of the test, beside SPY" info={d.evidence}><Chart option={years(d, tok)} style={FULL} /><p className="note">{NOTE}</p></Panel>
    </div>
  );
}

function Row({ r, most }: { r: FundRow; most: number }) {
  const at = (v: number) => 50 + (50 * v) / most, x = at(r.ret_pct);
  return <div title={`${r.say}. ${pct(r.ret_pct, true)} over 210 sessions against ${pct(r.hurdle_pct, true)} for T-bills. Yearly swings ${pct(r.vol_pct)}.`}>
    <b>{r.ticker}</b><span className="muted clip1">{r.say}</span>
    <i><u style={{ left: `${Math.min(x, 50)}%`, width: `${Math.abs(x - 50)}%`, background: `var(${r.on ? "--green" : "--dim"})` }} /><s style={{ left: `${at(r.hurdle_pct)}%` }} /></i>
    <span className={`num ${r.on ? "up" : "muted"}`}>{pct(r.ret_pct, true)}</span>
    <span className="tf-w">{r.on ? <><em style={{ width: `${r.weight_pct}%`, background: `var(${HUE[r.ticker]})` }} /><b className="num">{pct(r.weight_pct)}</b></> : <span className="muted">not held</span>}</span></div>;
}

function Account({ a }: { a: Holds }) {
  return <div><div className="tf-n"><b>{a.name}</b><span className="num muted">{a.target_usd == null ? <Missing why={a.why ?? "not known"} /> : `${usd(a.target_usd)}${a.need_usd ? `, ${usd(a.need_usd)} still to buy` : ""}`}</span></div>
    {a.rows.length > 0 && <div className="tf-c num">{a.rows.map((r) => { const s = step(r); return <span key={r.ticker} title={s === "over" ? "You hold more than the slice needs. It may be there for another reason." : undefined}><b>{r.ticker}</b> {num(r.want)} <em className={s === "buy" ? "wa" : "muted"}>hold {num(r.have)}</em></span>; })}</div>}
    {a.why && <p className="wa">{a.why}</p>}</div>;
}
