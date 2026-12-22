// "Send to Stage" (J1): the only way a Stage ticket is made, from Index (SPX/RUT), Stocks (16 Dec 2026: single
// stocks/ETFs, routed SMART) or an open trade being closed. Lots and a limit per combo, then Stage confirms.
// Before Send lights up the hub looks up every leg's quote itself (23 Dec 2026): old, model or demo prices don't go.
import { useEffect, useRef, useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Tag } from "../../ui/components";
import { go } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useGet, type J } from "../market/data";
import { parseLimit, sendBlock, startLimits, type Combo, type StageCheck } from "./stage";

const RECHECK_MS = 60_000;

/** The shared verdict on this NEW trade, beside Send and on its ticket: red when the hub says Stand aside (or a VIX gate
 *  fails), amber when the verdict can't be read. It only warns: the ticket can still go (his choice, 22 Dec 2026). */
function Verdict({ w, blocked }: { w: J; blocked?: boolean }) {
  return w.level === "stand_aside" ? <Banner tone="r" title={w.text}>{blocked ? null : "You can still send it."}</Banner> : <Banner tone="a" title={w.text} />;
}

export function EntryWarning({ source, symbol, strategy, account, saved }: { source: string; symbol: string; strategy: string | null; account: string; saved?: J | null }) {
  const r = useGet(`/api/stage/warning?source=${source}&symbol=${encodeURIComponent(symbol)}&strategy=${encodeURIComponent(strategy ?? "")}&account=${encodeURIComponent(account)}`);
  const w: J = r.data ? r.data.warning : r.err ? { level: "unknown", text: `Not checked against the hub's verdict: ${r.err}` } : saved;
  if (!w) return r.data || r.err ? null : <p className="muted" style={{ fontSize: 12, margin: "4px 0" }}>Checking the hub's verdict…</p>;
  return <Verdict w={w} />;
}

/** Legs whose price isn't a live bid/ask mid, each with what it is instead. */
export function WeakLegs({ weak }: { weak: string[] }) {
  return <Banner tone="a" title={`Not a live bid/ask on ${weak.length} leg${weak.length > 1 ? "s" : ""}: the limit is a guess`}>{weak.join(" · ")}</Banner>;
}

export function SendToStage({ combos, symbol, account, strategy, name, source = "index", bare, closing, note }: { combos: Combo[]; symbol: string; account: string; strategy: string; name: string; source?: "index" | "stocks"; bare?: boolean; closing?: boolean; note?: string }) {
  const { refreshTick } = useHub();
  const [lots, setLots] = useState(1);
  const [typed, setTyped] = useState<Record<number, string>>({});   // only what he typed: the rest follows the hub's quotes
  const [seen, setSeen] = useState(false);
  const [check, setCheck] = useState<StageCheck | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ tone: "g" | "r"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);   // state alone lets a fast double click through before the re-render
  const key = `${name}|${account}|${combos.map((c) => `${c.name}:${c.legs.map((l) => `${l.qty}${l.strike}${l.right}${l.expiry}`).join(",")}`).join("|")}`;
  const body = { source, symbol, account, strategy, name, closing, quantity: closing ? 1 : lots, combos: combos.map((c) => ({ name: c.name, legs: c.legs })) };
  useEffect(() => { setTyped({}); setSeen(false); setCheck(null); setErr(null); setMsg(null); }, [key]);
  useEffect(() => {
    let live = true;
    const ask = () => postJSON<StageCheck>("/api/stage/check", body)
      .then((c) => { if (live) { setCheck(c); setErr(null); } })
      .catch((e) => { if (live) { setCheck(null); setErr(e.message); } });
    ask();
    const id = window.setInterval(() => { if (!document.hidden) ask(); }, RECHECK_MS);
    return () => { live = false; window.clearInterval(id); };
  }, [key, lots, refreshTick]);
  const weak = check?.prices.weak.join("|") ?? "";
  useEffect(() => setSeen(false), [weak]);   // a new list of guessed legs needs a new look
  const start = startLimits(combos, check);
  const limits = combos.map((_, i) => typed[i] ?? start[i]);
  const why = sendBlock({ account, check, error: err, limits, seen });
  const send = () => {
    if (why || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    postJSON<J>("/api/stage/tickets", { ...body, combos: combos.map((c, i) => ({ name: c.name, legs: c.legs, limit: parseLimit(limits[i]) })) })
      .then((t) => setMsg({ tone: "g", text: t.duplicate ? `Already on Stage as ticket #${t.id}: no second ticket was made.` : `Ticket #${t.id} is on Stage, waiting for your confirm there.` }))
      .catch((e) => setMsg({ tone: "r", text: e.message }))
      .finally(() => { inFlight.current = false; setBusy(false); });
  };
  return (
    <div className="stage-send" style={{ marginTop: bare ? 0 : 12, padding: 8, border: "1px solid var(--amber)", borderRadius: 6 }}>
      {!bare && <h3>{closing ? "Close on Stage" : "Send to Stage"} <Tag kind="read-only" /></h3>}
      <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 16px", alignItems: "center" }}>
      {!closing && <label className="muted">Lots <input type="number" min={1} max={50} value={lots} onChange={(e) => setLots(Math.min(50, Math.max(1, Math.floor(+e.target.value || 1))))} style={{ width: 60 }} /></label>}
      {combos.map((c, i) => (
        <div key={`${i}${c.name}`} style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <span>{c.name}</span>
          <label className="muted">limit <input value={limits[i]} onChange={(e) => setTyped((t) => ({ ...t, [i]: e.target.value }))} placeholder="+ debit / − credit" style={{ width: 90 }} /></label>
          {check && start[i] === "" && <span className="muted" style={{ fontSize: 11.5 }}>no price on every leg: set it</span>}
        </div>
      ))}
      </div>
      {check && !check.block && <p className="muted" style={{ fontSize: 12, margin: "6px 0 0" }}>{check.prices.text}</p>}
      {check && !check.block && check.prices.weak.length > 0 && <>
        <WeakLegs weak={check.prices.weak} />
        <label style={{ display: "flex", gap: 6, fontSize: 12.5 }}><input type="checkbox" checked={seen} onChange={(e) => setSeen(e.target.checked)} />I have checked this limit against TWS.</label>
      </>}
      {check?.cash && !check.block && (check.cash.level === "ok" ? <p className="muted" style={{ fontSize: 12, margin: "6px 0 0" }}>{check.cash.text}</p> : <Banner tone="a" title={check.cash.text} />)}
      {check?.warning && <Verdict w={check.warning} blocked={!!check.block} />}
      <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
        <button className="btn primary" onClick={send} disabled={!!why || busy} title={why ?? undefined}>{busy ? "Sending…" : "Send to Stage"}</button>
        {why && <span className="muted" style={{ fontSize: 12, alignSelf: "center" }}>{why}</span>}
        {msg?.tone === "g" && <button className="btn" onClick={() => go("stage")}>Open Stage</button>}
      </div>
      {msg && <Banner tone={msg.tone} title={msg.text} />}
      <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>{note ? `${note} ` : ""}Makes a ticket only. Stage asks you to tick a box and type {symbol}; the order is then created in TWS with transmit off ({account}).</p>
    </div>
  );
}
