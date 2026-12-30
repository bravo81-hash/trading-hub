// One open trade on the phone (24 Dec 2026): its whole plan and how it tends to end, its risk graph, what happened to it, why it is up or
// down, and the changes worth comparing. View only: the PC works it all out, and only the PC sends orders.
import { useMemo, useState } from "react";
import { MoneyLine, OddsBar, sh, Timeline, px } from "../tabs/plan/Parts";
import { ICON, TONE, type Plan, type Slim } from "../tabs/plan/logic";
import { edgeText, finding, gaveBack, rail, upDays, type RangeRow } from "../tabs/story/range";
import { fall, legText, PARTS, plain, STEP_ICON, STEP_TONE, type Leg, type Split, type Step } from "../tabs/story/logic";
import type { Greeks } from "../tabs/risk/trades/data";
import { GreekStrip } from "../tabs/risk/trades/GreekBits";
import { greekName, greekText, guessedOf, lineKey, perOf, type GreekId } from "../tabs/risk/trades/greeks";
import { GreekTable, OneButton, useOneLook } from "../tabs/risk/trades/GreekTable";
import { COL_PHONE, rowsOf } from "../tabs/risk/trades/oneTable";
import { around, fitted, tipHtml, type Around } from "../ui/riskDraw";
import type { Zoom } from "../ui/zoom";
import { useZoom } from "../ui/ZoomBits";
import { day, greek, money, num, pct, pnl, pnl0, signClass } from "../ui/fmt";
import { OwnAlerts, ownOf } from "./OwnAlerts";
import { emptyText, et } from "./asof";
import { Chart, css } from "./chart";
import type { J } from "./data";
import { ago, arr, isNum, lots, obj } from "./h";
import { detail, words, type Order } from "../tabs/risk/trades/exits";
import { Chip, MISSING, Paged, Pills, Stat } from "./ui";

