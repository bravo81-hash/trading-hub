// The whole book under stress on the phone (24 Dec 2026): each market move against volatility, past market days on today's trades, and
// where every limit stands. View only; the sums are the PC's own (stressSum.ts, limitRules.ts).
import { useMemo, useState } from "react";
import { MAIN, OLD, stands, trying, using, valueOf, type Each, type Row, type State, type Use } from "../tabs/risk/trades/limitRules";
import { withWaiting } from "../tabs/risk/trades/budgetSum";
import { CRASH, makers, navOf, rowName, signed, total, USUAL, volWords, type PastRow, type StressTrade, type VolRow } from "../tabs/risk/trades/stressSum";
import { sh } from "../tabs/plan/Parts";
import { num, pct, pnl0, signClass } from "../ui/fmt";
import { emptyText } from "./asof";
import { Chart, css } from "./chart";
import type { J } from "./data";
import { arr, isNum, obj, short } from "./h";
import { Card, Chip, MISSING, Paged, Pills, Stat } from "./ui";

const k = (v: number) => (Math.abs(v) < 0.5 ? "0" : `${v > 0 ? "+" : "−"}${Math.abs(v) >= 1000 ? `${(Math.abs(v) / 1000).toFixed(Math.abs(v) >= 9950 ? 0 : 1)}k` : Math.round(Math.abs(v))}`);
export type Made = { id: string; name: string; v: number };

/** Bars from the middle: which trades make a result. */
export function Who({ rows, empty = "No trade changes by a dollar here." }: { rows: Made[]; empty?: string }) {
  const top = Math.max(1, ...rows.map((r) => Math.abs(r.v)));
  return <Paged items={rows} rowH={25} gap={3} empty={empty} render={(r) => (
    <div key={r.id} className="walkr num"><span>{r.name}</span>
      <span className="bar mid"><i style={{ [r.v >= 0 ? "left" : "right"]: "50%", width: `${(50 * Math.abs(r.v)) / top}%`, background: `var(${r.v >= 0 ? "--green" : "--red"})` }} /></span>
      <b className={signClass(r.v)}>{pnl0(r.v)}</b></div>)} />;
}

export function Stress({ d, wide }: { d: J; wide: boolean }) {
  const s = obj(d.stress), all: StressTrade[] = arr(s.trades), moves: number[] = arr(s.moves), rows: VolRow[] = arr(s.rows);
  const [acct, setAcct] = useState("All"), [at, setAt] = useState<[number, number] | null>(null);
  const accts = ["All", ...new Set(all.map((t) => t.account))], mine = useMemo(() => all.filter((t) => acct === "All" || t.account === acct), [d, acct]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!all.length || !rows.length) return <Card title="Stress test" grow><div className="pempty">{s.why ?? emptyText(d, "risk/stress", "Not in the PC's copy yet.")}</div></Card>;
  const cells = total(mine, rows.length, moves.length), nav = navOf(obj(s.navs), mine.map((t) => t.account)), full = Math.max(1, ...cells.flat().map(Math.abs));
  const [i, j] = at ?? [USUAL, moves.indexOf(-10)], left = arr(s.skipped).filter((x) => acct === "All" || x.account === acct);
  const tile = (m: number) => { const x = moves.indexOf(m), v = cells[USUAL][x], c = cells[CRASH][x]; return <Stat key={m} k={`SPX ${signed(m, "%")}`} v={pnl0(v)} cls={signClass(v)} sub={m < 0 ? `crash ${k(c)}` : nav ? `${pct((100 * v) / nav, true)} NAV` : volWords(rows[USUAL], x)} />; };
  const grid = (
    <Card title="Market move × volatility" right={<span className="dim">volatility points</span>} grow className="stg">
      <table className="heatp num"><thead><tr><th />{rows.map((r, y) => <th key={y}>{r.key === "usual" ? "meas." : r.key === "crash" ? "crash" : r.iv ? signed(r.iv) : "same"}</th>)}</tr></thead>
        <tbody>{moves.map((m, x) => <tr key={m}><th>{m ? signed(m, "%") : "0%"}</th>{rows.map((_, y) => { const v = cells[y][x], w = Math.round(8 + 44 * Math.sqrt(Math.abs(v) / full));
          return <td key={y}><button className={`${y === USUAL ? "usual " : ""}${y === i && x === j ? "on" : ""}`} style={{ background: Math.abs(v) < 1 ? undefined : `color-mix(in srgb, var(${v > 0 ? "--green" : "--red"}) ${w}%, transparent)` }} onClick={() => setAt([y, x])}>{k(v)}</button></td>; })}</tr>)}</tbody></table>
    </Card>);
  const who = (
    <Card title={`SPX ${signed(moves[j], "%") || "0%"}, ${rows[i].key === "iv" ? "" : `${rowName(rows[i]).toLowerCase()}, `}${volWords(rows[i], j)}`} right={<b className={`num ${signClass(cells[i][j])}`}>{pnl0(cells[i][j])}</b>} grow>
      <Who rows={makers(mine, i, j, 40).map((x) => ({ id: x.t.id, name: x.t.name, v: x.v }))} /></Card>);
  const note = <div className="dim tiny">A model. Meas.: volatility as options really moved on 51 recorded days (falls up to 4.5%). Crash: more than twice that, for stocks only where it hurts.{(() => { const n = mine.filter((t) => t.soft).length; return n ? ` ${n} trade${n > 1 ? "s" : ""} partly guessed: no live price or volatility.` : ""; })()}{left.length ? ` ${left.length} trade${left.length > 1 ? "s" : ""} without a price left out.` : ""}{arr(s.beta_guessed).length ? ` ${arr(s.beta_guessed).join(", ")} move one for one with SPX.` : ""}</div>;
  const head = <><Pills value={acct} on={setAcct} options={accts.map((a) => ({ id: a, label: a }))} /><Card><div className="stats4">{[-20, -10, -5, 5].filter((m) => moves.includes(m)).map(tile)}</div></Card></>;
  return wide ? <div className="grid2"><div className="col fill">{head}{grid}</div><div className="col fill">{who}{note}</div></div> : <div className="col fill">{head}{grid}{who}{note}</div>;
}

