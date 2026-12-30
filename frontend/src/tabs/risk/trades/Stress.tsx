// C13 stress test (24 Dec 2026, from Optiverse's stress grid): the whole book at each market move and volatility change, and every past
// market day replayed on today's trades. A click on a cell or a day says which trades make it.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { Chart } from "../../../ui/Chart";
import { Banner, Info, ITabs, Panel, Pill, Tile } from "../../../ui/components";
import { day, num, pct, pnl0, signClass } from "../../../ui/fmt";
import { goWith, useRoute } from "../../../ui/route";
import { useHub } from "../../../shell/context";
import { Head, State, tok } from "./common";
import { acctParam, useRisk, type Meta } from "./data";
import { CRASH, makers, navOf, rowName, signed, total, USUAL, volWords, type PastResp, type PastRow, type StressResp } from "./stressSum";
import { zeroLine } from "./TradeGraph";

const FULL = { flex: "1 1 0", height: "auto", minHeight: 0 } as const;
const k = (v: number) => (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(Math.abs(v) >= 10000 ? 0 : 1)}k` : String(v));
const HOW = "Every option is repriced by the model right after the move, at its own volatility plus the shift. The shift is in points of 30-day volatility: longer options move less, by the square root of time. Stocks move by their own beta to SPX over the last year, RUT 1.2 times. "
  + "As measured: what options at a fixed strike did on 51 recorded days of SPX and RUT quotes, about 0.65 points for each 1% the index moves. The largest recorded fall was 4.5%, so further down it is the same line drawn on. "
  + "Crash: every strike gains 1.5 points for each 1% of a fall, all of the jump in at-the-money volatility. A stock takes the extra points only where they cost you, because a stock's own jump was never measured. It is the harsher case, not a forecast.";
const HOW_PAST = "Each past day's own SPX move and VIX change is put on today's trades, as if it happened tomorrow. RUT uses its own move of that day, stocks their beta to SPX. A fixed strike takes 0.55 of the VIX change plus half a point for each 1% of the index's move, as measured on 51 recorded days; 'in a crash' gives every index strike the whole VIX change, and a stock's options too where that costs them. It says what the past would do to this book, not how likely it is to come back.";

export default function StressView() {
  const { account, refreshTick } = useHub(), { params } = useRoute();
  const past = params.v === "past";
  const { data, err } = useRisk<StressResp & Meta>("/api/risk/stress", {}, refreshTick);
  const ok = data?.status === "ok" ? data : null;
  const tabs = <ITabs items={[{ id: "grid", label: "Market move × volatility" }, { id: "past", label: "Past market days" }]} value={past ? "past" : "grid"} onChange={(v) => goWith("risk", "stress", { v: v === "past" ? v : params.v ? "full" : undefined })} />;
  if (!ok) return <State m={data} err={err} />;
  return past ? <Past tabs={tabs} m={ok} account={account} tick={refreshTick} /> : <Grid d={ok} tabs={tabs} account={account} />;
}

/** Trades left out and stocks with no beta: said in one chip each, never hidden. */
function Notes({ skipped, guessed, soft = [] }: { soft?: { name: string; soft?: string | null }[]; skipped: { name: string; why: string }[]; guessed: string[] }) {
  return <>{soft.length > 0 && <span title={`These count in the totals, but their figures can be far off: with a stand-in volatility a put can look calmer than it is.\n${soft.map((s) => `${s.name}: ${s.soft}`).join("\n")}`}><Pill tone="a">{soft.length} trade{soft.length > 1 ? "s" : ""} partly guessed</Pill></span>}
    {skipped.length > 0 && <span title={skipped.map((s) => `${s.name}: ${s.why}`).join("\n")}><Pill tone="a">{skipped.length} trade{skipped.length > 1 ? "s" : ""} without a price left out</Pill></span>}
    {guessed.length > 0 && <span title={`No year of daily prices for ${guessed.join(", ")}: they move one for one with SPX here.`}><Pill tone="n">beta 1 assumed for {guessed.length}</Pill></span>}</>;
}

/** Bars from the middle: which trades make a result. */
function Who({ rows, all }: { rows: { id: string; name: string; v: number }[]; all: number }) {
  const top = Math.max(1, ...rows.map((r) => Math.abs(r.v)));
  return <div className="sy-lb stw num">{rows.map((r) => (
    <button key={r.id} onClick={() => (/^(held|extra):/.test(r.id) ? goWith("positions", "held", {}) : goWith("risk", "manage", { id: r.id }))} title={`${r.name}\nOpen it`}><span className="clip1">{r.name}</span>
      <span className="bar"><i style={{ [r.v >= 0 ? "left" : "right"]: "50%", width: `${(50 * Math.abs(r.v)) / top}%`, background: `var(${r.v >= 0 ? "--green" : "--red"})` }} /></span>
      <b className={signClass(r.v)}>{pnl0(r.v)}</b></button>))}
    {!rows.length && <p className="muted">No trade changes by a dollar here.</p>}
    <div className="tot"><span>Together</span><span /><b className={signClass(all)}>{pnl0(all)}</b></div></div>;
}

function Grid({ d, tabs, account }: { d: StressResp & Meta; tabs: React.ReactNode; account: string }) {
  const [at, setAt] = useState<[number, number]>([USUAL, 2]), [unit, setUnit] = useState<"usd" | "pct">("usd");
  const trades = useMemo(() => d.trades.filter((t) => account === "All" || t.account === account), [d, account]);
  const cells = useMemo(() => total(trades, d.rows.length, d.moves.length), [trades, d]);
  const nav = navOf(d.navs, trades.map((t) => t.account)), show = unit === "pct" && nav ? (v: number) => pct((100 * v) / nav, true) : pnl0;
  const full = Math.max(1, ...cells.flat().map(Math.abs)), [i, j] = at;
  const worst = d.moves.reduce((a, _, x) => (cells[USUAL][x] < cells[USUAL][a] ? x : a), 0);
  const accs = [...new Set(trades.map((t) => t.account))].sort();
  const curve = useMemo<echarts.EChartsOption>(() => {
    const path = (ts: typeof trades) => d.moves.map((m, x) => [m, ts.reduce((s, t) => s + t.cells[USUAL][x], 0)]);
    const zero = d.rows.findIndex((r) => r.iv === 0), line = (name: string, data: number[][], c: string, more = {}) => ({ name, type: "line" as const, data, smooth: 0.25, lineStyle: { color: tok(c), width: 1.6, ...more }, itemStyle: { color: tok(c) } });
    return {
      animation: false, grid: { left: 52, right: 14, top: 26, bottom: 24 }, legend: { top: 0, right: 0, itemHeight: 8 }, tooltip: { trigger: "axis", valueFormatter: (v) => pnl0(v as number) ?? "—" },
      xAxis: { type: "value", min: d.moves[0], max: d.moves[d.moves.length - 1], axisLabel: { formatter: (v: number) => signed(v, "%") } }, yAxis: { type: "value", axisLabel: { formatter: k }, splitNumber: 4 },
      series: [{ ...line(accs.length > 1 ? "Together" : "As measured", path(trades), "--blue", { width: 2.6 }), areaStyle: { color: tok("--blue"), opacity: 0.1 }, markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, ...zeroLine() }, { xAxis: d.moves[j], label: { show: false }, lineStyle: { color: tok("--amber"), type: "dotted" as const } }] } },
        ...(accs.length > 1 ? accs.map((a, x) => line(a, path(trades.filter((t) => t.account === a)), ["--violet", "--teal", "--amber"][x % 3])) : []),
        line("Crash", d.moves.flatMap((m, x) => (m <= 0 ? [[m, cells[CRASH][x]]] : [])), "--red", { type: "dashed" as const }),
        line("Volatility unchanged", d.moves.map((m, x) => [m, cells[zero][x]]), "--dim", { type: "dashed" as const })],
    };
  }, [d, trades, cells, j]);   // eslint-disable-line react-hooks/exhaustive-deps
  const tile = (m: number) => { const x = d.moves.indexOf(m), v = cells[USUAL][x], c = cells[CRASH][x]; return <Tile key={m} label={`SPX ${signed(m, "%")}`} value={pnl0(v)} valueClass={signClass(v)} sub={<>{nav ? `${pct((100 * v) / nav, true)} of NAV` : volWords(d.rows[USUAL], x)}{m < 0 && <> · in a crash <span className={signClass(c)}>{pnl0(c)}</span></>}</>} onClick={() => setAt([USUAL, x])} />; };
  return (
    <div className="str fit">
      <div className="tiles compact">{[-10, -5, 5].map(tile)}
        <Tile label="Worst as measured" value={pnl0(cells[USUAL][worst])} valueClass={signClass(cells[USUAL][worst])} sub={`at SPX ${signed(d.moves[worst], "%")}`} onClick={() => setAt([USUAL, worst])} />
        {(() => { const flat = cells.flat(), lo = flat.indexOf(Math.min(...flat)), a = Math.floor(lo / d.moves.length), b = lo % d.moves.length;
          return <Tile label="Worst cell on the grid" value={pnl0(flat[lo])} valueClass={signClass(flat[lo])} sub={`SPX ${signed(d.moves[b], "%")}, ${volWords(d.rows[a], b)}`} onClick={() => setAt([a, b])} />; })()}
      </div>
      <Panel className="str-g" title={tabs} info={HOW} right={<><Notes skipped={d.skipped.filter((s) => account === "All" || s.account === account)} soft={trades.filter((t) => t.soft)} guessed={d.beta_guessed.filter((u) => trades.some((t) => t.underlying === u))} />
        <ITabs items={[{ id: "usd", label: "$" }, { id: "pct", label: <span title={nav ? undefined : "The net value of an account in view isn't known yet"}>% of NAV</span> }]} value={nav ? unit : "usd"} onChange={(u) => nav && setUnit(u)} /><Head m={d} /></>}>
        <table className="heat strt"><thead><tr><th title="Change in 30-day volatility, in points">Volatility</th>{d.moves.map((m) => <th key={m} className="r">{m ? `SPX ${signed(m, "%")}` : "No move"}</th>)}</tr></thead>
          <tbody>{d.rows.map((row, r) => <tr key={r} className={row.key}><td className="muted num">{row.key === "iv" ? rowName(row) : <b>{rowName(row)}</b>}</td>{d.moves.map((m, c) => { const v = cells[r][c], w = Math.round(8 + 44 * Math.sqrt(Math.abs(v) / full));
            return <td key={m} className="r"><button className={`num ${signClass(v)} ${r === i && c === j ? "on" : ""}`} style={{ background: Math.abs(v) < 1 ? undefined : `color-mix(in srgb, var(${v > 0 ? "--green" : "--red"}) ${w}%, transparent)` }}
              onClick={() => setAt([r, c])} title={`SPX ${signed(m, "%")}, ${volWords(row, c)} points${row.key === "usual" && Math.abs(m) > d.measured_to ? ": further than any recorded day" : ""}`}>{show(v)}</button></td>; })}</tr>)}</tbody></table>
      </Panel>
      <div className="str-b">
        <section className="panel"><h4>Who makes SPX {signed(d.moves[j], "%") || "0%"} {d.rows[i].key === "crash" ? "in a crash" : d.rows[i].key === "usual" ? "as measured" : ""}, {volWords(d.rows[i], j)}</h4><Who rows={makers(trades, i, j, 7).map((x) => ({ id: x.t.id, name: `${x.t.name}${account === "All" ? ` · ${x.t.account}` : ""}`, v: x.v }))} all={cells[i][j]} /></section>
        <section className="panel"><h4>Each move: as measured, in a crash, and with volatility left alone</h4><Chart option={curve} style={FULL} /></section>
      </div>
    </div>
  );
}

function Past({ tabs, m, account, tick }: { tabs: React.ReactNode; m: StressResp & Meta; account: string; tick: number }) {
  const [span, setSpan] = useState<"day" | "week">("day"), [list, setList] = useState<"worst" | "named">("worst"), [sel, setSel] = useState<string | null>(null);
  const { data, err } = useRisk<PastResp & Meta>("/api/risk/stress/past", { span, account: acctParam(account) }, tick);
  const d = data?.status === "ok" && data.span === span ? data : null;
  const rows = d ? (list === "worst" ? d.worst : d.named) : [], cur: PastRow | null = rows.find((r) => r.date === sel) ?? rows[0] ?? null;
  const hist = useMemo<echarts.EChartsOption>(() => {
    if (!d) return {};
    const { edges, count } = d.hist, high = Math.sqrt(Math.max(...count)), bar = (up: boolean) => ({
      name: up ? "gain" : "loss", type: "line" as const, step: "end" as const, lineStyle: { width: 0 }, itemStyle: { color: tok(up ? "--green" : "--red") }, areaStyle: { opacity: 0.6 },
      data: [...count, 0].map((n, x) => [edges[x], (edges[x] >= 0) === up ? Math.sqrt(n) : null]) });
    const mark = (v: number, text: string, c: string) => ({ xAxis: v, label: { formatter: text, color: tok(c), fontSize: 11, position: "end" as const }, lineStyle: { color: tok(c), type: "dashed" as const, width: 1.4 } });
    return {
      animation: false, grid: { left: 16, right: 16, top: 20, bottom: 22 }, xAxis: { type: "value", min: edges[0], max: edges[edges.length - 1], axisLabel: { formatter: k } }, yAxis: { type: "value", show: false, max: high * 1.05 },
      tooltip: { trigger: "axis", formatter: (p) => { const x = Math.min((Array.isArray(p) ? p[0] : p).dataIndex, count.length - 1); return `${pnl0(edges[x])} to ${pnl0(edges[x + 1])}<br/><b>${num(count[x])}</b> of ${num(d.n)} ${span}s`; } },
      series: [bar(false), bar(true), { type: "line", data: [], markLine: { symbol: "none", silent: true, animation: false, data: [mark(d.in100, "1 in 100", "--red"), mark(d.in20, "1 in 20", "--amber")] } }],
    };
  }, [d, span]);
  const cloud = useMemo<echarts.EChartsOption>(() => {
    if (!d) return {};
    const named = d.named.filter((x) => Math.abs(x.pnl) >= 0.35 * Math.abs(d.worst[0].pnl) || Math.abs(x.move) > 7).sort((a, b) => Math.abs(b.move) - Math.abs(a.move)).slice(0, 5);
    return { animation: false, grid: { left: 52, right: 16, top: 12, bottom: 24 }, tooltip: { trigger: "item", formatter: (p) => { const v = (p as unknown as { value: [number, number, string] }).value; return `<b>${day(v[2], true)}</b><br/>SPX ${pct(v[0], true)}<br/>this book ${pnl0(v[1])}`; } },
      xAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => signed(v, "%") } }, yAxis: { type: "value", axisLabel: { formatter: k }, splitNumber: 4 },
      series: [{ type: "scatter", data: d.cloud, symbolSize: 4, large: false, itemStyle: { color: tok("--blue"), opacity: 0.45 }, markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, ...zeroLine() }] } },
        { type: "scatter", data: named.map((x) => [x.move, x.pnl, x.date]), symbolSize: 8, itemStyle: { color: tok("--amber") }, label: { show: true, formatter: (p) => named[p.dataIndex].label ?? "", position: "right", color: tok("--amber"), fontSize: 11 }, labelLayout: { hideOverlap: true } },
        ...(cur ? [{ type: "scatter" as const, data: [[cur.move, cur.pnl, cur.date]], symbolSize: 13, z: 6, itemStyle: { color: "transparent", borderColor: tok("--red"), borderWidth: 2.4 } }] : [])] };
  }, [d, cur]);
  const crash = (v: number, c: number) => <>{d?.nav ? `${pct((100 * v) / d.nav, true)} of NAV · ` : ""}in a crash <span className={signClass(c)}>{pnl0(c)}</span></>;
  return (
    <div className="str past fit">
      <div className="tiles compact">
        <Tile label={`1 ${span} in 20 is worse than`} value={d && pnl0(d.in20)} valueClass={signClass(d?.in20)} sub={d ? crash(d.in20, d.crash.in20) : undefined} />
        <Tile label={`1 ${span} in 100 is worse than`} value={d && pnl0(d.in100)} valueClass={signClass(d?.in100)} sub={d ? crash(d.in100, d.crash.in100) : undefined} />
        <Tile label="Average of that worst 1%" value={d && pnl0(d.tail)} valueClass={signClass(d?.tail)} sub={d ? crash(d.tail, d.crash.tail) : undefined} />
        <Tile label="Worst of all" value={d && pnl0(d.worst[0].pnl)} valueClass={signClass(d?.worst[0].pnl)} sub={d ? `${day(d.worst[0].date, true)} · SPX ${pct(d.worst[0].move, true)}` : undefined} />
        <Tile label={`Losing ${span}s`} value={d && pct(100 * d.lost, false, 0)} sub={d ? `best ${pnl0(d.best.pnl)}, ${day(d.best.date, true)}` : undefined} />
      </div>
      <Panel className="str-g" title={tabs} info={HOW_PAST} right={<>{d && <span className="muted num">{num(d.n)} {span}s, {d.from.slice(0, 4)} to {d.to.slice(0, 4)}</span>}{d && <Notes skipped={d.skipped} guessed={d.beta_guessed} soft={d.soft} />}
        <ITabs items={[{ id: "day", label: "One day" }, { id: "week", label: "One week" }]} value={span} onChange={(s) => { setSpan(s); setSel(null); }} /><Head m={m} /></>}>
        {d ? <div className="str-h"><div><h4>How often each result came up <span className="muted">rare ones drawn taller than they are, so they show</span></h4><Chart option={hist} style={FULL} /></div><div><h4>SPX move against the result</h4><Chart option={cloud} style={FULL} /></div></div>
          : err || data?.status === "missing" ? <Banner tone={err ? "r" : "n"} title={err ? "Couldn't replay the past" : "Not enough history yet"}>{err ?? data?.why}</Banner> : <span className="muted">Replaying every {span} since the VIX began…</span>}
      </Panel>
      {d && <div className="str-b">
        <section className="panel"><h4><ITabs items={[{ id: "worst", label: `Worst ${span}s for this book` }, { id: "named", label: "Days you remember" }]} value={list} onChange={(v) => { setList(v); setSel(null); }} /></h4>
          <div className="str-w num">{rows.slice(0, 16).map((r) => <button key={r.date} className={r.date === cur?.date ? "on" : ""} onClick={() => setSel(r.date)} title={`${r.label ? `${r.label}\n` : ""}VIX ${num(r.vix[0], 1)} to ${num(r.vix[1], 1)}`}>
            <b>{day(r.date, true)?.replace(/^\w+\s/, "")}</b><span className="clip1">{r.label ?? `VIX ${num(r.vix[0], 0)}→${num(r.vix[1], 0)}`}</span><i className={signClass(r.move)}>{pct(r.move, true)}</i><em className={signClass(r.pnl)}>{pnl0(r.pnl)}</em></button>)}</div></section>
        <section className="panel">{cur && <><h4>{cur.label ?? "That day"}, {day(cur.date, true)}: who makes it</h4><Who rows={cur.by.map((x) => ({ id: x.id, name: x.name, v: x.pnl }))} all={cur.pnl} /></>}</section>
      </div>}
    </div>
  );
}
