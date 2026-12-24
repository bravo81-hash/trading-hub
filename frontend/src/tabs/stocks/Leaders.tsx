// Ideas → Stocks → Leaders (G31, docs/research/MULTIBAGGERS.md, 25 Dec 2026): the 20 strongest of the 500 most traded US
// stocks, picked again at each month-end. Pictures first: the basket, the map, how the rule did, the odds of a triple.
// Beside each stock his TradingView template "Multi-Bagger - Investment.SK" as three lights. Look-only.
import { useCallback, useEffect, useMemo, useState } from "react";
import { postJSON } from "../../ui/api";
import { Chart } from "../../ui/Chart";
import { Banner, Info, ITabs, Missing, Pill, Tag, Tile } from "../../ui/components";
import { day, num } from "../../ui/fmt";
import { tok, useGet } from "./data";
import { lights, movePct, rankedWords, SK_NAMES, spark, type Light } from "./leaderwords";

type Traits = { year: string; gross: number | null; operating: number | null; assets_up: number | null; shares_up: number | null; burning: boolean | null };
export type Row = {
  t: string; name: string | null; sector: string | null; rank: number | null; rank_now: number | null; gain: number | null; swing: number | null;
  price: number | null; avg: number | null; above: boolean | null; held: boolean; since?: string; since_gain?: number | null; new?: boolean;
  sk: { avg: boolean | null; rs: boolean | null; cmo: number | null }; traits?: Traits | null;
};
type Perf = { year: number; fall: number; sharpe: number };
type Evidence = {
  compare: ({ key: string; label: string } & Record<"1995-2009" | "2010-now", Perf>)[]; t_since_2010: number;
  odds: { label: string; n: number; x3: number; half: number; median: number }[];
  growth: { m: string[]; leaders: number[]; spy: number[]; sk: number[] }; years: { y: number[]; leaders: number[]; spy: number[] };
  stays: { n: number; win: number; median: number; mean: number; months: number; hist: number[]; edges: number[]; best: [string, string, string, number][]; top10_share: number };
  dead_included: { source: string; rows: [string, number, number][] }; fund: { t: string; since: string; year: number; fall: number; spy_year: number; spy_fall: number }; survivor_note: string;
  live_note: string; checks: { label: string; year: number; fall: number }[];
};
type Data = {
  status: "ok" | "none"; running?: boolean; due?: boolean; note?: string | null; at?: number; asked?: number; got?: number; bars_to?: string; pick_day?: string; next_pick?: string;
  basket?: string[]; top?: string[]; rows?: Record<string, Row>; dots?: [string, number, number][]; came?: string[]; left?: string[];
  weeks?: string[]; charts?: Record<string, (number | null)[]>; evidence: Evidence; rules: Record<string, number>;
};
type View = "basket" | "map" | "test" | "odds";
const LIGHT: Record<Light, string> = { yes: "var(--green)", no: "var(--red)", mid: "var(--amber)", missing: "var(--track)" };
const GROW = { flex: 1, minHeight: 0 } as const;

