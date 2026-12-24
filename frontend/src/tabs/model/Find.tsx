// Ideas › Trade finder (24 Dec 2026, G28, an idea from OptionStrat): he says where he expects the price and when, and the most he would
// risk; the hub builds what fits on real strikes and ranks it by what it makes if he is right. Read-only: a pick opens in the Modeler.
import type * as echarts from "echarts";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useHub } from "../../shell/context";
import { postJSON } from "../../ui/api";
import { Chart } from "../../ui/Chart";
import { useZoom } from "../../ui/ZoomBits";
import { Banner, ITabs } from "../../ui/components";
import { day, num, pnl0, signClass } from "../../ui/fmt";
import { goWith, useRoute } from "../../ui/route";
import { tok } from "../risk/trades/common";
import { band, zeroLine } from "../risk/trades/TradeGraph";
import { Facts0, read, slotKey, write } from "./bits";
import { alive, legWords, restore, type Look, type Opened } from "./logic";
import { firstView, keptView, leftOut, shortLegs, weekday, withPick, type Finds, type Found, type Mode, type View } from "./findlogic";
import { Mini, Target } from "./Target";

const MODES: { id: Mode; label: string; tip: string }[] = [
  { id: "payoff", label: "Biggest payoff", tip: "Most money for each dollar at risk if you're right. These usually need you to be exactly right." },
  { id: "balanced", label: "Balanced", tip: "Payoff times the odds the options give it." },
  { id: "odds", label: "Best odds", tip: "Makes money at the widest range of prices. They pay less, and still at least a tenth of what they risk." },
];
const RISKS = [500, 1000, 2000, 5000], WAIT_MS = 250;
const sh = (d: string) => day(d)?.replace(/^\w+\s/, "") ?? d;

