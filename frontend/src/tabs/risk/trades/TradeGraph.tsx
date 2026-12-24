// C5: per-trade risk graph (expiry, T+0, T+N) with date / IV / range controls.
import type * as echarts from "echarts";
import { ReactNode, useEffect, useMemo, useState } from "react";
import { Chart } from "../../../ui/Chart";
import { Column, Panel, Pill, SubTabs, Table, Tile, V } from "../../../ui/components";
import { FitChart, FitTable } from "../../../ui/fit";
import type { Zoom } from "../../../ui/zoom";
import { useZoom } from "../../../ui/ZoomBits";
import { usePick } from "../../../ui/pickbar";
import { day, greek, money, num, pct, pnl, pnl0, signClass } from "../../../ui/fmt";
import { useHub } from "../../../shell/context";
import { CloseToStage } from "./CloseToStage";
import { askFor } from "./greeks";
import { GreekLines, GreekPick, useGreekChoice } from "./GreekLines";
import { Head, Knob, SHIFT_TIP, ShiftNote, State, grid, tok } from "./common";
import { OddsBar } from "../../plan/Parts";
import { about, leftOut, type Odds } from "../../plan/logic";
import { TradeGraph as TG, TradesResp, acctParam, ok, useRisk } from "./data";

/** Underlying levels where a curve crosses zero (linear between grid points). */
function breakevens(levels: number[], ys: number[]): number[] {
  const out: number[] = [];
  for (let i = 1; i < ys.length; i++) {
    if ((ys[i - 1] < 0) !== (ys[i] < 0)) out.push(levels[i - 1] + (levels[i] - levels[i - 1]) * (-ys[i - 1]) / (ys[i] - ys[i - 1]));
  }
  return out;
}

export const BASIS = { live: "live marks", snapshot: "every leg priced, but not all live (prior close, delayed or frozen)", full: "last fully priced total", partial: "a leg has no price: counted at its open price" };

type At = { dn: number | null; up: number | null } | null | undefined;
/** How a trade is likely to end (/api/plan/odds): the shares, or why there are none, and the prices its target and stop are reached at today. */
export type Ending = { odds: Odds | null; why: string | null; fired: string | null; target: { usd: number | null; at: At }; stop: { usd: number | null; at: At } };
const ENDS = "Which comes first, from 2,000 simulated paths: the target (green), the date in profit (teal), the date at a loss (amber), or the stop (red). The model's shares at today's volatility, to the nearest 5%, without rolls, adjustments or earnings: not a forecast.";

/** Where the target and the stop would be reached if the price went there today: lines for the graph. */
const lines = (e: Ending | undefined, spot: number): { x: number; label: string; tone: string; top?: boolean }[] =>
  !e ? [] : [["target", "--green"] as const, ["stop", "--red"] as const].flatMap(([id, tone]) => [e[id].at?.dn, e[id].at?.up].filter((x): x is number => ok(x) && Math.abs(x / spot - 1) < 0.5).map((x) => ({ x, label: id, tone, top: id === "stop" })));

function EndsCell({ e }: { e: Ending | undefined }) {
  if (!e?.odds) return <span className="muted" title={e?.why ?? "loading"}>{e?.fired ? "reached" : "—"}</span>;
  const o = e.odds;
  return <span className="ends-c num" title={[`Target first ${about(o.target)}`, `Date, in profit ${about(o.time_win)}`, `Date, at a loss ${about(o.time_loss)}`, `Stop first ${about(o.stop)}`, leftOut(o)].filter(Boolean).join("\n")}><b className={o.target == null ? "muted" : ""}>{about(o.target)}</b>
    <span>{([[o.target, "--green"], [o.time_win, "--teal"], [o.time_loss, "--amber"], [o.stop, "--red"]] as const).map(([v, c]) => <i key={c} style={{ width: `${100 * (v ?? 0)}%`, background: `var(${c})` }} />)}</span></span>;
}