export function LeadersView() {
  const [bump, setBump] = useState(0);
  const g = useGet<Data>("/api/stocks/leaders", bump);
  const d = g.data;
  const [view, setView] = useState<View>("basket");
  const [pick, setPick] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const working = busy || !!d?.running;
  useEffect(() => { if (!d?.running || busy) return; const id = setTimeout(() => setBump((b) => b + 1), 10_000); return () => clearTimeout(id); }, [d, busy]);
  const refresh = async () => {
    setBusy(true); setMsg(null);
    try { await postJSON("/api/stocks/leaders/refresh"); setBump((b) => b + 1); }
    catch (e) { setMsg(String((e as Error)?.message ?? e)); } finally { setBusy(false); }
  };
  if (!d) return <p className="muted">{g.err ?? "Loading…"}</p>;
  const ev = d.evidence, lead = ev.compare.find((c) => c.key === "leaders")!["2010-now"], spy = ev.compare.find((c) => c.key === "spy")!["2010-now"];
  const have = d.status === "ok";
  const sel = have ? d.rows![pick ?? ""] ?? d.rows![d.basket![0]] : null;
  const button = <button className="chip" disabled={working} onClick={refresh}>{working ? "Ranking 1,200 stocks…" : "Rank again"}</button>;
  return (
    <div className="fit" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div className="tiles compact" style={{ gridTemplateColumns: "repeat(5, minmax(0, 1fr))" }}>
        <Tile label="Picked at the close of" value={have ? day(d.pick_day) : null} why="not ranked yet" sub={have ? <>next pick {day(d.next_pick)} · prices to {day(d.bars_to)}</> : undefined}
          info="The rule looks once a month, at the end of the week that holds the month's last Monday." />
        <Tile label="In / out this month" value={have ? `${d.came!.length} in · ${d.left!.length} out` : null} why="not ranked yet"
          sub={have ? <span title={`In: ${d.came!.join(", ") || "none"}. Out: ${d.left!.join(", ") || "none"}`}><span className="up">{d.came!.slice(0, 3).join(" ")}</span> <span className="dn">{d.left!.slice(0, 3).join(" ")}</span></span> : undefined}
          info="Worked out again from today's list of stocks each time, so an entry date or a leaver can differ from what this page showed that month." />
        <Tile label="A year since 2010" value={`${num(lead.year, 1)}%`} sub={<>S&amp;P 500 fund {num(spy.year, 1)}% <Tag kind="heuristic" /></>}
          info={`After costs. The gap is not proven: it could be luck (t = ${ev.t_since_2010}; about 2 is the usual bar). ${ev.live_note}`} />
        <Tile label="Worst fall since 2010" value={`${num(lead.fall, 0)}%`} valueClass="dn" sub={<>S&amp;P 500 fund {num(spy.fall, 0)}% · before that −59%</>} info="Month-end to month-end. The −59% was 2000 to 2009." />
        <Tile label="Same idea as a fund" value={ev.fund.t} sub={<>{num(ev.fund.year, 1)}% a year, S&amp;P {num(ev.fund.spy_year, 1)}%</>}
          info={`${ev.fund.t} holds the S&P 500 stocks with the best gain for their swing and re-picks twice a year. Real results since ${ev.fund.since}, fees taken off; worst fall ${ev.fund.fall}% against ${ev.fund.spy_fall}%.`} />
      </div>
      {(msg || d.note || (have && d.due && !working)) && <Banner tone={msg ? "r" : "a"} title={msg ?? (d.due && !working ? "This ranking is out of date: rank again." : d.note)} />}
      <div style={{ ...GROW, display: "grid", gridTemplateColumns: view === "test" || view === "odds" || !have ? "minmax(0, 1fr)" : "minmax(0, 1.7fr) minmax(0, 1fr)", gap: 10 }}>
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0, overflow: "hidden" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <ITabs<View> value={view} onChange={setView} items={[{ id: "basket", label: `The ${d.basket?.length ?? 20}` }, { id: "map", label: "Map of 500" }, { id: "test", label: "Does it work?" }, { id: "odds", label: "Odds of a triple" }]} />
            <span className="note" style={{ marginLeft: "auto", whiteSpace: "nowrap" }}>{have && rankedWords(d)}</span>{button}
          </div>
          {view === "test" ? <Test ev={ev} /> : view === "odds" ? <Odds ev={ev} />
            : !have ? <p className="muted"><Missing why="nothing downloaded yet" /> Not ranked yet. It reads weekly prices for about 1,200 stocks and takes a minute or two.</p>
              : view === "basket" ? <Basket d={d} sel={sel!.t} onPick={setPick} /> : <Map d={d} sel={sel!.t} onPick={setPick} />}
        </div>
        {sel && (view === "basket" || view === "map") && <Card d={d} r={sel} />}
      </div>
    </div>
  );
}

function Lights({ r }: { r: Row }) {
  return <span style={{ display: "inline-flex", gap: 3 }}>{lights(r.sk).map((l, i) =>
    <span key={i} title={`${SK_NAMES[i]}: ${l === "missing" ? "not enough history" : l === "mid" ? "in between" : l}`} style={{ width: 9, height: 9, borderRadius: 9, background: LIGHT[l] }} />)}</span>;
}

