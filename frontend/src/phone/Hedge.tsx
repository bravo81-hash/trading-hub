// Exposure and hedge on the phone (C19, 25 Dec 2026): how long or short the book is as the S&P moves, how big a hedge would balance it, and the
// lights that say when. The sums are the PC's (hedge.ts). It works out a size only: Send to Stage is on the PC, the phone never prepares an order.
import { useMemo, useState } from "react";
import { book, byName, checks, cover, inView, needs, placeOf, sizeFor, TOOL, toolsFor, unit, withHedge, type Exposure, type Tool } from "../tabs/risk/trades/hedge";
import { navOf, signed } from "../tabs/risk/trades/stressSum";
import { day, num, pct, pnl0, signClass } from "../ui/fmt";
import { emptyText, readOf } from "./asof";
import { Chart, css } from "./chart";
import type { J } from "./data";
import { Card, Chip, MISSING, Paged, Pills, Stat } from "./ui";

const usd = (v: number) => { const a = Math.abs(v); return `${v < 0 ? "−" : ""}$${a >= 1e6 ? `${(a / 1e6).toFixed(2)}M` : a >= 1000 ? `${(a / 1000).toFixed(a >= 10000 ? 0 : 1)}k` : a.toFixed(0)}`; };
const side = (v: number) => (Math.abs(v) < 100 ? "Flat" : `${v > 0 ? "Long" : "Short"} ${usd(Math.abs(v))}`);

