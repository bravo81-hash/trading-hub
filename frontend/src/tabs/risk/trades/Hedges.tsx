// C23 hedge finder (27 Dec 2026, an idea from Optiverse): puts, put spreads and futures tried on the same cases as Likely results. How much smaller does the
// bad end get for the money he is willing to lose a day? C27 (29 Dec 2026): the risk graph with and without each hedge, and Send to Stage.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { Chart } from "../../../ui/Chart";
import { Banner, ITabs, Panel, Pill, Tag, Tile } from "../../../ui/components";
import { day, num, pct, pnl0, signClass } from "../../../ui/fmt";
import { goWith, useRoute } from "../../../ui/route";
import { useHub } from "../../../shell/context";
import { Head, tok } from "./common";
import { useRisk, type Meta } from "./data";
import { HedgeButton } from "./HedgeToStage";
import { askOf } from "./hedgeStage";
import { howMany, orderText, propose, riskOn, rowsOf, sells, SPAN, takes, tooDear, unsure, type Hedges, type Offer, type Span } from "./hedgeFind";
import { Gaps, kUsd } from "./Outcomes";
import { signed } from "./stressSum";
import { zeroLine } from "./TradeGraph";

const FULL = { flex: "1 1 0", height: "auto", minHeight: 0 } as const;
export const HUE: Record<string, string> = { put: "--blue", far: "--teal", spread: "--violet", ratio: "--amber", crash: "--red", call: "--blue", callspread: "--violet", mes: "--muted", meslong: "--muted", sh: "--muted" };
const HOW = "Each hedge is added to your book and all the past cases of Likely results are played again. Cost a day is what it loses on average if the market stands still for 30 days. Prices come from the model, at the volatility the recorded SPX options have at that strike: look at the bid and ask in TWS first, and that the strike is listed. Spread and fees come on top. "
  + "Sizes stop at what the account has spare; when that isn't known they stop only at its whole net value, and the page says so. "
  + "Smaller by is the lesser of two readings: volatility as it was measured, and the whole jump of the VIX on every strike. "
  + "Hedges cost money over the years. They make a bad end smaller, not the book better.";
const usd = (v: number) => `$${Math.abs(v) >= 10000 ? `${(Math.abs(v) / 1000).toFixed(0)}k` : num(Math.round(Math.abs(v)))}`;
const say = (o: Offer, smsf: boolean) => { const h = howMany(o, smsf); return h.unit.startsWith("US$") ? `$${num(h.n)} of SH` : `${num(h.n)} ${h.unit}`; };

