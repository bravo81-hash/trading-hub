// Building a trade: ready-made structures, the legs one by one, and the option chain to buy and sell from.
import { useEffect, useState } from "react";
import { postJSON } from "../../ui/api";
import { Missing } from "../../ui/components";
import { day, num, pct, pnl0 } from "../../ui/fmt";
import { addLeg, nearestStrike, shiftExpiry, shiftStrikes, stepStrike, strikesOf, FIX, type Head, type Idea, type Leg, type Look, type MenuItem, type Quoted } from "./logic";

const short = (e: string) => day(e)?.replace(/^\w+\s/, "") ?? e;
/** The rough payoff of each ready-made structure at expiry, drawn from left (price falls) to right (price rises). */
const SHAPE: Record<string, string> = {
  zebra: "2,26 20,26 34,14 58,2", bull_call: "2,25 22,25 40,6 58,6", diagonal: "2,24 20,22 38,4 58,12", itm_diag: "2,26 24,10 40,7 58,13", csp: "2,28 26,9 58,9", bull_put: "2,25 14,25 28,8 58,8",
  long_call: "2,22 30,22 58,2", bear_put: "2,6 20,6 38,25 58,25", long_put: "2,2 30,22 58,22", a14: "2,26 14,26 26,2 36,14 58,14", put_bwb: "2,26 14,26 26,2 36,14 58,14", f49: "2,26 10,26 20,2 30,15 58,15", fly: "2,20 16,20 28,2 38,14 50,8 58,16",
};

/** The same for the ideas on an open trade: the line it had (faint) is left to the graph; this is only what it becomes. */
const AFTER: Record<string, string> = { diagonal: "2,24 20,22 38,4 58,12", later: "2,26 20,26 34,14 58,2", cap: "2,26 20,26 40,5 58,5", free: "2,24 30,24 58,2", half: "2,20 22,20 38,12 58,12", down: "2,26 16,11 58,11" };

export function Ideas({ x, on, sel, onPick }: { x: { rows: Idea[]; why: string | null } | null; on: (string | null)[]; sel: string | null; onPick: (i: Idea) => void }) {
  if (!x) return <p className="muted">Pricing a few changes to this trade…</p>;
  if (!x.rows.length) return <p className="muted">{x.why}</p>;
  return (
    <div className="md-menu md-ideas">
      {x.rows.map((i) => (
        <button key={i.key} className={`${sel === FIX + i.key ? "sel" : ""} ${on.includes(FIX + i.key) ? "in" : ""}`} onClick={() => onPick(i)} title={`${i.when}.\nIdeas to compare: ${i.tag}`}>
          <svg viewBox="0 0 60 30" aria-hidden="true"><path d="M2,18 H58" /><polyline points={AFTER[i.key] ?? "2,15 58,15"} /></svg>
          <span><b>{i.name}<em className={`num ${i.net == null ? "" : i.net >= 0 ? "up" : "dn"}`} title={i.net == null ? "A leg has no price" : i.net >= 0 ? "Cash in today, at the mid" : "Cash out today, at the mid"}>{pnl0(i.net) ?? "—"}</em></b><span>{i.say}</span></span>
        </button>))}
    </div>);
}

const NOT: Record<string, string> = { wait: "wait", missing: "can't tell", aside: "stand aside", fit: "" };

