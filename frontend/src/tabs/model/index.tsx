// Ideas › Modeler (24 Dec 2026, Bhavik: "input a ticker and it would fetch right info from TWS and show risk profile … compare with
// different scenario or trade structure … then stage it … for existing trades compare existing, modeled, combined … like OptionNet
// Explorer"). Prices and figures come from api/modeler.py. Nothing here places an order: Stage makes a ticket, he transmits in TWS.
import { WEIGHTED } from "../risk/trades/greeks";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, ITabs, Missing, Tag } from "../../ui/components";
import { day, num, pct, pnl0, signClass, timeET } from "../../ui/fmt";
import { useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import { SendToStage } from "../index/send";
import { combosFor, sourceOf } from "../index/stage";
import { Graph } from "../risk/trades/TradeGraph";
import { FollowPick, FOLLOWS, SHIFT_TIP, ShiftNote, useFollow } from "../risk/trades/common";
import { AlertEditor } from "../alerts/Editor";
import { DraftPlan } from "../plan/Draft";
import type { Own } from "../plan/logic";
import { Facts0, read, slotKey, write } from "./bits";
import { Curves, Heat, type Curve, type When } from "./Curves";
import { Ideas, Ladder, LegEditor, Start } from "./Legs";
import Finder from "./Find";
import { Handles, type Drag } from "./Handles";
import { LookChart } from "./Look";
import { addLeg, alive, best, COLOR, contractKey, deltaFlip, FIX, flipText, freeSlot, legWords, lotsThatFit, MAX, netLegs, restore, SLOTS, recent, strikesOf, ticketsOf, undrag, type Base, type Facts, type Figures, type Head, type Held, type Idea, type Leg, type Look, type MenuItem, type Opened, type Result, type Scenario } from "./logic";

const RECHECK_MS = 60_000, WAIT_MS = 220;
type Left = "ideas" | "start" | "legs" | "chain";
/** One trade's plan values follow its legs: another strike is another plan. */
const planKey = (r: Result) => `${r.lots}|${legWords(r.legs)}`;
const usd = (v: number | null | undefined) => pnl0(v);

export default function ModelTab() {
  const { sub, params } = useRoute();
  if (sub === "find") return <Finder key={params.t ?? ""} />;
  return <Modeler key={`${params.t ?? ""}|${params.base ?? ""}|${params.shape ?? ""}|${params.pick ?? ""}`} pick0={params.pick ?? null} t0={params.t?.toUpperCase() ?? null} base0={params.base ?? null} shape0={params.shape ?? null} />;
}

function Modeler({ t0, base0, shape0, pick0 }: { pick0: string | null; t0: string | null; base0: string | null; shape0: string | null }) {
  const { account, refreshTick } = useHub();
  const [ticker, setTicker] = useState<string | null>(() => t0 ?? (read("hub.model.last") as string | null));
  const [typed, setTyped] = useState("");
  const [o, setO] = useState<Opened | null>(null), [err, setErr] = useState<string | null>(null), [opening, setOpening] = useState(false);
  const [base, setBase] = useState<string | null>(base0);
  const [sc, setSc] = useState<Scenario[]>([]), [sel, setSel] = useState("A");
  const [f, setF] = useState<Figures | null>(null), [figErr, setFigErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null), [left, setLeft] = useState<Left>("start");
  const [look, setLook] = useState<Look | null>(null), [ideas, setIdeas] = useState<{ rows: Idea[]; why: string | null } | null>(null), [every, setEvery] = useState(true);
  const [days, setDays] = useState(0), [dv, setDv] = useState(0), [follow] = useFollow();
  const [own, setOwn] = useState<Record<string, Own>>({});   // his target, stop and date for each trade, by its legs
  // A dragged leg: the last legs that had prices, the contracts found without a bid and ask, and what to say about it (BUG-114)
  const priced = useRef<{ on: string; legs: Leg[] } | null>(null), dragged = useRef(false), dead = useRef(new Map<string, number>()), [back, setBack] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null), asked = useRef(0), first = useRef(shape0);

  const build = useCallback((t: string, m: MenuItem) => postJSON<{ legs: Leg[] }>("/api/modeler/build", { ticker: t, shape: m.key }).then((x): Omit<Scenario, "id"> => ({ name: m.name, shape: m.key, lots: 1, legs: x.legs })), []);

  /** Ideas for a trade he holds. With nothing modeled on it yet, the first three are drawn at once. */
  const readIdeas = useCallback((b: string, fill: boolean, n: number) => {
    setIdeas(null);
    postJSON<{ ideas: Idea[]; why: string | null }>("/api/modeler/repairs", { base: b }).then((x) => {
      if (n !== asked.current) return;
      setIdeas({ rows: x.ideas, why: x.why });
      if (fill && x.ideas.length) setSc((p) => (p.length ? p : x.ideas.slice(0, 3).map((i, k) => ({ ...asScenario(i), id: SLOTS[k] }))));
    }).catch((e) => { if (n === asked.current) setIdeas({ rows: [], why: e.message }); });
  }, []);

  const open = useCallback((t: string, b: string | null, fresh = false) => {
    const n = ++asked.current;
    setOpening(true); setErr(null); setBack(null); dead.current = new Map(); dragged.current = false;
    const seen = fresh ? null : postJSON<Look>("/api/modeler/look", { ticker: t, account }).then((x) => { if (n === asked.current) setLook(x); return x; }).catch(() => null);
    if (!fresh) setLook(null);
    postJSON<Opened>("/api/modeler/open", { ticker: t, fresh }).then(async (x) => {
      if (n !== asked.current) return;
      setO(x); setTicker(x.head.ticker); write("hub.model.last", x.head.ticker);
      if (fresh) return;
      const kept = alive(x.head, restore(read(slotKey(x.head.ticker, b))));
      setF(null); setDays(0); setDv(0); setSc(kept); setSel((kept.find((s) => s.id === pick0) ?? kept[0])?.id ?? "A"); setLeft(b ? "ideas" : kept.length ? "legs" : "start");
      if (b) { readIdeas(b, !kept.length, n); return; }
      const asks = first.current ? x.menu.find((m) => m.key === first.current) : undefined;
      first.current = null;
      if (asks && !asks.ok) setFigErr(asks.why);
      if (kept.length) {     // "try it on" from the Strategies page, next to what he had here
        const same = kept.find((s) => s.shape === asks?.key);
        if (same) setSel(same.id);
        else if (asks?.ok) { const g = await build(x.head.ticker, asks), id = freeSlot(kept) ?? SLOTS[SLOTS.length - 1]; if (n === asked.current) { setSc([...kept.filter((s) => s.id !== id), { ...g, id }].sort((p, q) => p.id.localeCompare(q.id))); setSel(id); } }
        return;
      }
      // nothing here yet: what fits this chart, else three different ideas, so the page is never empty
      const fits = (await Promise.race([seen, new Promise<null>((r) => window.setTimeout(() => r(null), 4000))]))?.fits ?? {};
      const rank = Object.keys(fits).sort((p, q) => fits[p] - fits[q]), usual = x.head.index ? ["a14", "put_bwb", "bull_put"] : ["bull_call", "diagonal", "bull_put"];
      const want = [...new Set([...(asks ? [asks.key] : []), ...rank, ...usual])].map((k) => x.menu.find((m) => m.key === k)).filter((m): m is MenuItem => !!m?.ok).slice(0, 3);
      const got = await Promise.all(want.map((m) => build(x.head.ticker, m).catch(() => null)));
      if (n === asked.current) setSc(got.filter((g): g is Omit<Scenario, "id"> => !!g).map((g, i) => ({ ...g, id: SLOTS[i] })));
    }).catch((e) => { if (n === asked.current) { setErr(e.message); if (!fresh) setO(null); } }).finally(() => { if (n === asked.current) setOpening(false); });
  }, [build, readIdeas, account, pick0]);
  useEffect(() => { if (ticker) open(ticker, base); else input.current?.focus(); }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  const head = o?.head ?? null, name = head?.ticker ?? null;
  useEffect(() => { if (name && (sc.length || f)) write(slotKey(name, base), sc); }, [sc]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Figures follow every change, a moment after the last one; and once a minute the prices in use are read again.
  const say = JSON.stringify({ ticker: name, scenarios: sc, base, account, days, dv, follow });
  useEffect(() => {
    if (!name || (!sc.length && !base)) { setF(null); return; }
    let live = true, wait = 0;
    const on = `${name}|${base}|${sel}`, legs = sc.find((s) => s.id === sel)?.legs ?? [];
    const ask = () => postJSON<Figures>("/api/modeler/figures", JSON.parse(say)).then((x) => { if (live) {
      const r = x.scenarios.find((s) => s.id === sel), to = undrag(r, dragged.current, priced.current?.on === on ? priced.current.legs : null, legs);
      if (to) {
        for (const c of r!.unquoted!) dead.current.set(contractKey(c), Date.now());
        const c = r!.unquoted![0];
        setLegs(to); setBack(`No bid and ask for ${+c.strike.toFixed(2)}${c.right} ${day(c.expiry)}, so that leg went back.`);
        return;
      }
      if (r?.status === "ok") { priced.current = { on, legs }; dragged.current = false; }
      setF(x); setFigErr(null); setO((p) => (p && p.head.ticker === x.head.ticker ? { ...p, head: x.head } : p)); } }).catch((e) => { if (live) setFigErr(e.message); });
    wait = window.setTimeout(ask, WAIT_MS);
    const t = window.setInterval(() => { if (!document.hidden) ask(); }, RECHECK_MS);
    return () => { live = false; window.clearTimeout(wait); window.clearInterval(t); };
  }, [say, refreshTick]);   // eslint-disable-line react-hooks/exhaustive-deps

  const cur = sc.find((s) => s.id === sel) ?? null;
  const setLegs = (legs: Leg[], byDrag = false) => { dragged.current = byDrag; setBack(null); setSc((p) => {
    const id = p.some((s) => s.id === sel) ? sel : freeSlot(p) ?? sel;
    if (id !== sel) setSel(id);
    return p.some((s) => s.id === id) ? p.map((s) => (s.id === id ? { ...s, legs } : s)) : [...p, { id, name: base ? "Adjustment" : "My own", shape: null, lots: 1, legs }].sort((a, b) => a.id.localeCompare(b.id));
  }); };
  const put = (x: Omit<Scenario, "id">) => {   // a new column while there is room, else the chosen one is replaced
    const id = freeSlot(sc) ?? sel;
    setSc((p) => [...p.filter((s) => s.id !== id), { ...x, id }].sort((a, b) => a.id.localeCompare(b.id)));
    setSel(id);
  };
  const start = (m: MenuItem) => { if (!name) return; setBusy(m.key); setFigErr(null); build(name, m).then((x) => { put(x); setLeft("legs"); }).catch((e) => setFigErr(e.message)).finally(() => setBusy(null)); };
  const drop = (id: string) => { const rest = sc.filter((s) => s.id !== id); setSc(rest); write(slotKey(name!, base), rest); if (sel === id) setSel(rest[0]?.id ?? "A"); };
  const goTicker = () => { const t = typed.trim(); if (t) { setTyped(""); setBase(null); open(t, null); } };
  const pickBase = (id: string) => { const b = id || null, kept = alive(head!, restore(read(slotKey(name!, b)))); setBase(b); setF(null); setSc(kept); setSel(kept[0]?.id ?? "A"); setLeft(b ? "ideas" : kept.length ? "legs" : "start"); if (b) readIdeas(b, !kept.length, asked.current); };
  const idea = (i: Idea) => { const had = sc.find((s) => s.shape === FIX + i.key); if (had) setSel(had.id); else put(asScenario(i)); };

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
            <ITabs items={[...(base ? [{ id: "ideas" as const, label: "Ideas" }] : []), { id: "start" as const, label: base ? "Add" : "Start from" }, { id: "legs" as const, label: `Legs${cur ? ` of ${cur.id}` : ""}` }, { id: "chain" as const, label: "Chain" }]} value={left} onChange={setLeft} />
            {left === "ideas" ? <Ideas x={ideas} on={sc.map((s) => s.shape)} sel={cur?.shape ?? null} onPick={idea} />
              : left === "start" ? <Start menu={o.menu} busy={busy} look={look} onPick={start} onBlank={() => { put({ name: base ? "Adjustment" : "My own", shape: null, lots: 1, legs: [] }); setLeft("chain"); }} />
              : left === "legs" ? <>{base && f?.base?.status === "ok" && <HeldLegs b={f.base} legs={cur?.legs ?? []} onChange={setLegs} />}<LegEditor head={head} legs={cur?.legs ?? []} quoted={f?.scenarios.find((x) => x.id === sel)?.legs ?? null} onChange={setLegs} /></>
              : <>{base && f?.base?.status === "ok" && <HeldLegs b={f.base} legs={cur?.legs ?? []} onChange={setLegs} />}<Ladder head={head} legs={cur?.legs ?? []} stamp={head.fetched_at} onChange={setLegs} onHead={(h) => setO((p) => (p ? { ...p, head: h } : p))} /></>}
          </div>
          <Picture f={f} back={back} err={figErr} sel={sel} base={base} every={every} setEvery={setEvery} look={look} menu={o.menu} busy={!!busy} onStart={start} days={days} setDays={setDays} dv={dv} setDv={setDv} account={account} own={own} setOwn={setOwn} drag={cur?.legs.length ? { held: f?.base?.status === "ok" ? f.base.legs.map(plain) : [], legs: cur.legs, listed: (e, r) => strikesOf(head, e).filter((k) => !recent(dead.current.get(contractKey({ expiry: e, strike: k, right: r })), Date.now())), onLegs: (l) => setLegs(l, true) } : null} />
          <Compare sc={sc} f={f} sel={sel} base={base} every={every} held={o.held} idea={ideas?.rows.find((i) => FIX + i.key === cur?.shape) ?? null} demo={o.demo} account={account} head={head} onSel={setSel} own={own} />
        </>}
    </div>
  );
}