export default function TradeGraphView() {
  const { account, refreshTick, openDrawer } = useHub();
  const [days, setDays] = useState(7);
  const [dv, setDv] = useState(0);
  const [sel, setSel] = useState<string | null>(null);
  const { data, err } = useRisk<TradesResp>("/api/risk/trades", { days, dv, account: acctParam(account) }, refreshTick);
  const ends = useRisk<{ trades: Record<string, Ending> }>("/api/plan/odds", {}, refreshTick).data?.trades ?? {};
  const trades = data?.status === "ok" ? data.trades : null;
  const pick = usePick(trades, (t) => ({ name: t.trade.name, ticker: t.trade.underlying, strategy: t.trade.strategy, expiries: t.trade.legs.map((l) => l.expiry) }));
  const cur = trades?.find((t) => t.id === sel) ?? pick.rows?.[0] ?? null;

  const cols: Column<TG>[] = [
    { key: "n", label: "Trade", sort: (t) => t.trade.name, render: (t) => <b className="tg-n" title={t.trade.name}>{t.trade.name}</b> },
    ...(account === "All" ? [{ key: "a", label: "Acct", sort: (t: TG) => t.trade.account, render: (t: TG) => t.trade.account }] : []),
    { key: "x", label: "Expiry", title: "The first expiry", sort: (t) => t.trade.first_exp, render: (t) => <V v={day(t.trade.first_exp)} why="no legs" /> },
    { key: "dit", label: <span className="wide">DIT</span>, title: "Days in the trade", align: "r", sort: (t) => t.trade.dit_now, render: (t) => <span className="wide" title={t.trade.entered ? `Opened ${day(t.trade.entered, true)}` : undefined}><V v={ok(t.trade.dit_now) ? String(t.trade.dit_now) : null} why="ONE has no open date for this trade" /></span> },
    { key: "p", label: "P&L now", align: "r", sort: (t) => t.trade.pnl_now, render: (t) => <V v={pnl0(t.trade.pnl_now)} why="no spot or marks" className={signClass(t.trade.pnl_now)} /> },
    { key: "pc", label: "% margin", align: "r", sort: (t) => t.trade.total_pct, render: (t) => <V v={pct(t.trade.total_pct, true)} why="no ONE margin for this trade" className={signClass(t.trade.total_pct)} /> },
    { key: "d", label: "Delta / 1%", align: "r", sort: (t) => t.greeks?.dollar_delta_1pct, render: (t) => <V v={pnl0(t.greeks?.dollar_delta_1pct)} why="not priced" /> },
    { key: "th", label: "Theta / day", align: "r", sort: (t) => t.greeks?.theta, render: (t) => <V v={pnl(t.greeks?.theta)} why="not priced" className={signClass(t.greeks?.theta)} /> },
    { key: "w", label: "Worst", title: `The worst it gets within ±10%, ${days ? `at T+${days}` : "on the way to expiry"}`, align: "r", sort: (t) => t.worst?.dated.pnl, render: (t) => <V v={pnl0(t.worst?.dated.pnl)} why="not priced" className="dn" /> },
    { key: "o", label: "Target first", title: ENDS, sort: (t) => ends[t.id]?.odds?.target, render: (t) => <EndsCell e={ends[t.id]} /> },
    { key: "b", label: "", title: "Are its option prices live?", render: (t) => <span title={[BASIS[t.trade.basis], t.trade.quotes?.join(", ")].filter(Boolean).join("\n")} className={t.trade.basis === "live" ? "up" : t.trade.basis === "partial" ? "dn" : "wa"}>●</span> },
  ];

  return (
    <>
      <Panel title="Risk graph per trade" info="Every open ONE trade repriced with Black-Scholes at its legs' own IVs (model). T+N is frozen at the trade's first expiry. The graph opens on the whole trade: every strike, the breakevens and what the price can do by expiry. Turn the mouse wheel to zoom, drag to move, double-click to go back."
        right={<><span style={{ display: "inline-flex", gap: 18, alignItems: "center" }}>
          <Knob label="IV shift" tip={SHIFT_TIP} v={dv} set={setDv} min={-10} max={20} fmt={(v) => `${v > 0 ? "+" : ""}${v} pts`} /><ShiftNote s={cur?.vol_shift} />
        </span><span style={{ marginLeft: "auto" }}><Head m={data} /></span></>}>{null}</Panel>
      <State m={data} err={err} />
      {trades && (
        <div className="tgv" style={grid("minmax(0, 1.42fr) minmax(0, 1fr)")}>
          <Panel title="Open trades" info="Click a trade to draw it; the ⓘ drawer shows its legs.">
            {pick.bar}
            <FitTable columns={cols} rows={pick.rows} empty={pick.on ? "No trade matches the filter." : undefined} rowKey={(t) => t.id} selected={cur?.id ?? null}
              onRowClick={(t) => { setSel(t.id); openDrawer({ title: t.trade.name, sub: `${t.trade.account} · ${t.trade.underlying} · ${BASIS[t.trade.basis]}`, body: <><CloseToStage t={t} demo={data?.demo} /><Legs t={t} /></> }); }} />
          </Panel>
          {cur && <Graph t={cur} days={days} marks={lines(ends[cur.id], cur.spot)} foot={ends[cur.id]?.odds ? <OddsBar o={ends[cur.id].odds!} /> : ends[cur.id]?.why ? <p className="muted clip1" style={{ fontSize: 12, marginTop: 6 }} title={ends[cur.id].why!}>How it ends: {ends[cur.id].why}</p> : null} />}
        </div>
      )}
    </>
  );
}