export function Start({ menu, busy, look, onPick, onBlank }: { look: Look | null; menu: MenuItem[]; busy: string | null; onPick: (m: MenuItem) => void; onBlank: () => void }) {
  return (
    <div className="md-menu">
      {menu.map((m) => (
        <button key={m.key} disabled={!m.ok || !!busy} onClick={() => onPick(m)} title={m.why ?? `${m.say}. ${m.card ? "Strikes picked by the deltas and days on the hub's own card; only Find ideas also checks the chart." : "A plain structure: the hub has no rules or tests for it."}`}>
          <svg viewBox="0 0 60 30" aria-hidden="true"><path d="M2,18 H58" /><polyline points={SHAPE[m.key] ?? "2,15 58,15"} /></svg>
          <span><b>{busy === m.key ? "Reading…" : m.name}{!!look?.fits[m.key] && <em className="fit" title={look.unsure ?? "Fits this chart and these option prices"}>{look.fits[m.key] === 1 ? "best fit" : "fits"}{look.unsure ? ", check earnings" : ""}</em>}{!look?.fits[m.key] && look?.marks?.[m.key] && <em className="no" title={`${look.marks[m.key].short}. ${look.marks[m.key].why}`}>{NOT[look.marks[m.key].state] ?? "not now"}</em>}{m.card && <i title="A strategy the hub has rules for"> ●</i>}</b><span>{m.ok ? m.say : m.why}</span></span>
        </button>))}
      <button disabled={!!busy} onClick={onBlank} title="An empty column: buy and sell from the option chain"><svg viewBox="0 0 60 30" aria-hidden="true"><path d="M30,6 V24 M21,15 H39" /></svg><span><b>Build my own</b><span>From the option chain</span></span></button>
    </div>
  );
}

export function LegEditor({ head, legs, quoted, onChange }: { head: Head; legs: Leg[]; quoted: Quoted[] | null; onChange: (l: Leg[]) => void }) {
  const set = (i: number, p: Partial<Leg>) => onChange(legs.map((l, k) => (k === i ? { ...l, ...p } : l)));
  const move = (next: Leg[] | null) => { if (next) onChange(next); };
  const up = shiftStrikes(head, legs, 1), down = shiftStrikes(head, legs, -1), later = shiftExpiry(head, legs, 1), sooner = shiftExpiry(head, legs, -1);
  return (
    <div className="md-legs num">
      {legs.map((l, i) => {
        const q = quoted?.find((x) => x.expiry === l.expiry && x.right === l.right && x.strike === l.strike), ks = strikesOf(head, l.expiry);
        return (
          <div key={i} className="md-leg">
            <button className={`qty ${l.qty > 0 ? "up" : "dn"}`} title="Click to turn this leg round: bought or sold" onClick={() => set(i, { qty: -l.qty })}>{l.qty > 0 ? "Buy" : "Sell"}</button>
            <span className="step"><button aria-label="One fewer" disabled={Math.abs(l.qty) === 1} onClick={() => set(i, { qty: l.qty - Math.sign(l.qty) })}>−</button><b>{Math.abs(l.qty)}</b><button aria-label="One more" onClick={() => set(i, { qty: l.qty + Math.sign(l.qty) })}>+</button></span>
            <select aria-label="Expiry" value={l.expiry} onChange={(e) => set(i, { expiry: e.target.value, strike: nearestStrike(strikesOf(head, e.target.value), l.strike) })}>
              {head.expiries.map((x) => <option key={x.expiry} value={x.expiry}>{short(x.expiry)} · {x.dte}d{x.monthly ? " M" : ""}</option>)}</select>
            <span className="step"><button aria-label="Strike down" onClick={() => set(i, { strike: stepStrike(ks, l.strike, -1) })}>◂</button>
              <select aria-label="Strike" value={l.strike} onChange={(e) => set(i, { strike: +e.target.value })}>{(ks.includes(l.strike) ? ks : [...ks, l.strike].sort((a, b) => a - b)).map((k) => <option key={k} value={k}>{k}</option>)}</select>
              <button aria-label="Strike up" onClick={() => set(i, { strike: stepStrike(ks, l.strike, 1) })}>▸</button></span>
            <button className="rt" title="Click for call or put" onClick={() => set(i, { right: l.right === "C" ? "P" : "C" })}>{l.right === "C" ? "Call" : "Put"}</button>
            <button className="x" aria-label="Remove this leg" onClick={() => onChange(legs.filter((_, k) => k !== i))}>✕</button>
            <span className="q" title={q ? `Bid ${num(q.bid, 2) ?? "—"}, ask ${num(q.ask, 2) ?? "—"}, volatility ${pct(100 * q.iv, false, 0)}` : undefined}>{q ? <><b>{num(q.mid, 2)}</b> · Δ {num(q.delta, 2) ?? "—"} · {pct(100 * q.iv, false, 0)}</> : <span className="muted">no price yet</span>}</span>
          </div>);
      })}
      {!legs.length && <p className="muted">No legs yet. Buy and sell on the Chain tab, or start from a ready-made one.</p>}
      {legs.length > 0 && <div className="md-shift"><span className="muted">All legs</span>
        <button disabled={!down} onClick={() => move(down)}>◂ strikes</button><button disabled={!up} onClick={() => move(up)}>strikes ▸</button>
        <button disabled={!sooner} onClick={() => move(sooner)}>◂ sooner</button><button disabled={!later} onClick={() => move(later)}>later ▸</button></div>}
    </div>
  );
}

