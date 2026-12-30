// Book, Hedge (C32 step 2): the ways to make a fall hurt less, the whole book with and without the one he picks, whether he needs one at all, and the way
// to TWS. The sums are the Hedge finder's (hedgeFind.ts) and the light is Exposure's; both pages stay a click away. Orders only through Stage's own drawer.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { useHub } from "../shell/context";
import { Banner, Dot, Missing, Tag } from "../ui/components";
import { Chart } from "../ui/Chart";
import { day, num, pct, pnl0, signClass } from "../ui/fmt";
import { tok } from "../tabs/market/data";
import { Head as Marks } from "../tabs/risk/trades/common";
import { useRisk, type Meta } from "../tabs/risk/trades/data";
import type { Exposure } from "../tabs/risk/trades/hedge";
import { howMany, isFree, propose, riskOn, rowsOf, sells, takes, tooDear, unsure, type Hedges, type Offer } from "../tabs/risk/trades/hedgeFind";
import { askOf } from "../tabs/risk/trades/hedgeStage";
import { HedgeButton } from "../tabs/risk/trades/HedgeToStage";
import { signed } from "../tabs/risk/trades/stressSum";
import { kUsd } from "../tabs/risk/trades/Outcomes";
import { zeroLine } from "../tabs/risk/trades/TradeGraph";
import { Seg } from "./bits";
import { go } from "./bookBits";

const usd = (v: number) => `$${num(Math.round(Math.abs(v)))}`;
const size = (o: Offer, smsf: boolean) => { const h = howMany(o, smsf); return h.unit.startsWith("US$") ? `$${num(h.n)} of SH` : `${num(h.n)} ${h.unit}`; };