/** The trades side by side, one card each: what it costs, and how the most it can make sits against the most it can lose. */
function Cards({ sc, f, sel, onSel, onDrop, onLots, onCopy, onAdd }: { sc: Scenario[]; f: Figures | null; sel: string; onSel: (id: string) => void; onDrop: (id: string) => void; onLots: (id: string, n: number) => void; onCopy: (s: Scenario) => void; onAdd: () => void }) {
  return (
    <div className="md-cards">
      {sc.map((s) => {
        const r = f?.scenarios.find((x) => x.id === s.id), x = r?.status === "ok" ? r.combined?.figures ?? r.figures : null, i = SLOTS.indexOf(s.id);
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
function Picture({ f, back, err, sel, base, every, setEvery, look, menu, busy, onStart, days, setDays, dv, setDv, account, own, setOwn, drag }: { drag: Drag | null; back: string | null; every: boolean; setEvery: (b: boolean) => void; look: Look | null; menu: MenuItem[]; busy: boolean; onStart: (m: MenuItem) => void; account: string; own: Record<string, Own>; setOwn: (o: Record<string, Own>) => void; f: Figures | null; err: string | null; sel: string; base: string | null; days: number; setDays: (n: number) => void; dv: number; setDv: (n: number) => void }) {
  const [tab, setTab] = useState<"graph" | "chart" | "table" | "plan">("graph"), [follow, setFollow] = useFollow();
  const [off, setOff] = useState<Set<string>>(new Set());
  const [lines, setLines] = useState<When[]>(["today", "expiry"]);
  const all = useMemo<Curve[]>(() => {
    if (!f) return [];
    const good = f.scenarios.filter((x) => x.status === "ok"), color = (id: string) => COLOR[SLOTS.indexOf(id)];
    if (!base) return good.map((x) => ({ id: x.id, label: `${x.id} ${x.name}`, color: color(x.id), graph: x.graph }));
    const cur = good.find((x) => x.id === sel), held: Curve[] = f.base?.status === "ok" ? [{ id: "existing", label: every && good.length > 1 ? "Now" : "Existing", color: "--dim", graph: f.base.graph }] : [];
    if (every && good.length > 1) return [...held, ...good.filter((x) => x.combined).map((x) => ({ id: x.id, label: `${x.id} ${x.name}`, color: color(x.id), graph: x.combined!.graph }))];
    return cur?.combined ? [...held, { id: "modeled", label: "Modeled", color: "--violet", graph: cur.graph }, { id: "combined", label: "Combined", color: "--blue", graph: cur.combined.graph }] : held;
  }, [f, base, sel, every]);
  const on = all.filter((c) => !off.has(c.id)), shown = on.length ? on : all.slice(-1);
  const res = f?.scenarios.find((x) => x.id === sel && x.status === "ok") as Result | undefined, em = (res ?? f?.scenarios.find((x) => x.status === "ok"))?.figures.em ?? f?.base?.figures?.em ?? null;
  const max = Math.max(1, ...(f?.scenarios ?? []).filter((x) => x.status === "ok").map((x) => x.figures.dte), ...(f?.base?.status === "ok" ? [f.base.figures.dte] : []));
  const only = (id: string) => setOff(new Set(all.filter((c) => c.id !== id).map((c) => c.id)));
  const flip = (id: string) => setOff((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const one = shown.length === 1 ? shown[0] : null, held = drag && shown.some((c) => [sel, "modeled", "combined"].includes(c.id)) ? drag : null;   // flags only over a line they move
  const draft = res && f && !base ? { source: sourceOf(f.head.ticker), symbol: f.head.ticker, account, strategy: res.strategy, quantity: res.lots, max_loss: res.figures.max_loss == null ? null : -res.figures.max_loss / res.lots, combos: combosFor(res.strategy, res.name, ticketsOf(res)[0].legs) } : null;
  return (
    <div className="panel md-pic">
      <div className="md-pic-top">
        <ITabs items={[{ id: "graph", label: "Graph" }, { id: "chart", label: "Chart" }, { id: "table", label: "Table" }, { id: "plan", label: "Plan" }]} value={tab} onChange={setTab} />
        {tab === "graph" && all.length > 1 && all.map((c) => <button key={c.id} className={`chip ${off.has(c.id) ? "" : "on"}`} style={{ borderColor: `var(${c.color})`, opacity: off.has(c.id) ? 0.5 : 1 }} onClick={() => flip(c.id)} onDoubleClick={() => only(c.id)} title="Click to show or hide it, double-click to see it alone with five dates"><i style={{ background: `var(${c.color})` }} />{base && c.id.length > 1 ? c.label : c.id}</button>)}
        {tab === "graph" && base && (f?.scenarios.length ?? 0) > 1 && <button className="link" onClick={() => { setEvery(!every); setOff(new Set()); }} title={every ? "Only the chosen change: what you hold, the change, and both together" : "Your trade after each of these changes, over what you hold now"}>{every ? `Only ${sel}` : "All"}</button>}
        {tab === "graph" && !one && <span className="md-when">{(["today", "dated", "expiry"] as When[]).map((w) => <button key={w} className={lines.includes(w) ? "on" : ""} onClick={() => setLines((p) => (p.includes(w) ? (p.length > 1 ? p.filter((x) => x !== w) : p) : [...p, w]))}>{w === "today" ? "Today" : w === "dated" ? `+${days}d` : "Expiry"}</button>)}</span>}
        {(tab === "table" || tab === "plan") && res && <span className="muted">{base ? "The trade with these changes" : `${res.id} ${res.name}`}</span>}
      </div>
      {tab === "chart" ? (look ? <LookChart k={look} iv={f?.head.iv ?? null} legs={base ? (res && f?.base?.status === "ok" ? netLegs(f.base.legs.map(plain), res.legs.map((l) => ({ ...plain(l), qty: l.qty * res.lots }))) : []) : res?.legs ?? []} held={base && f?.base?.status === "ok" ? f.base.legs.map(plain) : []}
          ends={res?.figures.end ?? f?.base?.figures?.end ?? null} breakevens={(base ? res?.combined?.figures ?? f?.base?.figures : res?.figures)?.breakevens ?? []} menu={base ? [] : menu} busy={busy} onPick={onStart} /> : <p className="muted" style={{ padding: 10 }}>Reading its daily chart…</p>)
        : !f || !all.length ? <p className="muted" style={{ padding: 10 }}>{err ? <span className="wa">{err}</span> : f?.scenarios.find((x) => x.why)?.why ?? f?.base?.why ?? "Pick a structure to see what it does."}</p>
        : tab === "table" ? (res ? <Heat t={res.table} on={res.name} /> : <p className="muted">Pick a trade that has prices.</p>)
        : tab === "plan" ? (res && draft ? <DraftPlan body={draft} own={own[planKey(res)] ?? {}} setOwn={(o) => setOwn({ ...own, [planKey(res)]: o })} /> : <p className="muted" style={{ padding: 10 }}>{base ? "The plan of a trade you hold is in Book › Manage. A change closes or adds legs: its plan is worked out again once it is filled." : "Pick a trade that has prices."}</p>)
        : one ? <Graph t={one.graph} days={days} compact fill em={em} over={held ? (z) => <Handles d={held} zoom={z} /> : undefined} /> : <Curves curves={shown} lines={lines} days={days} em={em} drag={held} />}
      {(tab === "graph" || tab === "table") && <div className="md-knobs num">
        <label title="Move the dated line forward: what the trade is worth after this many days"><span>Days from now</span><input type="range" min={0} max={max} value={Math.min(days, max)} onChange={(e) => { const n = +e.target.value; setDays(n); if (n && !lines.includes("dated")) setLines((p) => [...p, "dated"]); }} /><b>{Math.min(days, max)}</b></label>
        <label title={SHIFT_TIP}><span>Volatility</span><input type="range" min={-15} max={30} value={Math.round(100 * dv)} onChange={(e) => setDv(+e.target.value / 100)} /><b>{dv > 0 ? "+" : ""}{Math.round(100 * dv)} pts</b></label>
        {(days > 0 || dv !== 0) && <button className="link" onClick={() => { setDays(0); setDv(0); }}>Reset</button>}
        {f && FOLLOWS.includes(f.head.ticker) && <FollowPick on={follow} set={setFollow} />}
        {(err || back) && f && <span className="wa clip1" title={err ?? back!}>{err ?? back}</span>}
        {dv !== 0 && <span style={{ marginLeft: "auto", minWidth: 0 }} className="clip1"><ShiftNote s={(all.find((c) => c.id === "combined" || c.id === sel) ?? all[0])?.graph.vol_shift} /></span>}
        {dv === 0 && em != null && <span className="muted em" title="One expected move to expiry, from the options' own volatility: the price ends inside it about two times in three"><i /> ±{num(em, em < 100 ? 1 : 0)} expected</span>}
      </div>}
    </div>
  );
}

type Line = { label: string; tip: string; of: (x: Facts) => number | null | undefined; show: (x: Facts) => React.ReactNode; good: "up" | "down" | null; bar?: boolean };
const LINES: Line[] = [
  { label: "Cost", tip: "What you pay (debit) or are paid (credit) for all lots, at the middle of bid and ask", of: (x) => x.fill?.mid, show: (x) => (x.fill ? <>{x.fill.mid >= 0 ? "" : "+"}{usdAbs(x)} <i className="dc">{x.fill.mid >= 0 ? "debit" : "credit"}</i></> : "—"), good: null },
  { label: "Max gain", tip: "At the first expiry. For a trade with a later leg it is an estimate at today's volatility", of: (x) => x.max_gain, show: (x) => (x.max_gain == null ? "no limit" : <b className="up">{usd(x.max_gain)}</b>), good: null },
  { label: "Max loss", tip: "At the first expiry, at any price. With a held trade that is the earlier of the two", of: (x) => (x.max_loss == null ? null : -x.max_loss), show: (x) => (x.max_loss == null ? <b className="dn">no limit</b> : <b className="dn">{usd(x.max_loss)}</b>), good: "down" },
  { label: "Return / risk", tip: "The most it can make, as a share of what it ties up", of: (x) => x.roc, show: (x) => (x.roc == null ? "—" : `${num(x.roc)}%`), good: null },
  { label: "Profit odds", tip: "How often the price ends where the trade makes money, going by what its options cost. It says nothing about taking profit early: the Plan tab shows that", of: (x) => 100 * x.pop, show: (x) => `${num(100 * x.pop)}%`, good: "up", bar: true },
  { label: "Breakeven", tip: "Prices at the first expiry where it neither makes nor loses", of: () => null, show: (x) => (x.breakevens.length ? x.breakevens.map((b) => num(b, b < 1000 ? 1 : 0)).join(" · ") : "—"), good: null },
  { label: "If flat", tip: "The result at the first expiry with the price where it is now", of: (x) => x.flat, show: (x) => <span className={signClass(x.flat)}>{usd(x.flat)}</span>, good: "up" },
  { label: "Theta, a day", tip: "What one day passing earns (+) or costs (−) now", of: (x) => x.greeks.theta, show: (x) => <span className={signClass(x.greeks.theta)}>{usd(x.greeks.theta)}</span>, good: "up" },
  { label: "If it rises 1%", tip: "What a 1% rise makes or costs today. A 1% fall does about the opposite", of: () => null, show: (x) => <span className={signClass(x.greeks.dollar_delta_1pct)}>{usd(x.greeks.dollar_delta_1pct)}</span>, good: null },
  { label: "Vega, +1 pt", tip: `Vega: what one point more volatility makes or costs, and in brackets weighted. ${WEIGHTED}`, of: () => null, show: (x) => <><span className={signClass(x.greeks.vega)}>{usd(x.greeks.vega)}</span>{x.greeks.wvega != null && <span className="muted"> ({usd(x.greeks.wvega)})</span>}</>, good: null },
  { label: "Spread cost", tip: "What buying at the ask and selling at the bid costs against the mid. A limit order at the mid tries to save it", of: (x) => x.fill?.slip, show: (x) => (x.fill?.slip == null ? "—" : `$${num(x.fill.slip)}`), good: "down" },
];
const usdAbs = (x: Facts) => `$${num(Math.abs(cost(x) ?? 0))}`;
const cost = (x: Facts) => (x.fill ? 100 * x.fill.mid : null);

/** Every figure side by side, the best one marked, what the hub says about each, and the way to Stage. */
function Compare({ sc, f, sel, base, every, held, idea, demo, account, head, onSel, own }: { every: boolean; held: Held[]; idea: Idea | null; own: Record<string, Own>; sc: Scenario[]; f: Figures | null; sel: string; base: string | null; demo: boolean; account: string; head: Head; onSel: (id: string) => void }) {
  const { openDrawer } = useHub();
  const good = (f?.scenarios ?? []).filter((x) => x.status === "ok"), cur = good.find((x) => x.id === sel);
  const many = !!base && every && good.length > 1, after = (x: Result): Facts => ({ ...x.combined!.figures, fill: x.figures.fill });     // cash is what the change costs today
  const cols: { id: string; label: string; color: string; x: Facts }[] = many
    ? [...(f?.base?.status === "ok" ? [{ id: "existing", label: "Now", color: "--dim", x: f.base.figures }] : []), ...good.filter((x) => x.combined).map((x) => ({ id: x.id, label: x.id, color: COLOR[SLOTS.indexOf(x.id)], x: after(x) }))]
    : base
    ? [...(f?.base?.status === "ok" ? [{ id: "existing", label: "Existing", color: "--dim", x: f.base.figures }] : []), ...(cur?.combined ? [{ id: "m", label: "Modeled", color: "--violet", x: cur.figures }, { id: "c", label: "Combined", color: "--blue", x: after(cur) }] : [])]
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
  const tell = () => { const s = sc.find((x) => x.id === sel); if (s) openDrawer({ title: `Tell me when to ${base ? "make this change" : `open this on ${head.ticker}`}`, sub: base && f?.base ? `${f.base.name} · ${f.base.account}` : undefined,
    body: <AlertEditor key={`${sel}${legWords(s.legs)}`} start={{ ticker: head.ticker, base, name: f?.base?.name, plan: { name: s.name, shape: s.shape, lots: s.lots, legs: s.legs } }} /> }); };
  const why = demo ? "Demo book: there is nothing real to trade" : !cur ? "Pick a trade with prices first" : cur.order.why ? `Can't be staged: ${cur.order.why}` : acct === "All" ? "Pick one account in the top bar first" : null;
  return (
    <div className="panel md-cmp">
      {cols.length ? <table className={`num ${cols.length > 4 ? "four five" : cols.length > (base && !many ? 2 : 3) ? "four" : ""}`}>
        <thead><tr><th>{many ? "After" : base ? "With your changes" : "Side by side"}</th>{cols.map((c) => <th key={c.id} className={c.id === sel ? "on" : ""} style={{ color: `var(${c.color})` }} onClick={() => { if (!base || (many && c.id !== "existing")) onSel(c.id); }}>{c.label}</th>)}</tr></thead>
        <tbody>{LINES.filter((l) => !base || l.label !== "Return / risk").map((l) => {
          const win = base && !many ? null : best(cols.map((c) => l.of(c.x)), l.good);
          return <tr key={l.label} className={l.label === "Breakeven" ? "bev" : undefined}><td title={l.tip}>{l.label}</td>{cols.map((c, i) => <td key={c.id} className={`${c.id === sel ? "on" : ""} ${i === win ? "win" : ""}`} title={i === win ? "The best of these" : l.label === "Return / risk" ? c.x.capital_how : undefined}>
            {l.bar ? <span className="pb"><i style={{ width: `${100 * c.x.pop}%`, background: `var(${c.color})` }} /></span> : null}{l.show(c.x)}{l.label.startsWith("Max") && c.x.estimated ? <i title="Estimated: a later leg is still open then"> ~</i> : null}</td>)}</tr>;
        })}
        {!base && good.some((x) => x.stage?.fits.length) && <tr><td title="How many lots stay inside the limits you set in Book › Limits">Lots that fit</td>{good.map((x) => <td key={x.id} className={x.id === sel ? "on" : ""}>{x.stage ? lotsThatFit(x.stage.fits) ?? <Missing why="a limit can't be checked: see Send to Stage" /> : "—"}</td>)}</tr>}
        </tbody></table> : <p className="muted">{f?.scenarios.find((x) => x.id === sel)?.why ?? "The figures come here."}</p>}
      {cur && <Notes index={head.index} r={cur} base={!!base} held={held} idea={idea} />}
      <div className="md-go">
        <button className="go grn" disabled={!!why} title={why ?? undefined} onClick={stage}>{base ? "Send these changes to Stage" : `Send ${cur?.id ?? ""} to Stage`}</button>
        <button className="btn" disabled={!cur} onClick={tell} title="Not now, but when something happens: say what, and this trade waits with the alert">Tell me when…</button>
        {why && !demo ? <span className="muted clip1" title={why}>{why}</span> : <span className="muted clip1"><Tag kind="model" /> after today</span>}
      </div>
    </div>
  );
}

/** What to know before choosing, a few words each, so none is ever cut off: the whole sentence is in the tooltip and on the ticket. */
function Notes({ r, base, held, idea, index }: { index: boolean; r: Result; base: boolean; held: Held[]; idea: Idea | null }) {
  const e = r.events, out: { tone: string; label: string; text: string }[] = [], sh = (d: string) => day(d)?.replace(/^\w+\s/, "") ?? d, flip = deltaFlip(r.legs), w = r.stage?.warning;
  if (w) out.push({ tone: w.level === "stand_aside" ? "r" : "a", label: w.level === "stand_aside" ? "Hub says stand aside" : "Read before you send", text: w.text });
  if (e.earnings) out.push({ tone: "a", label: `Earnings ${sh(e.earnings)}`, text: "Before it expires: the price can jump over any stop." });
  else if (e.unknown) out.push({ tone: "a", label: "Earnings date unknown", text: "Check it before you trade." });
  if (e.dividend && r.legs.some((l) => l.qty < 0 && l.right === "C")) out.push({ tone: "a", label: `Ex-dividend ${sh(e.dividend)}`, text: "A short call in the money can be exercised the day before." });
  if (!base && !index && r.stage && !w) out.push({ tone: "a", label: "Entry rules not checked", text: "Your limits were checked. The chart, how easily its options trade and earnings are only checked by Find ideas." });
  if (flip) out.push({ tone: flip.state === "over" ? "r" : "a", label: flip.state === "over" ? "Loses if it rises" : "Short call close to flipping", text: flipText(flip) });
  if (!base && held.length) out.push({ tone: "b", label: `You hold ${held.length} on it`, text: held.map((h) => `${h.name} (${h.account})`).join("\n") });
  if (base && r.order.mode === "roll") out.push({ tone: "n", label: "One order", text: "Both sides fill together or not at all." });
  if (base && r.order.mode === "two") out.push({ tone: "n", label: "Two tickets", text: "This change has too many legs for one order, or sells more than it buys back. The closing one goes first." });
  return <div className="md-notes">{idea && <p title={`${idea.say}. ${idea.tag}`}><b>Makes sense when</b> {idea.when}.</p>}{out.map((n) => <span key={n.label} className={`t-${n.tone}`} title={n.text}>{n.label}</span>)}</div>;
}
const plain = (l: { qty: number; right: string; strike: number; expiry: string }): Leg => ({ qty: l.qty, right: l.right as "C" | "P", strike: l.strike, expiry: l.expiry });
const asScenario = (i: Idea): Omit<Scenario, "id"> => ({ name: i.name, shape: FIX + i.key, lots: 1, legs: i.legs });