const STEP_COLORS = ["--text", "--blue", "--violet", "--teal"];   // as on the PC; expiry is green where it earns, red where it loses
const k = (v: number) => (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(Math.abs(v) >= 10000 ? 0 : 1)}k` : String(Math.round(v)));
const zero = () => ({ yAxis: 0, lineStyle: { color: css("--dim"), type: "solid" as const, width: 1 } });

/** Today's Greek over the price, lined up with the graph above it. */
function GreekPane({ t, id, weighted, zoom }: { t: J; id: GreekId; weighted: boolean; zoom: Zoom }) {
  const d = t.greek_lines, line = lineKey(id, weighted);
  const option = useMemo(() => {
    const pts = (key: string) => arr(d?.levels).map((x: number, i: number) => [x, d[key]?.[i]]);
    return { animation: false, grid: { left: 48, right: 18, top: 16, bottom: 0 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => greekText(v) }, xAxis: { type: "value", axisLabel: { show: false } }, yAxis: { type: "value", splitNumber: 2, axisLabel: { formatter: greekText } },
      series: [{ name: `${greekName(id, weighted)} today`, type: "line", data: pts(line), lineStyle: { color: css("--text"), width: 2 }, itemStyle: { color: css("--text") },
        markLine: { symbol: "none", silent: true, label: { show: false }, data: [zero(), ...(isNum(t.spot) ? [{ xAxis: t.spot, lineStyle: { color: css("--amber"), type: "dotted" } }] : [])] } },
        ...(line === "wvega" ? [{ name: "Not weighted", type: "line", data: pts("vega"), lineStyle: { color: css("--muted"), width: 1.2, type: "dotted" }, itemStyle: { color: css("--muted") } }] : [])] };
  }, [d, id, weighted, t.spot]);   // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="rg-greek"><b>{greekName(id, weighted)} <i>{perOf(id, weighted)}</i></b><Chart option={option} zoom={zoom} bare /></div>;
}

export function RiskGraph({ t }: { t: J }) {
  const steps = arr(t.steps), [greek, setGreek] = useState<{ id: GreekId; weighted: boolean }>({ id: "vega", weighted: true }), [look, setLook] = useOneLook(), [second, setSecond] = useState(false), one = look && !!t.greek_lines;
  const [on, setOn] = useState<Set<string>>(() => new Set(steps.map((s) => s.label)));
  const xs: number[] = arr(t.levels).length ? t.levels : arr(t.xs).map((x: number) => (t.spot ?? 1) * (1 + x));
  const zoom = useZoom(String(t.id), xs, t.view, isNum(t.spot) ? t.spot : undefined);
  const option = useMemo(() => {
    const end = steps[steps.length - 1], margin = isNum(t.margin) && t.margin > 0 ? t.margin : null, o = obj(t.odds);
    const goals = ([["target", "--green"], ["stop", "--red"]] as const).flatMap(([id, tone]) => (isNum(obj(o[id]).usd) ? [{ usd: obj(o[id]).usd, label: id, tone }] : []));
    const ring: Around | null = isNum(t.spot) ? { levels: xs, ys: end && on.has(end.label) && arr(end.ys).every(isNum) ? end.ys : null, spot: t.spot, tok: css, sd: t.sd, legs: arr(t.legs), now: isNum(t.pnl_now) ? t.pnl_now : null, goals, rich: false } : null;
    return {
      ...(ring ? { fit: fitted(ring) } : {}),
      grid: { left: 48, right: 18, top: 10, bottom: 24 },
      tooltip: { trigger: "axis", formatter: (ps: unknown) => tipHtml(ps, { spot: t.spot, sd: t.sd, margin, money: pnl0 }) },
      xAxis: { type: "value", min: Math.min(...xs), max: Math.max(...xs), axisLabel: { formatter: (x: number) => num(x) } },
      yAxis: { type: "value", axisLabel: { formatter: (x: number) => (Math.abs(x) >= 1000 ? `${(x / 1000).toFixed(1)}k` : String(x)) } },
      series: [
        ...(ring ? around(ring) : []),
        ...steps.flatMap((s, i) => (on.has(s.label) ? [{ name: s.label, type: "line", z: i ? 3 : 5, data: xs.map((x, j) => [x, arr(s.ys)[j]]), lineStyle: { width: i === steps.length - 1 ? 0 : i ? 1.4 : 2.4, color: css(STEP_COLORS[i % 4]) }, itemStyle: { color: css(i === steps.length - 1 ? "--green" : STEP_COLORS[i % 4]) } }] : [])),
      ],
    };
  }, [t, on, xs, steps]);
  if (!steps.length) return <div className="pempty">No risk graph from the PC for this trade.</div>;
  const all = steps.map((s) => s.label);
  return (
    <div className="rg">
      <div className="rg-tog">
        {steps.map((s, i) => (
          <button key={s.label} className={on.has(s.label) ? "on" : ""} style={{ borderColor: css(i === steps.length - 1 ? "--green" : STEP_COLORS[i % 4]) }}
            onClick={() => { const n = new Set(on); if (n.has(s.label)) n.delete(s.label); else n.add(s.label); setOn(n); }}>{s.label}</button>
        ))}
        <button onClick={() => setOn(new Set(on.size < all.length ? all : []))}>{on.size < all.length ? "All" : "None"}</button>{t.greek_lines && <OneButton on={look} set={setLook} className="rg-one" />}
      </div>
      <div className="rg-chart"><Chart option={option} zoom={zoom} /></div>
      {one ? <div className="rg-tab"><GreekTable rows={rowsOf(second ? "second" : "first", greek.weighted, { levels: xs, ys: arr(steps[0].ys) }, { levels: arr(t.greek_lines.levels), line: t.greek_lines })} spot={t.spot} margin={isNum(t.margin) && t.margin > 0 ? t.margin : null} zoom={zoom} left={48} right={18} col={COL_PHONE} date="Today" weighted={greek.weighted} guessed={guessedOf(arr(t.legs))} />
        <div className="rg-tog"><button className={second ? "" : "on"} onClick={() => setSecond(false)}>1st degree</button><button className={second ? "on" : ""} onClick={() => setSecond(true)}>2nd degree</button><button className={greek.weighted ? "on" : ""} onClick={() => setGreek({ ...greek, weighted: !greek.weighted })}>Weighted</button></div></div>
        : t.greek_lines && <GreekPane t={t} {...greek} zoom={zoom} />}
      {!one && <GreekStrip g={obj(t.greeks) as Greeks} guessed={guessedOf(arr(t.legs))} show={t.greek_lines ? greek.id : undefined} weighted={greek.weighted} on={t.greek_lines ? (id, w) => setGreek({ id, weighted: w ?? true }) : undefined} />}
      <div className={`dim tiny one${one ? " rg-note" : ""}`}>{obj(t.greeks).wvega != null ? "Weighted: far expiries count less, a rule of thumb. " : ""}{one ? "Theta is a day, vega a volatility point. " : "Pinch to zoom. "}{t.model ? "Model prices." : "Live marks."}</div>
    </div>
  );
}

/** The plan as the PC's own drawings want it. The copy holds its rules in one list. */
export const planOf = (w: J): Plan => ({ ...w, marks: arr(w.marks), exits: arr(w.rules), manage: [], today: et(Date.now()).day, max_gain: null, why_no_prices: null }) as unknown as Plan;

/** The closing order that waits in TWS for this trade, or that there is none. */
export function Waiting({ w }: { w: J | null }) {
  const [open, setOpen] = useState(false);
  if (!w) return null;
  if (!w.known) return <p className="dim tiny one">Orders in TWS unknown: {w.why ?? "not read yet"}</p>;
  const os: Order[] = arr(w.orders), [o, ...more] = os;
  return o ? <div className={`twait${o.working ? "" : " off"}`} role="button" onClick={() => setOpen(!open)}><i /><span>{open ? os.map(detail).join("\n\n") : `In TWS: ${words(o)}${more.length ? ` +${more.length}` : ""}`}</span></div>
    : <p className="dim tiny one">No closing order in TWS.{w.target?.px != null ? w.target.why ? ` No target order: ${w.target.why}.` : ` Target: ${String(w.target.side).toLowerCase()} at ${num(w.target.px, 2)}${w.target.usd != null ? ` for ${pnl0(w.target.usd)}` : ""}.` : ""}</p>;
}

/** The plan the PC works by: dates, money, odds, and every rule with where it stands. Tap a rule to read it. */
export function PlanTab({ t, d }: { t: J; d: J }) {
  const w = obj(t.whole), rules: Slim[] = arr(w.rules), o = obj(t.odds);
  const first = Math.max(0, rules.findIndex((r) => r.state === "fired"));
  const [at, setAt] = useState(first);
  if (!t.whole) return <OldPlan t={t} why={t.why_no_plan ?? emptyText(d, "plan", "")} />;
  const p = planOf(w);
  const cur = rules[at];
  return (
    <div className="ptab">
      {w.entered && w.first && <Timeline p={p} />}
      <MoneyLine p={p} pnl={t.pnl_now ?? null} why="no price for every leg" />
      {o.odds ? <OddsBar o={o.odds} /> : o.why && <p className="dim tiny one">How it ends: {o.why}</p>}
      <Waiting w={t.waiting ?? null} />
      <div className="ppbox" style={{ maxHeight: 48 * rules.length }}><Paged items={rules} rowH={43} gap={5} render={(r, i) => {
        const st = r.state ?? "info", tone = st !== "info" ? TONE[st] : r.kind === "target" ? "--green" : r.hard ? "--red" : "--amber";
        const amount = r.usd != null ? pnl0(r.usd) : r.price != null ? px(r.price) : r.date ? sh(r.date) : null;
        return (
          <div key={r.id} role="button" onClick={() => setAt(i)} className={`pl-rule${st === "fired" ? " fired" : ""}${i === at ? " sel" : ""}`} style={{ "--t": `var(${tone})` } as React.CSSProperties}>
            <i className="ic">{ICON[r.kind]}</i>
            <div className="tx"><b>{r.title}</b><span>{r.now || r.do}</span></div>
            <div className="am num">{amount && <b>{amount}</b>}{r.near != null && <span className="near"><i style={{ width: `${Math.max(3, 100 * r.near)}%` }} /></span>}</div>
          </div>);
      }} empty="No rules in this plan." /></div>
      {cur && <div className="rtext"><b>{cur.title}.</b> {cur.do}{cur.now ? <span className="dim"> Now: {cur.now.replace(/\.$/, "")}.</span> : null}</div>}
      <div className="dim tiny">{w.basis === "general" ? "A general guide: the hub has no rule of its own for this shape. " : ""}{o.odds ? "How it ends is a simulation. " : ""}As the PC saw it {ago(d.read_at?.plan ?? d.built)}.</div>
    </div>
  );
}

/** The short plan of a copy made before the whole one was sent, or of a trade it couldn't be worked out for. */
function OldPlan({ t, why }: { t: J; why: string }) {
  const p = obj(t.plan);
  return (
    <div className="plan">
      {why && <p className="am">{why}</p>}
      {p.why && <p>{p.why}</p>}
      <div className="stats4"><Stat k="Target" v={pct(p.tp, true) ?? "none"} cls="up" /><Stat k="Decide" v={pct(p.decide, true)} cls="am" /><Stat k="Stop" v={pct(p.stop, true)} cls="dn" /><Stat k="DTE" v={num(p.dte)} sub={p.time_dte ? `exit by ${p.time_dte} DTE` : undefined} /></div>
      <ul className="exits">{arr(p.exits).map((e, i) => <li key={i}>{e}</li>)}</ul>
    </div>
  );
}

type Pt = [string, number, number | null, string];
const legsText = (xs: Leg[]) => xs.map(legText).join(", ");

/** What happened: price and strikes on top, P&L below, every step on the line, and the steps as a list. */
export function StoryTab({ t, d }: { t: J; d: J }) {
  const s = obj(t.story), pts: Pt[] = arr(s.days), steps: Step[] = arr(s.steps);
  const option = useMemo(() => {
    const at = (x: string) => { let i = 0; pts.forEach((p, j) => { if (p[0] <= x) i = j; }); return i; };
    const prices = pts.map((p) => p[1]), lo = Math.min(...prices), hi = Math.max(...prices), pad = Math.max(hi - lo, hi * 0.03);
    // a strike is on from the step that brought it to the one that took it off; ones far from the price would flatten the line
    const ks = new Map<string, { k: number; short: boolean; ys: (number | null)[] }>();
    steps.forEach((x, n) => { const a = at(x.date), b = n + 1 < steps.length ? at(steps[n + 1].date) : pts.length - 1;
      x.after.forEach((l) => { const id = `${l.strike}${l.right}${l.qty < 0}`; if (l.strike < lo - 1.6 * pad || l.strike > hi + 1.6 * pad) return;
        const r = ks.get(id) ?? { k: l.strike, short: l.qty < 0, ys: pts.map(() => null) }; for (let i = a; i <= b; i++) r.ys[i] = l.strike; ks.set(id, r); }); });
    const near = [...ks.values()].map((x) => x.k);
    const dates = pts.map((p) => p[0]);
    return {
      animation: false, grid: [{ left: 46, right: 12, top: 14, height: "50%" }, { left: 46, right: 12, bottom: 20, height: "32%" }], axisPointer: { link: [{ xAxisIndex: "all" }] },
      tooltip: { trigger: "axis", formatter: (ps: J) => { const p = pts[(Array.isArray(ps) ? ps[0] : ps).dataIndex]; return [`<b>${sh(p[0])}</b> ${t.underlying} ${num(p[1], p[1] < 1000 ? 2 : 0)}`, `P&L <b>${pnl0(p[2]) ?? MISSING}</b>${p[3] === "model" ? " (model)" : p[3] === "kept" ? " (recorded)" : ""}`, ...steps.filter((x) => dates[at(x.date)] === p[0]).map((x) => `${STEP_ICON[x.kind]} ${x.title}`)].join("<br/>"); } },
      xAxis: [0, 1].map((g) => ({ type: "category", gridIndex: g, data: dates, boundaryGap: false, axisLabel: { show: g === 1, hideOverlap: true, formatter: (v: string) => sh(v) }, axisTick: { show: false } })),
      yAxis: [{ type: "value", gridIndex: 0, min: Math.min(lo, ...near) - 0.12 * pad, max: Math.max(hi, ...near) + 0.12 * pad, splitNumber: 3, axisLabel: { formatter: (v: number) => num(v), showMinLabel: false, showMaxLabel: false } },
        { type: "value", gridIndex: 1, splitNumber: 2, axisLabel: { formatter: k } }],
      series: [
        { type: "line", data: prices, xAxisIndex: 0, yAxisIndex: 0, z: 5, lineStyle: { color: css("--text"), width: 2 }, itemStyle: { color: css("--text") },
          markPoint: { symbol: "circle", symbolSize: 18, animation: false, data: steps.map((x) => ({ coord: [at(x.date), prices[at(x.date)]], itemStyle: { color: css("--panel"), borderColor: css(STEP_TONE[x.kind]), borderWidth: 2 }, label: { formatter: STEP_ICON[x.kind], color: css(STEP_TONE[x.kind]), fontSize: 10, fontWeight: 700 } })) } },
        ...[...ks.values()].map((x) => ({ type: "line", silent: true, z: 2, data: x.ys, xAxisIndex: 0, yAxisIndex: 0, lineStyle: { color: css(x.short ? "--red" : "--blue"), width: 1.5, type: x.short ? "solid" : "dashed" } })),
        { type: "line", data: pts.map((p) => p[2]), xAxisIndex: 1, yAxisIndex: 1, lineStyle: { color: css("--violet"), width: 2 }, itemStyle: { color: css("--violet") }, areaStyle: { color: css("--violet"), opacity: 0.14 }, markLine: { symbol: "none", silent: true, label: { show: false }, data: [zero()] } },
      ],
    };
  }, [t]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!t.story || !steps.length) return <div className="pempty">{s.why_none ?? emptyText(d, "story/open", "No story for this trade in the PC's copy.")}</div>;
  const newest = [...steps].reverse();
  return (
    <div className="ptab">
      {pts.length > 1 && s.range && <BestWorst r={{ id: t.id, pnl: isNum(s.pnl) ? s.pnl : null, target: obj(obj(t.odds).target).usd ?? null, stop: obj(obj(t.odds).stop).usd ?? null, range: s.range }} />}
      {pts.length > 1 ? <><div className="pt-chart"><Chart option={option} /></div>
        <div className="keyrow dim tiny"><span style={{ color: "var(--red)" }}>━ sold strike</span><span style={{ color: "var(--blue)" }}>╌ bought strike</span><span style={{ color: "var(--violet)" }}>━ P&L</span></div></>
        : <div className="pempty">{s.split?.ok ? "Opened today: the days fill in from tomorrow." : "No daily prices for the days it was on."}</div>}
      <div className="ppbox" style={{ maxHeight: 51 * steps.length }}><Paged items={newest} rowH={46} gap={5} render={(x, i) => (
        <div key={i} className="stepr" style={{ "--t": `var(${STEP_TONE[x.kind]})` } as React.CSSProperties}><i>{STEP_ICON[x.kind]}</i>
          <div><b>{x.title}</b><span className="num">{[x.off.length ? `off ${legsText(x.off)}` : "", x.on.length ? `on ${legsText(x.on)}` : ""].filter(Boolean).join(" · ")}</span></div>
          <em className="num"><b>{sh(x.date)}</b>{x.cash >= 0 ? "in" : "out"} ${num(Math.abs(x.cash))}</em></div>)} /></div>
      <div className="dim tiny">{s.partial ? "Earlier adjustments aren't in ONE's last report. " : ""}{isNum(s.off) ? `${pnl0(s.off)} off ONE's figure. ` : ""}The days in between are the model's; the result is real.</div>
    </div>
  );
}