export default function HedgePick() {
  const { account, refreshTick } = useHub();
  const { data, err } = useRisk<Hedges & Meta>("/api/risk/hedges", { span: "month" }, refreshTick), ex = useRisk<Exposure & Meta>("/api/risk/exposure", {}, refreshTick);
  const [spend, setSpend] = useState<{ key: string; v: number } | null>(null), [which, setWhich] = useState<string | null>(null), [own, setOwn] = useState<{ key: string; n: number } | null>(null), [when, setWhen] = useState("0");
  const d = data?.status === "ok" ? data : null, a = d ? d.accounts[account] ?? null : null, budget = spend?.key === account ? spend.v : a?.budget ?? 10;
  const offers = useMemo(() => (d && a ? propose(d, a, budget) : []), [d, a, budget]);
  const base = offers.find((o) => o.t.id === which) ?? offers[0] ?? null, key = `${account}|${base?.t.id}`, sizes = base && a ? rowsOf(base.t, a) : [], cur = base ? (own?.key === key ? sizes.find((r) => r.n === own.n) ?? base : base) : null;
  const k = d?.risk_days?.indexOf(+when) ?? -1, on = useMemo(() => (d && a ? riskOn(d, a, k < 0 ? 0 : k, cur ? [cur] : []) : null), [d, a, k, cur]), now = useMemo(() => (d && a ? riskOn(d, a, 0, cur ? [cur] : []) : null), [d, a, cur]);
  const option = useMemo<echarts.EChartsOption>(() => {
    if (!on) return {};
    const line = (name: string, ys: number[], c: string, w: number, dash = false) => ({ name, type: "line" as const, showSymbol: false, data: on.moves.map((m, i) => [m, Math.round(ys[i])]), itemStyle: { color: tok(c) }, lineStyle: { color: tok(c), width: w, type: dash ? "dashed" as const : "solid" as const } });
    return { animation: false, grid: { left: 58, right: 16, top: 12, bottom: 28 }, tooltip: { trigger: "axis", valueFormatter: (v) => pnl0(v as number) ?? "—" }, xAxis: { type: "value", min: -12, max: 8, axisLabel: { fontSize: 12, formatter: (v: number) => signed(v, "%") || "0%" } }, yAxis: { type: "value", axisLabel: { fontSize: 12, formatter: kUsd } },
      series: [{ ...line("As it is", on.now, "--text", 2, true), markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, ...zeroLine() }, { xAxis: 0, label: { formatter: "now", color: tok("--amber"), position: "insideStartTop" as const }, lineStyle: { color: tok("--amber"), type: "dotted" as const } }] } },
        ...(cur ? [line("With the hedge", on.hedged[0], "--blue", 2.8)] : [])].map((s) => ({ ...s, data: s.data.filter(([m]) => m >= -12 && m <= 8) })) };
  }, [on, cur]);
  if (err || data?.status === "missing") return <Banner tone={err ? "r" : "n"} title={err ? "Couldn't try the hedges" : "Nothing to work from yet"}>{err ?? data?.why}</Banner>;
  if (!d) return <p className="muted">Trying each hedge on every past month…</p>;
  if (!a) return <Banner tone="n" title={`Nothing with a price in ${account}`}>Pick another account in the top bar.</Banner>;
  // what hurts this book: a fall for most, a rise for one that is short. The question asked is the one that hurts
  const bad = a.down < 0.5 ? 7 : -7, when7 = `the S&P ${bad > 0 ? "rises" : "falls"} 7%`;
  const at = d.risk_moves?.indexOf(bad) ?? -1, helps = (o: Offer) => (o.t.risk?.[0]?.[at] != null ? o.n * o.t.risk[0][at] : null), top = Math.max(4 * (a.budget ?? 10), 1.2 * budget, a.nav ? (0.1 * a.nav) / 365 : 0);
  const none = d.tools.filter((t) => t.why), dear = tooDear(d, a, budget), need = cur ? takes(cur) : 0, over = a.excess != null && need > a.excess, doubt = cur ? unsure(a, need) : null, left = d.skipped.filter((s) => account === "All" || s.account === account);
  const tr = ex.data?.status === "ok" ? ex.data.triggers.trend : null, above = tr?.px && tr.avg ? 100 * (tr.px / tr.avg - 1) : null, asIs = now && at >= 0 ? now.now[at] : null, held = now && at >= 0 && cur ? now.hedged[0][at] : null;
  return (
    <div className="bk bk-hed fit">
      <section className="panel bk-ways">
        <div className="ph"><h3>Ways to hedge</h3><span className="muted">help if {when7}</span></div>
        <div className="list">{offers.map((o) => <button key={o.t.id} className={o.t.id === cur?.t.id ? "on" : ""} aria-pressed={o.t.id === cur?.t.id} onClick={() => { setWhich(o.t.id); setOwn(null); }} title={`${o.t.say}\nA bad month gets ${pnl0(o.cut)} smaller.`}>
          <b className="clip1">{o.t.name}</b><b className={`num ${signClass(helps(o))}`}>{pnl0(helps(o)) ?? <Missing why="no risk graph for this one" />}</b><span className="muted clip1">{size(o, a.smsf)}. {isFree(o.t) ? (sells(o.t) ? `Nothing a day, can lose ${usd(takes(o))}` : `Nothing a day, loses if it ${o.t.id === "meslong" ? "falls" : "rises"}`) : `${usd(o.day)} a day`}</span></button>)}
          {!offers.length && <p className="muted">Nothing here makes a bad month smaller for this money.</p>}</div>
        <p className="note muted">{dear.length > 0 && <span title={dear.map((x) => `${x.t.name}: from ${usd(x.first.day)} a day`).join("\n")}>{dear.length} cost more than that. </span>}{none.length > 0 && <span className="wa" title={none.map((t) => `${t.name}: ${t.why}`).join("\n")}>{none.length} can't be priced now. </span>}{a.smsf ? "The SMSF can only hold bought puts or SH." : account === "All" ? `Sized for every account, held in ${a.place}. Its gain can't cover a loss in the SMSF.` : ""}</p>
        <label className="bk-spend"><span>What may it cost a day? <b className="num">{usd(budget)}</b></span><input type="range" aria-label="What a hedge may cost a day" min={0} max={Math.ceil(top)} step={top > 60 ? 1 : 0.5} value={budget} onChange={(e) => { setSpend({ key: account, v: +e.target.value }); setOwn(null); }} /><em className="muted">{a.nav ? `${pct((36500 * budget) / a.nav)} of net value a year` : "net value not known"}</em></label>
      </section>
      <section className="panel bk-pic">
        <div className="ph"><h3>Your whole book, with and without it</h3><Marks m={d} /><Seg label="When" items={[{ id: "0", label: "Today" }, ...(d.risk_days?.includes(30) ? [{ id: "30", label: "In 30 days" }] : [])]} value={when} onChange={setWhen} /></div>
        {on ? <Chart option={option} style={{ flex: "1 1 0", height: "auto", minHeight: 0 }} /> : <p className="muted"><Missing why="not in this reading" /> No risk graph in this reading yet.</p>}
        <div className="bk-key"><span><i className="dash" />As it is</span>{cur && <span><i />With {size(cur, a.smsf)}</span>}<em className="muted">across: the S&P's move from now</em></div>
      </section>
      <section className="panel bk-need">
        <h3>Do you need one?</h3>
        {tr && !tr.why ? <><p className="lead"><Dot tone={tr.on ? "r" : "g"} /> <b>The light is {tr.on ? "on" : "off"}</b></p><p className="muted">The S&P is {above == null ? "at an unknown distance from" : `${num(Math.abs(above), 1)}% ${above >= 0 ? "above" : "under"}`} its 200-day line. {tr.on ? `On since ${day(tr.since)}, off again at a close 1% over the line.` : "It turns on at a close 1% under it."}</p></> : <p className="muted"><Missing why="not known" /> {ex.err ?? tr?.why ?? "Reading the 200-day line…"}</p>}
        <h3>If {when7}</h3>
        <div className="dk-list"><div><span>As it is</span><b className={`num ${signClass(asIs)}`}>{pnl0(asIs) ?? <Missing why="no risk graph in this reading" />}</b></div><div><span>With the hedge</span><b className={`num ${signClass(held)}`}>{pnl0(held) ?? <Missing why="no hedge picked" />}</b></div>
          {cur && <><div title="The average of the worst twentieth of past months, played on today's trades"><span>A bad month</span><b className="num"><span className={signClass(a.bad)}>{kUsd(a.bad)}</span> → <span className={signClass(cur.bad)}>{kUsd(cur.bad)}</span></b></div>
            <div><span>{cur.t.margin ? "Margin, about" : sells(cur.t) ? "Can lose" : "Price, about"}</span><b className={`num ${over ? "dn" : ""}`} title={a.excess == null ? "What the account has spare isn't known" : `${usd(a.excess)} spare`}>{usd(need)}</b></div>{cur.t.legs && <div><span>Ends</span><b>{day(cur.t.legs[0].expiry)}</b></div>}</>}</div>
        {cur && sizes.length > 1 && <label className="bk-spend"><span>How much <b className="num">{size(cur, a.smsf)}</b></span><input type="range" aria-label="Size of the hedge" min={0} max={sizes.length - 1} value={Math.max(0, sizes.findIndex((r) => r.n === cur.n))} onChange={(e) => setOwn({ key, n: sizes[+e.target.value].n })} /></label>}
        {(doubt || left.length > 0) && <p className={`note ${over ? "dn" : "wa"}`}>{doubt ?? `${left.length} holding${left.length > 1 ? "s have" : " has"} no price, so the size may be wrong.`}</p>}
        <div className="dk-foot">{cur && <div className="bk-send"><HedgeButton ask={askOf(cur, a.smsf)} account={a.place} label="Put it in TWS" /></div>}
          <p className="note muted">{cur ? `Goes in ${a.place}. ` : ""}You check it, then press Transmit in TWS. Model prices <Tag kind="heuristic" /></p><button className="link" onClick={() => go("risk/exposure")}>Balance the book with futures</button></div>
      </section>
    </div>
  );
}
