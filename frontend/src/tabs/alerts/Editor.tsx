// The form of one alert (N17): "if … and …, for N minutes, tell me", with the change he modeled saved beside it. The condition is a line he can
// drag; the sentence below always says what will be saved. It opens in the side panel from the Modeler, Manage and Book › My alerts.
import { useEffect, useMemo, useState } from "react";
import { CondRail, shown } from "../../ui/CondRail";
import { getJSON, postJSON } from "../../ui/api";
import { Banner, Missing } from "../../ui/components";
import { day, num } from "../../ui/fmt";
import { chance, firstClause, fresh, holds, KIND, touch, type Clause, type Kind, type LegRef, type Mark, type OwnAlert, type OwnAlerts, type Planned } from "../../ui/ownalerts";
import { goWith } from "../../ui/route";
import { legWords } from "../model/logic";

export type Values = { symbol: string; values: Record<"price" | "pnl" | "delta" | "dte", { v: number | null; at?: string | null; why?: string } | null>; legs: (LegRef & { qty: number; delta: number | null })[]; marks: Mark[]; iv: number | null; last: string | null; today: string; demo: boolean };
export type Start = { ticker: string; base: string | null; name?: string | null; plan?: (Planned & { shape?: string | null }) | null; alert?: OwnAlert; clauses?: Clause[] };
const HOLDS = [0, 1, 2, 5, 10, 15, 30, 60], MOST = 6;
const legKey = (l: LegRef) => `${l.expiry}|${l.strike}|${l.right}`;
const ny = () => new Intl.DateTimeFormat("en-GB", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date());
const sh = (d: string) => day(d)?.replace(/^\w+\s/, "") ?? d;