function Basket({ d, sel, onPick }: { d: Data; sel: string; onPick: (t: string) => void }) {
  return (
    <div style={{ ...GROW, display: "grid", gridTemplateColumns: "repeat(5, minmax(0, 1fr))", gridTemplateRows: "repeat(4, minmax(0, 1fr))", gap: 8 }}>
      {d.basket!.map((t) => {
        const r = d.rows![t], up = (r.since_gain ?? 0) >= 0, out = r.rank_now == null || r.rank_now > d.rules.keep;
        return (
          <button key={t} onClick={() => onPick(t)} aria-pressed={sel === t} title={`${r.name ?? t}. In since ${day(r.since)}, rank ${r.rank} then, ${r.rank_now ?? "outside the list"} on today's price`}
            style={{ all: "unset", cursor: "pointer", boxSizing: "border-box", minHeight: 0, overflow: "hidden", borderRadius: 10, padding: "6px 8px", display: "flex", flexDirection: "column", gap: 2,
              background: "var(--panel2)", border: `1px solid ${sel === t ? "var(--blue)" : "var(--line)"}` }}>
            <span style={{ display: "flex", alignItems: "center", gap: 6 }}><b>{t}</b>{r.new && <Pill tone="b">new</Pill>}{out && <Pill tone="a">slipping</Pill>}<span style={{ marginLeft: "auto" }}><Lights r={r} /></span></span>
            <svg viewBox="0 0 100 30" preserveAspectRatio="none" style={{ ...GROW, width: "100%" }} aria-hidden>
              <polyline points={spark(d.charts![t]?.slice(-52) ?? [])} fill="none" stroke={up ? "var(--green)" : "var(--red)"} strokeWidth={1.6} vectorEffect="non-scaling-stroke" /></svg>
            <span className="num" style={{ display: "flex", justifyContent: "space-between", fontSize: 13 }}><span className="muted">year {movePct(r.gain)}</span><b className={up ? "up" : "dn"}>{movePct(r.since_gain)}</b></span>
          </button>);
      })}
    </div>
  );
}

function Map({ d, sel, onPick }: { d: Data; sel: string; onPick: (t: string) => void }) {
  const opt = useMemo(() => {
    const cap = (v: number) => Math.min(v, 400);
    const rows = Object.values(d.rows!).filter((r) => r.gain != null && r.swing != null);
    const pt = (r: Row) => ({ name: r.t, value: [100 * r.swing!, cap(100 * r.gain!)], symbolSize: r.t === sel ? 20 : r.held ? 14 : 9 });
    const label = { show: true, position: "right" as const, formatter: "{b}", color: tok("--text"), fontSize: 12 };
    return {
      grid: { left: 54, right: 40, top: 30, bottom: 40 }, legend: { top: 0, right: 0 },
      tooltip: { formatter: (p: unknown) => { const q = p as { name: string; value: number[] }; return `<b>${q.name}</b><br/>gain ${q.value[1] >= 400 ? "over 400" : q.value[1].toFixed(0)}% · swing ${q.value[0].toFixed(0)}% a year`; } },
      xAxis: { type: "log" as const, min: 10, max: 250, name: "how much it swings in a year, % (calmer ← → wilder)", nameLocation: "middle" as const, nameGap: 26, splitLine: { show: false } },
      yAxis: { type: "value" as const, name: "gain in the year to last month, %" , nameTextStyle: { align: "left" as const } },
      series: [
        { name: "The other most traded", type: "scatter" as const, symbolSize: 5, itemStyle: { color: tok("--dim"), opacity: 0.45 }, data: d.dots!.map(([t, x, y]) => ({ name: t, value: [x, cap(y)] })) },
        { name: "Next in line (to rank 40)", type: "scatter" as const, itemStyle: { color: tok("--amber") }, data: rows.filter((r) => !r.held).map(pt) },
        { name: "In the basket", type: "scatter" as const, itemStyle: { color: tok("--green") }, label, labelLayout: { hideOverlap: true }, data: rows.filter((r) => r.held).map(pt) },
      ],
    };
  }, [d, sel]);
  const click = useCallback((p: unknown) => { const t = (p as { name?: string }).name; if (t && d.rows![t]) onPick(t); }, [d, onPick]);
  return <><Chart option={opt} style={GROW} onClick={click} /><div className="note">High and to the left wins: a big gain without wild swings. Click a green or amber dot.</div></>;
}

