// Falling market on the phone (G32, 25 Dec 2026): the managed futures slice and the bear put spread, to look at. The MES short is on Book › What if.
import { lines, payoff } from "../tabs/stocks/fallcharts";
import { FUND_NOTE, fill, ordersText, PUT_NOTE, PUT_STATE, putOrder, usd, type Falling as F } from "../tabs/stocks/fallwords";
import { day, num, pct } from "../ui/fmt";
import { emptyText, reading } from "./asof";
import { Chart, css, type Opt } from "./chart";
import type { J } from "./data";
import { Card, Chip, MISSING, Pills, useSub } from "./ui";

const PARTS = ["slice", "put"] as const;
const bar = (label: string, v: number, max: number) => <div key={label} className="walkr num"><span>{label}</span><span className="bar mid"><i style={{ [v >= 0 ? "left" : "right"]: "50%", width: `${(50 * Math.min(Math.abs(v), max)) / max}%`, background: `var(${v >= 0 ? "--green" : "--red"})` }} /></span><b className={v >= 0 ? "up" : "dn"}>{pct(v, true, 0)}</b></div>;

export function Falling({ d, wide }: { d: J; wide: boolean }) {
  const x = d.falling as F | undefined, [part, setPart] = useSub("falling", PARTS);
  if (!x?.trend) return <Card title="Falling market" grow><div className="pempty">{emptyText(d, "stocks/falling", "Not in the PC's copy yet.")}</div></Card>;
  const { trend: t, slice: s, put: p } = x, state = p.state ? PUT_STATE[p.state] : null, y = s.test;
  // The copy can be hours old: a book from another session gives no share or spread counts here either.
  const at = x.book?.as_of, read = at && !Number.isNaN(Date.parse(at)) ? reading(at, d, Date.now()) : null, fresh = !!read && read.tone !== "warn" && !x.book.old, example = p.state === "not_now";
  const head = <Card><div className="rowx"><Chip t={t.side === "below" ? "act" : t.side ? "ok" : "n"}>{t.side ? `S&P ${t.side === "below" ? "under" : "over"} its 200-day` : "S&P's trend not known"}</Chip>
    <span className="dim tiny">{t.side ? `since ${day(t.since)}. MES size: Book › What if` : t.why}</span></div></Card>;
  const slice = <>
    <Card title={`Managed futures, ${num(x.cfg.fund_pct)}% held always`} right={<span className="dim tiny">heuristic</span>} grow>{s.chart ? <Chart option={lines(s.chart, css) as Opt} /> : <div className="pempty">No fund prices on the PC yet.</div>}</Card>
    <Card title="Your slice" right={<span className={`tiny ${fresh ? "dim" : "a"}`}>{read ? read.text : "accounts not read"}</span>}><div className="pfk">{s.accounts.map((a) => { const f = fill(a); return <div key={a.name}><div className="tr-top"><b>{a.name}</b><span className="num">{a.held_usd == null ? MISSING : `${usd(a.held_usd)} of ${usd(a.target_usd)}`}</span></div>
      {f != null && <i><u style={{ width: `${f}%`, background: `var(${a.act === "hold" ? "--green" : "--amber"})` }} /></i>}<span className="tiny dim">{fresh ? [a.act && ordersText(a), a.why].filter(Boolean).join(" · ") : "No share counts: the reading is old."}</span></div>; })}
      {!s.accounts.length && <span className="dim tiny">Account values not known: TWS wasn't connected.</span>}</div></Card>
    <Card title="Funds in the falls" right={<span className="dim tiny">{pct(y.avg_year_pct, true, 1)} a year over cash, worst {pct(y.worst_fall_pct, true, 0)}</span>}>{y.years.map((r) => bar(`${r.label} (S&P ${pct(r.sp, true, 0)})`, r.fund, 40))}<span className="dim tiny">{FUND_NOTE}</span></Card>
  </>;
  const put = <>
    <Card title="Bear put spread" right={state && <Chip t={p.state === "not_now" ? "n" : "warn"}>{state.label}</Chip>} grow>{p.plan ? <Chart option={payoff(p.plan, css) as Opt} /> : <div className="pempty">Can't price it: {p.why}.</div>}</Card>
    {p.plan && <Card title={example ? "An example" : "The trade"} right={<span className="dim tiny">model, {p.plan.priced === "close" ? `close of ${day(p.plan.priced_at)}` : p.plan.priced_at ? reading(p.plan.priced_at, d, Date.now()).text : "time unknown"}</span>}><div className="num">{example ? `XSP ${num(p.plan.buy)} / ${num(p.plan.sell)} puts, ${day(p.plan.expiry)}` : putOrder(p.plan).split("\n").slice(0, 2).join(": ")}</div>
      <span className="dim tiny">Loses {usd(p.plan.max_loss)} and about {usd(p.plan.cost)} of costs at most, makes up to {usd(p.plan.max_gain)}. Out in profit with RSI(2) under 10, or by {day(p.plan.exit_by)}.</span>
      <div className="syms">{p.accounts.map((a) => <Chip key={a.name} t={!fresh || a.n == null || a.why ? "warn" : "n"}>{a.name}: {!fresh || a.n == null ? `${MISSING} ${fresh ? a.why ?? "" : "old reading"}` : `${num(a.n)} × ${usd(p.plan!.max_loss + p.plan!.cost)}`}</Chip>)}</div></Card>}
    <Card title="In ten days" right={<span className="dim tiny">{p.test.n} modelled trades, all {pct(p.test.avg_pct, true, 1)}: break-even</span>}>{p.test.by.map((o) => bar(o.label, o.pct, 100))}<span className="dim tiny">{PUT_NOTE}</span></Card>
  </>;
  if (wide) return <div className="col fill">{head}<div className="grid2"><div className="col fill">{slice}</div><div className="col fill">{put}</div></div></div>;
  return <div className="col fill">{head}<Pills small value={part} on={setPart} options={[{ id: "slice", label: "Managed futures" }, { id: "put", label: "Bear put spread" }]} />{part === "slice" ? slice : put}</div>;
}