/** How high and how low it has been, with now on the line between, and what that means in a few words. */
function BestWorst({ r }: { r: RangeRow }) {
  const x = r.range!, at = rail(r), f = finding(r), back = gaveBack(r), pc = (v: number) => `${100 * at!(v)}%`;
  if (!at) return null;
  return (
    <div className="pbw num">
      <div><span>Worst <b className={signClass(x.worst.usd)}>{edgeText(x.worst, sh)}</b></span><span>Best <b className={signClass(x.best.usd)}>{edgeText(x.best, sh)}</b></span></div>
      <div className="track"><i className="l" style={{ left: pc(Math.min(0, x.worst.usd)), width: `${100 * (at(Math.min(0, x.best.usd)) - at(Math.min(0, x.worst.usd)))}%` }} /><i className="g" style={{ left: pc(Math.max(0, x.worst.usd)), width: `${100 * (at(Math.max(0, x.best.usd)) - at(Math.max(0, x.worst.usd)))}%` }} />
        <u style={{ left: pc(0) }} />{r.stop != null && <u className="s" style={{ left: pc(r.stop) }} />}{r.target != null && <u className="t" style={{ left: pc(r.target) }} />}{r.pnl != null && <em style={{ left: pc(r.pnl) }} />}</div>
      <div className="dim">{f ? <b style={{ color: `var(${f.tone === "g" ? "--green" : f.tone === "r" ? "--red" : "--amber"})` }}>{f.label}</b> : <span>{upDays(x)}</span>}{back != null && back >= 25 && <span>{pnl0(-back)} off its best</span>}</div>
    </div>
  );
}

