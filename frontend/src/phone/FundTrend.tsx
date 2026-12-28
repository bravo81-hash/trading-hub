// The six-fund monthly trend on the phone (G33), to look at. The rule, the words and the graphs are the PC's own (tabs/stocks/trendwords.ts).
import { usd } from "../tabs/stocks/fallwords";
import { headline, months, NOTE, step, type TrendFunds } from "../tabs/stocks/trendwords";
import { day, num, pct } from "../ui/fmt";
import { emptyText, reading } from "./asof";
import { Chart, css, type Opt } from "./chart";
import type { J } from "./data";
import { Card, Chip, MISSING } from "./ui";

export function FundTrend({ d, wide }: { d: J; wide: boolean }) {
  const x = d.fund_trend as TrendFunds | undefined;
  if (!x?.decided) return <Card title="Fund trend" grow><div className="pempty">{emptyText(d, "stocks/trend-funds", "Not in the PC's copy yet.")}</div></Card>;
  if (x.status !== "ok") return <Card title="Fund trend" grow><div className="pempty">No mix: {x.why}.</div></Card>;
  const at = x.book.as_of, read = at && !Number.isNaN(Date.parse(at)) ? reading(at, d, Date.now()) : null, fresh = !!read && read.tone !== "warn" && !x.book.old, most = Math.max(20, ...x.rows.map((r) => Math.max(Math.abs(r.ret_pct), r.hurdle_pct)));
  const head = <Card><div className="tr-top"><b>{headline(x)}</b><span className="num">{pct(x.cash_pct)} in T-bills</span></div><span className="dim tiny">Decided {day(x.decided)}. Next: {day(x.next)}, after the close.</span></Card>;
  const funds = <Card title="Last 210 sessions" right={<span className="dim tiny">T-bills {pct(x.rows[0]?.hurdle_pct, true)}</span>}>{x.rows.map((r) => (
    <div key={r.ticker} className="walkr num"><span>{r.ticker} {pct(r.ret_pct, true)}</span><span className="bar mid"><i style={{ [r.ret_pct >= 0 ? "left" : "right"]: "50%", width: `${(50 * Math.abs(r.ret_pct)) / most}%`, background: `var(${r.on ? "--green" : "--dim"})` }} /><u style={{ left: `${50 + (50 * r.hurdle_pct) / most}%`, position: "absolute", top: 0, bottom: 0, width: 2, background: "var(--amber)" }} /></span><b className={r.on ? "up" : "dim"}>{r.on ? pct(r.weight_pct) : "out"}</b></div>))}</Card>;
  const mix = <Card title="The mix, month by month" grow><Chart option={months(x, css) as Opt} /></Card>;
  const mine = <Card title={`A ${num(x.cfg.fund_pct)}% slice`} right={<span className={`tiny ${fresh ? "dim" : "a"}`}>{read ? read.text : "accounts not read"}</span>}>{x.accounts.map((a) => (
    <div key={a.name}><div className="tr-top"><b>{a.name}</b><span className="num">{a.target_usd == null ? MISSING : usd(a.target_usd)}</span></div>
      <div className="syms">{fresh && a.rows.map((r) => <Chip key={r.ticker} t={step(r) === "buy" ? "warn" : "n"}>{r.ticker} {num(r.want)}, hold {num(r.have)}</Chip>)}</div>{(a.why || !fresh) && <span className="dim tiny">{fresh ? a.why : "No share counts: the reading is old."}</span>}</div>))}
    {!x.accounts.length && <span className="dim tiny">Account values not known: TWS wasn't connected.</span>}</Card>;
  const test = <div className="dim tiny">{pct(x.test.a_year, true)} a year since {x.test.from} (SPY {pct(x.test.spy_a_year, true)}), worst fall {pct(x.test.worst_fall, true)} (SPY {pct(x.test.spy_worst_fall, true, 0)}). {NOTE}</div>;
  return wide ? <div className="col fill">{head}<div className="grid2"><div className="col fill">{funds}{mine}</div><div className="col fill">{mix}{test}</div></div></div> : <div className="col fill">{head}{funds}{mix}{mine}{test}</div>;
}
