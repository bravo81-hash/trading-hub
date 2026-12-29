// C19 exposure and hedge (25 Dec 2026): how long or short the book is as the S&P moves, and what ES, MES, SPY (or in the SMSF a put or SH) would
// do about it. The figures come from the stress test's own model. The order can go to Stage from here (C27) or be typed in TWS.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { Chart } from "../../../ui/Chart";
import { postJSON } from "../../../ui/api";
import { Info, ITabs, Panel, Pill, Tag, Tile } from "../../../ui/components";
import { day, num, pct, pnl0, signClass, usdShort } from "../../../ui/fmt";
import { goWith } from "../../../ui/route";
import { useHub } from "../../../shell/context";
import { AlertEditor } from "../../alerts/Editor";
import { Head, State, tok } from "./common";
import { useRisk, type Meta } from "./data";
import { book, byName, checks, cover, follows, inView, needs, order, placeOf, sizeFor, TOOL, toolsFor, unit, withHedge, type Exposure, type Tool } from "./hedge";
import { HedgeButton } from "./HedgeToStage";
import { askTool } from "./hedgeStage";
import { navOf, signed } from "./stressSum";
import { zeroLine } from "./TradeGraph";

const FULL = { flex: "1 1 0", height: "auto", minHeight: 0 } as const;
export const usd = usdShort;
const axis = (v: number) => (v < 0 ? "−" : "") + usd(v), side = (v: number) => (Math.abs(v) < 1 ? "flat" : v > 0 ? "long" : "short");
const HOW = "What the book acts like: US$ of the S&P 500 that would gain or lose the same on a small move. Every option is repriced at each step with the volatility change measured for that move, the same model as the Stress test. "
  + "This is the price move alone, with volatility standing still from that point; in the Profit or loss graph volatility keeps moving, so short options lose a little faster there than this says. "
  + "Stocks count by their own beta to SPX over the last year, RUT 1.2 times. Shares, index futures and options the ONE report doesn't have yet are in it.";
const TONE = { well: "--blue", partly: "--teal", hardly: "--amber", unknown: "--dim" } as const;
const FOLLOW = { well: "follows the S&P well", partly: "follows the S&P partly", hardly: "hardly follows the S&P: this hedge does little for it", unknown: "no year of prices to tell" } as const;

