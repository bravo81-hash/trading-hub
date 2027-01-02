// C5: per-trade risk graph (expiry, T+0, T+N) with date / IV / range controls.
import type * as echarts from "echarts";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { Chart } from "../../../ui/Chart";
import { Column, Panel, Pill, SubTabs, Table, Tile, V } from "../../../ui/components";
import { FitChart, FitTable } from "../../../ui/fit";
import { around, crossings as breakevens, fitted, marginAxis, priceText, worstNear, tipHtml, topAxis, type Around } from "../../../ui/riskDraw";
import type { Zoom } from "../../../ui/zoom";
import { useZoom } from "../../../ui/ZoomBits";
import { usePick } from "../../../ui/pickbar";
import { day, greek, money, num, pct, pnl, pnl0, signClass } from "../../../ui/fmt";
import { useHub } from "../../../shell/context";
import { moving, withLive } from "../../../shell/live";
import { useLive } from "../../../shell/useLive";
import { LiveMark } from "../../../ui/LiveBits";
import { CloseToStage } from "./CloseToStage";
import { askFor, guessedOf } from "./greeks";
import { GreekStrip, VegaByExpiry } from "./GreekBits";
import { GreekLines, GreekPick, readAt, useGreekChoice, useGreekLines } from "./GreekLines";
import { GreekTable, useOneLook } from "./GreekTable";
import { rowsOf } from "./oneTable";
import { FollowPick, Head, Knob, SHIFT_TIP, ShiftNote, State, grid, tok, useFollow } from "./common";
import { OddsBar } from "../../plan/Parts";
import { about, leftOut, type Odds } from "../../plan/logic";
import { LIVE_MS, Meta, TradeGraph as TG, TradesResp, acctParam, ok, useRisk } from "./data";
import { colourOf, lost, onTicker, still, tick, type Seen } from "./together";
import { TogetherGraph } from "./TogetherBits";

export const BASIS = { live: "live marks", snapshot: "every leg priced, but not all live (last reading, prior close, delayed or frozen)", full: "last fully priced total", partial: "a leg has no price: counted at its open price" };

type At = { dn: number | null; up: number | null } | null | undefined;
/** How a trade is likely to end (/api/plan/odds): the shares, or why there are none, and the prices its target and stop are reached at today. */
export type Ending = { odds: Odds | null; why: string | null; fired: string | null; target: { usd: number | null; at: At }; stop: { usd: number | null; at: At } };
const ENDS = "Which comes first, from 2,000 simulated paths: the target (green), the date in profit (teal), the date at a loss (amber), or the stop (red). The model's shares at today's volatility, to the nearest 5%, without rolls, adjustments or earnings: not a forecast.";

/** Where the target and the stop would be reached if the price went there today: lines for the graph. */
const lines = (e: Ending | undefined, spot: number): { x: number; label: string; tone: string; top?: boolean }[] =>
  !e ? [] : [["target", "--green"] as const, ["stop", "--red"] as const].flatMap(([id, tone]) => [e[id].at?.dn, e[id].at?.up].filter((x): x is number => ok(x) && Math.abs(x / spot - 1) < 0.5).map((x) => ({ x, label: id, tone, top: id === "stop" })));

