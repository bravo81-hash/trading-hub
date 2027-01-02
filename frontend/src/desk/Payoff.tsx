// The pictures of the new layout (C32). One trade is the same risk graph as in the old look (`Graph`): strikes, breakevens, the usual range, best
// and worst, the P&L now, the Greeks under it and the large window (BUG-242: the first version here drew only the lines). Several trades on
// different tickers share no price, so they get a graph of their own over the market's move, with the same things on it.
import type * as echarts from "echarts";
import { useEffect, useMemo, useState } from "react";
import { Chart } from "../ui/Chart";
import { around, crossings, fitted, tipHtml, type Around } from "../ui/riskDraw";
import { pnl0, signClass } from "../ui/fmt";
import { useZoom } from "../ui/ZoomBits";
import { V } from "../ui/components";
import { tok, type J } from "../tabs/market/data";
import type { TradeGraph } from "../tabs/risk/trades/data";
import { GreekLines, GreekPick, useGreekChoice } from "../tabs/risk/trades/GreekLines";
import { GreekTable, useOneLook } from "../tabs/risk/trades/GreekTable";
import type { GreekLine } from "../tabs/risk/trades/greeks";
import { rowsOf } from "../tabs/risk/trades/oneTable";
import { Graph, STEP_COLORS } from "../tabs/risk/trades/TradeGraph";
import { onDay, share } from "./logic";

/** One trade. `days` and `moved`: the sliders stand away from now, so the day on the slider takes the place of today's line. `now`: its P&L as it
 *  streams. `ghost`: the trade he has, beside the one after a roll. */
export function TradePic({ g, id, name, days = 0, moved = false, now, ghost }: { g: TradeGraph; /** What the large window is called. */ name?: string; id?: string; days?: number; moved?: boolean; now?: number | null; ghost?: TradeGraph | null }) {
  const t = useMemo(() => { const x = onDay(g, { id, days, moved, now }); return name ? { ...x, trade: { ...x.trade, name } } : x; }, [g, id, name, days, moved, now]);
  const had = useMemo(() => (ghost ? { label: "The trade you have, at expiry", levels: ghost.levels, ys: ghost.expiry } : null), [ghost]);
  return <div className="dk-pay"><Graph t={t} compact fill ghost={had} /></div>;
}