function Card({ d, r }: { d: Data; r: Row }) {
  const opt = useMemo(() => {
    const c = d.charts![r.t] ?? [], avg = c.map((_, i) => { const w = c.slice(Math.max(0, i - 42), i + 1).filter((x): x is number => x != null); return i >= 42 && w.length > 38 ? w.reduce((a, b) => a + b, 0) / w.length : null; });
    const at = r.since ? d.weeks!.filter((w) => w <= r.since!).at(-1) : undefined;
    return {
      grid: { left: 46, right: 10, top: 10, bottom: 22 }, tooltip: { trigger: "axis" as const },
      xAxis: { type: "category" as const, data: d.weeks!, axisLabel: { formatter: (v: string) => v.slice(0, 7) } }, yAxis: { type: "log" as const, splitLine: { show: false }, scale: true, min: "dataMin" as const, max: "dataMax" as const, axisLabel: { formatter: (v: number) => String(Math.round(v)) } },
      series: [
        { name: "Price (week)", type: "line" as const, showSymbol: false, data: c, lineStyle: { width: 2 },
          markLine: at ? { symbol: "none", silent: true, label: { formatter: "picked", color: tok("--green"), position: "insideStartTop" as const }, lineStyle: { color: tok("--green"), type: "dashed" as const }, data: [{ xAxis: at }] } : undefined },
        { name: "10-month average", type: "line" as const, showSymbol: false, data: avg, lineStyle: { width: 1.4, color: tok("--amber") }, itemStyle: { color: tok("--amber") } },
      ],
    };
  }, [d, r]);
  const x = r.traits, sk = lights(r.sk);
  return (
    <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0, overflow: "hidden" }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
        <h2 style={{ margin: 0, fontSize: 17 }}>{r.t}</h2><span className="muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.name}{r.sector ? ` · ${r.sector}` : ""}</span>
        <a className="chip" style={{ marginLeft: "auto", whiteSpace: "nowrap", color: "var(--text)", textDecoration: "none" }} href={`#model/trade?t=${r.t}`}>Model a trade</a>
      </div>
      <Chart option={opt} style={{ ...GROW, minHeight: 120 }} />
      <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 6 }}>
        {SK_NAMES.map((n, i) => <div key={n} style={{ border: `1px solid ${LIGHT[sk[i]]}`, borderRadius: 8, padding: "4px 8px", fontSize: 13 }}>
          <div className="muted" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{n}</div>
          {i === 2 ? <Gauge v={r.sk.cmo} /> : <b style={{ color: sk[i] === "missing" ? "var(--muted)" : LIGHT[sk[i]] }}>{sk[i] === "missing" ? <><Missing why="needs 100 months of prices" /> too young</> : sk[i]}</b>}
        </div>)}
      </div>
      <div className="note">Your SK template, monthly bars <Info text="Not part of the pick. On its own it made less than the S&P 500 fund, and added to Leaders it lowered the result. Stocks with all three green tripled less often (4% against 7.5%) but also halved less often (4.5% against 10%)." /></div>
      {x ? <div style={{ display: "grid", gridTemplateColumns: "auto minmax(0, 1fr) auto", gap: "4px 8px", alignItems: "center", fontSize: 13 }}>
        <Trait label="Operating profit / assets" v={x.operating} span={0.3} good={(v) => v > 0} />
        <Trait label="Assets grew" v={x.assets_up} span={0.5} good={(v) => v < 0.2} />
        <Trait label="New shares" v={x.shares_up} span={0.1} good={(v) => v <= 0.02} />
      </div> : <div className="note"><Missing why="Yahoo has no two yearly accounts" /> company accounts</div>}
      {x?.burning && <Banner tone="a" title="Loses money and grows its assets fast: small companies like this were the worst group from 1963 to 2009" />}
      <div className="note">{r.held ? <>Leaves at a month-end pick when it falls out of the best {d.rules.keep} or closes under its 10-month average, {num(r.avg, 2)} at the last pick.</> : <>Rank {r.rank}. It joins when a place opens.</>}</div>
    </div>
  );
}