/** The best and worst of a curve on the graph as it opens, the move it is reached at, and whether it goes on past the edge. */
export function extremes(t: TG, ys: number[]): { best: End; worst: End } {
  const [lo, hi] = t.view ?? [t.levels[0], t.levels[t.levels.length - 1]], idx = t.levels.flatMap((x, i) => (x >= lo - 1e-6 && x <= hi + 1e-6 ? [i] : [])), n = ys.length - 1;
  const end = (sign: 1 | -1): End => {
    const i = idx.reduce((b, k) => (sign * ys[k] > sign * ys[b] ? k : b), idx[0]), v = ys[i], more = sign * (i === idx[0] ? ys[0] - v : i === idx[idx.length - 1] ? ys[n] - v : 0);
    return { pnl: v, move: t.levels[i] / t.spot - 1, on: more > Math.max(1, 0.02 * Math.abs(v)) };
  };
  return { best: end(1), worst: end(-1) };
}
type End = { pnl: number; move: number; on: boolean };

const SIZES = { S: 220, M: 300, L: 460 } as const;

/** Axis tooltip: the underlying level, its % distance from spot, then each curve's P&L. */
function tip(spot: number) {
  return (ps: unknown) => {
    const arr = (Array.isArray(ps) ? ps : [ps]) as { value: [number, number]; marker: string; seriesName: string }[];
    if (!arr.length) return "";
    const lv = arr[0].value[0];
    const d = spot ? (100 * (lv - spot)) / spot : null;
    const head = `<b>${num(lv, 2)}</b> <span style="opacity:.75">${d == null ? "" : `${d >= 0 ? "+" : "−"}${Math.abs(d).toFixed(2)}% from spot`}</span>`;
    return [head, ...arr.map((p) => `${p.marker} ${p.seriesName} <b style="float:right;margin-left:14px">${pnl(p.value[1]) ?? "—"}</b>`)].join("<br/>");
  };
}

/** The $0 line: solid and a step brighter than the dashed grid, so it reads without shouting. */
export const zeroLine = () => ({ lineStyle: { color: tok("--muted"), type: "solid" as const, width: 1.2, opacity: 0.85 }, label: { show: false } });

const STEP_COLORS = ["--teal", "--blue", "--violet", "--amber", "--dim"];

/** The one-expected-move range, softly shaded: about two times in three the price ends inside it. */
export const band = (spot: number, em: number | null | undefined) => (em ? { markArea: { silent: true, animation: false, itemStyle: { color: tok("--amber"), opacity: 0.07 }, label: { show: false }, data: [[{ xAxis: spot - em }, { xAxis: spot + em }]] as never } } : {});

/** The curves to draw: five from today to the first expiry (T+0 … expiry), or the older three-curve shape. */
function curvesOf(t: TG, days: number): { label: string; ys: number[]; worst: { pnl: number; move: number } }[] {
  if (t.steps?.length) return t.steps;
  return [{ label: "Today", ys: t.today, worst: t.worst.today }, { label: `T+${days}`, ys: t.dated, worst: t.worst.dated },
    { label: "Expiry", ys: t.expiry, worst: t.worst.expiry }];
}

