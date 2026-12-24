// Ideas › Modeler (24 Dec 2026, Bhavik: "input a ticker and it would fetch right info from TWS and show risk profile … compare with
// different scenario or trade structure … then stage it … for existing trades compare existing, modeled, combined … like OptionNet
// Explorer"). Prices and figures come from api/modeler.py. Nothing here places an order: Stage makes a ticket, he transmits in TWS.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, ITabs, Missing, Tag } from "../../ui/components";
import { day, num, pct, pnl0, signClass, timeET } from "../../ui/fmt";
import { useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import { SendToStage } from "../index/send";
import { combosFor, sourceOf } from "../index/stage";
import { Graph } from "../risk/trades/TradeGraph";
import { DraftPlan } from "../plan/Draft";
import type { Own } from "../plan/logic";
import { Curves, Heat, type Curve, type When } from "./Curves";
import { Ladder, LegEditor, Start } from "./Legs";
import { addLeg, alive, best, COLOR, freeSlot, legWords, lotsThatFit, MAX, restore, SLOTS, ticketsOf, type Base, type Facts, type Figures, type Head, type Leg, type MenuItem, type Opened, type Result, type Scenario } from "./logic";

const SOURCE = { tws: "TWS", yahoo: "Yahoo, about 15 min late", demo: "demo prices" };
const RECHECK_MS = 60_000, WAIT_MS = 220;
const read = (k: string): unknown => { try { return JSON.parse(localStorage.getItem(k) ?? "null"); } catch { return null; } };
const write = (k: string, v: unknown) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window */ } };
const slotKey = (t: string, base: string | null) => `hub.model.${t}${base ? `.${base}` : ""}`;
/** One trade's plan values follow its legs: another strike is another plan. */
const planKey = (r: Result) => `${r.lots}|${legWords(r.legs)}`;
const usd = (v: number | null | undefined) => pnl0(v);

export default function ModelTab() {
  const { sub, params } = useRoute();
  if (sub === "desk") return <iframe className="fit md-desk" src="/desk" title="Study desk" />;
  return <Modeler key={`${params.t ?? ""}|${params.base ?? ""}`} t0={params.t?.toUpperCase() ?? null} base0={params.base ?? null} />;
}