/** Chande momentum, −100 to +100, with the template's lines at −25 and +25. */
function Gauge({ v }: { v: number | null }) {
  if (v == null) return <Missing why="needs 11 months of prices" />;
  return <div style={{ display: "flex", alignItems: "center", gap: 6 }}><div style={{ position: "relative", flex: 1, height: 8, borderRadius: 8, background: "linear-gradient(90deg, var(--red-bg) 37.5%, var(--track) 37.5% 62.5%, var(--green-bg) 62.5%)" }}>
    <span style={{ position: "absolute", left: `${(v + 100) / 2}%`, top: -2, width: 4, height: 12, marginLeft: -2, borderRadius: 2, background: "var(--text)" }} /></div><b className="num">{v.toFixed(0)}</b></div>;
}

function Trait({ label, v, span, good }: { label: string; v: number | null; span: number; good: (v: number) => boolean }) {
  const w = v == null ? 0 : Math.min(1, Math.abs(v) / span) * 50;
  return <><span className="muted">{label}</span>
    <span style={{ position: "relative", height: 8, borderRadius: 8, background: "var(--track)" }}>{v != null && <span style={{ position: "absolute", top: 0, bottom: 0, borderRadius: 8, left: v < 0 ? `${50 - w}%` : "50%", width: `${w}%`, background: good(v) ? "var(--green)" : "var(--red)" }} />}</span>
    <b className="num" style={{ textAlign: "right" }}>{v == null ? <Missing why="not in the accounts" /> : movePct(v)}</b></>;
}

function Test({ ev }: { ev: Evidence }) {
  const color = useCallback((k: string) => tok(k === "leaders" ? "--green" : k === "spy" ? "--blue" : "--amber"), []);
  const grow = useMemo(() => ({
    grid: { left: 46, right: 12, top: 28, bottom: 22 }, legend: { top: 0 }, tooltip: { trigger: "axis" as const, valueFormatter: (v: unknown) => `$${Number(v).toFixed(1)}` },
    xAxis: { type: "category" as const, data: ev.growth.m }, yAxis: { type: "log" as const, splitLine: { lineStyle: { color: tok("--line") } }, axisLabel: { formatter: "${value}" } },
    series: ([["leaders", "Leaders"], ["spy", "S&P 500 fund"], ["sk", "SK template alone"]] as const).map(([k, name]) => ({ name, type: "line" as const, showSymbol: false, data: ev.growth[k], lineStyle: { width: 2, color: color(k) }, itemStyle: { color: color(k) } })),
  }), [ev, color]);
  const years = useMemo(() => {
    const at = ev.years.y.indexOf(2010), diff = ev.years.y.slice(at).map((_, i) => Math.round(10 * (ev.years.leaders[at + i] - ev.years.spy[at + i])) / 10);
    return { grid: { left: 40, right: 8, top: 10, bottom: 22 }, tooltip: { trigger: "axis" as const, valueFormatter: (v: unknown) => `${v} points` }, xAxis: { type: "category" as const, data: ev.years.y.slice(at).map(String) }, yAxis: { type: "value" as const },
      series: [{ name: "Leaders minus S&P 500 fund", type: "bar" as const, data: diff.map((v) => ({ value: v, itemStyle: { color: tok(v >= 0 ? "--green" : "--red") } })) }] };
  }, [ev]);
  const stays = useMemo(() => {
    const e = ev.stays.edges, name = (i: number) => (i === 0 ? "worse than −30%" : i === e.length - 2 ? "over +200%" : `${e[i]} to ${e[i + 1]}%`);
    return { grid: { left: 112, right: 34, top: 4, bottom: 4 }, tooltip: {}, xAxis: { type: "value" as const, show: false }, yAxis: { type: "category" as const, inverse: true, data: ev.stays.hist.map((_, i) => name(i)) },
      series: [{ type: "bar" as const, data: ev.stays.hist.map((v, i) => ({ value: v, itemStyle: { color: tok(e[i] >= 0 ? "--green" : "--red") } })), label: { show: true, position: "right" as const, color: tok("--text") } }] };
  }, [ev]);
  const head = (t: string, i: string) => <div style={{ fontWeight: 600 }}>{t} <Info text={i} /></div>;
  const cell = { display: "flex", flexDirection: "column", minHeight: 0, minWidth: 0 } as const;
  return (
    <div style={{ ...GROW, display: "grid", gridTemplateColumns: "minmax(0, 1.4fr) minmax(0, 1fr)", gridTemplateRows: "minmax(0, 1fr) minmax(0, 1fr) auto", gap: "10px 18px" }}>
      <div style={cell}>{head("$1 since 1995, after costs", ev.survivor_note)}<Chart option={grow} style={GROW} /></div>
      <div style={cell}>{head("Leaders against the rest", `After 0.2% per side. Leaders tested harder: ${ev.checks.map((c) => `${c.label} ${num(c.year, 1)}% (fall ${num(c.fall, 0)}%)`).join("; ")}.`)}
        <table><thead><tr><th>Since 2010</th><th className="r">A year</th><th className="r">Worst fall</th></tr></thead><tbody>
          {ev.compare.map((c) => <tr key={c.key}><td>{c.key === "leaders" ? <b>{c.label}</b> : c.label}</td><td className="r num">{num(c["2010-now"].year, 1)}%</td><td className="r num dn">{num(c["2010-now"].fall, 0)}%</td></tr>)}
        </tbody></table>
        <div className="note" style={{ marginTop: 6, whiteSpace: "nowrap" }}>With dead companies counted <Info text={`Strongest tenth against all stocks, a year: ${ev.dead_included.rows.map(([p, a, b]) => `${p} ${a}% / ${b}%`).join(", ")}. ${ev.dead_included.source}.`} />: strongest tenth {num(ev.dead_included.rows.at(-1)![1], 1)}% a year, all {num(ev.dead_included.rows.at(-1)![2], 1)}%</div></div>
      <div style={cell}>{head("Better or worse than the S&P 500 fund, by year", "Percentage points. It lags for years at a time.")}<Chart option={years} style={GROW} /></div>
      <div style={cell}>{head(`${ev.stays.n} stays since 2010`, `Average stay ${ev.stays.months} months. ${ev.stays.win}% made money. Best: ${ev.stays.best.slice(0, 5).map(([t, a, b, r]) => `${t} ${a} to ${b} +${r}%`).join("; ")}.`)}
        <Chart option={stays} style={GROW} /><div className="note">Half make nothing. The best tenth make all the profit, so none can be skipped.</div></div>
      <div className="note" style={{ gridColumn: "1 / -1" }}>{ev.live_note}</div>
    </div>
  );
}