export default function ExposureView() {
  const { account, refreshTick, openDrawer } = useHub();
  const { data, err, reload } = useRisk<Exposure & Meta>("/api/risk/exposure", {}, refreshTick);
  const d = data?.status === "ok" ? data : null;
  const [tool, setTool] = useState<Tool | null>(null), [at, setAt] = useState(0), [typed, setTyped] = useState<{ n: number; key: string } | null>(null), [share, setShare] = useState(0.5);
  const items = useMemo(() => (d ? inView(d.items, account) : []), [d, account]);
  const b = useMemo(() => book(items, d?.moves.length ?? 0), [items, d]);
  if (!d) return <State m={data} err={err} />;

  const J = (m: number) => d.moves.indexOf(m), j = J(at), now = J(0), long = b.slope[j] >= 0;
  const place = placeOf(d.accounts, account), tools = toolsFor(place, long), t = tool && tools.includes(tool) ? tool : tools[0], u = unit(d, t, long);
  const key = `${account}|${t}|${long}`, n = typed?.key === key ? typed.n : sizeFor(b.slope[j], u, j, share), after = withHedge(b, u, n);
  const full = sizeFor(b.slope[j], u, j, 1), most = Math.max(4, Math.ceil(1.6 * Math.max(full, sizeFor(b.slope[J(-10)], u, J(-10), 1))), n), nav = navOf(Object.fromEntries(d.accounts.map((a) => [a.id, a.nav ?? 0])), items.map((i) => i.account));
  const pick = (m: number, s: number) => { setAt(m); setShare(s); setTyped(null); };
  const tile = (m: number, label: string) => { const v = 100 * b.slope[J(m)]; return <Tile key={m} label={label} value={Math.abs(v) < 100 ? "Flat" : `${v > 0 ? "Long" : "Short"} ${usd(v)}`} 
    sub={<>{nav ? `${num(Math.abs(v) / nav, 2)} × net value` : `${pnl0(v / 100)} per 1%`}{m ? ` · book ${pnl0(b.pnl[J(m)])}` : ` · ${pnl0(v / 100)} per 1%`}</>} onClick={() => pick(m, share)} />; };
  const left = inView(d.skipped, account), soft = items.filter((i) => i.soft), guessed = d.beta_guessed.filter((x) => items.some((i) => i.underlying === x));
  const warn = checks(d, account, t, n, long), stop = !!warn[0]?.stop;
  const need = u && n ? needs(d, t, u, n, long) : 0, today = (d.as_of ?? new Date().toISOString()).slice(0, 10);

  const late = b.later && after.later ? { book: b.later, hedged: after.later, say: `in ${d.later_days} days` } : null;
  const chart = (rows: number[], hedged: number[], k: number, later: typeof late = null): echarts.EChartsOption => {
    const xy = (ys: number[]) => d.moves.map((m, i) => [m, ys[i] * k]);
    return { animation: false, grid: { left: 54, right: 14, top: 24, bottom: 22 }, legend: { type: "scroll", top: 0, right: 0, itemHeight: 8, itemGap: 10 }, tooltip: { trigger: "axis", valueFormatter: (v) => (k === 1 ? pnl0(v as number) ?? "—" : `${side(v as number)} ${usd(v as number)}`) },
      xAxis: { type: "value", min: d.moves[0], max: d.moves[d.moves.length - 1], axisLabel: { formatter: (v: number) => signed(v, "%") } }, yAxis: { type: "value", axisLabel: { formatter: axis }, splitNumber: 4 },
      series: [{ name: "Book now", type: "line", data: xy(rows), itemStyle: { color: tok("--blue") }, lineStyle: { width: 2.4, color: tok("--blue") }, areaStyle: { color: tok("--blue"), opacity: n ? 0.06 : 0.14 },
        markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, ...zeroLine() }, { xAxis: at, label: { show: false }, lineStyle: { color: tok("--amber"), type: "dotted" as const } }] } },
        ...(n && !stop ? [{ name: "With the hedge", type: "line" as const, data: xy(hedged), itemStyle: { color: tok("--green") }, lineStyle: { width: 2.6, color: tok("--green") }, areaStyle: { color: tok("--green"), opacity: 0.12 } }] : []),
        ...(later ? [{ name: `Book ${later.say}`, type: "line" as const, data: xy(later.book), itemStyle: { color: tok("--blue") }, lineStyle: { width: 1.5, color: tok("--blue"), type: "dashed" as const } }] : []),
        ...(later && n && !stop ? [{ name: `With it ${later.say}`, type: "line" as const, data: xy(later.hedged), itemStyle: { color: tok("--green") }, lineStyle: { width: 1.6, color: tok("--green"), type: "dashed" as const } }] : [])] };
  };
  const names = byName(items, now, window.innerHeight < 720 ? 7 : 8), top = Math.max(1, ...names.map((r) => Math.abs(r.v)));
  return (
    <div className="hx fit">
      <div className="tiles compact">{tile(0, "The book now acts")}{tile(-5, "After S&P −5%")}{tile(-10, "After S&P −10%")}{tile(5, "After S&P +5%")}
        <Tile label="S&P −10% with this hedge" value={stop ? "—" : pnl0(after.pnl[J(-10)])} valueClass={stop ? "" : signClass(after.pnl[J(-10)])} sub={stop ? "part of the book has no price" : n ? `without it ${pnl0(b.pnl[J(-10)])}` : "no hedge picked"} /></div>
      <Panel className="hx-c" title="How long you are as the S&P moves" info={HOW} right={<Pill tone="n">price move only</Pill>}><Chart option={chart(b.slope, after.slope, 100)} style={FULL} /></Panel>
      <Panel className="hx-c" title="Risk graph" info="Profit or loss from now if the S&P moves this far, volatility moving along as it usually does. Solid lines: today. Dashed: a month from now, so with the time your options earn and the hedge costs. Blue is the book, green the book with the hedge." right={<Head m={data} />}><Chart option={chart(b.pnl, after.pnl, 1, late)} style={FULL} /></Panel>

      <Panel className="hx-b" title={`Hedge in ${place?.id ?? "—"}`} info="Works out the size. Send to Stage looks up the live price and makes a ticket you confirm there; or type the order in TWS yourself." right={account === "All" ? <span title={`Sized for every account together and held in ${place?.id}. Its gain lands there: it can't be moved into the SMSF. Pick an account in the top bar to hedge that one alone.`}><Pill tone="a">for all accounts</Pill></span> : undefined}>
        <ITabs items={tools.map((x) => ({ id: x, label: <span title={TOOL[x].tip}>{TOOL[x].label}</span> }))} value={t} onChange={(x) => { setTool(x); setTyped(null); }} />
        {u ? <>
          <div className="hx-r"><span>Balance it at</span><ITabs items={[0, -5, -10].map((m) => ({ id: String(m), label: m ? `S&P ${signed(m, "%")}` : "Now" }))} value={String(at)} onChange={(m) => pick(Number(m), share)} /></div>
          <div className="hx-r"><span>Take away</span><ITabs items={[0, 0.25, 0.5, 0.75, 1].map((s) => ({ id: String(s), label: s ? pct(100 * s, false, 0) : "None" }))} value={typed?.key === key ? "" : String(share)} onChange={(s) => pick(at, Number(s))} /></div>
          <div className="hx-n"><b className="num">{stop ? "—" : num(n)}</b><span>{n === 1 ? TOOL[t].one : TOOL[t].many}</span>
            <input type="range" min={0} max={most} step={1} value={n} aria-label="Size of the hedge" disabled={stop} onChange={(e) => setTyped({ n: Number(e.target.value), key })} /></div>
          <div className="hx-v">{[0, -5, -10].map((m) => { const c = cover(b.slope[J(m)], u, n, J(m)); return <div key={m} title={c == null ? "Hardly any exposure there to take away" : `Of the exposure at that point, the hedge takes away ${pct(100 * c, false, 0)}`}>
            <span>{m ? signed(m, "%") : "Now"}</span><i><u style={{ width: `${Math.min(100, Math.max(0, 100 * (c ?? 0)))}%`, background: `var(${c != null && c > 1.1 ? "--red" : "--green"})` }} /></i><b className="num">{c == null ? "—" : pct(100 * c, false, 0)}</b></div>; })}</div>
          <dl className="hx-f num"><dt>{t === "PUT" ? "Costs about" : "Worth"}</dt><dd>{usd(n * u.value)}{t === "PUT" && d.put ? ` · ${num(d.put.strike)} put, ${day(d.put.expiry)}` : ""}</dd>
            <dt title={t === "MES" || t === "ES" ? `About ${usd(d.margin.MES)} per MES overnight, ${d.margin.asof}. TWS's order preview has today's figure.` : undefined}>{t === "PUT" || t === "SH" || !long ? "Money it takes" : "Margin, about"}</dt><dd className={place?.excess != null && need > place.excess ? "dn" : ""}>{usd(need)}{place?.excess != null ? ` of ${usd(place.excess)} spare` : ""}</dd>
            <dt>If the S&P gains 5%</dt><dd className={signClass(n * u.pnl[J(5)])}>{pnl0(n * u.pnl[J(5)])}</dd></dl>
          {warn.length > 0 && <p className={`hx-q ${warn[0].stop ? "dn" : "am"}`} title={warn.map((w) => (w.more ? `${w.text}\n${w.more}` : w.text)).join("\n\n")}>{warn[0].text}.{warn.length > 1 ? ` +${warn.length - 1} more` : ""}</p>}
          {warn[0]?.stop ? <p className="muted">No order shown until every holding has a price: refresh the option prices.</p> : n > 0 ? <pre className="tws" title="The order in words, to copy into TWS if you would rather type it">{order(d, t, n, long, today)}</pre> : <p className="muted">Pick a size to see the order.</p>}
          {!stop && n > 0 && place && <div><HedgeButton ask={askTool(d, t, n, long)} account={place.id} /></div>}
        </> : <p className="muted">Can't price this one: {t === "PUT" ? d.put_why : "no S&P price yet"}.</p>}
        {place?.smsf && <p className="note" title="IBKR Australia: SMSF accounts are cash accounts and may not sell securities short. Its page doesn't say if one may hold futures, so the hub doesn't offer them.">SMSF: nothing sold short, so no short SPY. Futures: ask IBKR first.</p>}
      </Panel>

      <Panel className="hx-w" title="Who makes you long or short now" info="Exposure by ticker, in S&P terms. The color says how closely the name moved with the S&P over the last year. A hedge in the S&P does nothing for a stock's own bad news." right={<>
        {left.length > 0 && <span title={left.map((s) => `${s.name} (${s.account}): ${s.why}`).join("\n")}><Pill tone="a">{left.length} left out</Pill></span>}
        {soft.length > 0 && <span title={soft.map((s) => `${s.name}: ${s.soft}`).join("\n")}><Pill tone="a">{soft.length} partly guessed</Pill></span>}
        {guessed.length > 0 && <span title={`No year of daily prices for ${guessed.join(", ")}: they move one for one with SPX here.`}><Pill tone="n">beta 1 assumed for {guessed.length}</Pill></span>}</>}>
        <div className="sy-lb stw num">{names.map((r) => { const f = follows(r.corr); return (
          <button key={r.u} onClick={() => goWith("risk", "greeks", {})} title={`${r.u}: ${FOLLOW[f]}${r.corr == null ? "" : ` (correlation ${num(r.corr, 2)})`}`}><span className="clip1">{r.u}</span>
            <span className="bar"><i style={{ [r.v >= 0 ? "left" : "right"]: "50%", width: `${(50 * Math.abs(r.v)) / top}%`, background: `var(${TONE[f]})` }} /></span><b className={signClass(r.v)}>{axis(100 * r.v)}</b></button>); })}</div>
        <div className="hx-k">{(["well", "partly", "hardly"] as const).map((f) => <span key={f}><i style={{ background: `var(${TONE[f]})` }} />{f}</span>)}<em>follows the S&P</em></div>
      </Panel>

      <When d={d} times={nav ? (100 * b.slope[J(-5)]) / nav : null} reload={reload} tell={(line) => openDrawer({ title: "Tell me when the S&P breaks its trend", wide: true, body: <AlertEditor start={{ ticker: "SPX", base: null, clauses: [{ kind: "price", op: "below", value: Math.round(line) }] }} /> })} />
    </div>
  );
}