export default function Finder() {
  const { params } = useRoute(), { account } = useHub();
  const [o, setO] = useState<Opened | null>(null), [look, setLook] = useState<Look | null>(null), [view, setView] = useState<View | null>(null);
  const [risk, setRisk] = useState<number>(() => (read("hub.find.risk") as number | null) ?? 1000), [mode, setMode] = useState<Mode>(() => (read("hub.find.mode") as Mode | null) ?? "balanced");
  const [x, setX] = useState<Finds | null>(null), [err, setErr] = useState<string | null>(null), [busy, setBusy] = useState<"open" | "find" | null>(null);
  const [typed, setTyped] = useState(""), [sel, setSel] = useState<string | null>(null), asked = useRef(0), input = useRef<HTMLInputElement>(null);

  const open = useCallback((t: string) => {
    const n = ++asked.current;
    setBusy("open"); setErr(null); setX(null); setLook(null); setView(null); setO(null);
    Promise.all([postJSON<Opened>("/api/modeler/open", { ticker: t }), postJSON<Look>("/api/modeler/look", { ticker: t, account })]).then(([a, b]) => {
      if (n !== asked.current) return;
      const h = a.head, today = todayOf(a);
      setO(a); setLook(b); write("hub.find.last", h.ticker);
      setView(keptView(read(`hub.find.${h.ticker}`), h.spot, today) ?? firstView(h.spot, today));
    }).catch((e) => { if (n === asked.current) setErr(e.message); }).finally(() => { if (n === asked.current) setBusy((p) => (p === "open" ? null : p)); });
  }, [account]);
  useEffect(() => { const t = params.t?.toUpperCase() ?? (read("hub.find.last") as string | null) ?? (read("hub.model.last") as string | null); if (t) open(t); else input.current?.focus(); }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  const name = o?.head.ticker ?? null, ask = name && view ? JSON.stringify({ ticker: name, ...view, risk, account }) : null;
  useEffect(() => {
    if (!ask || !name) return;
    write(`hub.find.${name}`, view); write("hub.find.risk", risk);
    let live = true;
    const t = window.setTimeout(() => {
      setBusy("find");
      postJSON<Finds>("/api/modeler/find", JSON.parse(ask)).then((r) => { if (live) { setX(r); setErr(null); } }).catch((e) => { if (live) { setErr(e.message); setX(null); } }).finally(() => { if (live) setBusy(null); });
    }, WAIT_MS);
    return () => { live = false; window.clearTimeout(t); };
  }, [ask]);   // eslint-disable-line react-hooks/exhaustive-deps

  const rows = useMemo(() => (x ? x.best[mode].map((i) => x.rows[i]) : []), [x, mode]);
  const cur = rows.find((r) => r.id === sel) ?? rows.find((r) => r.key === sel?.split(":")[0]) ?? rows[0] ?? null;    // the same kind stays chosen when his view moves
  const today = o ? todayOf(o) : "";
  const model = (r: Found) => { const got = withPick(alive(o!.head, restore(read(slotKey(name!, null)))), r); write(slotKey(name!, null), got.sc); goWith("model", "trade", { t: name, pick: got.id }); };

  return (
    <div className="md fd fit">
      <div className="panel md-top">
        <form onSubmit={(e) => { e.preventDefault(); const t = typed.trim(); if (t) { setTyped(""); open(t); } }}><input ref={input} value={typed} onChange={(e) => setTyped(e.target.value.toUpperCase())} placeholder={name ? `${name} · type another` : "Ticker: AAPL, SPY, SPX"} aria-label="Ticker" />
          <button className="btn primary" disabled={!typed.trim() || busy === "open"}>{busy === "open" ? "Reading…" : "Open"}</button></form>
        {o && <Facts0 head={x?.head ?? o.head} />}
      </div>
      {!o || !look || !view ? <div className="panel md-empty">{err ? <Banner tone="r" title={err} /> : busy ? <p className="muted">Reading its chart, price and options. About 10 seconds.</p>
        : <><h3>Type a ticker to start</h3><p className="muted">Say where you expect the price, by when, and the most you would risk. The hub builds the trades that fit and puts the best ones first.</p></>}</div> : <>
        <div className="panel fd-view">
          <div className="fd-say num"><span>I expect <b className="tk">{name}</b> at</span><Field v={view.target} label="Price you expect" step={o.head.spot < 100 ? 0.5 : 1} onSet={(t) => setView({ ...view, target: t })} />
            <span>by</span><input type="date" aria-label="By when" value={view.by} min={today} onChange={(e) => { const by = e.target.value; if (by > today) setView({ ...view, by: weekday(by) > today ? weekday(by) : by }); }} />
            <span>and would risk up to</span><Field v={risk} label="The most you would risk" pre="$" step={100} onSet={setRisk} /><span className="fd-q">{RISKS.map((r) => <button key={r} className={r === risk ? "on" : ""} onClick={() => setRisk(r)}>${r >= 1000 ? `${r / 1000}k` : r}</button>)}</span></div>
          {look.bars.length ? <Target k={look} iv={x?.iv ?? o.head.iv} today={today} view={view} x={x && x.target === view.target && x.by === view.by ? x : null} pick={cur} onView={setView} /> : <p className="muted">{look.why ?? "No daily bars"}. Type your price and date above.</p>}
          <div className="md-look-k"><span>Drag the blue dot, or click where you expect the price</span><span><i className="cone" />two times in three, by the options</span>{cur && <><span><i style={{ background: "var(--green)" }} />{cur.name.toLowerCase()} makes money that day</span><span><i style={{ background: "var(--red)" }} />loses</span></>}</div>
        </div>
        <div className={`panel fd-list ${busy === "find" ? "wait" : ""}`}>
          <div className="fd-top"><ITabs items={MODES.map((m) => ({ id: m.id, label: <span title={m.tip}>{m.label}</span> }))} value={mode} onChange={(m) => { setMode(m); write("hub.find.mode", m); }} />{busy === "find" && <span className="muted">Working…</span>}</div>
          {err ? <Banner tone="a" title={err} /> : !x ? <p className="muted">Reading the strikes around your price.</p> : !rows.length ? <p className="muted">Nothing makes money at that price for ${num(risk)} at risk. {leftOut(x)}</p> : <>
            <div className="fd-h"><span title={`Profit and loss by price on ${sh(x.on)}`}>By price</span><span /><span title="Averaged a little either side of your price: nobody hits it to the cent. Before trading costs">About right</span><span title="At the first expiry, at any price, with the cost of getting in. With a later option in it: at least all it costs">Most lost</span><span title="How often the price ends that day where the trade makes money, going by what its options cost. After trading costs. A model's share, not a forecast, and it doesn't know your view">Odds</span></div>
            <div className="fd-rows">{rows.map((r) => <Row key={r.id} x={x} r={r} on={r === cur} onPick={() => setSel(r.id)} onOpen={() => model(r)} />)}</div></>}
          <p className="fd-note">Ranked by what pays if you're right. That doesn't show the trade has an edge. Lots fit the amount you typed, not your limits or cash. {x && <span title={leftOut(x)}>{num(x.tried)} tried.</span>}</p>
        </div>
        <div className="panel fd-pick">{x && cur && <Pick x={x} r={cur} onOpen={() => model(cur)} />}</div>
      </>}
    </div>
  );
}

/** The day the prices belong to: the first expiry less the days to it, so the demo clock and New York both hold. */
const todayOf = (o: Opened) => { const e = o.head.expiries[0]; return e ? new Date(Date.parse(e.expiry) - e.dte * 86_400_000).toISOString().slice(0, 10) : new Date().toISOString().slice(0, 10); };

/** A number he types; it counts when he presses Enter or leaves the box, so half a price is never looked up. */
function Field({ v, label, step, pre, onSet }: { v: number; label: string; step: number; pre?: string; onSet: (n: number) => void }) {
  const [s, setS] = useState<string | null>(null), done = () => { const n = Number(s); if (s != null && Number.isFinite(n) && n > 0) onSet(n); setS(null); };
  return <span className="fd-f">{pre}<input type="number" min={0} step={step} aria-label={label} value={s ?? v} onChange={(e) => setS(e.target.value)} onBlur={done} onKeyDown={(e) => { if (e.key === "Enter") done(); }} style={{ width: `${Math.max(4, String(s ?? v).length) + 4}ch` }} /></span>;
}

function Row({ x, r, on, onPick, onOpen }: { x: Finds; r: Found; on: boolean; onPick: () => void; onOpen: () => void }) {
  return (
    <button className={`fd-row num ${on ? "on" : ""}`} aria-pressed={on} onClick={onPick} onDoubleClick={onOpen} title={`${r.say}. Double-click opens it in the Modeler`}>
      <Mini x={x} r={r} />
      <span className="nm"><b>{r.lots > 1 && `${r.lots}× `}{r.name}{r.card && <i title="A strategy the hub has rules for"> ●</i>}{r.events?.earnings && <em title={`Earnings ${sh(r.events.earnings)}, before it expires: the price can gap past anything`}>earnings</em>}</b>
        <span>{r.late && x.head.live && <em title={`TWS sends ${r.late} prices for one of its options: check the bid and ask before you trust these figures`}>{r.late}</em>}{r.aside && <em title={r.aside}>not now</em>}{shortLegs(r.legs)}{r.later && <i> {sh(r.legs.find((l) => l.expiry !== r.end)!.expiry)}</i>}</span></span>
      <b className="up">{pnl0(r.gain)}</b><b className="dn">{pnl0(r.at_risk ?? r.max_loss)}</b>
      <span className="od"><b>{num(100 * r.pop)}%</b><i><i style={{ width: `${100 * r.pop}%` }} /></i></span>
    </button>
  );
}

/** The chosen trade: three endings, its whole profit and loss, and the way on. */
function Pick({ x, r, onOpen }: { x: Finds; r: Found; onOpen: () => void }) {
  const ends = Math.abs(x.target - x.spot) < 0.005 * x.spot ? [{ k: "You're right", p: x.target, v: r.right }] : [{ k: "You're right", p: x.target, v: r.right }, { k: "It goes nowhere", p: x.spot, v: r.flat }, { k: "The other way", p: 2 * x.spot - x.target, v: r.wrong }];
  const most = Math.max(1, ...ends.map((e) => Math.abs(e.v))), whole = r.max_gain == null ? "no limit" : pnl0(r.max_gain), es = [...new Set(r.legs.map((l) => l.expiry))].sort();
  return (
    <>
      <div className="fd-3">
        <h4>{r.name}{!r.card && <span className="muted" title="It is a plain structure: no entry rules, no plan of its own, no test">no hub rules</span>}{r.events?.unknown && <span className="wa" title="Check it before you trade">earnings date unknown</span>}{r.late && <span className="wa" title="TWS does not send live prices for one of its options: check the bid and ask first">{r.late} prices</span>}</h4><p className="muted num">{r.lots}× {legWords(r.legs)} · {es.map(sh).join(" and ")}</p>
        {ends.map((e) => <div key={e.k} className="num"><span>{e.k} <i>{num(e.p, e.p < 1000 ? 1 : 0)}</i></span><span className="b"><i className={e.v >= 0 ? "g" : "r"} style={{ width: `${(50 * Math.abs(e.v)) / most}%` }} /></span><b className={signClass(e.v)}>{pnl0(e.v)}</b></div>)}
        <p className="num sm"><span title="At the middle of bid and ask">{r.cost >= 0 ? "Costs" : "Pays you"} <b>${num(Math.abs(r.cost))}</b></span><span title={r.later ? "At the first expiry, an estimate at today's volatility" : "At expiry"}>Most it makes <b>{whole}</b></span><span title="Buying at the ask, selling at the bid, and commissions, in and out; an option that runs to expiry is not sold. A limit at the mid saves part of it">Trading costs <b>${num(r.slip)}</b></span></p>
        <div className="fd-go"><button className="btn primary" onClick={onOpen} title="Change strikes and dates, compare, see the plan, and send it to Stage">Open in Modeler</button></div>
      </div>
      <Payoff x={x} r={r} />
    </>
  );
}

function Payoff({ x, r }: { x: Finds; r: Found }) {
  const zoom = useZoom(`find:${x.head.ticker}`, x.xs, undefined, x.spot);
  const option = useMemo<echarts.EChartsOption>(() => {
    const line = (name: string, ys: number[], color: string, width: number, type: "solid" | "dashed") => ({ name, type: "line" as const, showSymbol: false, data: x.xs.map((p, i) => [p, ys[i]]), lineStyle: { color: tok(color), width, type }, itemStyle: { color: tok(color) } });
    return {
      animation: false, legend: { top: 0, left: 50, itemWidth: 16, itemHeight: 8, data: [`On ${sh(x.on)}`, `Expiry ${sh(r.end)}`] },
      tooltip: { trigger: "axis", formatter: (ps: unknown) => { const a = (Array.isArray(ps) ? ps : [ps]) as { value: [number, number]; marker: string; seriesName: string }[]; return a.length ? [`<b>${num(a[0].value[0], 2)}</b>`, ...a.map((p) => `${p.marker} ${p.seriesName} <b style="float:right;margin-left:14px">${pnl0(p.value[1])}</b>`)].join("<br/>") : ""; } },
      grid: { left: 54, right: 14, top: 38, bottom: 24 },
      xAxis: { type: "value", min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => num(v) ?? "" } },
      yAxis: { type: "value", axisLabel: { formatter: (v: number) => (Math.abs(v) >= 1000 ? `${+(v / 1000).toFixed(1)}k` : String(v)) } },
      series: [line(`On ${sh(x.on)}`, r.curve, "--blue", 2.6, "solid"), line(`Expiry ${sh(r.end)}`, r.expiry, "--violet", 1.6, "dashed"),
        { name: "marks", type: "line", data: [], ...band(x.target, (x.band[1] - x.band[0]) / 2), markLine: { symbol: "none", silent: true, animation: false, data: [
          { xAxis: x.spot, lineStyle: { color: tok("--amber"), type: "dotted" }, label: { formatter: "now", color: tok("--amber") } },
          { xAxis: x.target, lineStyle: { color: tok("--blue"), type: "solid", width: 1.4 }, label: { formatter: Math.abs(x.target - x.spot) < 0.01 * x.spot ? "" : "your price", color: tok("--blue") } }, { yAxis: 0, ...zeroLine() }] } }],
    };
  }, [x, r]);
  return <Chart option={option} zoom={zoom} style={{ flex: 1, height: "auto", minHeight: 80, minWidth: 0 }} />;
}