export type Curve = { label: string; days: number; ys: number[] };
const LEFT = 56, RIGHT = 14;
/** The best (1) or worst (-1) of a line; `on`: it is at the edge, so it goes on past it. */
const furthest = (levels: number[], ys: number[], sign: 1 | -1) => { const i = ys.reduce((b, y, k) => (sign * y > sign * ys[b] ? k : b), 0); return { pnl: ys[i], x: levels[i], on: i === 0 || i === ys.length - 1 }; };
/** Trades on any tickers as one: along the bottom the market's move in %. `greeks`: each date's Greeks at each move, delta in $ for 1% of the market. */
export function MixedPic({ id, title, levels, steps, now, greeks }: { id: string; title: string; levels: number[]; /** Today (or the day on the slider) first, expiry last. */ steps: Curve[]; now: number | null; greeks: GreekLine[] | null }) {
  const [off, setOff] = useState<ReadonlySet<number>>(new Set()), zoom = useZoom(id, levels, null, 0), last = steps.length - 1;
  const [view, setView] = useGreekChoice(), [one] = useOneLook(), [at, setAt] = useState(0), when = Math.min(at, last - 1);
  const option = useMemo<echarts.EChartsOption>(() => {
    const ys = steps[last].ys, end = (sign: 1 | -1) => furthest(levels, ys, sign);
    const ring: Around = { levels, ys: off.has(last) ? null : ys, spot: 0, say: share, tok, now, best: end(1), worst: end(-1), rich: false };
    return {
      animation: false, fit: fitted(ring), grid: { left: LEFT, right: RIGHT, top: 14, bottom: 28 },
      tooltip: { trigger: "axis", formatter: (ps: unknown) => tipHtml(ps, { spot: 0, say: (x) => `Market ${share(x)}`, money: pnl0 }) },
      xAxis: { type: "value", unit: "%", min: "dataMin", max: "dataMax", axisLabel: { formatter: share } },
      yAxis: { type: "value", axisLabel: { formatter: (v: number) => (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(1)}k` : String(v)) } },
      series: [...around(ring), ...steps.flatMap((s, i) => (off.has(i) ? [] : [{ name: s.label, type: "line", z: i ? 3 : 5, data: levels.map((l, k) => [l, s.ys[k]]), lineStyle: { color: tok(STEP_COLORS[i % 4]), width: i === last ? 0 : i ? 1.4 : 2.4 }, itemStyle: { color: tok(i === last ? "--green" : STEP_COLORS[i % 4]) } }]))],
    } as unknown as echarts.EChartsOption;
  }, [levels, steps, now, off, last]);
  const toggle = (i: number) => setOff((o) => { const n = new Set(o); if (n.has(i)) n.delete(i); else n.add(i); return n; });
  const be = crossings(levels, steps[last].ys), got = greeks?.length ? { levels, lines: steps.slice(0, -1).map((s) => greeks.reduce((b, x) => (Math.abs(x.days - s.days) < Math.abs(b.days - s.days) ? x : b))) } : null, on = view.show !== "off", names = steps.map((s, i) => ({ label: s.label, color: STEP_COLORS[i % 4], on: !off.has(i) }));
  const [big, setBig] = useState(false);
  useEffect(() => {
    if (!big) return;
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); setBig(false); } };
    window.addEventListener("keydown", k, true);
    return () => window.removeEventListener("keydown", k, true);
  }, [big]);
  const body = (
    <div className="dk-pay"><div className={`gfill${one && on ? " g1on" : ""}`}>
      <div className="gfill-top"><div className="gpick">{names.map((s, i) => <button key={i} className={`chip ${s.on ? "on" : ""}`} aria-pressed={s.on} style={{ opacity: s.on ? 1 : 0.45, borderColor: `var(${i === last ? "--green" : s.color})` }} onClick={() => toggle(i)} title={s.on ? "Hide this line" : "Show this line"}>{s.label}</button>)}
        <button className="link" onClick={() => setOff(off.size ? new Set() : new Set(steps.map((_, i) => i)))} title="Show or hide every line">{off.size ? "All" : "None"}</button></div><span style={{ marginLeft: "auto" }} /><GreekPick value={view} onChange={setView} />{!big && <button className="btn" title="Open the graph in a large window (Esc closes)" aria-label="Expand" onClick={() => setBig(true)}>⤢</button>}</div>
      <div className="hd-box"><Chart option={option} zoom={zoom} style={{ flex: 1, height: "auto", minHeight: 90 }} /></div>
      {on && (one ? <div className="gk one"><GreekTable rows={rowsOf(view.show, view.weighted, { levels, ys: steps[when].ys }, got?.lines[when] ? { levels, line: got.lines[when] } : null)} say={share} spot={0} margin={null} zoom={zoom} left={LEFT} right={RIGHT} weighted={view.weighted} date={names[when].label} err={got ? null : "No Greeks for these trades."} next={last > 1 ? () => setAt((when + 1) % last) : undefined} /></div>
        : <GreekLines spot={0} say={share} view={view} got={got} err={got ? null : "No Greeks for these trades."} zoom={zoom} names={names} />)}
      <div className="dk-under num"><span title="Where the trades together end at zero, at the first expiry"><i>Breaks even at</i> {be.length ? be.map((x) => share(x)).join(" and ") : "no move shown"}</span>{([["Best", 1, "↑"], ["Worst", -1, "↓"]] as const).map(([w, sign, more]) => { const e = furthest(levels, steps[last].ys, sign); return <span key={w} title={`At the first expiry, with the market at ${share(e.x)}${e.on ? ", and it goes on past the graph" : ""}`}><i>{w}</i> <b className={signClass(e.pnl)}>{pnl0(e.pnl)}{e.on ? ` ${more}` : ""}</b></span>; })}<span className="clip1"><i>Delta: $ for each 1% of the market</i></span></div>
    </div></div>
  );
  if (!big) return body;
  return <><div className="dk-pay" /><div className="overlay" style={{ placeItems: "center", paddingTop: 0 }} onClick={() => setBig(false)}><div className="panel gbig dk-big" onClick={(e) => e.stopPropagation()}><div className="ph"><h3>{title}</h3><button className="btn" onClick={() => setBig(false)}>Close ✕</button></div>{body}</div></div></>;
}

/** Days on and volatility, and what the trade makes at today's price with both. */
export function Sliders({ days, setDays, most, dv, setDv, here, label = "at this price" }: { days: number; setDays: (n: number) => void; most: number; dv: number; setDv: (n: number) => void; here: number | null; label?: string }) {
  return (
    <div className="dk-sl">
      <label>Days on <input type="range" min={0} max={Math.max(1, Math.floor(most))} value={days} onChange={(e) => setDays(+e.target.value)} aria-label="Days on" /><b>{days ? `+${days} day${days > 1 ? "s" : ""}` : "today"}</b></label>
      <label title="Options dearer or cheaper, in points of 30-day volatility. A guide, not a forecast">Volatility <input type="range" min={-10} max={20} value={dv} onChange={(e) => setDv(+e.target.value)} aria-label="Volatility" /><b>{dv ? `${dv > 0 ? "+" : "−"}${Math.abs(dv)} point${Math.abs(dv) > 1 ? "s" : ""}` : "as now"}</b></label>
      {(days > 0 || dv !== 0) && <button className="link" onClick={() => { setDays(0); setDv(0); }}>Back to now</button>}
      <span className="r">{label} <V v={pnl0(here)} why="not priced" className={signClass(here)} /></span>
    </div>
  );
}