type Side = { bid: number | null; ask: number | null; mid: number | null; delta: number | null; iv: number | null };
type Rung = { strike: number; C: Side; P: Side };

/** One expiry's calls and puts. Click an ask to buy one, a bid to sell one. */
export function Ladder({ head, legs, stamp, onChange, onHead }: { head: Head; legs: Leg[]; stamp: string; onChange: (l: Leg[]) => void; onHead: (h: Head) => void }) {
  const [exp, setExp] = useState(() => legs[0]?.expiry ?? head.expiries.find((x) => x.read)?.expiry ?? head.expiries[0]?.expiry);
  const [rows, setRows] = useState<Rung[] | null>(null), [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setErr(null);
    postJSON<{ rows: Rung[]; head: Head }>("/api/modeler/ladder", { ticker: head.ticker, expiry: exp }).then((x) => { if (live) { setRows(x.rows); onHead(x.head); } }).catch((e) => { if (live) { setRows(null); setErr(e.message); } });
    return () => { live = false; };
  }, [head.ticker, exp, stamp]);   // eslint-disable-line react-hooks/exhaustive-deps
  const at = head.spot, spotRow = rows?.findIndex((r) => r.strike <= at) ?? -1;
  const mine = (r: "C" | "P", k: number) => legs.find((l) => l.expiry === exp && l.right === r && l.strike === k)?.qty ?? 0;
  const cell = (r: "C" | "P", x: Rung, s: "bid" | "ask") => {
    const v = x[r][s], buy = s === "ask", q = mine(r, x.strike);
    return <td className={`${q && (q > 0) === buy ? (buy ? "bought" : "sold") : ""}`}>{v == null ? <Missing why="no quote" /> : <button className={buy ? "up" : "dn"} title={`${buy ? "Buy" : "Sell"} one ${x.strike} ${r === "C" ? "call" : "put"}`} onClick={() => onChange(addLeg(legs, { qty: buy ? 1 : -1, right: r, strike: x.strike, expiry: exp }))}>{v.toFixed(v < 100 ? 2 : 1)}</button>}</td>;
  };
  return (
    <div className="md-chain">
      <div className="md-chain-top"><select className="chip" aria-label="Expiry" value={exp} onChange={(e) => { setRows(null); setExp(e.target.value); }}>{head.expiries.map((x) => <option key={x.expiry} value={x.expiry}>{day(x.expiry)} · {x.dte} days{x.monthly ? " · monthly" : ""}</option>)}</select>
        <span className="muted">Click an <b className="up">ask</b> to buy, a <b className="dn">bid</b> to sell</span></div>
      {err ? <p className="wa">{err}</p> : !rows ? <p className="muted">Reading this expiry…</p> : (
        <table className="num"><thead><tr><th>Δ</th><th>Call bid</th><th>Ask</th><th>Strike</th><th>Put bid</th><th>Ask</th><th>Δ</th></tr></thead>
          <tbody>{rows.slice(0, 16).map((r, i) => (
            <tr key={r.strike} className={i === spotRow ? "spot" : ""}><td className="muted">{num(r.C.delta, 2) ?? "—"}</td>{cell("C", r, "bid")}{cell("C", r, "ask")}<th>{r.strike}</th>{cell("P", r, "bid")}{cell("P", r, "ask")}<td className="muted">{num(r.P.delta, 2) ?? "—"}</td></tr>))}</tbody></table>)}
    </div>
  );
}