export function PastDays({ d, wide }: { d: J; wide: boolean }) {
  const p = obj(d.stress?.past), [which, setWhich] = useState<"worst" | "named">("worst"), [at, setAt] = useState(0);
  const rows: PastRow[] = arr(p[which]), cur = rows[Math.min(at, rows.length - 1)], h = obj(p.hist), edges: number[] = arr(h.edges), count: number[] = arr(h.count);
  const option = useMemo(() => ({
    animation: false, grid: { left: 20, right: 20, top: 16, bottom: 20 }, tooltip: { trigger: "axis", formatter: (x: J) => { const i = x[0].dataIndex; return `${pnl0(edges[i])} to ${pnl0(edges[i + 1])}<br/><b>${num(count[i])}</b> days`; } },
    xAxis: { type: "category", data: count.map((_, i) => (edges[i] + edges[i + 1]) / 2), axisLabel: { formatter: (v: string) => k(+v), interval: Math.ceil(count.length / 6) } }, yAxis: { type: "log", min: 0.7, show: false },
    series: [{ type: "bar", barCategoryGap: "12%", data: count.map((c, i) => ({ value: c || null, itemStyle: { color: css(edges[i] + edges[i + 1] >= 0 ? "--green" : "--red"), opacity: 0.8 } })),
      markLine: { symbol: "none", silent: true, label: { fontSize: 10, color: css("--muted"), formatter: (x: J) => x.name }, lineStyle: { color: css("--amber"), type: "dashed" }, data: [[p.in20, "1 in 20"], [p.in100, "1 in 100"]].filter((x) => isNum(x[0])).map(([v, name]) => ({ name, xAxis: Math.max(0, edges.findIndex((e) => e > v) - 1) })) } }],
  }), [d]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!rows.length) return <Card title="Past market days" grow><div className="pempty">{p.why ?? emptyText(d, "risk/stress/past", "Not in the PC's copy yet.")}</div></Card>;
  const share = (v: number) => (p.nav ? `${pct((100 * v) / p.nav, true)} NAV` : undefined);
  const tiles = <Card><div className="stats4">
    <Stat k="1 day in 20" v={pnl0(p.in20)} cls={signClass(p.in20)} sub={p.crash ? `crash ${k(p.crash.in20)}` : "or worse"} /><Stat k="1 day in 100" v={pnl0(p.in100)} cls={signClass(p.in100)} sub={p.crash ? `crash ${k(p.crash.in100)}` : share(p.in100)} />
    <Stat k="Worst day" v={pnl0(arr(p.worst)[0]?.pnl)} cls="dn" sub={arr(p.worst)[0] ? `${sh(arr(p.worst)[0].date)} ${arr(p.worst)[0].date.slice(0, 4)}` : undefined} /><Stat k="Losing days" v={pct(100 * p.lost, false, 0)} sub={`of ${num(p.n)}`} /></div></Card>;
  const chart = <Card title={`Every day since ${String(p.from ?? "").slice(0, 4)}, on today's trades`} right={<span className="dim">log scale</span>} grow><Chart option={option} /></Card>;
  const list = (
    <Card grow title={<Pills small value={which} on={(v) => { setWhich(v); setAt(0); }} options={[{ id: "worst", label: "Worst for you" }, { id: "named", label: "Famous days" }]} />}>
      <Paged items={rows} rowH={34} gap={3} render={(r, i) => (
        <div key={r.date} role="button" className={`pastr num${r === cur ? " on" : ""}`} onClick={() => setAt(i)}><span>{sh(r.date)} {r.date.slice(0, 4)}</span><b>{r.label ?? ""}</b><em>{pct(r.move, true)}</em><b className={signClass(r.pnl)}>{pnl0(r.pnl)}</b></div>)} /></Card>);
  const who = cur && <Card title={`${cur.label ?? sh(cur.date)}: SPX ${pct(cur.move, true)}, VIX ${num(cur.vix[0], 0)} to ${num(cur.vix[1], 0)}`} right={<b className={`num ${signClass(cur.pnl)}`}>{pnl0(cur.pnl)}</b>} grow><Who rows={cur.by.map((x) => ({ id: x.id, name: x.name, v: x.pnl }))} /></Card>;
  const note = <div className="dim tiny">What the past would do to this book, by the model, with volatility moving as measured. Crash: every index option takes the VIX's whole change, a stock's only where that hurts.{arr(p.skipped).length ? ` ${arr(p.skipped).length} holding${arr(p.skipped).length > 1 ? "s" : ""} without a price left out.` : ""}{arr(p.beta_guessed).length ? ` ${arr(p.beta_guessed).join(", ")} move one for one with SPX.` : ""} It doesn't say how likely it is to come back.</div>;
  return wide ? <div className="grid2"><div className="col fill">{tiles}{chart}{note}</div><div className="col fill">{list}{who}</div></div> : <div className="col fill">{tiles}{chart}{list}{who}{note}</div>;
}