/** `fill`: no panel and no size picker; the chart takes the height its parent leaves (side panels on Index and Stocks). */
export function Graph({ t, days = 0, size0 = "M", compact = false, fill = false, ghost, marks, em, foot, over }: { /** Drawn over the plot, with the zoom it stands on: the strikes he can drag in the Modeler. */ over?: (z: Zoom) => ReactNode; t: TG; /** What stands under the figures (how the trade is likely to end). */ foot?: ReactNode; days?: number; size0?: keyof typeof SIZES; compact?: boolean; fill?: boolean;
  /** A second line to compare with, over the same prices (the trade as it is, beside the trade after a roll). */ ghost?: { label: string; levels: number[]; ys: number[] } | null;
  /** Prices worth seeing: strikes and breakevens, as thin upright lines. */ marks?: { x: number; label: string; tone?: string; top?: boolean }[];
  /** One expected move, in points: shaded around the price. */ em?: number | null }) {
  const [size, setSize] = useState<keyof typeof SIZES>(size0);
  const [off, setOff] = useState<Set<string>>(new Set());
  const [big, setBig] = useState(false), [greekOn, setGreek] = useGreekChoice(), can = useMemo(() => !!askFor(t), [t]);
  useEffect(() => {
    if (!big) return;
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); setBig(false); } };
    window.addEventListener("keydown", k, true);
    return () => window.removeEventListener("keydown", k, true);
  }, [big]);
  const lines = t.status === "ok" ? curvesOf(t, days) : [];
  const zoom = useZoom(`${t.id}|${t.trade?.underlying}`, t.levels ?? [], t.view, t.spot);
  const option = useMemo<echarts.EChartsOption>(() => {
    if (t.status !== "ok") return {};
    const pts = (ys: number[]) => t.levels.map((x, i) => [x, ys[i]]);
    const shown = lines.map((l, i) => ({ l, i })).filter(({ l }) => !off.has(l.label));
    const color = (i: number, last: boolean) => tok(last ? "--dim" : STEP_COLORS[i % (STEP_COLORS.length - 1)]);
    return {
      tooltip: { trigger: "axis", formatter: tip(t.spot) },
      grid: { left: 56, right: 14, top: 14, bottom: 28 },
      xAxis: { type: "value", min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => num(v) ?? "" },
        axisPointer: { label: { formatter: (p) => { const v = Number(p.value); return `${num(v) ?? ""} (${t.spot ? `${v >= t.spot ? "+" : "−"}${Math.abs((100 * (v - t.spot)) / t.spot).toFixed(1)}%` : "—"})`; } } } },
      yAxis: { type: "value", axisLabel: { formatter: (v: number) => (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(1)}k` : String(v)) } },
      series: [
        ...shown.map(({ l, i }) => {
          const last = i === lines.length - 1;
          return { name: l.label, type: "line" as const, data: pts(l.ys), lineStyle: { color: color(i, last), width: i === 0 ? 2.2 : 1.6, type: last ? ("dashed" as const) : ("solid" as const) },
            itemStyle: { color: color(i, last) } };
        }),
        ...(ghost ? [{ name: ghost.label, type: "line" as const, data: ghost.levels.map((x, i) => [x, ghost.ys[i]]), lineStyle: { color: tok("--muted"), width: 1.6, type: "dotted" as const }, itemStyle: { color: tok("--muted") }, z: 1 }] : []),
        ...(marks?.length ? [{ name: "levels", type: "line" as const, data: [], markLine: { symbol: "none", silent: true, animation: false,
          data: marks.map((m) => ({ xAxis: m.x, lineStyle: { color: tok(m.tone ?? "--violet"), type: "solid" as const, width: 1, opacity: 0.7 },
            label: { formatter: m.label, color: tok(m.tone ?? "--violet"), fontSize: 11, position: (m.top ? "insideEndBottom" : "insideStartTop") as "insideStartTop", rotate: 0, distance: 4 } })) } }] : []),
        { name: "spot", type: "line" as const, data: [], ...band(t.spot, em), markLine: { symbol: "none", silent: true, lineStyle: { color: tok("--amber"), type: "dotted" as const }, label: { formatter: "spot", color: tok("--amber") },
          data: [{ xAxis: t.spot }, { yAxis: 0, ...zeroLine() }] },
          markPoint: { symbol: "circle", symbolSize: 8, itemStyle: { color: tok("--amber") }, label: { show: false }, data: t.trade.pnl_now != null ? [{ name: "now", coord: [t.spot, t.trade.pnl_now] }] : [] } },
      ],
    };
  }, [t, days, off, ghost, marks, em]);
  const toggle = (k: string) => setOff((o) => { const n = new Set(o); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const names = lines.map((l, i) => ({ label: l.label, color: i === lines.length - 1 ? "--dim" : STEP_COLORS[i % (STEP_COLORS.length - 1)], on: !off.has(l.label) }));
  const under = can && greekOn !== "off" ? <GreekLines t={t} show={greekOn} zoom={zoom} names={names} /> : null, greekPick = can ? <GreekPick value={greekOn} onChange={setGreek} /> : null;
  const picker = (
    <div className="gpick">
      {lines.map((l, i) => {
        const on = !off.has(l.label), last = i === lines.length - 1;
        return <button key={l.label} className={`chip ${on ? "on" : ""}`} onClick={() => toggle(l.label)} title={on ? "Hide this line" : "Show this line"}
          style={{ opacity: on ? 1 : 0.45, borderColor: tok(last ? "--dim" : STEP_COLORS[i % (STEP_COLORS.length - 1)]) }}>
          <span style={{ display: "inline-block", width: 10, height: 2, background: tok(last ? "--dim" : STEP_COLORS[i % (STEP_COLORS.length - 1)]), marginRight: 6, verticalAlign: "middle" }} />{l.label}</button>;
      })}
      <button className="link" onClick={() => setOff(off.size ? new Set() : new Set(lines.map((l) => l.label)))} title="Show or hide every line">{off.size ? "All" : "None"}</button>
    </div>
  );
  if (t.status !== "ok") return <Panel title={t.id}><State m={null} err={t.why ?? "not priced"} /></Panel>;
  const be = breakevens(t.levels, t.expiry), { best, worst } = extremes(t, t.expiry);
  const where = (e: End, more: string) => `${e.on ? "" : "at "}${pct(100 * e.move, true)}${e.on ? `, ${more} beyond` : ""}`;
  const tiles = (
    <div className={`tiles${compact ? " compact" : ""}`} style={{ marginTop: 8, ...(compact ? { gridTemplateColumns: "repeat(3, minmax(0, 1fr))" } : {}) }}>
      <Tile label="Breakevens at expiry" value={be.length ? be.map((b) => num(b)).join(" · ") : null} why="it never crosses zero"
        sub={be.length ? be.map((b) => pct((100 * (b - t.spot)) / t.spot, true, 1)).join(" · ") : undefined} />
      <Tile label="Best at expiry" value={pnl(best.pnl)} valueClass={signClass(best.pnl)} sub={where(best, "more")} />
      <Tile label="Worst at expiry" value={pnl(worst.pnl)} valueClass={signClass(worst.pnl)} sub={where(worst, "worse")} />
      {(() => { const m = lines[Math.floor((lines.length - 1) / 2)] ?? { label: `T+${days}`, ys: t.dated }, w = extremes(t, m.ys).worst;
        return <Tile label={`Worst at ${m.label}`} value={pnl(w.pnl)} valueClass={signClass(w.pnl)} sub={where(w, "worse")} />; })()}
      <Tile label="Delta / Gamma" value={`${greek(t.greeks.delta)} / ${greek(t.greeks.gamma)}`} sub="$ per point" />
      <Tile label="Vega / pt" value={pnl(t.greeks.vega)} valueClass={signClass(t.greeks.vega)} sub={`theta ${pnl(t.greeks.theta)} / day`} />
    </div>
  );
  const head = <span className="muted">{t.trade.underlying} {num(t.spot, 2)} · first expiry {day(t.trade.first_exp)}</span>;
  const controls = (
    <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
      {head}
      <SubTabs items={(["S", "M", "L"] as const).map((id) => ({ id, label: id }))} value={size} onChange={setSize} />
      <button className="btn" title="Open the graph in a large window (Esc closes)" onClick={() => setBig(true)}>⤢ Expand</button>
    </span>
  );
  const line = (
      <div className="gfill-line num">
        <span><i>Breakevens</i> {be.length ? be.map((b) => num(b)).join(" · ") : "none"}</span>
        <span title={`At expiry, ${where(best, "more")}`}><i>Best</i> <b className={signClass(best.pnl)}>{pnl(best.pnl)}{best.on ? " ↑" : ""}</b></span>
        <span title={`At expiry, ${where(worst, "worse")}`}><i>Worst</i> <b className={signClass(worst.pnl)}>{pnl(worst.pnl)}{worst.on ? " ↓" : ""}</b></span>
        <span><i>Θ/day</i> <b className={signClass(t.greeks.theta)}>{pnl(t.greeks.theta)}</b></span>
        <span><i>Vega</i> <b className={signClass(t.greeks.vega)}>{pnl(t.greeks.vega)}</b></span>
      </div>
  );
  if (fill) return (
    <div className="gfill">
      <div className="gfill-top">{picker}<span style={{ marginLeft: "auto" }} />{greekPick}
        <button className="btn" title="Open the graph in a large window (Esc closes)" aria-label="Expand" onClick={() => setBig(true)}>⤢</button></div>
      <div className="hd-box"><Chart option={option} zoom={zoom} style={{ flex: 1, height: "auto", minHeight: 90 }} />{over?.(zoom)}</div>
      {under}
      {line}
      <div className="gfill-tiles">{tiles}</div>
      {big && <Big t={t} under={under} greekPick={greekPick} zoom={zoom} head={head} picker={picker} option={option} tiles={tiles} close={() => setBig(false)} />}
    </div>
  );
  return (
    <>
      <Panel title={t.trade.name} right={controls}>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>{picker}<span style={{ marginLeft: "auto" }} />{greekPick}</div>
        <FitChart option={option} zoom={zoom} height={SIZES[size]} min={145} />
        {under}
        {under ? line : tiles}
        {foot}
      </Panel>
      {big && <Big t={t} under={under} greekPick={greekPick} zoom={zoom} head={head} picker={picker} option={option} tiles={tiles} close={() => setBig(false)} />}
    </>
  );
}

function Big({ t, under, greekPick, zoom, head, picker, option, tiles, close }: { under: ReactNode; greekPick: ReactNode; t: TG; zoom: Zoom; head: ReactNode; picker: ReactNode; option: echarts.EChartsOption; tiles: ReactNode; close: () => void }) {
  return (
    <div className="overlay" style={{ placeItems: "center", paddingTop: 0 }} onClick={close}>
      <div className="panel" style={{ width: "92vw", height: "88vh", display: "flex", flexDirection: "column", gap: 8 }} onClick={(e) => e.stopPropagation()}>
        <div className="ph"><h3>{t.trade.name}</h3>{head}{greekPick}<button className="btn" onClick={close}>Close ✕</button></div>
        {picker}
        <Chart option={option} zoom={zoom} style={{ flex: 1, height: "auto", minHeight: 240 }} />
        {under}
        {tiles}
      </div>
    </div>
  );
}

export function Legs({ t }: { t: TG }) {
  const cols: Column<TG["trade"]["legs"][number]>[] = [
    { key: "q", label: "Qty", align: "r", render: (l) => num(l.qty, 0, true) },
    { key: "k", label: "Strike", align: "r", render: (l) => `${num(l.strike)}${l.right}` },
    { key: "e", label: "Expiry", render: (l) => <span title={l.am_settled ? "AM-settled: expires at the 09:30 ET open" : "PM-settled"}>{day(l.expiry)}{l.am_settled ? " AM" : ""}</span> },
    { key: "o", label: "Open", align: "r", render: (l) => <V v={num(l.open_price, 2)} why="ONE has no open price" /> },
    { key: "m", label: "Mid", align: "r", render: (l) => <V v={num(l.mid, 2)} why="TWS gave no mid for this leg" /> },
    { key: "v", label: "IV", align: "r", render: (l) => <span title={`source: ${l.iv_src}`}>{pct(100 * l.vol)}{l.iv_src !== "TWS" ? " *" : ""}</span> },
  ];
  const m = t.trade.margin;
  return (
    <>
      <div className="tiles">
        <Tile label="ONE margin" value={money(m)} why="ONE report has no margin column" />
        <Tile label="Days in trade" value={ok(t.trade.dit_now) ? String(t.trade.dit_now) : null} why="no open time" sub={[day(t.trade.entered, true) ? `entered ${day(t.trade.entered, true)} (ET)` : null, ok(t.trade.entry_dte) ? `at ${t.trade.entry_dte} DTE` : null].filter(Boolean).join(" ") || undefined} />
      </div>
      <Table columns={cols} rows={t.trade.legs} rowKey={(l) => `${l.strike}${l.right}${l.expiry}`} />
      <p className="note">* IV not from TWS: the expiry's average IV, else 20%. Values are model-priced, not live.</p>
    </>
  );
}
