// All open on the new Desk (C32): every open trade in one list; the ticked ones become one graph over the market's move, on any mix of
// tickers (C31, api/risk_trades.py `mixed`). Nothing ticked means everything he sees. Heuristic: the hub's own model and betas.
import { useEffect, useMemo, useState } from "react";
import { useHub } from "../shell/context";
import { useLive } from "../shell/useLive";
import { getJSON } from "../ui/api";
import { Missing, Pill, Tag } from "../ui/components";
import { num, pnl0, signClass } from "../ui/fmt";
import { Pager, useRows } from "../ui/pagelist";
import { useGet, type J } from "../tabs/market/data";
import { datesOf, interp, split } from "./logic";
import { short } from "./bits";
import type { TradeGraph } from "../tabs/risk/trades/data";
import { MixedPic, Sliders, TradePic, type Curve } from "./Payoff";

export type Filter = "SPX" | "RUT" | "Stocks" | "All";
export const FILTERS: Filter[] = ["All", "SPX", "RUT", "Stocks"];
const kind = (u: string): Filter => (u.startsWith("SPX") ? "SPX" : u.startsWith("RUT") ? "RUT" : "Stocks");
const COLOURS = 8, colourOf = (i: number) => (i < COLOURS ? `var(--s${i + 1})` : "var(--muted)");

/** Every open trade of the account, its P&L as it streams. */
export function useOpen(account: string) {
  const { refreshTick } = useHub(), g = useGet("/api/manage", refreshTick), live = useLive();
  const rows = useMemo<J[] | null>(() => (g.data?.status === "ok" ? (g.data.trades as J[]).filter((r) => account === "All" || r.account === account).map((r) => { const x = live?.on ? live.trades[r.id] : undefined; return x?.pnl != null ? { ...r, pnl: x.pnl, pnl_pct: x.pct } : r; }) : null), [g.data, account, live]);
  return { rows, why: g.err ?? g.data?.why ?? "Loading your trades…" };
}

/** The names of the trades, with a box to see several as one. */
export function OpenList({ o, filter, setFilter, ticks, setTicks, on, open }: { o: ReturnType<typeof useOpen>; filter: Filter; setFilter: (f: Filter) => void; ticks: string[]; setTicks: (t: string[]) => void; on: string | null; open: (r: J) => void }) {
  const { account } = useHub(), rows = o.rows?.filter((r) => filter === "All" || kind(r.underlying) === filter) ?? [], { ref, n, page, setPage } = useRows(rows.length, 34, rows.findIndex((r) => r.id === on));
  useEffect(() => setPage(0), [filter, account]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!o.rows) return <p className="muted dk-none"><Missing why={o.why} /> {o.why}</p>;
  const tick = (id: string) => setTicks(ticks.includes(id) ? ticks.filter((x) => x !== id) : [...ticks, id]);
  return (
    <>
      <div className="dk-filter">{FILTERS.map((f) => <button key={f} className={f === filter ? "on" : ""} aria-pressed={f === filter} onClick={() => setFilter(f)}>{f}</button>)}{ticks.length > 0 && <button className="link" onClick={() => setTicks([])}>Untick</button>}</div>
      <div className="dk-open" ref={ref}>
        {rows.slice(page * n, (page + 1) * n).map((r) => { const i = ticks.indexOf(r.id), s = split(String(r.name)), act = r.do.rank <= 1 || r.do.tone === "r"; return (
          <div key={r.id} className={r.id === on ? "on" : ""}>
            <button role="checkbox" aria-checked={i >= 0} aria-label={`Show ${r.name} in the graph`} className="box" style={i >= 0 ? { background: colourOf(i), borderColor: colourOf(i) } : undefined} onClick={() => tick(r.id)}>{i >= 0 ? "✓" : ""}</button>
            <button className="nm" onClick={() => open(r)} title={`${r.name}, ${r.account}, ${short(r.expiry)}\n${r.do.label}: ${r.do.why}`}><span className="clip1"><b>{s.name}</b> {s.rest || short(r.expiry)}</span>{act && <Pill tone={r.do.tone}>{String(r.do.label).split(":")[0]}</Pill>}<em className={`num ${signClass(r.pnl)}`}>{pnl0(r.pnl) ?? <Missing why={r.why_no_pnl ?? "not priced"} />}</em></button>
          </div>); })}
        {!rows.length && <p className="muted">{o.rows.length ? "No open trade here." : "No open trades in this account."}</p>}
      </div>
      <Pager total={rows.length} n={n} page={page} setPage={setPage} />
      <p className="dk-hint">Tick trades to see them as one. Click a name to open that trade.</p>
    </>
  );
}