function Odds({ ev }: { ev: Evidence }) {
  const opt = useMemo(() => ({
    grid: { left: 54, right: 130, top: 26, bottom: 42 },
    tooltip: { formatter: (p: unknown) => { const o = ev.odds[(p as { dataIndex: number }).dataIndex]; return `<b>${o.label}</b><br/>tripled ${o.x3}% · lost half ${o.half}%<br/>middle result after 3 years ${o.median > 0 ? "+" : ""}${o.median}%`; } },
    xAxis: { type: "value" as const, min: 0, max: 35, name: "lost half or more after 3 years, % of stocks", nameLocation: "middle" as const, nameGap: 28 },
    yAxis: { type: "value" as const, min: 0, max: 25, name: "tripled at some point in 3 years, % of stocks", nameTextStyle: { align: "left" as const } },
    series: [{ type: "scatter" as const, data: ev.odds.map((o) => ({ name: o.label, value: [o.half, o.x3], symbolSize: 18, itemStyle: { color: tok(o.label === "Leaders" ? "--green" : o.label.startsWith("SK") ? "--amber" : "--blue") },
      label: { show: true, position: (o.label === "Leaders" ? "top" : o.label === "Above 10-month average" ? "bottom" : "right") as "right", formatter: "{b}", color: tok("--text"), fontSize: 13 } })) }],
  }), [ev]);
  return <><Chart option={opt} style={GROW} /><div className="note">2010 to 2023, stocks that still trade today. The real odds are lower and the real losses bigger, above all for fallen stocks: with dead companies counted, the weakest tenth made 6.7% a year since 2010 against 14.0% for the market. No filter raised the odds of a triple by more than a hair without also raising the odds of losing half.</div></>;
}