export function Hedge({ d, wide }: { d: J; wide: boolean }) {
  const x = d.exposure as Exposure | undefined, ok = x?.status === "ok" ? x : null;
  const [acct, setAcct] = useState("All"), [tool, setTool] = useState<Tool | null>(null), [at, setAt] = useState(0), [typed, setTyped] = useState<{ n: number; key: string } | null>(null), [low, setLow] = useState<"who" | "when" | "check">("who"), [draw, setDraw] = useState<"long" | "risk">("long");
  const items = useMemo(() => (ok ? inView(ok.items, acct) : []), [ok, acct]), b = useMemo(() => book(items, ok?.moves.length ?? 0), [items, ok]);
  const J = (m: number) => ok!.moves.indexOf(m), long = ok ? b.slope[J(at)] >= 0 : true, place = ok ? placeOf(ok.accounts, acct) : null, tools = toolsFor(place, long), t = tool && tools.includes(tool) ? tool : tools[0];
  const u = ok ? unit(ok, t, long) : null, key = `${acct}|${t}|${at}|${long}`, n = !ok ? 0 : typed?.key === key ? typed.n : sizeFor(b.slope[J(at)], u, J(at), 0.5);
  const after = withHedge(b, u, n);
  const warn = ok ? checks(ok, acct, t, n, long) : [], when = readOf(d, "risk/exposure"), stale = when?.tone !== "ok" && when?.tone !== "n", stop = stale || warn.some((w) => w.stop), need = ok && u && n ? needs(ok, t, u, n, long) : 0, over = place?.excess == null || need > place.excess;
  const option = useMemo(() => {
    if (!ok) return {};
    const line = (name: string, ys: number[], c: string, o: number) => ({ name, type: "line", data: ok.moves.map((m, i) => [m, (draw === "long" ? 100 : 1) * ys[i]]), itemStyle: { color: css(c) }, lineStyle: { color: css(c), width: o ? 2.2 : 1.4, type: o ? "solid" : "dashed" }, areaStyle: o ? { color: css(c), opacity: o } : undefined }), risk = draw === "risk", late = risk && b.later && after.later, on = n > 0 && !stop;
    return { animation: false, grid: { left: 46, right: 12, top: 22, bottom: 20 }, legend: { top: 0, right: 0, itemHeight: 7, data: [risk ? "Without" : "Now", ...(on ? ["With the hedge"] : [])] }, tooltip: { trigger: "axis", valueFormatter: (v: number) => (risk ? pnl0(v) : side(v)) },
      xAxis: { type: "value", min: -20, max: 10, axisLabel: { formatter: (v: number) => signed(v, "%") } }, yAxis: { type: "value", splitNumber: 3, axisLabel: { formatter: usd } },
      series: [{ ...line(risk ? "Without" : "Now", risk ? b.pnl : b.slope, "--blue", 0.12), markLine: { symbol: "none", silent: true, label: { show: false }, lineStyle: { color: css("--amber"), type: "dotted" }, data: [{ xAxis: at }] } }, ...(on ? [line("With the hedge", risk ? after.pnl : after.slope, "--green", 0.12)] : []), ...(late ? [line("in 30 days", b.later!, "--blue", 0), ...(on ? [line("with it", after.later!, "--green", 0)] : [])] : [])] };
  }, [ok, b, n, at, t, long, stop, draw]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!ok || !items.length && acct === "All") return <Card title="Exposure" grow><div className="pempty">{x?.why ?? emptyText(d, "risk/exposure", "Not in the PC's copy yet.")}</div></Card>;
  const nav = navOf(Object.fromEntries(ok.accounts.map((a) => [a.id, a.nav ?? 0])), items.map((i) => i.account));
  const tile = (m: number) => { const v = 100 * b.slope[J(m)]; return <Stat key={m} k={m ? `S&P ${signed(m, "%")}` : "Now"} v={side(v)} sub={nav ? `${num(Math.abs(v) / nav, 2)}× NAV` : undefined} />; };
  const most = Math.max(4, n, Math.ceil(1.6 * sizeFor(b.slope[J(-10)], u, J(-10), 1))), tr = ok.triggers.trend, c = ok.triggers.curve, five = nav ? (100 * b.slope[J(-5)]) / nav : null;
  const names = byName(items, J(0), 99), top = Math.max(1, ...names.map((r) => Math.abs(r.v)));
  const head = <><Pills value={acct} on={setAcct} options={["All", ...ok.accounts.map((a) => a.id)].map((a) => ({ id: a, label: a }))} /><Card><div className={wide ? "stats4 two" : "stats4"}>{[0, -5, -10, 5].map(tile)}</div></Card></>;
  const chart = <Card title={<Pills small value={draw} on={setDraw} options={[{ id: "long", label: "How long you are" }, { id: "risk", label: "Risk graph" }]} />} right={<span className="dim">{draw === "long" ? "US$ of the S&P" : "dashed: in 30 days"}</span>} grow><Chart option={option} /></Card>;
  const size = (
    <Card title={`Hedge in ${place?.id ?? MISSING}`} right={<Pills small value={String(at)} on={(v) => { setAt(Number(v)); setTyped(null); }} options={[0, -5, -10].map((m) => ({ id: String(m), label: m ? signed(m, "%") : "Now" }))} />} className="phg">
      <Pills small value={t} on={(v) => { setTool(v); setTyped(null); }} options={tools.map((k) => ({ id: k, label: TOOL[k].label }))} />
      {stop ? <div className="phg-q bad"><b>Check the size on the PC.</b> {stale ? (when ? `The positions here are old (${when.text.replace(/^Old: /, "")}), so a size would be wrong` : "The copy doesn't say when the positions were read, so a size could be wrong") : warn[0].text}.</div> : u ? <><div className="phg-n num"><b>{num(n)}</b><span>{long ? (t === "PUT" || t === "SH" ? "bought" : "sold") : "bought"}{n > 0 && <em className={over ? "dn" : ""}>{usd(need)} of {place?.excess == null ? MISSING : usd(place.excess)}</em>}</span><input type="range" min={0} max={most} step={1} value={n} aria-label="Size of the hedge" onChange={(e) => setTyped({ n: Number(e.target.value), key })} /></div>
        <div className="phg-c num">{[0, -5, -10].map((m) => { const k = cover(b.slope[J(m)], u, n, J(m)); return <span key={m}>{m ? signed(m, "%") : "Now"} <b>{k == null ? MISSING : pct(100 * k, false, 0)}</b></span>; })}<span>at −10% <b className={signClass(after.pnl[J(-10)])}>{pnl0(after.pnl[J(-10)])}</b></span></div></>
        : <div className="dim tiny">Can't price this one: {t === "PUT" ? ok.put_why : "no S&P price yet"}.</div>}
      {!stop && warn.length > 0 && <button className="phg-q" onClick={() => setLow("check")}>{warn[0].text}{warn.length > 1 ? ` · ${warn.length - 1} more` : ""}</button>}
    </Card>);
  const light = (on: boolean | undefined, name: string, say: string) => <div className="phg-l" key={name}><Chip t={on == null ? "n" : on ? "act" : "ok"}>{on == null ? "?" : on ? "on" : "off"}</Chip><div><b>{name}</b><span className="dim tiny">{say}</span></div></div>;
  const foot = (
    // On the small screen the lights take the height they need and the chart above gives way; the name list keeps paging by swipe.
    <Card grow={wide || low !== "when"} title={<Pills small value={low} on={setLow} options={[{ id: "who", label: "Who makes it" }, { id: "when", label: "When to hedge" }, ...(warn.length ? [{ id: "check" as const, label: `Check first ${warn.length}` }] : [])]} />}>
      {low === "check" ? <Paged items={warn} rowH={40} gap={4} empty="Nothing to check." render={(w) => <div key={w.text} className="phg-k"><b>{w.text}</b>{w.more && <span className="dim tiny clip1">{w.more.split("\n").join("; ")}</span>}</div>} />
        : low === "who" ? <Paged items={names} rowH={25} gap={3} empty="Nothing here." render={(r) => <div key={r.u} className="walkr num"><span>{r.u}</span><span className="bar mid"><i style={{ [r.v >= 0 ? "left" : "right"]: "50%", width: `${(50 * Math.abs(r.v)) / top}%`, background: css("--blue") }} /></span><b>{usd(100 * r.v)}</b></div>} />
        : <div className="phg-w">{light(tr.on, "S&P under its 200-day average", tr.why ?? (tr.on ? `since ${day(tr.since)}, off at a close over ${num(tr.back)}` : `turns on at a close under ${num(tr.line)}`))}
          {light(c.on, "VIX over VIX3M", c.why ?? `${num(c.term, 3)}, a warning only`)}
          {light(five == null ? undefined : five > ok.level.value, "Too long after a 5% fall", five == null ? "net value not known" : `${num(five, 2)}× NAV, your line is ${num(ok.level.value, 2)}×`)}</div>}
    </Card>);
  return wide ? <div className="grid2"><div className="col fill">{head}{chart}</div><div className="col fill">{size}{foot}</div></div> : <div className="col fill">{head}{chart}{size}{draw === "long" && foot}</div>;   // the risk graph needs the room of the lists
}