/** The result taken apart, as bars that walk from nothing to the result, and each option's own share. */
export function WhyTab({ t, d }: { t: J; d: J }) {
  const s = obj(t.story), [since, setSince] = useState<"entry" | "close">("entry");
  if (!t.story) return <div className="pempty">{emptyText(d, "story/open", "Not worked out for this trade.")}</div>;
  const sp = (since === "entry" ? s.split : s.today) as Split | null;
  const pills = <Pills small value={since} on={setSince} options={[{ id: "entry", label: "Since entry" }, { id: "close", label: "Since the last close" }]} />;
  if (!sp?.ok) return <div className="ptab">{pills}<div className="pempty">{sp?.why ? `${sp.why[0].toUpperCase()}${sp.why.slice(1)}.` : "Not known."}</div></div>;
  const bars = fall(sp, sp.pnl!), lo = Math.min(0, ...bars.map((b) => Math.min(b.from, b.to))), hi = Math.max(0, ...bars.map((b) => Math.max(b.from, b.to))), x = (v: number) => (100 * (v - lo)) / (hi - lo || 1);
  const legs = [...arr(sp.legs)].sort((a, b) => Math.abs(b.pnl) - Math.abs(a.pnl)), top = Math.max(1, ...legs.map((l) => Math.abs(l.pnl)));
  return (
    <div className="ptab">
      {pills}
      <p className="say">{plain(sp)}</p>
      <div className="walk num">{bars.map((b) => (
        <div key={b.id} className={b.id === "total" ? "tot" : ""}><span>{b.label}</span>
          <span className="bar"><u style={{ left: `${x(0)}%` }} /><i style={{ left: `${x(Math.min(b.from, b.to))}%`, width: `${Math.max(0.6, x(Math.max(b.from, b.to)) - x(Math.min(b.from, b.to)))}%`, background: `var(${b.color})` }} /></span>
          <b className={signClass(b.v)}>{pnl0(b.v)}</b></div>))}</div>
      <p className="dim tiny">{PARTS[0].say}</p>
      {legs.length > 0 && <><h4 className="ph4">By option</h4>
        <Paged items={legs} rowH={26} gap={4} render={(l, i) => (
          <div key={i} className="walkr num"><span className={l.qty < 0 ? "dn" : "bl"}>{legText(l)} <i className="dim">{sh(l.expiry)}{l.on ? "" : ", closed"}</i></span>
            <span className="bar mid"><i style={{ [l.pnl >= 0 ? "left" : "right"]: "50%", width: `${(50 * Math.abs(l.pnl)) / top}%`, background: `var(${l.pnl >= 0 ? "--green" : "--red"})` }} /></span>
            <b className={signClass(l.pnl)}>{pnl0(l.pnl)}</b></div>)} /></>}
      <div className="dim tiny">The result is real, the shares are the model's.</div>
    </div>
  );
}