export function AlertEditor({ start, onSaved }: { start: Start; onSaved?: (d: OwnAlerts) => void }) {
  const a0 = start.alert, [v, setV] = useState<Values | null>(null), [err, setErr] = useState<string | null>(null);
  const [cs, setCs] = useState<Clause[]>(a0?.clauses ?? start.clauses ?? []), [hold, setHold] = useState(a0?.hold ?? 2), [any, setAny] = useState(a0?.any_time ?? false), [note, setNote] = useState(a0?.note ?? "");
  const [plan, setPlan] = useState(start.plan ?? a0?.plan ?? null), [busy, setBusy] = useState(false), [ok, setOk] = useState<OwnAlerts | null>(null);
  useEffect(() => {
    let live = true;
    const read = () => getJSON<Values>(`/api/own-alerts/values?ticker=${encodeURIComponent(start.ticker)}${start.base ? `&base=${encodeURIComponent(start.base)}` : ""}`).then((x) => { if (live) { setV(x); setCs((p) => (p.length ? p : [firstClause(x.values.price?.v ?? null, x.marks)])); } }).catch((e) => { if (live) setErr(e.message); });
    void read();
    const t = window.setInterval(() => { if (!document.hidden) void read(); }, 30_000);
    return () => { live = false; window.clearInterval(t); };
  }, [start.ticker, start.base]);
  const now = (c: Clause): number | string | null => !v ? null : c.kind === "time" ? ny() : c.kind === "date" ? Math.round((Date.parse(String(c.value)) - Date.parse(v.today)) / 86_400_000) : c.kind === "leg" ? v.legs.find((l) => c.leg && legKey(l) === legKey(c.leg))?.delta ?? null : v.values[c.kind]?.v ?? null;
  const kinds = useMemo(() => (Object.keys(KIND) as Kind[]).filter((k) => start.base || k === "price" || k === "date" || k === "time"), [start.base]);
  if (err) return <Banner tone="r" title="Can't set an alert here">{err}</Banner>;
  if (!v) return <p className="muted">Reading where it stands now…</p>;
  const make = (k: Kind) => fresh(k, { spot: v.values.price?.v ?? null, pnl: v.values.pnl?.v ?? null, delta: v.values.delta?.v ?? null, dte: v.values.dte?.v ?? null, today: v.today, leg: v.legs.find((l) => l.qty < 0) ?? v.legs[0] });
  const set = (i: number, c: Clause) => { setOk(null); setCs((p) => p.map((x, j) => (j === i ? c : x))); };
  const add = () => { const k = kinds.find((x) => !cs.some((c) => c.kind === x)) ?? "price"; setOk(null); setCs((p) => [...p, make(k)]); };
  const good = (c: Clause) => (c.kind === "date" ? /^\d{4}-\d\d-\d\d$/.test(String(c.value)) : c.kind === "time" ? /^\d\d:\d\d$/.test(String(c.value)) : c.value !== "" && Number.isFinite(Number(c.value)) && (c.kind !== "price" || Number(c.value) > 0));
  const known = cs.map((c) => holds(c, now(c))), already = cs.length > 0 && known.every((x) => x === true), bad = !cs.length || !cs.every(good);
  const save = () => {
    setBusy(true); setErr(null);
    postJSON<OwnAlerts>("/api/own-alerts", { id: a0?.id, ticker: start.ticker, base: start.base, clauses: cs.map((c) => (typeof c.value === "string" && c.kind !== "date" && c.kind !== "time" ? { ...c, value: Number(c.value) } : c)), hold, any_time: any, note, plan })
      .then((d) => { setOk(d); onSaved?.(d); window.dispatchEvent(new Event("hub:badges")); window.dispatchEvent(new Event("hub:alerts")); }).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const price = cs.find((c) => c.kind === "price" && good(c)), until = v.last, left = until ? Math.max(1, (Date.parse(until) - Date.parse(v.today)) / 86_400_000) : 30;
  const p = price && holds(price, now(price)) === false ? touch(v.values.price?.v, Number(price.value), v.iv, left) : null;
  return (
    <div className="ae">
      {cs.map((c, i) => (
        <div key={i} className="ae-c" style={{ "--t": `var(${KIND[c.kind].tone})` } as React.CSSProperties}>
          <div className="ae-l">
            {i > 0 && <em>and</em>}<i className="ic">{KIND[c.kind].icon}</i>
            <select className="input" aria-label="What to follow" value={c.kind} onChange={(e) => set(i, make(e.target.value as Kind))}>{kinds.map((k) => <option key={k} value={k}>{k === "price" ? `${v.symbol} price` : KIND[k].label}</option>)}</select>
            {c.kind === "leg" && <select className="input" aria-label="Which option" value={c.leg ? legKey(c.leg) : ""} onChange={(e) => { const l = v.legs.find((x) => legKey(x) === e.target.value)!; set(i, { ...c, leg: { expiry: l.expiry, strike: l.strike, right: l.right } }); }}>
              {v.legs.map((l) => <option key={legKey(l)} value={legKey(l)}>{l.qty > 0 ? "+" : "−"}{Math.abs(l.qty)} {l.strike}{l.right} {sh(l.expiry)}</option>)}</select>}
            {c.kind === "dte" ? <span>at most</span> : c.kind === "date" || c.kind === "time" ? <span>from</span>
              : <span className="seg">{(["below", "above"] as const).map((o) => <button key={o} type="button" className={`chip ${c.op === o ? "on" : ""}`} onClick={() => set(i, { ...c, op: o })}>{o}</button>)}</span>}
            {c.kind === "date" ? <input className="input num" type="date" min={v.today} value={String(c.value)} aria-label="Date" onChange={(e) => set(i, { ...c, value: e.target.value })} />
              : c.kind === "time" ? <input className="input num" type="time" value={String(c.value)} aria-label="Time in New York" onChange={(e) => set(i, { ...c, value: e.target.value })} />
              : <input className="input num" inputMode="decimal" value={String(c.value)} aria-label="Value" onFocus={(e) => e.target.select()} onChange={(e) => set(i, { ...c, value: /^-?\d*\.?\d*$/.test(e.target.value) ? (/^-?\d+(\.\d*[1-9])?$/.test(e.target.value) ? Number(e.target.value) : e.target.value) : c.value })} />}
            <span className="muted num nw">{c.kind === "date" ? `${now(c)} days from now` : now(c) == null ? <Missing why={(c.kind !== "time" && c.kind !== "leg" && v.values[c.kind]?.why) || "not known right now"} /> : `now ${shown(c, now(c))}`}</span>
            {cs.length > 1 && <button type="button" className="x" aria-label="Take this condition out" onClick={() => { setOk(null); setCs((q) => q.filter((_, j) => j !== i)); }}>✕</button>}
          </div>
          {good(c) && <CondRail c={{ ...c, value: c.kind === "date" || c.kind === "time" ? c.value : Number(c.value) }} now={now(c)} marks={v.marks} big onMove={(x) => set(i, { ...c, value: x })} />}
        </div>))}
      <div className="ae-row">{cs.length < MOST && <button type="button" className="btn" onClick={add}>+ and…</button>}
        <span className="muted">{cs.some((c) => c.kind === "price") ? "Drag the mark, or type. " : ""}{p != null ? <>The chance it gets there by {until ? sh(until) : "30 days from now"} is <b title="A model's estimate from the options' own volatility, with no trend">{chance(p)}</b>.</> : null}</span></div>
      <div className="ae-row"><span>Has to stay true for</span><select className="input" value={hold} onChange={(e) => { setOk(null); setHold(+e.target.value); }} aria-label="Minutes it has to stay true">{HOLDS.map((h) => <option key={h} value={h}>{h === 0 ? "no time: at once" : `${h} minute${h > 1 ? "s" : ""}`}</option>)}</select>
        <button type="button" role="switch" aria-checked={any} title="Outside your alert hours your phone is told when they start, unless this is on" className={`ae-any ${any ? "on" : ""}`} onClick={() => { setOk(null); setAny(!any); }}><i className="sw" /><span><b>Wake me</b><em>{any ? "Your phone is told at any hour" : "No: only in your alert hours"}</em></span></button></div>
      <div className="ae-plan">{plan ? <><i>⇄</i><div><b>{plan.name}{plan.lots > 1 ? ` ×${plan.lots}` : ""}</b><span className="num">{legWords(plan.legs)} · {[...new Set(plan.legs.map((l) => sh(l.expiry)))].join(", ")}</span><em>Saved with the alert, priced again on opening.</em></div><button type="button" className="x" aria-label="Save the alert without the change" title="Save the alert without it" onClick={() => { setOk(null); setPlan(null); }}>✕</button></>
        : <><i className="off">⇄</i><div><b>No change planned</b><em>Model one first and press “Tell me when” there, and it is saved with the alert.</em></div><button type="button" className="btn" onClick={() => goWith("model", "trade", { t: v.symbol, base: start.base })}>Model one</button></>}</div>
      <input className="input ae-note" maxLength={300} value={note} placeholder="A note to yourself (optional)" onChange={(e) => { setOk(null); setNote(e.target.value); }} />
      {already && !ok && <p className="wa">All of this is true right now, so you would be told within a few minutes.</p>}
      {err && <p className="dn">{err}</p>}
      <div className="ae-end">{ok ? <Saved d={ok} /> : <button className="go grn" disabled={busy || bad} onClick={save}>{busy ? "Saving…" : a0 ? "Save and watch from now" : "Save this alert"}</button>}
        {!ok && <p className="muted ae-f">Looked at in the US session while this hub and TWS run: prices every minute, P&L and delta every 5. It only tells you. Nothing is sent to TWS.</p>}</div>
    </div>
  );
}

const PHONE = { on: "Your phone is told too.", off: "Phone alerts are off, so you only see it here. To turn them on: open the phone app and tap the bell.", none: "No phone has asked for alerts yet, so you only see it here. Open the phone app and tap the bell.", muted: "Your phone is not told: your own alerts are switched off in System › Phone alerts." };
function Saved({ d }: { d: OwnAlerts }) {
  return <Banner tone="g" title="Saved. It is watching now.">{PHONE[d.phone.state]} <button className="link" onClick={() => goWith("risk", "alerts", {})}>See all your alerts →</button></Banner>;
}
export const nowText = (n: number | null | undefined) => (n == null ? "?" : num(n, n < 1000 ? 2 : 0));