/** The target and the stop in dollars, as levels on the graph. */
const goalsOf = (e: Ending | undefined): Goal[] => (!e ? [] : [["target", "--green"] as const, ["stop", "--red"] as const].flatMap(([id, tone]) => (ok(e[id].usd) ? [{ usd: e[id].usd as number, label: id, tone }] : [])));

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
  const [picked, setPicked] = useState<string[]>([]);
  const [follow, setFollow] = useFollow();
  const { data, err } = useRisk<TradesResp>("/api/risk/trades", { days, dv, follow: String(follow), account: acctParam(account) }, refreshTick);
  const ends = useRisk<{ trades: Record<string, Ending> }>("/api/plan/odds", {}, refreshTick).data?.trades ?? {};
  const trades = data?.status === "ok" ? data.trades : null;
  const [on, setOn] = useState<string[]>([]), live = useLive(on);      // the trades on the graph stream (C30)
  const now = useMemo(() => trades?.map((t) => withLive(t, live?.on ? live.trades[t.id] : undefined)) ?? null, [trades, live]);
  const pick = usePick(now, (t) => ({ name: t.trade.name, ticker: t.trade.underlying, strategy: t.trade.strategy, expiries: t.trade.legs.map((l) => l.expiry) }));
  const kept = still(picked, trades ?? []), first = pick.rows?.[0], shown = kept.length ? kept : picked.length === 1 && trades?.some((t) => t.id === picked[0]) ? picked : first ? [first.id] : [];
  const cur = trades?.find((t) => t.id === shown[0]) ?? null, many = shown.length > 1, names = shown.join(",");
  useEffect(() => setOn(names ? names.split(",") : []), [names]);
  const moves = moving(live, shown), lg = useRisk<TG & Meta>(moves && !many && cur ? `/api/risk/trades/${encodeURIComponent(cur.id)}` : null, { days, dv, follow: String(follow), live: "true" }, refreshTick, LIVE_MS);
  const drawn = moves && lg.data?.id === cur?.id && lg.data?.status === "ok" ? lg.data : cur;
  const seen = useRef<Seen>({});
  trades?.forEach((t) => { seen.current[t.id] = { name: t.trade.name, account: t.trade.account }; });
  const gone = trades ? lost(picked, trades, seen.current, account) : [];
  const peers = onTicker(pick.rows ?? [], cur?.trade.underlying), all = peers.length > 1 && peers.every((x) => shown.includes(x));

  const cols: Column<TG>[] = [
    { key: "t", label: "", title: "Tick the trades to see together on one graph (one ticker at a time)", render: (t) => {
      const on = shown.includes(t.id), dead = t.status !== "ok", other = !on && t.trade.underlying !== cur?.trade.underlying;
      return <label className="tog-tick" title={dead ? `No price for it: ${t.why ?? "not priced"}` : on ? (many ? "On the graph. Click to take it off" : "On the graph. Tick more to see them together") : other ? `Show it. ${t.trade.underlying} and ${cur?.trade.underlying} can't share a graph` : "Add it to the graph"} onClick={(e) => e.stopPropagation()}>
        <input type="checkbox" aria-label={`${t.trade.name} on the graph`} checked={on && !dead} disabled={dead} style={many && on ? { accentColor: `var(${colourOf(t.id, trades ?? [])})` } : undefined} onChange={() => setPicked(tick(shown, t.id, trades ?? []))} /></label>; } },
    { key: "n", label: "Trade", sort: (t) => t.trade.name, render: (t) => <b className="tg-n" title={t.trade.name}>{t.trade.name}</b> },
    ...(account === "All" ? [{ key: "a", cls: "spare", label: "Acct", sort: (t: TG) => t.trade.account, render: (t: TG) => t.trade.account }] : []),
    { key: "x", label: "Expiry", title: "The first expiry", sort: (t) => t.trade.first_exp, render: (t) => <V v={day(t.trade.first_exp)} why="no legs" /> },
    { key: "dit", cls: "spare", label: <span className="wide">DIT</span>, title: "Days in the trade", align: "r", sort: (t) => t.trade.dit_now, render: (t) => <span className="wide" title={t.trade.entered ? `Opened ${day(t.trade.entered, true)}` : undefined}><V v={ok(t.trade.dit_now) ? String(t.trade.dit_now) : null} why="ONE has no open date for this trade" /></span> },
    { key: "p", label: "P&L now", align: "r", sort: (t) => t.trade.pnl_now, render: (t) => <V v={pnl0(t.trade.pnl_now)} why="no spot or marks" className={signClass(t.trade.pnl_now)} /> },
    { key: "pc", label: "% margin", align: "r", sort: (t) => t.trade.total_pct, render: (t) => <V v={pct(t.trade.total_pct, true)} why="no ONE margin for this trade" className={signClass(t.trade.total_pct)} /> },
    { key: "d", cls: "spare slim", label: "Delta / 1%", align: "r", sort: (t) => t.greeks?.dollar_delta_1pct, render: (t) => <V v={pnl0(t.greeks?.dollar_delta_1pct)} why="not priced" /> },
    { key: "th", cls: "spare slim", label: "Theta / day", align: "r", sort: (t) => t.greeks?.theta, render: (t) => <V v={pnl(t.greeks?.theta)} why="not priced" className={signClass(t.greeks?.theta)} /> },
    { key: "w", label: "Worst", title: `The worst it gets within ±10%, ${days ? `at T+${days}` : "on the way to expiry"}`, align: "r", sort: (t) => t.worst?.dated.pnl, render: (t) => <V v={pnl0(t.worst?.dated.pnl)} why="not priced" className="dn" /> },
    { key: "o", cls: "spare", label: "Target first", title: ENDS, sort: (t) => ends[t.id]?.odds?.target, render: (t) => <EndsCell e={ends[t.id]} /> },
    { key: "b", label: "", title: "Are its option prices live?", render: (t) => live?.on && live.trades[t.id]?.at && t.trade.basis !== "partial" ? <LiveMark r={live.trades[t.id]} d={live} dot /> : <span title={[BASIS[t.trade.basis], t.trade.quotes?.join(", ")].filter(Boolean).join("\n")} className={t.trade.basis === "live" ? "up" : t.trade.basis === "partial" ? "dn" : "wa"}>●</span> },
  ];

  return (
    <>
      <Panel title="Risk graph per trade" info="Every open ONE trade repriced with Black-Scholes at its legs' own IVs (model); on SPX and RUT those move with the price, as measured, unless you hold them still. T+N is frozen at the trade's first expiry. The graph opens on the whole trade: every strike, the breakevens and what the price can do by expiry. Turn the mouse wheel to zoom, drag to move, double-click to go back."
        right={<><span style={{ display: "inline-flex", gap: 18, alignItems: "center" }}>
          <Knob label="IV shift" tip={SHIFT_TIP} v={dv} set={setDv} min={-10} max={20} fmt={(v) => `${v > 0 ? "+" : ""}${v} pts`} /><ShiftNote s={cur?.vol_shift} /><FollowPick on={follow} set={setFollow} />
        </span><span style={{ marginLeft: "auto" }}><Head m={data} /></span></>}>{null}</Panel>
      <State m={data} err={err} />
      {trades && (
        <div className="tgv" style={grid("minmax(0, 1.42fr) minmax(0, 1fr)")}>
          <Panel title="Open trades" info="Click a trade to draw it alone; the drawer shows its legs. Tick more trades on the same ticker to see them as one graph: at every price the sum of what each makes there. Shares and futures you hold beside them are not in it. Percentages are of ONE's margins added up, over accounts too."
            right={peers.length > 1 ? <button className={`chip clickable ${all ? "on" : ""}`} aria-pressed={all} title={all ? "Back to one trade" : `One graph of the ${peers.length} ${cur!.trade.underlying} trades in this list`} onClick={() => setPicked(all ? [shown[0]] : peers)}>{all ? "Back to one trade" : `All ${peers.length} ${cur!.trade.underlying} together`}</button> : undefined}>
            {pick.bar}
            {gone.length > 0 && <p className="wa clip1 tog-gone" title={gone.map((x) => `${x.name} ${x.why}`).join("\n")}>Off the graph: {gone.map((x) => `${x.name} ${x.why}`).join(", ")}. <button className="link" onClick={() => setPicked(shown)}>OK</button></p>}
            <FitTable columns={cols} rows={pick.rows} empty={pick.on ? "No trade matches the filter." : undefined} rowKey={(t) => t.id} selected={many ? null : cur?.id ?? null}
              onRowClick={(t) => { setPicked([t.id]); openDrawer({ title: t.trade.name, sub: `${t.trade.account} · ${t.trade.underlying} · ${BASIS[t.trade.basis]}`, body: <><CloseToStage t={t} demo={data?.demo} /><Legs t={t} /></> }); }} />
          </Panel>
          {many ? <TogetherGraph ids={shown} days={days} dv={dv} follow={follow} tick={refreshTick} rows={trades} live={moves} /> : cur && drawn && <Graph t={drawn} days={days} marks={lines(ends[cur.id], cur.spot)} goals={goalsOf(ends[cur.id])} foot={ends[cur.id]?.odds ? <OddsBar o={ends[cur.id].odds!} /> : ends[cur.id]?.why ? <p className="muted clip1" style={{ fontSize: 12, marginTop: 6 }} title={ends[cur.id].why!}>How it ends: {ends[cur.id].why}</p> : null} />}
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

/** The $0 line: solid and a step brighter than the dashed grid, so it reads without shouting. */
export const zeroLine = () => ({ lineStyle: { color: tok("--muted"), type: "solid" as const, width: 1.2, opacity: 0.85 }, label: { show: false } });

/** Today first, then the dates on the way; expiry is green where it earns and red where it loses. */
export const STEP_COLORS = ["--text", "--blue", "--violet", "--teal"];
const EXPIRY = "linear-gradient(90deg, var(--red) 50%, var(--green) 50%)";
type Goal = { usd: number; label: string; tone: string };

/** The one-expected-move range, softly shaded: about two times in three the price ends inside it. */
export const band = (spot: number, em: number | null | undefined) => (em ? { markArea: { silent: true, animation: false, itemStyle: { color: tok("--amber"), opacity: 0.07 }, label: { show: false }, data: [[{ xAxis: spot - em }, { xAxis: spot + em }]] as never } } : {});

/** The curves to draw: five from today to the first expiry (T+0 … expiry), or the older three-curve shape. */
function curvesOf(t: TG, days: number): { label: string; ys: number[]; worst: { pnl: number; move: number } }[] {
  if (t.steps?.length) return t.steps;
  return [{ label: "Today", ys: t.today, worst: t.worst.today }, { label: `T+${days}`, ys: t.dated, worst: t.worst.dated },
    { label: "Expiry", ys: t.expiry, worst: t.worst.expiry }];
}

/** `fill`: no panel and no size picker; the chart takes the height its parent leaves (side panels on Index and Stocks). */
export function Graph({ t, days = 0, size0 = "M", compact = false, fill = false, ghost, marks, goals, strikes = true, em, foot, over, parts }: { /** Thin lines of the trades it is the sum of (C29): at expiry, or today when he has hidden expiry. */ parts?: { name: string; colour: string; today: number[]; expiry: number[] }[]; /** Drawn over the plot, with the zoom it stands on: the strikes he can drag in the Modeler. */ over?: (z: Zoom) => ReactNode; t: TG; /** What stands under the figures (how the trade is likely to end). */ foot?: ReactNode; days?: number; size0?: keyof typeof SIZES; compact?: boolean; fill?: boolean;
  /** A second line to compare with, over the same prices (the trade as it is, beside the trade after a roll). */ ghost?: { label: string; levels: number[]; ys: number[] } | null;
  /** Prices worth seeing: strikes and breakevens, as thin upright lines. */ marks?: { x: number; label: string; tone?: string; top?: boolean }[];
  /** Target and stop in dollars, as level lines. */ goals?: Goal[]; /** Off when the strikes are shown another way. */ strikes?: boolean;
  /** One expected move, in points: shaded around the price. */ em?: number | null }) {
  const [size, setSize] = useState<keyof typeof SIZES>(size0);
  const [off, setOff] = useState<Set<string>>(new Set());
  const [big, setBig] = useState(false), [greekOn, setGreek] = useGreekChoice(), can = useMemo(() => !!askFor(t), [t]), [look] = useOneLook(), one = look && can && greekOn.show !== "off", key = `${t.id}|${t.trade?.underlying}`, [on1, setOn1] = useState({ key, i: 0 });
  const { got, err: greekErr, late } = useGreekLines(t, key, can && (big || greekOn.show !== "off")), read = useRef(got);
  read.current = late ? null : got;
  useEffect(() => {
    if (!big) return;
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); setBig(false); } };
    window.addEventListener("keydown", k, true);
    return () => window.removeEventListener("keydown", k, true);
  }, [big]);
  const lines = t.status === "ok" ? curvesOf(t, days) : [];
  const zoom = useZoom(key, t.levels ?? [], t.view, t.spot);
  const ends = useMemo(() => (t.status === "ok" ? extremes(t, t.expiry) : null), [t]), margin = t.trade?.margin && t.trade.margin > 0 ? t.trade.margin : null, busy = !!over;
  const draw = (rich: boolean): echarts.EChartsOption => {
    if (t.status !== "ok" || !ends) return {};
    const last = lines.length - 1, end = (e: End) => ({ pnl: e.pnl, on: e.on, x: t.spot * (1 + e.move) }), right = rich && margin;
    const ring: Around = { levels: t.levels, ys: lines[last] && !off.has(lines[last].label) ? lines[last].ys : null, spot: t.spot, tok, sd: em ?? t.sd, legs: strikes && !busy ? t.trade.legs : [], now: t.trade.pnl_now, best: end(ends.best), worst: end(ends.worst), goals, rich };
    return {
      fit: fitted(ring),
      tooltip: { trigger: "axis", formatter: (ps: unknown) => tipHtml(ps, { spot: t.spot, sd: em ?? t.sd, margin, money: pnl0, more: (x) => readAt(read.current, x) }) },
      grid: { left: 56, right: right ? 50 : 14, top: rich ? 30 : 14, bottom: 28 },
      xAxis: [{ type: "value", min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => num(v) ?? "" } }, ...(rich ? [topAxis(t.spot)] : [])],
      yAxis: [{ type: "value", axisLabel: { formatter: (v: number) => (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(1)}k` : String(v)) } }, ...(right ? [marginAxis(right)] : [])],
      series: [
        ...around(ring),
        ...lines.flatMap((l, i) => (off.has(l.label) ? [] : [{ name: l.label, type: "line" as const, data: t.levels.map((x, k) => [x, l.ys[k]]), z: i ? 3 : 5, lineStyle: { color: tok(STEP_COLORS[i % STEP_COLORS.length]), width: i === last ? 0 : i ? 1.4 : 2.4 }, itemStyle: { color: tok(i === last ? "--green" : STEP_COLORS[i % STEP_COLORS.length]) } }])),
        ...(parts ? parts.map((p) => ({ name: p.name, type: "line" as const, data: t.levels.map((x, k) => [x, (off.has(lines[last]?.label) ? p.today : p.expiry)[k]]), z: 4, showSymbol: false, lineStyle: { color: p.colour, width: 1.6, type: "dashed" as const }, itemStyle: { color: p.colour } })) : []),
        ...(ghost ? [{ name: ghost.label, type: "line" as const, data: ghost.levels.map((x, i) => [x, ghost.ys[i]]), lineStyle: { color: tok("--muted"), width: 1.6, type: "dotted" as const }, itemStyle: { color: tok("--muted") }, z: 1 }] : []),
        ...(marks?.length ? [{ name: "\u200blevels", type: "line" as const, data: [], markLine: { symbol: "none", silent: true, animation: false,
          data: marks.map((m) => ({ xAxis: m.x, lineStyle: { color: tok(m.tone ?? "--violet"), type: "solid" as const, width: 1, opacity: 0.7 },
            label: { formatter: m.label, color: tok(m.tone ?? "--violet"), fontSize: 11, position: (m.top ? "insideEndBottom" : "insideStartTop") as "insideStartTop", rotate: 0, distance: 4 } })) } }] : []),
      ],
    } as unknown as echarts.EChartsOption;
  };
  const drawn = [t, days, off, parts, ghost, marks, goals, em, strikes, busy];
  const option = useMemo(() => draw(!fill), [...drawn, fill]);   // eslint-disable-line react-hooks/exhaustive-deps
  const bigOption = useMemo(() => (big ? draw(true) : {}), [...drawn, big]);   // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = (k: string) => setOff((o) => { const n = new Set(o); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const names = lines.map((l, i) => ({ label: l.label, color: STEP_COLORS[i % STEP_COLORS.length], on: !off.has(l.label) }));
  const dates = Math.max(1, lines.length - 1), when = Math.min(on1.key === key ? on1.i : 0, dates - 1), room = (stack: boolean) => (!fill || stack ? (margin ? 50 : 14) : 14);
  const table = (stack: boolean) => <div className={`gk one ${stack ? "stack" : ""}`}><GreekTable rows={rowsOf(greekOn.show, greekOn.weighted, { levels: t.levels, ys: lines[when]?.ys ?? [] }, got?.lines[when] ? { levels: got.levels, line: got.lines[when] } : null)}
    spot={t.spot} margin={margin} zoom={zoom} left={56} right={room(stack)} weighted={greekOn.weighted} err={greekErr} date={lines[when]?.label ?? ""} late={late} guessed={guessedOf(t.trade.legs)} follow={!!t.follow} next={dates > 1 ? () => setOn1({ key, i: (when + 1) % dates }) : undefined} /></div>;
  const panes = (stack: boolean) => (one ? table(stack) : can && greekOn.show !== "off" ? <GreekLines spot={t.spot} view={greekOn} got={got} err={greekErr} zoom={zoom} names={names} stack={stack} right={room(stack)} late={late} /> : null);
  const under = panes(false), greekPick = can ? <GreekPick value={greekOn} onChange={setGreek} /> : null;
  const strip = t.status === "ok" ? <GreekStrip g={t.greeks} guessed={guessedOf(t.trade.legs)} show={greekOn.show} weighted={greekOn.weighted} on={can ? (id, w) => setGreek({ show: greekOn.show === id && (w == null || w === greekOn.weighted) ? "first" : id, ...(w == null ? {} : { weighted: w }) }) : undefined} /> : null;
  const picker = (
    <div className="gpick">
      {lines.map((l, i) => {
        const on = !off.has(l.label), last = i === lines.length - 1;
        return <button key={l.label} className={`chip ${on ? "on" : ""}`} onClick={() => toggle(l.label)} title={on ? "Hide this line" : "Show this line"}
          style={{ opacity: on ? 1 : 0.45, borderColor: tok(last ? "--green" : STEP_COLORS[i % STEP_COLORS.length]) }}>
          <span style={{ display: "inline-block", width: 10, height: 2, background: last ? EXPIRY : tok(STEP_COLORS[i % STEP_COLORS.length]), marginRight: 6, verticalAlign: "middle" }} />{l.label}</button>;
      })}
      <button className="link" onClick={() => setOff(off.size ? new Set() : new Set(lines.map((l) => l.label)))} title="Show or hide every line">{off.size ? "All" : "None"}</button>
    </div>
  );
  if (t.status !== "ok") return <Panel title={t.id}><State m={null} err={t.why ?? "not priced"} /></Panel>;
  const be = breakevens(t.levels, t.expiry), { best, worst } = ends!;
  const where = (e: End, more: string) => `${e.on ? "" : "at "}${pct(100 * e.move, true)}${e.on ? `, ${more} beyond` : ""}`;
  const tiles = (
    <div className={`tiles${compact ? " compact" : ""}`} style={{ marginTop: 8, ...(compact ? { gridTemplateColumns: "repeat(4, minmax(0, 1fr))" } : {}) }}>
      <Tile label="Breakevens at expiry" value={be.length ? be.map(priceText).join(" · ") : null} why="it never crosses zero"
        sub={be.length ? be.map((b) => pct((100 * (b - t.spot)) / t.spot, true, 1)).join(" · ") : undefined} />
      <Tile label="Best at expiry" value={pnl(best.pnl)} valueClass={signClass(best.pnl)} sub={where(best, "more")} />
      <Tile label="Worst at expiry" value={pnl(worst.pnl)} valueClass={signClass(worst.pnl)} sub={where(worst, "worse")} />
      {(() => { const m = lines[Math.floor((lines.length - 1) / 2)] ?? { label: `T+${days}`, ys: t.dated }, w = worstNear(t.xs, m.ys);
        return <Tile label={`Worst at ${m.label}, market ±10%`} value={w && pnl(w.pnl)} why="not priced" valueClass={signClass(w?.pnl)} sub={w ? where({ pnl: w.pnl, move: t.levels[w.i] / t.spot - 1, on: w.on }, "worse") : undefined} />; })()}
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
        <span><i>Breakevens</i> {be.length ? be.map(priceText).join(" · ") : "none"}</span>
        <span title={`At expiry, ${where(best, "more")}`}><i>Best</i> <b className={signClass(best.pnl)}>{pnl(best.pnl)}{best.on ? " ↑" : ""}</b></span>
        <span title={`At expiry, ${where(worst, "worse")}`}><i>Worst</i> <b className={signClass(worst.pnl)}>{pnl(worst.pnl)}{worst.on ? " ↓" : ""}</b></span>
      </div>
  );
  if (fill) return (
    <div className={`gfill${one ? " g1on" : ""}`}>
      <div className="gfill-top">{picker}<span style={{ marginLeft: "auto" }} />{greekPick}
        <button className="btn" title="Open the graph in a large window (Esc closes)" aria-label="Expand" onClick={() => setBig(true)}>⤢</button></div>
      <div className="hd-box"><Chart option={option} zoom={zoom} style={{ flex: 1, height: "auto", minHeight: 90 }} />{over?.(zoom)}</div>
      {under}
      {strip}
      {line}
      <div className="gfill-tiles">{tiles}</div>
      {big && <Big t={t} under={panes(true)} greekPick={greekPick} zoom={zoom} head={head} picker={picker} option={bigOption} tiles={tiles} strip={strip} close={() => setBig(false)} />}
    </div>
  );
  return (
    <>
      <Panel title={t.trade.name} right={controls}>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>{picker}<span style={{ marginLeft: "auto" }} />{greekPick}</div>
        <FitChart option={option} zoom={zoom} height={SIZES[size]} min={145} />
        {under}
        {one ? null : strip}
        {under ? line : tiles}
        {foot}
      </Panel>
      {big && <Big t={t} under={panes(true)} greekPick={greekPick} zoom={zoom} head={head} picker={picker} option={bigOption} tiles={tiles} strip={strip} close={() => setBig(false)} />}
    </>
  );
}

/** All of it at once: the graph with the Greeks lined up under it, and beside them the figures, the vega by expiry and the options. */
function Big({ t, under, greekPick, zoom, head, picker, option, tiles, strip, close }: { under: ReactNode; greekPick: ReactNode; t: TG; zoom: Zoom; head: ReactNode; picker: ReactNode; option: echarts.EChartsOption; tiles: ReactNode; strip: ReactNode; close: () => void }) {
  return (
    <div className="overlay" style={{ placeItems: "center", paddingTop: 0 }} onClick={close}>
      <div className="panel gbig" onClick={(e) => e.stopPropagation()}>
        <div className="ph"><h3>{t.trade.name}</h3>{head}<button className="btn" onClick={close}>Close ✕</button></div>
        <div className="gbig-main">
          <div style={{ display: "flex", gap: 6, alignItems: "center" }}>{picker}<span style={{ marginLeft: "auto" }} />{greekPick}</div>
          <Chart option={option} zoom={zoom} style={{ flex: "3 1 0", height: "auto", minHeight: 200 }} />
          {under}
        </div>
        <div className="gbig-side">
          {tiles}
          {strip && <><h4>Greeks at {num(t.spot, t.spot < 1000 ? 2 : 0)}</h4>{strip}</>}
          {t.greeks.by_expiry && <><h4>Where the vega sits</h4><VegaByExpiry rows={t.greeks.by_expiry} max={5} /></>}
          <BigLegs legs={t.trade.legs} />
        </div>
      </div>
    </div>
  );
}

const LEG_H = 20;   // pixels: one option in the list below
/** The options, as many as there is room for under the figures; the rest a page on. */
function BigLegs({ legs }: { legs: TG["trade"]["legs"] }) {
  const el = useRef<HTMLDivElement>(null), [n, setN] = useState(4), [at, setAt] = useState(0);
  useEffect(() => {
    if (!el.current) return;
    const ro = new ResizeObserver(([e]) => setN(Math.max(1, Math.floor(e.contentRect.height / LEG_H))));
    ro.observe(el.current);
    return () => ro.disconnect();
  }, []);
  const from = at < legs.length ? at : 0, more = legs.length > n;
  return (
    <>
      <h4 className="gbig-lh">Options{more && <span className="num"><button className="btn" disabled={!from} onClick={() => setAt(Math.max(0, from - n))} aria-label="Previous options">‹</button>{from + 1}–{Math.min(legs.length, from + n)} of {legs.length}<button className="btn" disabled={from + n >= legs.length} onClick={() => setAt(from + n)} aria-label="Next options">›</button></span>}</h4>
      <div ref={el} className="gbig-lb"><table className="gbig-legs num"><tbody>{legs.slice(from, from + n).map((l, i) => <tr key={i} style={{ height: LEG_H }}><td className={signClass(l.qty)}>{num(l.qty, 0, true)}</td><td>{num(l.strike, l.strike % 1 ? 1 : 0)}{l.right}</td><td>{day(l.expiry)?.replace(/^\w+\s/, "")}</td><td title="Implied volatility">{pct(100 * l.vol)}</td></tr>)}</tbody></table></div>
    </>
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