const most = (v: number | null | undefined, up: boolean) => (v == null ? (up ? "no limit" : "no floor") : pnl0(v));
/** The changes the PC worked out ahead, each against the trade as it is. */
export function IdeasTab({ t, d }: { t: J; d: J }) {
  const a = obj(t.ideas), list = arr(a.ideas), [at, setAt] = useState(0), cur = list[Math.min(at, list.length - 1)];
  const now = obj(a.now), then = obj(cur?.after), xs: number[] = arr(a.levels), zoom = useZoom(String(t.id), xs, a.view, isNum(a.spot) ? a.spot : undefined);
  const option = useMemo(() => ({
    animation: false, grid: { left: 46, right: 12, top: 8, bottom: 20 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => pnl0(v) ?? "" },
    xAxis: { type: "value", min: xs[0], max: xs[xs.length - 1], axisLabel: { formatter: (v: number) => num(v), showMinLabel: false, showMaxLabel: false } }, yAxis: { type: "value", splitNumber: 4, axisLabel: { formatter: k } },
    series: [{ name: "As it is", type: "line", data: xs.map((x, i) => [x, arr(now.ys)[i]]), lineStyle: { color: css("--muted"), type: "dashed", width: 1.8 }, itemStyle: { color: css("--muted") }, markLine: { symbol: "none", silent: true, label: { show: false }, data: [zero(), ...(isNum(a.spot) ? [{ xAxis: a.spot, lineStyle: { color: css("--amber"), type: "dotted" } }] : [])] } },
      ...(cur?.after ? [{ name: "After", type: "line", data: xs.map((x, i) => [x, arr(then.ys)[i]]), lineStyle: { color: css("--blue"), width: 2.6 }, itemStyle: { color: css("--blue") }, areaStyle: { color: css("--blue"), opacity: 0.08 } }] : [])],
  }), [a, cur]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!list.length) return <div className="pempty">{a.why ?? noIdeas(t, d)}</div>;
  const be = (f: J) => arr(f.breakevens).map((v) => px(v)).join(" / ") || "none";
  const row = (label: string, was: React.ReactNode, is: React.ReactNode) => <tr><th>{label}</th><td>{was}</td><td>{cur.after ? is : MISSING}</td></tr>;
  return (
    <div className="ptab">
      <div className="ideap">{list.map((i, n) => <button key={i.key} className={i === cur ? "on" : ""} onClick={() => setAt(n)}>{i.name}</button>)}</div>
      <p className="say">{cur.say}. <span className="dim">{cur.when}.</span></p>
      <div className="pt-chart"><Chart option={option} zoom={zoom} /></div>
      <div className="keyrow dim tiny"><span>╌ as it is</span><span className="bl">━ after the change</span><span className="am">┊ price {num(a.spot, a.spot < 1000 ? 2 : 0)}</span><span>on {sh(now.end ?? "")}</span></div>
      <table className="cmpt num"><thead><tr><th /><th>Now</th><th>After</th></tr></thead><tbody>
        {row("Most it can lose", most(now.max_loss, false), most(then.max_loss, false))}
        {row("Most it can make", most(now.max_gain, true), most(then.max_gain, true))}
        {row("Breakeven", be(now), be(then))}
        {row("Chance of a profit", isNum(now.pop) ? pct(100 * now.pop, false, 0) : MISSING, isNum(then.pop) ? pct(100 * then.pop, false, 0) : MISSING)}
      </tbody></table>
      <div className="ilegs num"><b className={signClass(cur.net)}>{cur.net == null ? "Cost not known" : `${cur.net >= 0 ? "Takes in" : "Costs"} $${num(Math.abs(cur.net))}`}</b>{arr(cur.legs).map((l, i) => <span key={i} className={l.qty < 0 ? "dn" : "bl"}>{legText(l)} <i className="dim">{sh(l.expiry)}</i></span>)}</div>
      {cur.why && <p className="am tiny">{cur.why}</p>}
      <div className="dim tiny">Worked out {ago(a.at)}{a.source === "yahoo" ? " on Yahoo's delayed prices" : ""}. Judgement, not tested. Compare and send it on the PC, in the Modeler.</div>
    </div>
  );
}