export default function HedgesView() {
  const { account, refreshTick } = useHub(), { params } = useRoute();
  const span: Span = params.s === "day" || params.s === "week" ? params.s : "month";
  const { data, err } = useRisk<Hedges & Meta>("/api/risk/hedges", { span }, refreshTick);
  const [spend, setSpend] = useState<{ key: string; v: number } | null>(null), [which, setWhich] = useState<string | null>(null), [size, setSize] = useState<{ key: string; n: number } | null>(null);
  const [draw, setDraw] = useState<"this" | "all" | "past">("this"), [late, setLate] = useState(30);
  const d = data?.status === "ok" && data.span === span ? data : null, a = d ? d.accounts[account] ?? null : null;
  const start = a?.budget ?? 10, budget = spend?.key === account ? spend.v : start;
  const offers = useMemo(() => (d && a ? propose(d, a, budget) : []), [d, a, budget]);
  const base = offers.find((o) => o.t.id === which) ?? offers[0] ?? null, key = `${account}|${span}|${base?.t.id}`;
  const cur = base && a ? (size?.key === key ? rowsOf(base.t, a).find((r) => r.n === size.n) ?? base : base) : null;
  const top = a ? Math.max(4 * start, 1.2 * budget, ...offers.filter((o) => !o.free).map((o) => 1.5 * (o.t.idle ?? 0)), a.nav ? (0.1 * a.nav) / 365 : 0) : 1;
  const trade = useMemo<echarts.EChartsOption>(() => {
    if (!d || !a) return {};
    const lines = d.tools.filter((t) => t.price != null && (t.idle ?? 0) > 0.005 && a.sizes[t.id]?.length);
    return { animation: false, grid: { left: 52, right: 18, top: 26, bottom: 38 }, legend: { top: 0, left: 0, itemHeight: 8, itemGap: 12 }, tooltip: { trigger: "item", formatter: (p) => { const v = (p as unknown as { value: [number, number, string] }).value, s = (p as { seriesName?: string }).seriesName; return `<b>${s}</b> ${v[2] ?? ""}<br/>costs ${usd(v[0])} a day<br/>bad end ${pnl0(v[1])} smaller`; } },
      xAxis: { type: "value", min: 0, max: Math.ceil(top), name: "US$ a day while nothing happens", nameLocation: "middle", nameGap: 22, axisLabel: { formatter: (v: number) => `$${num(v)}` } }, yAxis: { type: "value", min: 0, axisLabel: { formatter: kUsd }, splitNumber: 4 },
      series: [...lines.map((t, i) => ({ name: t.name, type: "line" as const, symbol: "circle", symbolSize: 6, showSymbol: true, z: cur?.t.id === t.id ? 5 : 2, data: [[0, 0, ""], ...rowsOf(t, a).filter((r) => r.day <= 1.15 * top).map((r) => [r.day, r.cut, say(r, a.smsf)])],
        itemStyle: { color: tok(HUE[t.id]) }, lineStyle: { width: cur?.t.id === t.id ? 3 : 1.6, color: tok(HUE[t.id]) },
        ...(i === 0 ? { markLine: { symbol: "none", silent: true, animation: false, data: [{ xAxis: budget, label: { formatter: "your budget", color: tok("--amber"), fontSize: 11, position: "insideEndTop" as const }, lineStyle: { color: tok("--amber"), type: "dashed" as const, width: 1.6 } }] } } : {}) })),
        ...(cur && !cur.free ? [{ name: cur.t.name, type: "scatter" as const, data: [[cur.day, cur.cut, say(cur, a.smsf)]], symbolSize: 15, z: 9, itemStyle: { color: "transparent", borderColor: tok("--text"), borderWidth: 2.4 } }] : [])] };
  }, [d, a, budget, cur, top]);
  const risk = useMemo<{ o: echarts.EChartsOption; strip: { m: number; a: number; b: number | null }[] } | null>(() => {
    if (!d || !a) return null;
    const all = draw === "all", picks = all ? offers.map((o) => (o.t.id === cur?.t.id ? cur : o)) : cur ? [cur] : [], k = d.risk_days?.indexOf(late) ?? -1, on = riskOn(d, a, k, picks), now = all || !late ? null : riskOn(d, a, 0, picks);
    if (!on) return null;
    const line = (name: string, ys: number[], c: string, w: number, dash = false) => ({ name, type: "line" as const, showSymbol: false, data: on.moves.map((m, i) => [m, Math.round(ys[i])]), itemStyle: { color: tok(c) }, lineStyle: { color: tok(c), width: w, type: dash ? "dashed" as const : "solid" as const } });
    const when = late ? `in ${late} days` : "today", at = [-20, -10, -5, 0, 5].map((m) => ({ m, i: on.moves.indexOf(m) })).filter((x) => x.i >= 0), mine = cur ? picks.indexOf(cur) : -1;
    const zero = { markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, ...zeroLine() }] } };
    const series = all ? picks.map((o, i) => ({ ...line(o.t.name, on.hedged[i].map((v, j) => v - on.now[j]), HUE[o.t.id], o === cur ? 3 : 1.6), ...(i ? {} : zero) }))
      : now ? [{ ...line("Book today", now.now, "--blue", 2.4), ...zero }, ...(cur ? [line("With the hedge", now.hedged[0], "--green", 2.6)] : []), line(`Book ${when}`, on.now, "--blue", 1.5, true), ...(cur ? [line(`With it ${when}`, on.hedged[0], "--green", 1.6, true)] : [])]
      : [{ ...line("Book today", on.now, "--blue", 2.4), ...zero }, ...(cur ? [line("With the hedge", on.hedged[0], "--green", 2.6)] : [])];
    return { strip: at.map(({ m, i }) => ({ m, a: on.now[i], b: mine < 0 ? null : on.hedged[mine][i] })),
      o: { animation: false, grid: { left: 52, right: 14, top: 24, bottom: 22 }, legend: { type: "scroll", top: 0, left: 0, itemHeight: 8, itemGap: 10 }, tooltip: { trigger: "axis", valueFormatter: (v) => pnl0(v as number) ?? "—" },
        xAxis: { type: "value", min: on.moves[0], max: on.moves[on.moves.length - 1], axisLabel: { formatter: (v: number) => signed(v, "%") } }, yAxis: { type: "value", axisLabel: { formatter: kUsd }, splitNumber: 4 }, series } };
  }, [d, a, offers, cur, draw, late]);
  const curve = useMemo<echarts.EChartsOption>(() => {
    if (!d || !a) return {};
    const line = (name: string, ys: number[], c: string, o: number) => ({ name, type: "line" as const, smooth: 0.2, showSymbol: false, data: d.moves.map((m, i) => [m, Math.round(ys[i])]), itemStyle: { color: tok(c) }, lineStyle: { color: tok(c), width: 2.4 }, areaStyle: { color: tok(c), opacity: o } });
    return { animation: false, grid: { left: 52, right: 14, top: 24, bottom: 22 }, legend: { top: 0, right: 0, itemHeight: 8 }, tooltip: { trigger: "axis", valueFormatter: (v) => pnl0(v as number) ?? "—" },
      xAxis: { type: "value", min: Math.floor(d.moves[0]), max: Math.ceil(d.moves[d.moves.length - 1]), axisLabel: { formatter: (v: number) => signed(v, "%") } }, yAxis: { type: "value", axisLabel: { formatter: kUsd }, splitNumber: 4 },
      series: [{ ...line("Book now", a.curve, "--blue", 0.07), markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, ...zeroLine() }] } }, ...(cur?.t.curve ? [line("With the hedge", a.curve.map((v, i) => v + cur.n * cur.t.curve![i]), "--green", 0.1)] : [])] };
  }, [d, a, cur]);
  if (err || data?.status === "missing") return <Banner tone={err ? "r" : "n"} title={err ? "Couldn't try the hedges" : "Nothing to work from yet"}>{err ?? data?.why}</Banner>;
  const pick = <ITabs items={(["day", "week", "month"] as Span[]).map((s) => ({ id: s, label: SPAN[s].label }))} value={span} onChange={(s) => goWith("risk", "hedges", { v: params.v, s: s === "month" ? undefined : s })} />;
  if (!d) return <Panel title={pick}><span className="muted">Trying each hedge on every past {SPAN[span].one}…</span></Panel>;
  if (!a) return <Banner tone="n" title={`Nothing with a price in ${account}`}>Pick another account in the top bar.</Banner>;

  const left = d.skipped.filter((s) => account === "All" || s.account === account), dear = tooDear(d, a, budget), none = d.tools.filter((t) => t.why), sizes = cur ? rowsOf(cur.t, a) : [], at = cur ? sizes.findIndex((r) => r.n === cur.n) : 0;
  const need = cur ? takes(cur) : 0, over = a.excess != null && need > a.excess, doubt = cur ? unsure(a, need) : null, today = (d.as_of ?? new Date().toISOString()).slice(0, 10), best = Math.max(1, ...offers.map((o) => o.cut));
  const row = (o: Offer) => <button key={o.t.id} className={`hf-r num${o.t.id === cur?.t.id ? " on" : ""}`} onClick={() => { setWhich(o.t.id); setSize(null); }} title={o.t.say}>
    <i style={{ background: `var(${HUE[o.t.id]})` }} /><b>{o.t.name}</b><span>{say(o, a.smsf)}</span><span className="hf-b"><u style={{ width: `${(100 * o.cut) / best}%` }} /></span><em className="up">{pnl0(o.cut)}</em><span>{!o.free ? `${usd(o.day)} a day` : sells(o.t) ? `can lose ${usd(takes(o))}` : "nothing"}</span></button>;
  return (
    <div className="hf fit">
      <div className="tiles compact">
        <Tile label={`Bad ${SPAN[span].one} now`} info="The average of the worst twentieth of the cases, from Likely results." value={pnl0(a.bad)} valueClass={signClass(a.bad)} sub={a.nav ? `${pct((100 * a.bad) / a.nav, true)} of net value` : undefined} onClick={() => goWith("risk", "outcomes", { s: span === "week" ? undefined : span })} />
        <Tile label="With this hedge" info="Below it the same with the whole VIX jump on every strike, the harsher case of Likely results." value={cur ? pnl0(cur.bad) : null} why="no hedge fits the budget" valueClass={signClass(cur?.bad)} sub={cur ? `${pct((100 * (cur.bad - a.bad)) / Math.abs(a.bad), false, 0)} smaller${cur.full != null && a.full != null ? `, whole VIX jump ${kUsd(a.full)} → ${kUsd(cur.full)}` : ""}` : undefined} />
        <Tile label={`A usual ${SPAN[span].one}`} info="The middle result, without and with the hedge: what the protection takes from an ordinary one." value={cur ? `${pnl0(a.mid)} → ${pnl0(cur.mid)}` : pnl0(a.mid)} sub={cur ? `${pnl0(cur.mid - a.mid)} for the hedge` : undefined} />
        <Tile label="It costs" value={cur ? (cur.free ? sells(cur.t) ? `Can lose ${usd(need)}` : "Nothing a day" : `${usd(cur.day)} a day`) : null} why="no hedge fits the budget" sub={cur && !cur.free ? `${a.theta > 0 ? `${pct((100 * cur.day) / a.theta, false, 0)} of what time earns you` : "time earns you nothing now"}` : cur ? sells(cur.t) ? "nothing a day, but the sold leg can cost you" : "it loses when the market goes the other way" : undefined} />
        <div className="kpi hf-s"><div className="lab">What may it cost a day?</div><div className="hf-v num"><b>{usd(budget)}</b><input type="range" aria-label="Budget a day" min={0} max={Math.ceil(top)} step={top > 60 ? 1 : 0.5} value={budget} onChange={(e) => { setSpend({ key: account, v: Number(e.target.value) }); setSize(null); }} /></div>
          <div className="sub">{a.nav ? `${pct((36500 * budget) / a.nav, false, 1)} of net value a year` : "net value not known"}{spend?.key === account ? <button className="link" onClick={() => setSpend(null)}>reset</button> : ""}</div></div>
      </div>
      <Panel className="hf-t" title={pick} info={HOW} right={<><Gaps skipped={left} soft={[]} guessed={a.guessed ?? d.beta_guessed} /><Head m={d} /></>}>
        <h4>More protection is up, more cost is right. Each dot is the next size up.</h4><Chart option={trade} style={FULL} /></Panel>
      <Panel className="hf-l" title="Hedges inside your budget" info="Options at the largest size the budget pays for, the most helpful first. Below them what costs nothing a day, at the size that helps as much." right={<>{none.length > 0 && <span title={none.map((t) => `${t.name}: ${t.why}`).join("\n")}><Pill tone="n">{none.length} not priced</Pill></span>}<Tag kind="model" /></>}>
        <div className="hf-rs"><div className="hf-r head"><i /><span>Hedge</span><span>Size</span><span>Bad end smaller by</span><span /><span>Costs</span></div>
          {offers.filter((o) => !o.free).map(row)}
          {!offers.some((o) => !o.free) && <p className="muted">{dear.length ? "One contract of each costs more than the budget." : a.down < 0.5 ? "No bought option makes this bad end smaller." : "No option could be priced."}</p>}
          {dear.length > 0 && <p className="muted clip1" title={dear.map((x) => `${x.t.name}: the smallest costs ${usd(x.first.day)} a day`).join("\n")}>Over budget: {dear.map((x) => `${x.t.name} (${usd(x.first.day)})`).join(", ")}</p>}
          {a.excess == null && <p className="am clip1">What {a.place} has spare isn't known, so no size is checked against it.</p>}{a.tight?.length ? <p className="am clip1">Needs more than {a.place} has spare: {a.tight.map((id) => d.tools.find((t) => t.id === id)?.name ?? id).join(", ")}</p> : null}
          {offers.some((o) => o.free) && <div className="hf-r sep">Nothing a day, but they lose another way</div>}{offers.filter((o) => o.free).map(row)}</div>
      </Panel>
      <Panel className="hf-c" title={<ITabs items={[{ id: "this", label: "Risk graph" }, { id: "all", label: "Each hedge alone" }, { id: "past", label: "Past cases" }]} value={draw} onChange={setDraw} />}
        info={draw === "past" ? `The average result of the past ${SPAN[span].many} with a move that size, so volatility and time are in it.` : "Profit or loss of the whole book from now at every S&P move, volatility moving along as it usually does: the same sum as Exposure & hedge. Model prices, no spread or fees. Each hedge alone: what every hedge in the list would add on that day, at its size there."}
        right={draw === "past" ? <><Gaps skipped={[]} soft={[]} guessed={[]} ends={(a.ends ?? []).map((name) => ({ name }))} />{(a.soft ?? d.soft) > 0 && <Pill tone="a">{a.soft ?? d.soft} partly guessed</Pill>}</>
          : <ITabs items={(d.risk_days ?? []).map((n) => ({ id: String(n), label: n ? `${n}d` : "Today" }))} value={String(late)} onChange={(n) => setLate(Number(n))} />}>
        {draw === "past" ? <Chart option={curve} style={FULL} /> : risk ? <><Chart option={risk.o} style={FULL} />
          <div className="hf-g num"><span>S&P{late ? `, in ${late} days` : ", today"}<em>without</em><em>with</em></span>{risk.strip.map((x) => <span key={x.m}>{x.m ? signed(x.m, "%") : "0%"}<b className={signClass(x.a)}>{kUsd(x.a)}</b><b className={signClass(x.b)}>{x.b == null ? "—" : kUsd(x.b)}</b></span>)}</div></>
          : <p className="muted">No risk graph in this reading yet.</p>}
      </Panel>
      <Panel className="hf-o" title={cur ? `${cur.t.name} in ${a.place}` : "Your pick"} right={account === "All" ? <Pill tone="a">for all accounts</Pill> : undefined}>
        {cur ? <>{account === "All" ? <p className="am clip1" title={cur.t.say}>Sized for all accounts, held in {a.place}. Its gain can't cover a loss in the SMSF.</p> : <p className="muted">{cur.t.say}</p>}
          <div className="hx-n"><b className="num">{say(cur, a.smsf)}</b><HedgeButton ask={askOf(cur, a.smsf)} account={a.place} /><input type="range" aria-label="Size of the hedge" min={0} max={sizes.length - 1} step={1} value={at} onChange={(e) => setSize({ key, n: sizes[Number(e.target.value)].n })} /></div>
          <dl className="hx-f num"><dt>{cur.t.margin ? "Margin, about" : sells(cur.t) ? "Can lose" : "Price, about"}</dt><dd className={over ? "dn" : ""}>{usd(need)}{a.excess != null ? ` · ${usd(a.excess)} spare` : " · spare not known"}</dd>
            {cur.t.legs && <><dt>Expiry</dt><dd>{day(cur.t.legs[0].expiry, true)}</dd><dt>Volatility from</dt><dd title={`The recorded SPX options of ${day(cur.t.iv_expiry)}`}>{day(d.iv_day)}</dd></>}</dl>
          <pre className="tws" title="The order in words, to copy into TWS if you would rather type it">{orderText(cur, a.smsf, today)}</pre>
          <p className={`hx-q${over ? " dn" : " am"}`}>{doubt ? doubt : left.length ? `${left.length} holding${left.length > 1 ? "s have" : " has"} no price, so the size may be wrong.` : cur.t.legs ? "Model price, no spread or fees: check the bid, the ask and that the strike is listed." : a.smsf ? "Over weeks SH drifts from the exact opposite of the S&P." : "Check today's margin in TWS's order preview."}</p></>
          : <p className="muted">Nothing here makes the bad end smaller for this money.</p>}
      </Panel>
    </div>
  );
}
