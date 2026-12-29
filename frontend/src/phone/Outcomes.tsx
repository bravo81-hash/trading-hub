// Likely results and the hedge finder on the phone (C22, C23, 27 Dec 2026): what the whole book could make or lose in a week or a month, which trades cause
// the bad end, and what would make it smaller for how much a day. The sums are the PC's (hedgeFind.ts). View only: the phone never prepares an order.
import { useMemo, useState } from "react";
import { howMany, makersOf, marketSay, propose, riskOn, rowsOf, sells, SPAN, takes, tooDear, unsure, type Hedges, type Offer, type Outcomes, type Span } from "../tabs/risk/trades/hedgeFind";
import { navOf, signed } from "../tabs/risk/trades/stressSum";
import { day, num, pct, pnl0, signClass } from "../ui/fmt";
import { emptyText, readOf } from "./asof";
import { Chart, css } from "./chart";
import type { J } from "./data";
import { arr, obj } from "./h";
import { Card, Chip, Paged, Pills, Stat } from "./ui";

const k = (v: number) => `${v < 0 ? "−" : ""}${Math.abs(v) >= 1000 ? `${(Math.abs(v) / 1000).toFixed(Math.abs(v) >= 9950 ? 0 : 1)}k` : Math.round(Math.abs(v))}`;
const usd = (v: number) => `$${num(Math.round(Math.abs(v)))}`;

export function Likely({ d, wide }: { d: J; wide: boolean }) {
  const all = obj(d.outcomes), [span, setSpan] = useState<Span>("week"), [acct, setAcct] = useState("All");
  const o = { ...obj(all[span]), items: arr(all.items) } as Outcomes, v = o.status === "ok" ? o.views[acct] ?? o.views.All : null;
  const option = useMemo(() => {
    if (!v) return {};
    const { edges, count } = v.hist, mid = (i: number) => (edges[i] + edges[i + 1]) / 2, near = (x: number) => { const i = edges.findIndex((e) => e > x); return i < 0 ? count.length - 1 : Math.max(0, i - 1); };
    const line = (x: number, name: string, c: string) => ({ name, xAxis: near(x), lineStyle: { color: css(c), type: "dashed" }, label: { color: css(c), fontSize: 10, formatter: name } });
    return { animation: false, grid: { left: 14, right: 16, top: 18, bottom: 18 }, yAxis: { type: "value", show: false }, tooltip: { trigger: "axis", formatter: (p: J) => { const i = p[0].dataIndex; return `${pnl0(edges[i])} to ${pnl0(edges[i + 1])}<br/><b>${pct((100 * count[i]) / o.n, false, 1)}</b> of the ${SPAN[span].many}`; } },
      xAxis: { type: "category", data: count.map((_, i) => String(Math.round(mid(i)))), axisLabel: { formatter: (x: string) => k(+x), interval: Math.ceil(count.length / 6) } },
      series: [{ type: "bar", barCategoryGap: "8%", data: count.map((n, i) => ({ value: n, itemStyle: { color: css(mid(i) <= v.in20 ? "--red" : mid(i) < 0 ? "--amber" : "--green"), opacity: mid(i) <= v.in20 ? 0.9 : 0.6 } })),
        markLine: { symbol: "none", silent: true, data: [line(v.in20, `1 in ${SPAN[span].real}`, "--red"), line(v.mid, "middle", "--text")] }, markArea: { silent: true, itemStyle: { color: css("--blue"), opacity: 0.12 }, data: [[{ xAxis: near(v.low) }, { xAxis: near(v.high) }]] } }] };
  }, [d, span, acct]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!v) return <Card title="Likely results" grow><div className="pempty">{(o.why as string) ?? emptyText(d, "risk/outcomes", "Not in the PC's copy yet.")}</div></Card>;
  const makers = makersOf(o, v, "trade"), top = Math.max(1, ...makers.map((m) => Math.abs(m.v))), left = arr(all.skipped).filter((s) => acct === "All" || s.account === acct), soft = o.items.filter((i) => i.soft && v.by[i.id]).length;
  const nav = navOf(obj(all.navs), o.items.filter((i) => v.by[i.id]).map((i) => i.account)), of = (x: number) => (nav ? `${pct((100 * x) / nav, true)} NAV` : undefined);
  const head = <><Pills value={acct} on={setAcct} options={Object.keys(o.views).map((a) => ({ id: a, label: a }))} />
    <Card><div className="stats4 pol"><Stat k="Half the time" v={<>{k(v.low)} to {k(v.high)}</>} sub={`middle ${k(v.mid)}`} /><Stat k="Ahead" v={pct(100 * v.won, false, 0)} sub={`of ${SPAN[span].many}`} /><Stat k={`1 ${SPAN[span].one} in ${SPAN[span].real}`} v={pnl0(v.in20)} cls={signClass(v.in20)} sub="or worse, about" /><Stat k="Bad end" v={pnl0(v.bad)} cls={signClass(v.bad)} sub={`whole VIX ${k(v.full)}`} /></div></Card></>;
  const chart = <Card title={<Pills small value={span} on={setSpan} options={(["week", "month"] as Span[]).map((s) => ({ id: s, label: SPAN[s].label }))} />} right={<span className="dim">VIX {num(o.vix, 1)}</span>} grow><Chart option={option} /></Card>;
  const who = <Card title="Which trades cause the bad end" right={<b className={`num ${signClass(v.bad)}`}>{pnl0(v.bad)}</b>} grow>
    <Paged items={makers} rowH={25} gap={3} empty="No trade changes by a dollar." render={(r) => <div key={r.id} className="walkr num"><span>{r.name}</span><span className="bar mid"><i style={{ [r.v >= 0 ? "left" : "right"]: "50%", width: `${(50 * Math.abs(r.v)) / top}%`, background: `var(${r.v >= 0 ? "--green" : "--red"})` }} /></span><b className={signClass(r.v)}>{pnl0(r.v)}</b></div>} /></Card>;
  const note = <div className="dim tiny pnote">{marketSay(v, span)} A model: every past {SPAN[span].one} since {String(o.from).slice(0, 4)}, scaled to today's VIX.{soft ? ` ${soft} partly guessed.` : ""}{left.length ? ` ${left.length} without a price left out.` : ""}{o.items.some((i) => (o.ends ? o.ends.includes(i.id) : i.ends) && v.by[i.id]) ? " Options that end inside it are valued at its end." : ""}</div>;
  return wide ? <div className="grid2"><div className="col fill">{head}{chart}</div><div className="col fill">{who}{note}</div></div> : <div className="col fill">{head}{chart}{who}{note}</div>;
}