/** The three lights that say it is time to think about a hedge. */
function When({ d, times, reload, tell }: { d: Exposure; times: number | null; reload: () => void; tell: (line: number) => void }) {
  const { trend: tr, curve: c } = d.triggers, [v, setV] = useState<string | null>(null), [bad, setBad] = useState<string | null>(null);
  const save = () => { if (v == null) return; postJSON("/api/risk/exposure/level", { value: v.trim() === "" ? null : Number(v) }).then(() => { setBad(null); setV(null); reload(); }).catch((e) => setBad(e.message)); };
  const spark = useMemo<echarts.EChartsOption>(() => {
    const h = tr.hist ?? [], line = (name: string, k: 1 | 2, col: string, type: "solid" | "dashed") => ({ name, type: "line" as const, data: h.map((r) => r[k]), lineStyle: { width: k === 1 ? 1.8 : 1.4, color: tok(col), type }, itemStyle: { color: tok(col) } });
    return { animation: false, grid: { left: 2, right: 2, top: 4, bottom: 2 }, xAxis: { type: "category", show: false, data: h.map((r) => r[0]) }, yAxis: { type: "value", show: false, scale: true }, tooltip: { trigger: "axis", valueFormatter: (x) => num(x as number) ?? "—" }, series: [line("S&P 500", 1, "--blue", "solid"), line("200-day average", 2, "--amber", "dashed")] };
  }, [tr]);
  const light = (on?: boolean) => <i className={`dot ${on == null ? "n" : on ? "r" : "g"}`} />, gauge = (x: number, lo: number, hi: number, mark: number) => { const p = (y: number) => `${100 * Math.min(1, Math.max(0, (y - lo) / (hi - lo)))}%`;
    return <span className="hx-g"><i style={{ width: p(x), background: `var(${x > mark ? "--red" : "--green"})` }} /><u style={{ left: p(mark) }} /></span>; };
  return (
    <Panel className="hx-t" title="When to hedge" info="Lights to look at, not orders. A hedge is insurance: over the years every rule tested cost money and made the worst falls smaller.">
      <div className="hx-l"><div title="On at a close 1% under the 200-day average, off at one 1% over it. Shorting the whole S&P while it was on, 1990 to 2026: the worst fall went from −57% to −22%, and it cost 2.7% of the hedged amount a year. 55 times on in 37 years. On 1950 to 1989, years not used to choose it: −48% to −21%.">{light(tr.on)}<b>S&P under its 200-day average</b><Tag kind="validated" /></div>
        {tr.why ? <p className="muted">{tr.why}</p> : <><Chart option={spark} style={{ height: 36 }} /><p className="num">{tr.on ? `On since ${day(tr.since)}. Off again at a close over ${num(tr.back)}` : `Turns on at a close under ${num(tr.line)}, ${pct(100 * (tr.line! / tr.px! - 1), true)} from here`}{!tr.on && <button className="link" onClick={() => tell(tr.line!)}>Tell me →</button>}</p></>}</div>
      <div className="hx-l"><div title="Near-term fear above three-month fear. Shorting only while it was on (2007 to 2026) still left a −43% fall, and the S&P often bounced hard on those days. So it is a warning, not a reason by itself.">{light(c.on)}<b>VIX over VIX3M</b><Pill tone="n">warning only</Pill></div>
        {c.term == null ? <p className="muted">{c.why}</p> : <>{gauge(c.term, 0.75, 1.15, 1)}<p className="num">{num(c.term, 3)}, on above 1</p></>}</div>
      <div className="hx-l"><div title="How long the book would be after a 5% fall, against your own line. Judgement, not tested: type the number you are comfortable with.">{light(times == null ? undefined : times > d.level.value)}<b>Too long after a 5% fall</b><Tag kind="heuristic" /></div>
        {times == null ? <p className="muted">The accounts' net value isn't known yet</p> : gauge(times, 0, Math.max(3, 1.2 * d.level.value), d.level.value)}
        <p className="num">{times == null ? "" : `${num(times, 2)} × net value, `}your line <input className="hx-i" aria-label="Your line, times net value" inputMode="decimal" value={v ?? String(d.level.value)} onChange={(e) => setV(e.target.value)} onBlur={save} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />{bad ? <b className="dn"> {bad}</b> : d.level.own ? "" : <Info text="1.5 is the hub's guess until you type yours. Empty the box to go back to it." />}</p></div>
    </Panel>
  );
}