const INDEX = ["SPX", "RUT", "NDX", "XSP"];
/** Why there are no ideas, in words that say what he can do about it. */
function noIdeas(t: J, d: J): string {
  if (INDEX.includes(t.underlying)) return "An index trade is closed by its card, or rolled whole. It is never reshaped.";
  const lost = emptyText(d, "ahead", "");
  return lost || "The PC works these out once an hour in the US session, for stock trades that need a decision. Flag this one and it joins the next round.";
}

export function LegsTab({ t }: { t: J }) {
  return (
          <table className="legs num">
            <thead><tr><th>Qty</th><th>Strike</th><th>Expiry</th><th>Open</th><th>Mark</th></tr></thead>
            <tbody>{arr(t.legs).map((l, i) => (
              <tr key={i}><td className={signClass(l.qty)}>{num(l.qty, 0, true)}</td><td>{num(l.strike)}{l.right}</td><td>{day(l.expiry)}</td>
                <td>{num(l.open_price, 2)}</td><td title={l.price_src}>{num(l.mid, 2)}{l.price_src?.includes("model") ? "ᵐ" : ""}</td></tr>))}
            </tbody>
          </table>
  );
}

type Tab = "alerts" | "plan" | "graph" | "story" | "why" | "ideas" | "legs";
export function TradeDetail({ t, d, onNote, flagged }: { t: J; d: J; onNote: (ref: string, kind?: "note" | "flag") => void; flagged: Set<string> }) {
  const g = obj(t.greeks), act = obj(t.do?.label ? t.do : { tone: (t.plan?.pri ?? 9) > 2 ? "n" : "r", label: t.plan?.label, why: t.plan?.why });
  const [tab, setTab] = useState<Tab>("plan"), own = ownOf(d, String(t.id));
  const tabs: { id: Tab; label: string; n?: number }[] = [{ id: "plan", label: "Plan" }, ...(own.length ? [{ id: "alerts" as const, label: "🔔", n: own.length }] : []), { id: "graph", label: "Graph" }, { id: "story", label: "Story" }, { id: "why", label: "Why" }, { id: "ideas", label: "Ideas", n: arr(t.ideas?.ideas).length }, { id: "legs", label: "Legs" }];
  return (
    <div className="tdetail">
      <div className="stats4">
        <Stat k="P&L" v={pnl(t.pnl_now)} cls={signClass(t.pnl_now)} sub={pct(t.total_pct, true)} />
        <Stat k="Margin" v={money(t.margin)} sub={lots(t.name)} />
        <Stat k="Days in" v={num(t.dit_now)} sub={t.entered ? `since ${day(t.entered)}` : undefined} />
        <Stat k="Δ / Θ" v={<>{greek(g.delta)} / {greek(g.theta)}</>} sub={`$Δ 1% ${pnl(g.dollar_delta_1pct) ?? MISSING}`} />
      </div>
      {act.label && <div className="actl"><Chip t={act.tone === "b" ? "n" : act.tone}>{act.label}</Chip><span className="clamp2">{String(act.why ?? "").replace(new RegExp(`^${act.label}\\. `), "")}</span></div>}
      <Pills small value={tab} on={setTab} options={tabs} />
      <div className="tdetail-body" key={`${t.id}-${tab}`}>
        {tab === "plan" && <PlanTab t={t} d={d} />}
        {tab === "alerts" && <OwnAlerts d={d} trade={String(t.id)} />}
        {tab === "graph" && <RiskGraph t={t} />}
        {tab === "story" && <StoryTab t={t} d={d} />}
        {tab === "why" && <WhyTab t={t} d={d} />}
        {tab === "ideas" && <IdeasTab t={t} d={d} />}
        {tab === "legs" && <LegsTab t={t} />}
      </div>
      <div className="tactions">
        {flagged.has(t.id) ? <span className="pbtn on">⚑ Flagged</span>
          : <button className="pbtn primary" onClick={() => onNote(t.id, "flag")}>⚑ Flag for last hour</button>}
        <button className="pbtn" onClick={() => onNote(t.id, "note")}>✎ Note</button>
      </div>
    </div>
  );
}