const TONE: Record<State, string> = { off: "n", ok: "ok", near: "warn", over: "act", unknown: "warn" };
const SAY: Record<State, string> = { off: "no limit", ok: "inside", near: "close", over: "over", unknown: "not sure" };

/** Every limit of one account: what it uses, the value in force or being tried, and where that stands. */
export function limitRows(l: J, acct: J) {
  const each: Each[] = arr(l.each), values = obj(l.values), draft = obj(l.trial), share = trying(values, draft, OLD.find((r) => r.key === "bad:A14")!, "") ?? 28;
  return [...MAIN, ...OLD.filter((r) => r.key !== "bad:A14")].map((r) => {
    const kept = valueOf(values, r.key, r.per ? acct.label : ""), v = trying(values, draft, r, r.per ? acct.label : ""), lim = v ?? (r.key === "ids:A14" ? 4 : null), u = using(r.key, each, acct.label, acct.nav_usd ?? null, share, arr(l.budget));
    return { r, u, lim, trial: v !== kept, state: stands(u, lim) };
  }).filter((x) => x.r.per && MAIN.includes(x.r) ? true : x.lim != null);
}

export function LimitsNow({ d, wide }: { d: J; wide: boolean }) {
  const l = obj(d.limits), accts = arr(l.accounts), draft = obj(l.trial);
  const [a0, setAcct] = useState<string | null>(null), [key, setKey] = useState("stress");
  const acct = accts.find((a) => a.label === a0) ?? accts[0];
  if (!acct) return <Card title="Limits" grow><div className="pempty">{emptyText(d, "risk/limits", d.limits ? "No account was checked." : "Not in the PC's copy yet.")}</div></Card>;
  const rows = limitRows(l, acct);
  const cur = rows.find((x) => x.r.key === key) ?? rows[0], name = (r: Row) => (r.key === "stress" ? `A bad day: ${num(l.move ?? 5)}% either way` : r.label);
  const said = (r: Row, v: number | null) => (v == null ? MISSING : r.unit === "ids" ? num(v) : `${num(v, Number.isInteger(v) ? 0 : 1)}%`);
  const next = cur.r.key === "budget" ? withWaiting(arr(l.waiting), acct.label, cur.u.pct, acct.nav_usd ?? null, cur.lim) : null, out = cur.r.key === "budget" ? arr(l.left_out).filter((x) => x.account === acct.label).length : 0;
  const trying_ = Object.keys(draft).length > 0;
  const top = (x: { u: Use; lim: number | null }) => (x.lim == null ? Math.max(100, x.u.pct ?? 0) : Math.max(x.lim, x.u.pct ?? 0) * 1.12);     // no limit: a share of the whole account
  const list = (
    <Card title="% of the account's value" right={<span className="dim">used, limit</span>} grow>
      <Paged items={rows} rowH={56} gap={4} render={(x) => (
        <div key={x.r.key} role="button" className={`limr${x === cur ? " on" : ""}`} onClick={() => setKey(x.r.key)}>
          <div className="tr-top"><b>{name(x.r)}</b><Chip t={TONE[x.state]}>{SAY[x.state]}</Chip></div>
          <div className="limb"><i className={`f ${x.state}`} style={{ width: `${(100 * (x.u.pct ?? 0)) / top(x)}%` }} />{x.lim != null && <i className="m" style={{ left: `${(100 * x.lim) / top(x)}%` }} />}</div>
          <div className="tr-bot num"><span className="dim">{x.u.none ? "one trade has no ceiling" : `${(x.u.guessed ?? 0) > 0 ? "about " : ""}${said(x.r, x.u.pct)} used`}</span><span className={x.trial ? "am" : "dim"}>{x.lim == null ? "no limit set" : `${x.trial ? "trying " : "limit "}${said(x.r, x.lim)}`}</span></div>
        </div>)} /></Card>);
  const parts = cur.u.parts, most = Math.max(0.01, ...parts.map((p) => Math.abs(p.pct)));
  const who = (
    <Card title={`What makes it: ${name(cur.r)}`} grow>
      <Paged items={parts} rowH={25} gap={3} empty="Nothing counts towards it." render={(p) => (
        <div key={p.id} className="walkr num"><span>{short(p.name, 40)}</span><span className="bar"><i style={{ left: 0, width: `${(100 * Math.abs(p.pct)) / most}%`, background: `var(${p.pct < 0 ? "--green" : "--red"})` }} /></span><b>{said(cur.r, Math.round(p.pct * 10) / 10)}</b></div>)} /></Card>);
  const stops: string[] = arr(acct.stops), alerts: string[] = [...stops, ...arr(acct.alerts).filter((x: string) => !stops.includes(x))], warn = !acct.checked ? `Can't check ${acct.label}: ${acct.reason}. Missing is not a pass.` : acct.left_out ? `Leaves out something you hold: ${acct.left_out}.` : alerts[0] ? `${alerts[0][0].toUpperCase()}${alerts[0].slice(1)}.${stops.length ? " No new trades here." : " A warning: it stops no new trade."}` : null;
  const head = <><Pills value={acct.label} on={setAcct} options={accts.map((a) => ({ id: a.label, label: a.label, n: arr(a.alerts).length }))} />{warn && <div className="warnl">{warn}{alerts.length > 1 ? ` And ${alerts.length - 1} more.` : ""}</div>}</>;
  const note = <div className="dim tiny">{next ? `Held only; ${next.text}. ` : ""}{out ? `${out} holding${out > 1 ? "s" : ""} not counted. ` : ""}{trying_ ? "Amber: a value you are trying, not in force. " : ""}{cur.r.key === "budget" ? "Stops count with 40% more; an overnight gap can cost more. " : ""}{cur.u.short ? `${cur.u.short} trade${cur.u.short > 1 ? "s have" : " has"} no figure here. ` : ""}A bar in green offsets the others. Change limits on the PC, under Book.</div>;
  return wide ? <div className="grid2"><div className="col fill">{head}{list}</div><div className="col fill">{who}{note}</div></div> : <div className="col fill">{head}{list}{who}{note}</div>;
}