export function FindHedge({ d, wide }: { d: J; wide: boolean }) {
  const x = d.hedges as Hedges | undefined, ok = x?.status === "ok" ? x : null;
  const [acct, setAcct] = useState("All"), [spend, setSpend] = useState<{ a: string; v: number } | null>(null), [which, setWhich] = useState<string | null>(null), [draw, setDraw] = useState("30");
  const a = ok ? ok.accounts[acct] ?? ok.accounts.All : null, start = a?.budget ?? 10, budget = spend?.a === acct ? spend.v : start;
  const offers = useMemo(() => (ok && a ? propose(ok, a, budget) : []), [ok, a, budget]), cur = offers.find((o) => o.t.id === which) ?? offers[0] ?? null;
  const option = useMemo(() => {
    if (!ok || !a) return {};
    const g = draw === "past" ? null : riskOn(ok, a, ok.risk_days?.indexOf(Number(draw)) ?? -1, cur ? [cur] : []);
    if (!g && draw !== "past") return null;
    const xs = g?.moves ?? ok.moves, now = g?.now ?? a.curve, hedged = g ? g.hedged[0] : cur?.t.curve ? a.curve.map((v, i) => v + cur.n * cur.t.curve![i]) : undefined;
    const line = (name: string, ys: number[], c: string) => ({ name, type: "line", smooth: g ? 0 : 0.2, data: xs.map((m, i) => [m, Math.round(ys[i])]), itemStyle: { color: css(c) }, lineStyle: { color: css(c), width: 2.2 } });
    return { animation: false, grid: { left: 40, right: 12, top: 22, bottom: 18 }, legend: { top: 0, right: 0, itemHeight: 7 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => pnl0(v) },
      xAxis: { type: "value", min: Math.floor(xs[0]), max: Math.ceil(xs[xs.length - 1]), axisLabel: { formatter: (v: number) => signed(v, "%") } }, yAxis: { type: "value", splitNumber: 3, axisLabel: { formatter: k } },
      series: [{ ...line("Without", now, "--blue"), markLine: { symbol: "none", silent: true, label: { show: false }, lineStyle: { color: css("--dim") }, data: [{ yAxis: 0 }] } }, ...(hedged ? [line("With the hedge", hedged, "--green")] : [])] };
  }, [ok, a, cur, draw]);
  if (!ok || !a) return <Card title="Hedge finder" grow><div className="pempty">{x?.why ?? emptyText(d, "risk/hedges", "Not in the PC's copy yet.")}</div></Card>;
  const top = Math.max(4 * start, 1.2 * budget, a.nav ? (0.1 * a.nav) / 365 : 0, ...ok.tools.filter((t) => rowsOf(t, a).length).map((t) => 1.5 * (t.idle ?? 0))), best = Math.max(1, ...offers.map((o) => o.cut)), dear = tooDear(ok, a, budget), over = cur && a.excess != null && takes(cur) > a.excess, doubt = cur ? unsure(a, takes(cur)) : null;
  const say = (o: Offer) => { const h = howMany(o, a.smsf); return h.unit.startsWith("US$") ? `$${num(h.n)} SH` : `${num(h.n)} ${h.unit.replace(/ futures?/, "")}`; };
  const when = readOf(d, "risk/hedges"), stale = when?.tone !== "ok" && when?.tone !== "n";
  const head = <><Pills value={acct} on={(v) => { setAcct(v); setWhich(null); }} options={Object.keys(ok.accounts).map((n) => ({ id: n, label: n }))} />
    <Card><div className="stats4"><Stat k="Bad month" v={pnl0(a.bad)} cls={signClass(a.bad)} sub={a.full != null ? `whole VIX ${k(a.full)}` : "on average"} /><Stat k="With it" v={cur ? pnl0(cur.bad) : "—"} cls={signClass(cur?.bad)} sub={cur ? (cur.full != null ? `whole VIX ${k(cur.full)}` : `${pct((100 * (cur.bad - a.bad)) / Math.abs(a.bad), false, 0)} smaller`) : "nothing fits"} /><Stat k="Usual month" v={cur ? pnl0(cur.mid) : pnl0(a.mid)} sub={cur ? `was ${pnl0(a.mid)}` : undefined} /><Stat k="Costs" v={cur ? (cur.free ? "nothing" : usd(cur.day)) : "—"} sub={cur && sells(cur.t) ? `can lose ${k(takes(cur))}` : "a day"} /></div></Card></>;
  const list = <Card title="Inside your budget" right={<span className="dim">bad month smaller by</span>} grow className="pfh">
    <label className="pfh-b num"><b>{usd(budget)}</b><span className="dim">a day</span><input type="range" aria-label="Budget a day" min={0} max={Math.ceil(top)} step={top > 60 ? 1 : 0.5} value={budget} onChange={(e) => { setSpend({ a: acct, v: Number(e.target.value) }); setWhich(null); }} /></label>
    <Paged items={offers} rowH={42} gap={3} empty={dear.length ? "One contract of each costs more than that." : a.down < 0.5 ? "Your bad months come from a rise: no put helps." : "Nothing here makes a bad month smaller."} render={(o) => (
      <div key={o.t.id} role="button" className={`pfh-r num${o === cur ? " on" : ""}`} onClick={() => setWhich(o.t.id)}><div className="tr-top"><b>{o.t.name}</b><b className="up">{pnl0(o.cut)}</b></div>
        <div className="pfh-l"><span className="bar"><i style={{ width: `${(100 * o.cut) / best}%` }} /></span><span className="dim">{say(o)}</span><span className="dim">{o.free ? (sells(o.t) ? `can lose ${usd(takes(o))}` : "nothing a day, loses the other way") : `${usd(o.day)} a day`}</span></div></div>)} /></Card>;
  const chart = <Card title={<Pills small value={draw} on={setDraw} options={[...(ok.risk_days ?? []).map((n) => ({ id: String(n), label: n ? `In ${n} days` : "Today" })), { id: "past", label: "Past months" }]} />} right={cur && <Chip t={over ? "act" : "n"}>{cur.t.margin ? "margin" : sells(cur.t) ? "can lose" : "price"} {usd(takes(cur))}{over ? ", too much" : a.excess == null ? ", spare not known" : ""}</Chip>} grow>{option ? <Chart option={option} /> : <div className="pempty">Not in the PC's copy yet.</div>}</Card>;
  const note = <div className="dim tiny pnote">{stale && <b className="am">{when?.text ?? "Time of reading not known"}: sizes are for the positions of then. </b>}{doubt && <b className="am">{doubt} </b>}{a.ends?.length ? `${a.ends.length} trade${a.ends.length > 1 ? "s" : ""} with an option that ends inside the month, valued at its end. ` : ""}{cur ? `${cur.t.say}${cur.t.legs ? ` ${cur.t.legs.map((l) => `${l.qty > 0 ? "Buy" : "Sell"} ${Math.abs(l.qty)} × ${num(l.strike)} ${l.right === "P" ? "put" : "call"}`).join(", ")} (SPX strikes), ${day(cur.t.legs[0].expiry)}.` : ""} ` : ""}{acct === "All" && a.place ? `Held in ${a.place}: its gain can't cover the SMSF. ` : ""}{ok.skipped.length ? `${ok.skipped.length} holdings without a price left out, so the size may be wrong. ` : ""}{(a.soft ?? ok.soft) ? `${a.soft ?? ok.soft} partly guessed. ` : ""}Model prices{ok.iv_day ? `, volatility of ${day(ok.iv_day)}` : ""}. Send to Stage is on the PC.</div>;
  return wide ? <div className="grid2"><div className="col fill">{head}{chart}{note}</div><div className="col fill">{list}</div></div> : <div className="col fill">{head}{list}{chart}{note}</div>;
}