function Modeler({ t0, base0 }: { t0: string | null; base0: string | null }) {
  const { account, refreshTick } = useHub();
  const [ticker, setTicker] = useState<string | null>(() => t0 ?? (read("hub.model.last") as string | null));
  const [typed, setTyped] = useState("");
  const [o, setO] = useState<Opened | null>(null), [err, setErr] = useState<string | null>(null), [opening, setOpening] = useState(false);
  const [base, setBase] = useState<string | null>(base0);
  const [sc, setSc] = useState<Scenario[]>([]), [sel, setSel] = useState("A");
  const [f, setF] = useState<Figures | null>(null), [figErr, setFigErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null), [left, setLeft] = useState<"start" | "legs" | "chain">("start");
  const [days, setDays] = useState(0), [dv, setDv] = useState(0);
  const [own, setOwn] = useState<Record<string, Own>>({});   // his target, stop and date for each trade, by its legs
  const input = useRef<HTMLInputElement>(null), asked = useRef(0);

  const build = useCallback((t: string, m: MenuItem) => postJSON<{ legs: Leg[] }>("/api/modeler/build", { ticker: t, shape: m.key }).then((x): Omit<Scenario, "id"> => ({ name: m.name, shape: m.key, lots: 1, legs: x.legs })), []);

  const open = useCallback((t: string, b: string | null, fresh = false) => {
    const n = ++asked.current;
    setOpening(true); setErr(null);
    postJSON<Opened>("/api/modeler/open", { ticker: t, fresh }).then(async (x) => {
      if (n !== asked.current) return;
      setO(x); setTicker(x.head.ticker); write("hub.model.last", x.head.ticker);
      if (fresh) return;
      const kept = alive(x.head, restore(read(slotKey(x.head.ticker, b))));
      setF(null); setDays(0); setDv(0); setSc(kept); setSel(kept[0]?.id ?? "A"); setLeft(b ? "chain" : kept.length ? "legs" : "start");
      if (kept.length || b) return;
      // nothing here yet: three different ideas to look at, so the page is never empty
      const want = x.head.index ? ["a14", "put_bwb", "bull_put"] : ["bull_call", "diagonal", "bull_put"];
      const got = await Promise.all(x.menu.filter((m) => m.ok && want.includes(m.key)).map((m) => build(x.head.ticker, m).catch(() => null)));
      if (n === asked.current) setSc(got.filter((g): g is Omit<Scenario, "id"> => !!g).map((g, i) => ({ ...g, id: SLOTS[i] })));
    }).catch((e) => { if (n === asked.current) { setErr(e.message); if (!fresh) setO(null); } }).finally(() => { if (n === asked.current) setOpening(false); });
  }, [build]);
  useEffect(() => { if (ticker) open(ticker, base); else input.current?.focus(); }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  const head = o?.head ?? null, name = head?.ticker ?? null;
  useEffect(() => { if (name && (sc.length || f)) write(slotKey(name, base), sc); }, [sc]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Figures follow every change, a moment after the last one; and once a minute the prices in use are read again.
  const say = JSON.stringify({ ticker: name, scenarios: sc, base, account, days, dv });
  useEffect(() => {
    if (!name || (!sc.length && !base)) { setF(null); return; }
    let live = true, wait = 0;
    const ask = () => postJSON<Figures>("/api/modeler/figures", JSON.parse(say)).then((x) => { if (live) { setF(x); setFigErr(null); setO((p) => (p && p.head.ticker === x.head.ticker ? { ...p, head: x.head } : p)); } }).catch((e) => { if (live) setFigErr(e.message); });
    wait = window.setTimeout(ask, WAIT_MS);
    const t = window.setInterval(() => { if (!document.hidden) ask(); }, RECHECK_MS);
    return () => { live = false; window.clearTimeout(wait); window.clearInterval(t); };
  }, [say, refreshTick]);   // eslint-disable-line react-hooks/exhaustive-deps

  const cur = sc.find((s) => s.id === sel) ?? null;
  const setLegs = (legs: Leg[]) => setSc((p) => {
    const id = p.some((s) => s.id === sel) ? sel : freeSlot(p) ?? sel;
    if (id !== sel) setSel(id);
    return p.some((s) => s.id === id) ? p.map((s) => (s.id === id ? { ...s, legs } : s)) : [...p, { id, name: base ? "Adjustment" : "My own", shape: null, lots: 1, legs }].sort((a, b) => a.id.localeCompare(b.id));
  });
  const put = (x: Omit<Scenario, "id">) => {   // a new column while there is room, else the chosen one is replaced
    const id = freeSlot(sc) ?? sel;
    setSc((p) => [...p.filter((s) => s.id !== id), { ...x, id }].sort((a, b) => a.id.localeCompare(b.id)));
    setSel(id);
  };
  const start = (m: MenuItem) => { if (!name) return; setBusy(m.key); setFigErr(null); build(name, m).then((x) => { put(x); setLeft("legs"); }).catch((e) => setFigErr(e.message)).finally(() => setBusy(null)); };
  const drop = (id: string) => { const rest = sc.filter((s) => s.id !== id); setSc(rest); write(slotKey(name!, base), rest); if (sel === id) setSel(rest[0]?.id ?? "A"); };
  const goTicker = () => { const t = typed.trim(); if (t) { setTyped(""); setBase(null); open(t, null); } };
  const pickBase = (id: string) => { const b = id || null, kept = alive(head!, restore(read(slotKey(name!, b)))); setBase(b); setF(null); setSc(kept); setSel(kept[0]?.id ?? "A"); setLeft(b ? "chain" : kept.length ? "legs" : "start"); };

  return (
    <div className="md fit">
      <div className="panel md-top">
        <form onSubmit={(e) => { e.preventDefault(); goTicker(); }}><input ref={input} value={typed} onChange={(e) => setTyped(e.target.value.toUpperCase())} placeholder={name ? `${name} · type another` : "Ticker: AAPL, SPY, SPX"} aria-label="Ticker" />
          <button className="btn primary" disabled={!typed.trim() || opening}>{opening ? "Reading…" : "Open"}</button></form>
        {head && <Facts0 head={head} />}
        {o && o.held.length > 0 && <select className="chip" aria-label="What to model" value={base ?? ""} onChange={(e) => pickBase(e.target.value)} title="Model a new trade, or changes on top of one you hold">
          <option value="">A new trade</option>{o.held.map((h) => <option key={h.id} value={h.id}>Change: {h.name} · {h.account}</option>)}</select>}
        {head && <button className="btn" disabled={opening} onClick={() => open(head.ticker, base, true)} title="Read the price and the options again">{opening ? "Reading…" : "Read again"}</button>}
      </div>
      {!o || !head ? <div className="panel md-empty">{err ? <Banner tone="r" title={err} /> : opening ? <p className="muted">Reading {typed || ticker}: its price, expiries and the strikes worth looking at. About 10 seconds.</p>
        : <><h3>Type a ticker to start</h3><p className="muted">The hub reads its options from TWS and puts three trades side by side. Change any strike or expiry, add your own, then send the one you like to Stage.</p></>}</div>
        : <>
          <Cards sc={sc} f={f} sel={sel} onSel={(id) => { setSel(id); if (left === "start") setLeft("legs"); }} onDrop={drop} onLots={(id, n) => setSc((p) => p.map((s) => (s.id === id ? { ...s, lots: n } : s)))} onCopy={(s) => put({ name: s.name, shape: s.shape, lots: s.lots, legs: s.legs })} onAdd={() => setLeft("start")} />
          <div className="panel md-left">
            <ITabs items={[{ id: "start", label: base ? "Add a structure" : "Start from" }, { id: "legs", label: `Legs${cur ? ` of ${cur.id}` : ""}` }, { id: "chain", label: "Chain" }]} value={left} onChange={setLeft} />
            {left === "start" ? <Start menu={o.menu} busy={busy} onPick={start} onBlank={() => { put({ name: base ? "Adjustment" : "My own", shape: null, lots: 1, legs: [] }); setLeft("chain"); }} />
              : left === "legs" ? <>{base && f?.base?.status === "ok" && <HeldLegs b={f.base} legs={cur?.legs ?? []} onChange={setLegs} />}<LegEditor head={head} legs={cur?.legs ?? []} quoted={f?.scenarios.find((x) => x.id === sel)?.legs ?? null} onChange={setLegs} /></>
              : <>{base && f?.base?.status === "ok" && <HeldLegs b={f.base} legs={cur?.legs ?? []} onChange={setLegs} />}<Ladder head={head} legs={cur?.legs ?? []} stamp={head.fetched_at} onChange={setLegs} onHead={(h) => setO((p) => (p ? { ...p, head: h } : p))} /></>}
          </div>
          <Picture f={f} err={figErr} sel={sel} base={base} days={days} setDays={setDays} dv={dv} setDv={setDv} account={account} own={own} setOwn={setOwn} />
          <Compare f={f} sel={sel} base={base} demo={o.demo} account={account} head={head} onSel={setSel} own={own} />
        </>}
    </div>
  );
}

function Facts0({ head: h }: { head: Head }) {
  const e = h.events, old = h.source !== "tws", sh = (d: string) => day(d)?.replace(/^\w+\s/, "");
  return (
    <div className="md-facts num">
      <span><b className="tk">{h.ticker}</b> <b>{num(h.spot, h.spot < 1000 ? 2 : 0)}</b></span>
      <span title="The volatility its at-the-money options are priced at"><i>IV</i> <b>{pct(h.iv == null ? null : 100 * h.iv, false, 0) ?? <Missing why="no at-the-money quote" />}</b></span>
      {!h.index && <span title="A trade open over earnings can gap past any stop"><i>Earnings</i> <b>{e.earnings ? sh(e.earnings) : <Missing why="date unknown: check it before you trade" />}</b></span>}
      {e.dividend?.date && <span><i>Ex-div</i> <b>{sh(e.dividend.date)}</b></span>}
      <span className={old ? "wa" : "muted"} title={h.why_not_tws ?? undefined}>{SOURCE[h.source]}{h.source !== "demo" && ` · ${timeET(h.fetched_at) ?? "?"}`}{h.source === "tws" && !h.open_market ? " · market shut" : ""}</span>
    </div>
  );
}

/** The trades side by side, one card each: what it costs, and how the most it can make sits against the most it can lose. */
function Cards({ sc, f, sel, onSel, onDrop, onLots, onCopy, onAdd }: { sc: Scenario[]; f: Figures | null; sel: string; onSel: (id: string) => void; onDrop: (id: string) => void; onLots: (id: string, n: number) => void; onCopy: (s: Scenario) => void; onAdd: () => void }) {
  return (
    <div className="md-cards">
      {sc.map((s) => {
        const r = f?.scenarios.find((x) => x.id === s.id), x = r?.status === "ok" ? r.figures : null, i = SLOTS.indexOf(s.id);
        const g = x?.max_gain ?? null, l = x?.max_loss ?? null, span = (g ?? 0) - (l ?? 0) || 1;
        return (
          <div key={s.id} className={`panel md-card ${s.id === sel ? "on" : ""}`} style={{ "--c": `var(${COLOR[i]})` } as React.CSSProperties} onClick={() => onSel(s.id)}>
            <div className="l1"><b className="slot">{s.id}</b><b className="nm" title={s.name}>{s.name}</b>
              <span className="step" onClick={(e) => e.stopPropagation()}><button aria-label="One lot fewer" disabled={s.lots <= 1} onClick={() => onLots(s.id, s.lots - 1)}>−</button><b title="Lots">{s.lots}×</b><button aria-label="One lot more" disabled={s.lots >= 50} onClick={() => onLots(s.id, s.lots + 1)}>+</button></span>
              {sc.length < MAX && <button className="ic" title="Copy to a new column, to try a change" onClick={(e) => { e.stopPropagation(); onCopy(s); }}>⧉</button>}<button className="ic" aria-label={`Remove ${s.name}`} title="Remove" onClick={(e) => { e.stopPropagation(); onDrop(s.id); }}>✕</button></div>
            <div className="l2 num" title={legWords(s.legs)}>{s.legs.length ? legWords(s.legs) : "no legs yet"}</div>
            {x ? <div className="l3 num"><span className="dn">{l == null ? "no limit" : usd(l)}</span>
              <span className="bar">{l != null && g != null ? <><i className="r" style={{ width: `${(-100 * l) / span}%` }} /><i className="g" style={{ width: `${(100 * g) / span}%` }} /></> : <><i className={l == null ? "r open" : "r"} style={{ width: "50%" }} /><i className={g == null ? "g open" : "g"} style={{ width: "50%" }} /></>}</span>
              <span className="up">{g == null ? "no limit" : usd(g)}</span></div>
              : <div className="l3 muted">{r?.why ?? "Working it out…"}</div>}
          </div>);
      })}
      {sc.length < MAX && <button className="md-add" onClick={onAdd}>+ Compare another</button>}
    </div>
  );
}

/** The legs he holds: one click models closing one. */
function HeldLegs({ b, legs, onChange }: { b: Base; legs: Leg[]; onChange: (l: Leg[]) => void }) {
  return (
    <div className="md-held num"><b>You hold</b>
      {b.legs.map((l) => {
        const off = legs.find((x) => x.expiry === l.expiry && x.right === l.right && x.strike === l.strike && x.qty * l.qty < 0), leg: Leg = { qty: -l.qty, right: l.right as "C" | "P", strike: l.strike, expiry: l.expiry };
        return <button key={`${l.strike}${l.right}${l.expiry}`} className={off ? "off" : ""} title={off ? "Being closed in this model. Click to keep it" : "Click to model closing this leg"}
          onClick={() => onChange(off ? legs.filter((x) => x !== off) : addLeg(legs, leg))}><span className={l.qty > 0 ? "up" : "dn"}>{num(l.qty, 0, true)}</span> {l.strike}{l.right} {day(l.expiry)?.replace(/^\w+\s/, "")} · {num(l.mid, 2) ?? "?"}<i>{off ? "closing ✓" : "close"}</i></button>;
      })}
    </div>
  );
}

/** The picture: one trade with its five dates, several over each other, or profit and loss by price and date. */
function Picture({ f, err, sel, base, days, setDays, dv, setDv, account, own, setOwn }: { account: string; own: Record<string, Own>; setOwn: (o: Record<string, Own>) => void; f: Figures | null; err: string | null; sel: string; base: string | null; days: number; setDays: (n: number) => void; dv: number; setDv: (n: number) => void }) {
  const [tab, setTab] = useState<"graph" | "table" | "plan">("graph");
  const [off, setOff] = useState<Set<string>>(new Set());
  const [lines, setLines] = useState<When[]>(["today", "expiry"]);
  const all = useMemo<Curve[]>(() => {
    if (!f) return [];
    const good = f.scenarios.filter((x) => x.status === "ok"), color = (id: string) => COLOR[SLOTS.indexOf(id)];
    if (!base) return good.map((x) => ({ id: x.id, label: `${x.id} ${x.name}`, color: color(x.id), graph: x.graph }));
    const cur = good.find((x) => x.id === sel), held: Curve[] = f.base?.status === "ok" ? [{ id: "existing", label: "Existing", color: "--dim", graph: f.base.graph }] : [];
    return cur?.combined ? [...held, { id: "modeled", label: "Modeled", color: "--violet", graph: cur.graph }, { id: "combined", label: "Combined", color: "--blue", graph: cur.combined.graph }] : held;
  }, [f, base, sel]);
  const on = all.filter((c) => !off.has(c.id)), shown = on.length ? on : all.slice(-1);
  const res = f?.scenarios.find((x) => x.id === sel && x.status === "ok") as Result | undefined, em = (res ?? f?.scenarios.find((x) => x.status === "ok"))?.figures.em ?? f?.base?.figures?.em ?? null;
  const max = Math.max(1, ...(f?.scenarios ?? []).filter((x) => x.status === "ok").map((x) => x.figures.dte), ...(f?.base?.status === "ok" ? [f.base.figures.dte] : []));
  const only = (id: string) => setOff(new Set(all.filter((c) => c.id !== id).map((c) => c.id)));
  const flip = (id: string) => setOff((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const one = shown.length === 1 ? shown[0] : null;
  const draft = res && f && !base ? { source: sourceOf(f.head.ticker), symbol: f.head.ticker, account, strategy: res.strategy, quantity: res.lots, max_loss: res.figures.max_loss == null ? null : -res.figures.max_loss / res.lots, combos: combosFor(res.strategy, res.name, ticketsOf(res)[0].legs) } : null;
  return (
    <div className="panel md-pic">
      <div className="md-pic-top">
        <ITabs items={[{ id: "graph", label: "Graph" }, { id: "table", label: "Price × date" }, { id: "plan", label: "Plan" }]} value={tab} onChange={setTab} />
        {tab === "graph" && all.length > 1 && all.map((c) => <button key={c.id} className={`chip ${off.has(c.id) ? "" : "on"}`} style={{ borderColor: `var(${c.color})`, opacity: off.has(c.id) ? 0.5 : 1 }} onClick={() => flip(c.id)} onDoubleClick={() => only(c.id)} title="Click to show or hide it, double-click to see it alone with five dates"><i style={{ background: `var(${c.color})` }} />{base ? c.label : c.id}</button>)}
        {tab === "graph" && !one && <span className="md-when">{(["today", "dated", "expiry"] as When[]).map((w) => <button key={w} className={lines.includes(w) ? "on" : ""} onClick={() => setLines((p) => (p.includes(w) ? (p.length > 1 ? p.filter((x) => x !== w) : p) : [...p, w]))}>{w === "today" ? "Today" : w === "dated" ? `+${days}d` : "Expiry"}</button>)}</span>}
        {tab !== "graph" && res && <span className="muted">{base ? "The trade with these changes" : `${res.id} ${res.name}`}</span>}
      </div>
      {!f || !all.length ? <p className="muted" style={{ padding: 10 }}>{err ? <span className="wa">{err}</span> : f?.scenarios.find((x) => x.why)?.why ?? f?.base?.why ?? "Pick a structure to see what it does."}</p>
        : tab === "table" ? (res ? <Heat t={res.table} on={res.name} /> : <p className="muted">Pick a trade that has prices.</p>)
        : tab === "plan" ? (res && draft ? <DraftPlan body={draft} own={own[planKey(res)] ?? {}} setOwn={(o) => setOwn({ ...own, [planKey(res)]: o })} /> : <p className="muted" style={{ padding: 10 }}>{base ? "The plan of a trade you hold is in Book › Manage. A change closes or adds legs: its plan is worked out again once it is filled." : "Pick a trade that has prices."}</p>)
        : one ? <Graph t={one.graph} days={days} compact fill em={em} /> : <Curves curves={shown} lines={lines} days={days} em={em} />}
      {tab !== "plan" && <div className="md-knobs num">
        <label title="Move the dated line forward: what the trade is worth after this many days"><span>Days from now</span><input type="range" min={0} max={max} value={Math.min(days, max)} onChange={(e) => { const n = +e.target.value; setDays(n); if (n && !lines.includes("dated")) setLines((p) => [...p, "dated"]); }} /><b>{Math.min(days, max)}</b></label>
        <label title="What if options got dearer or cheaper? Volatility points added to every leg"><span>Volatility</span><input type="range" min={-15} max={30} value={Math.round(100 * dv)} onChange={(e) => setDv(+e.target.value / 100)} /><b>{dv > 0 ? "+" : ""}{Math.round(100 * dv)} pts</b></label>
        {(days > 0 || dv !== 0) && <button className="link" onClick={() => { setDays(0); setDv(0); }}>Reset</button>}
        {err && f && <span className="wa clip1" title={err}>{err}</span>}
        {em != null && <span className="muted em" title="One expected move to expiry, from the options' own volatility: the price ends inside it about two times in three"><i /> ±{num(em, em < 100 ? 1 : 0)} expected</span>}
      </div>}
    </div>
  );
}

type Line = { label: string; tip: string; of: (x: Facts) => number | null | undefined; show: (x: Facts) => React.ReactNode; good: "up" | "down" | null; bar?: boolean };
const LINES: Line[] = [
  { label: "Cost", tip: "What you pay (debit) or are paid (credit) for all lots, at the middle of bid and ask", of: (x) => x.fill?.mid, show: (x) => (x.fill ? <>{x.fill.mid >= 0 ? "" : "+"}{usdAbs(x)} <i className="dc">{x.fill.mid >= 0 ? "debit" : "credit"}</i></> : "—"), good: null },
  { label: "Max gain", tip: "At the first expiry. For a trade with a later leg it is an estimate at today's volatility", of: (x) => x.max_gain, show: (x) => (x.max_gain == null ? "no limit" : <b className="up">{usd(x.max_gain)}</b>), good: null },
  { label: "Max loss", tip: "At the first expiry, at any price", of: (x) => (x.max_loss == null ? null : -x.max_loss), show: (x) => (x.max_loss == null ? <b className="dn">no limit</b> : <b className="dn">{usd(x.max_loss)}</b>), good: "down" },
  { label: "Return / risk", tip: "The most it can make, as a share of what it ties up", of: (x) => x.roc, show: (x) => (x.roc == null ? "—" : `${num(x.roc)}%`), good: null },
  { label: "Profit odds", tip: "How often the price ends where the trade makes money, going by what its options cost. It says nothing about taking profit early: the Plan tab shows that", of: (x) => 100 * x.pop, show: (x) => `${num(100 * x.pop)}%`, good: "up", bar: true },
  { label: "Breakeven", tip: "Prices at the first expiry where it neither makes nor loses", of: () => null, show: (x) => (x.breakevens.length ? x.breakevens.map((b) => num(b, b < 1000 ? 1 : 0)).join(" · ") : "—"), good: null },
  { label: "If flat", tip: "The result at the first expiry with the price where it is now", of: (x) => x.flat, show: (x) => <span className={signClass(x.flat)}>{usd(x.flat)}</span>, good: "up" },
  { label: "Theta, a day", tip: "What one day passing earns (+) or costs (−) now", of: (x) => x.greeks.theta, show: (x) => <span className={signClass(x.greeks.theta)}>{usd(x.greeks.theta)}</span>, good: "up" },
  { label: "If it rises 1%", tip: "What a 1% rise makes or costs today. A 1% fall does about the opposite", of: () => null, show: (x) => <span className={signClass(x.greeks.dollar_delta_1pct)}>{usd(x.greeks.dollar_delta_1pct)}</span>, good: null },
  { label: "Vega, +1 pt", tip: "Vega: what one point more volatility makes or costs", of: () => null, show: (x) => <span className={signClass(x.greeks.vega)}>{usd(x.greeks.vega)}</span>, good: null },
  { label: "Spread cost", tip: "What buying at the ask and selling at the bid costs against the mid. A limit order at the mid tries to save it", of: (x) => x.fill?.slip, show: (x) => (x.fill?.slip == null ? "—" : `$${num(x.fill.slip)}`), good: "down" },
];
const usdAbs = (x: Facts) => `$${num(Math.abs(cost(x) ?? 0))}`;
const cost = (x: Facts) => (x.fill ? 100 * x.fill.mid : null);

/** Every figure side by side, the best one marked, what the hub says about each, and the way to Stage. */
function Compare({ f, sel, base, demo, account, head, onSel, own }: { own: Record<string, Own>; f: Figures | null; sel: string; base: string | null; demo: boolean; account: string; head: Head; onSel: (id: string) => void }) {
  const { openDrawer } = useHub();
  const good = (f?.scenarios ?? []).filter((x) => x.status === "ok"), cur = good.find((x) => x.id === sel);
  const cols: { id: string; label: string; color: string; x: Facts }[] = base
    ? [...(f?.base?.status === "ok" ? [{ id: "existing", label: "Existing", color: "--dim", x: f.base.figures }] : []), ...(cur?.combined ? [{ id: "m", label: "Modeled", color: "--violet", x: cur.figures }, { id: "c", label: "Combined", color: "--blue", x: cur.combined.figures }] : [])]
    : good.map((x) => ({ id: x.id, label: x.id, color: COLOR[SLOTS.indexOf(x.id)], x: x.figures }));
  const acct = base ? f?.base?.account ?? account : account;
  const stage = () => {
    if (!cur) return;
    openDrawer({ title: `${cur.name} on ${head.ticker}`, sub: acct, body: <>{ticketsOf(cur).map((t) => (
      <div key={t.title}>{ticketsOf(cur).length > 1 && <h3>{t.title}</h3>}
        <SendToStage bare closing={t.kind === "close"} rolling={t.kind === "roll"} lots0={t.lots} source={sourceOf(head.ticker)} symbol={head.ticker} account={acct} strategy={cur.strategy} maxLoss={t.maxLoss} own0={own[planKey(cur)]}
          name={`${t.kind === "close" ? "Close part of" : t.kind === "roll" ? "Roll" : ""} ${base && f?.base ? f.base.name : `${cur.name} ${head.ticker}`}`.trim()}
          combos={t.kind === "roll" ? [{ name: "Roll", legs: t.legs }] : combosFor(cur.strategy, t.kind === "close" ? "Close" : cur.name, t.legs)} />
      </div>))}</> });
  };
  const why = demo ? "Demo book: there is nothing real to trade" : !cur ? "Pick a trade with prices first" : cur.order.why ? `Can't be staged: ${cur.order.why}` : acct === "All" ? "Pick one account in the top bar first" : null;
  return (
    <div className="panel md-cmp">
      {cols.length ? <table className={`num ${cols.length > (base ? 2 : 3) ? "four" : ""}`}>
        <thead><tr><th>{base ? "With your changes" : "Side by side"}</th>{cols.map((c) => <th key={c.id} className={c.id === sel ? "on" : ""} style={{ color: `var(${c.color})` }} onClick={() => { if (!base) onSel(c.id); }}>{c.label}</th>)}</tr></thead>
        <tbody>{LINES.filter((l) => !base || l.label !== "Return / risk").map((l) => {
          const win = base ? null : best(cols.map((c) => l.of(c.x)), l.good);
          return <tr key={l.label}><td title={l.tip}>{l.label}</td>{cols.map((c, i) => <td key={c.id} className={`${c.id === sel ? "on" : ""} ${i === win ? "win" : ""}`} title={i === win ? "The best of these" : l.label === "Return / risk" ? c.x.capital_how : undefined}>
            {l.bar ? <span className="pb"><i style={{ width: `${100 * c.x.pop}%`, background: `var(${c.color})` }} /></span> : null}{l.show(c.x)}{l.label.startsWith("Max") && c.x.estimated ? <i title="Estimated: a later leg is still open then"> ~</i> : null}</td>)}</tr>;
        })}
        {!base && good.some((x) => x.stage?.fits.length) && <tr><td title="How many lots stay inside the limits you set in Book › Limits">Lots that fit</td>{good.map((x) => <td key={x.id} className={x.id === sel ? "on" : ""}>{x.stage ? lotsThatFit(x.stage.fits) ?? <Missing why="a limit can't be checked: see Send to Stage" /> : "—"}</td>)}</tr>}
        </tbody></table> : <p className="muted">{f?.scenarios.find((x) => x.id === sel)?.why ?? "The figures come here."}</p>}
      {cur && <Notes r={cur} base={!!base} />}
      <div className="md-go">
        <button className="go grn" disabled={!!why} title={why ?? undefined} onClick={stage}>{base ? "Send these changes to Stage" : `Send ${cur?.id ?? ""} to Stage`}</button>
        {why && !demo ? <span className="muted clip1" title={why}>{why}</span> : <span className="muted clip1"><Tag kind="model" /> after today</span>}
      </div>
    </div>
  );
}

/** What to know before choosing: events before expiry, the hub's verdict, how the changes would be ordered. */
function Notes({ r, base }: { r: Result; base: boolean }) {
  const e = r.events, out: { tone: string; text: string }[] = [], sh = (d: string) => day(d)?.replace(/^\w+\s/, "");
  if (e.earnings) out.push({ tone: "wa", text: `Earnings on ${sh(e.earnings)}, before it expires: the price can jump over any stop.` });
  else if (e.unknown) out.push({ tone: "wa", text: "Earnings date unknown: check it before you trade." });
  if (e.dividend && r.legs.some((l) => l.qty < 0 && l.right === "C")) out.push({ tone: "wa", text: `Ex-dividend on ${sh(e.dividend)}: a short call in the money can be exercised the day before.` });
  if (r.stage?.warning) out.push({ tone: r.stage.warning.level === "stand_aside" ? "dn" : "wa", text: r.stage.warning.text });
  if (base && r.order.mode === "roll") out.push({ tone: "muted", text: "Goes to Stage as one order: both sides fill together or not at all." });
  if (base && r.order.mode === "two") out.push({ tone: "muted", text: "Goes to Stage as two tickets, the closing one first." });
  return <div className="md-notes">{out.slice(0, 3).map((n) => <div key={n.text} className={n.tone} title={n.text}>{n.text}</div>)}</div>;
}