const OWN = "This includes what the trades made or lost so far; the bad day in the bottom strip and on Limits is counted from now. That one also guesses volatility another way: every option gains the same 1.5 points for each 1% of a fall, while here one with a long time left gains less. So trades with long far-dated options lose more here.";
const MOVES = [-0.07, -0.05, -0.03, 0, 0.03];
export function AllOpen({ o, filter, ticks }: { o: ReturnType<typeof useOpen>; filter: Filter; ticks: string[] }) {
  const { refreshTick } = useHub(), rows = o.rows ?? [], seen = rows.filter((r) => (ticks.length ? ticks.includes(r.id) : filter === "All" || kind(r.underlying) === filter) && !r.expired), ids = ticks.length ? ticks.filter((x) => seen.some((r) => r.id === x)) : seen.map((r) => r.id as string);
  const [days, setDays] = useState(0), [dv, setDv] = useState(0), [g, setG] = useState<J | null>(null), [err, setErr] = useState<string | null>(null), key = ids.join(","), feed = useLive(), streams = !!feed?.on;
  useEffect(() => {
    if (!key) { setG(null); return; }
    let live = true, busy = false;
    const load = () => { if (busy || document.hidden) return; busy = true; getJSON<J>(`/api/risk/mixed?ids=${encodeURIComponent(key)}&days=${days}&dv=${dv}&live=true`).then((x) => { if (live) { setG(x); setErr(null); } }).catch((e) => { if (live) setErr(e.message); }).finally(() => { busy = false; }); };
    const wait = window.setTimeout(load, 120), t = streams ? window.setInterval(load, 15_000) : 0;
    return () => { live = false; window.clearTimeout(wait); window.clearInterval(t); };
  }, [key, days, dv, refreshTick, streams]);
  // all on one ticker: they share a price, so the graph can show strikes, breakevens and the usual range as for one trade (C29)
  const same = ids.length > 0 && new Set(seen.filter((r) => ids.includes(r.id)).map((r) => r.underlying)).size === 1, [one, setOne] = useState<{ key: string; g: TradeGraph } | null>(null);
  useEffect(() => {
    if (!same) { setOne(null); return; }
    let live = true, busy = false;
    const load = () => { if (busy || document.hidden) return; busy = true; getJSON<TradeGraph>(`/api/risk/together?ids=${encodeURIComponent(key)}&days=${days}&dv=${dv}&live=true`).then((x) => { if (live) setOne({ key, g: x }); }).catch(() => { if (live) setOne(null); }).finally(() => { busy = false; }); };      // it failed: the graph over the market's move stays
    const wait = window.setTimeout(load, 120), t = streams ? window.setInterval(load, 15_000) : 0;
    return () => { live = false; window.clearTimeout(wait); window.clearInterval(t); };
  }, [same, key, days, dv, refreshTick, streams]);
  const priced = same && one?.key === key && one.g.status === "ok" ? one.g : null;
  const ok = g?.status === "ok" && g.steps?.length ? g : null, main = ok && (days || dv) ? ok.dated : null, now = ok ? (main ?? ok.steps[0].ys) : null, at = (m: number) => (ok && now ? interp(ok.xs, now, m) : null);
  const pcts = useMemo(() => ok?.xs.map((v: number) => 100 * v) as number[] | undefined, [ok]), curves = useMemo<Curve[] | null>(() => (ok ? datesOf(ok.steps as Curve[], days || dv ? { days, ys: ok.dated } : null) : null), [ok]),   // eslint-disable-line react-hooks/exhaustive-deps
    half = seen.filter((r) => r.pnl == null).map((r) => r.name as string), word = `${ids.length} trade${ids.length === 1 ? "" : "s"}`, then = days || dv ? "then" : "now";
  const adds: { id: string; name: string; v: number }[] = ok ? (ok.parts as J[]).map((p) => ({ id: p.id, name: p.name, v: (interp(ok.xs, p.today, -0.05) ?? 0) - (interp(ok.xs, p.today, 0) ?? 0) })).sort((a, b) => a.v - b.v) : [], big = Math.max(1, ...adds.map((a) => Math.abs(a.v)));
  const line = (l: string, v: number | null | undefined, unit: string, tip: string) => <div title={tip}><span>{l}</span><b className={`num ${signClass(v)}`}>{v == null ? <Missing why="not priced" /> : `${pnl0(v)}${unit}`}</b></div>;
  return (
    <>
      <section className="panel dk-pic" aria-label="Your trades as one">
        <div className="dk-head"><div><h2><b>{!o.rows ? "All open trades as one" : ticks.length ? (ids.length === 1 ? "One trade" : `${word} as one`) : filter === "All" ? `All ${word} as one` : `${word} on ${filter === "Stocks" ? "stocks" : filter} as one`}</b></h2><span className="muted">{priced ? "What they make together at every price" : "Each trade moves with the market by its own beta"} <Tag kind="heuristic" /></span></div><span className="muted" title={OWN}>What they made so far is in it. {priced ? "Along the bottom: its price" : "Along the bottom: how far the market moves"}</span></div>
        <Sliders days={days} setDays={setDays} most={ok ? ok.steps[ok.steps.length - 1].days : 30} dv={dv} setDv={setDv} here={at(0)} label={priced ? "at this price" : "market unchanged"} />
        {priced ? <TradePic g={priced} id={`mixed|${key}`} days={days} moved={!!(days || dv)} /> : ok ? <MixedPic id={`mixed|${key}`} title={`${word} as one`} levels={pcts!} steps={curves!} now={at(0)} greeks={ok.greek_lines ?? null} /> : <p className={`dk-fill ${err || (g && g.status !== "ok") ? "wa" : "muted"}`}>{err ?? g?.why ?? (ids.length ? "Adding them up…" : o.rows ? "No open trade to draw." : o.why)}</p>}
        <div className="dk-four five">{MOVES.map((m) => <div key={m} title={at(m) != null && at(0) != null && m ? `${pnl0(at(m)! - at(0)!)} from ${then}. ${OWN}` : undefined}><span>Market {m ? `${m > 0 ? "+" : "−"}${Math.round(Math.abs(100 * m))}%` : "0%"}</span><b className={`num ${signClass(at(m))}`}>{pnl0(at(m)) ?? <Missing why="not priced" />}</b></div>)}</div>
      </section>
      <section className="panel dk-act" aria-label="Together">
        <h3>Together</h3>
        <div className="dk-list">{line("P&L now", ok?.pnl_now, "", "At the middle of bid and ask")}{line("Moves with the market", ok?.delta_1pct, " per 1%", "What a 1% rise of the S&P 500 makes or loses now")}{line("Time pays", ok?.theta, " a day", "What one day makes or costs now")}{line("Volatility up 1", ok?.wvega, "", "Vega, weighted for how far off each expiry is")}</div>
        <h3 title={`Each trade's change from ${then} if the market falls 5%`}>What each adds if the market falls 5%</h3>
        <div className="dk-adds">{adds.slice(0, 9).map((a) => <div key={a.id}><span className="clip1">{a.name}</span><b className={`num ${signClass(a.v)}`}>{pnl0(a.v)}</b><i><i style={{ width: `${(100 * Math.abs(a.v)) / big}%`, background: ticks.length ? colourOf(ticks.indexOf(a.id)) : a.v < 0 ? "var(--red)" : "var(--green)" }} /></i></div>)}
          {adds.length > 9 && <p className="muted">And {adds.length - 9} more, together {pnl0(adds.slice(9).reduce((s, a) => s + a.v, 0))}</p>}</div>
        <div className="dk-foot">{half.length > 0 && <p className="wa">Partly a guess, a leg has no price: {half.join(", ")}</p>}{!!g?.left_out?.length && <p className="wa">Left out, no price: {g.left_out.map((x: J) => x.name ?? x).join(", ")}</p>}{!!g?.guessed?.length && <p className="muted">No beta read for {g.guessed.map((x: J) => x.name ?? x).join(", ")}: counted as moving {num(1)} for 1.</p>}<p className="note">Click a name for that trade's own picture, plan and order.</p></div>
      </section>
    </>
  );
}
