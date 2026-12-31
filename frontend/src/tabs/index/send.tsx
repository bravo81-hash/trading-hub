// "Send to Stage" (J1): the only way a Stage ticket is made, from Index (SPX/RUT), Stocks (16 Dec 2026: single
// stocks/ETFs, routed SMART) or an open trade being closed. Lots and a limit per combo, then Stage confirms.
// Before Send lights up the hub looks up every leg's quote itself (23 Dec 2026): old, model or demo prices don't go.
import { useEffect, useRef, useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Tag } from "../../ui/components";
import { goWith } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useGet, type J } from "../market/data";
import { ImpactStrip } from "./Impact";
import { marginLine } from "./bookImpact";
import { TicketPlan } from "../plan/Draft";
import type { Own } from "../plan/logic";
import { amber, limitLine, plain, signedLimit, parseLimit, sendBlock, sendLabel, fitLine, sizeLine, standLine, startLimits, tickKey, type CheckLine, type Combo, type StageCheck, type Standing } from "./stage";

const RECHECK_MS = 60_000;

/** The shared verdict on this NEW trade, on its ticket: red when the hub says Stand aside (or a VIX gate
 *  fails), amber when the verdict can't be read. It only warns: the ticket can still go (his choice, 22 Dec 2026). */
function Verdict({ w }: { w: J }) {
  return w.level === "stand_aside" ? <Banner tone="r" title={w.text}>You can still send it.</Banner> : <Banner tone="a" title={w.text} />;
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

const MARK: Record<CheckLine["state"], { s: string; c: string }> = { ok: { s: "✓", c: "up" }, warn: { s: "!", c: "wa" }, stop: { s: "✕", c: "dn" }, missing: { s: "?", c: "wa" }, info: { s: "•", c: "muted" } };
const CHECK_ORDER = ["prices", "limit", "stands", "size", "fits", "margin", "cash", "clash", "smsf", "legs", "account", "exit", "verdict"];

/** What was checked about this ticket, in the order he reads them. ✕ stops it, ! and ? are his to weigh: one line each. What is fine shares
 *  one line, with the words in its tooltip, so the drawer keeps room for the book before and after. `keep`: a line that stays, as what a target
 *  order ends at is a figure to read, not only a check. */
function CheckList({ lines, keep }: { lines: CheckLine[]; keep?: string }) {
  const at = (x: CheckLine) => (CHECK_ORDER.indexOf(x.id) + 1 || CHECK_ORDER.length + 1);
  const all = [...lines].sort((a, b) => at(a) - at(b)), fine = all.filter((x) => x.state === "ok" && x.id !== keep), rest = fine.length > 1 ? all.filter((x) => !fine.includes(x)) : all;
  return (
    <div className="ckl">
      {fine.length > 1 && <div className="ck-ok" title={fine.map((x) => `${x.label}: ${x.text}`).join("\n")}><b className={MARK.ok.c} aria-label="ok">{MARK.ok.s}</b><span className="muted">Fine</span><span>{fine.map((x) => x.label).join(", ")}</span></div>}
      {rest.map((x) => (
        <div key={x.id} className={`ck-${x.state}`}><b className={MARK[x.state].c} aria-label={x.state}>{MARK[x.state].s}</b><span className="muted">{x.label}</span>
          <span>{x.id === "verdict" && x.state === "warn" ? x.text.replace(/\.+$/, "") : x.text}{x.id === "verdict" && x.state === "warn" ? ". You can still send it." : ""}</span></div>))}
    </div>
  );
}

export type SendProps = { combos: Combo[]; symbol: string; account: string; strategy: string; name: string; source?: "index" | "stocks" | "hedge"; closing?: boolean; /** one order that closes held legs and opens their replacement */ rolling?: boolean; /** a close at his target that waits in TWS until it fills or he cancels it */ standing?: Standing; onLimit?: (limit: number | null) => void; /** the lots he holds: a roll starts there and never goes above */ lots0?: number; /** the largest size of one ticket */ most?: number; note?: string; maxLoss?: number | null; /** his own target, stop and date from the Modeler */ own0?: Own };

/** Everything about one ticket before it is made: lots, limits, the hub's checks, what he has to have read, and why it can't go yet. One rule for
 *  the drawer below and for the action column of the new layout. */
export function useSend({ combos, symbol, account, strategy, name, source = "index", closing, rolling, standing, onLimit, lots0 = 1, most: cap = 50, maxLoss, own0 }: SendProps) {
  const { refreshTick } = useHub();
  const [lots, setLots] = useState(lots0), most = rolling ? lots0 : cap;
  const hedge = strategy === "hedge", one = plain(combos[0]?.legs ?? []), unit = !one ? "Lots" : combos[0].legs[0].sec === "FUT" ? "Contracts" : "Shares";   // a hedge has no trade plan; shares and futures no debit or credit
  const [typed, setTyped] = useState<Record<number, string>>({});   // only what he typed: the rest follows the hub's quotes
  const [seen, setSeen] = useState(false);
  const [check, setCheck] = useState<StageCheck | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ tone: "g" | "r"; text: string; id?: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [plan, setPlan] = useState<{ own: Own; why: string }>({ own: own0 ?? {}, why: "" });   // the trade plan that is saved with a new trade's ticket
  const [nudge, setNudge] = useState(0);
  const inFlight = useRef(false);   // state alone lets a fast double click through before the re-render
  const key = `${name}|${account}|${symbol}|${combos.map((c) => `${c.name}:${c.legs.map((l) => `${l.qty}${l.strike}${l.right}${l.expiry}`).join(",")}`).join("|")}`;
  const body = { source, symbol, account, strategy, name, closing, rolling, standing: !!standing, quantity: closing ? 1 : lots, combos: combos.map((c) => ({ name: c.name, legs: c.legs })) };
  useEffect(() => { setLots(lots0); setTyped({}); setSeen(false); setCheck(null); setErr(null); setMsg(null); setPlan({ own: own0 ?? {}, why: "" }); }, [key]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    let live = true;
    const ask = () => postJSON<StageCheck>("/api/stage/check", { ...body, max_loss: maxLoss ?? null })
      .then((c) => { if (live) { setCheck(c); setErr(null); } })
      .catch((e) => { if (live) { setCheck(null); setErr(e.message); } });
    ask();
    const id = window.setInterval(() => { if (!document.hidden) ask(); }, RECHECK_MS);
    return () => { live = false; window.clearInterval(id); };
  }, [key, lots, refreshTick, nudge]);
  const start = standing ? [standing.limit.toFixed(2)] : startLimits(combos, check);
  const limits = combos.map((_, i) => typed[i] ?? (one ? start[i].replace(/^-/, "") : start[i])), sent = combos.map((c, i) => signedLimit(limits[i], c.legs));
  const lines = check ? [...check.lines, standing ? standLine(standing, combos[0], limits[0], check) : limitLine(combos, sent, check), ...(closing || rolling ? [] : [source === "hedge" ? null : sizeLine(maxLoss, lots, check.nav, check.room, check.worst), fitLine(check.fits, lots), marginLine(check.impact, lots)].filter((l): l is CheckLine => !!l))] : [];
  const ask = amber(lines), asked = ask.length > 0 || !!check?.prices.weak.length;
  const read = tickKey(lines, lots, limits, check?.prices.weak);
  useEffect(() => setSeen(false), [read]);   // more lots, another limit or a changed amber line needs a new look (BUG-59)
  const first = parseLimit(limits[0]);
  useEffect(() => onLimit?.(first), [first]);   // eslint-disable-line react-hooks/exhaustive-deps
  const why = sendBlock({ account, check, error: err, limits, seen, lines });
  /** Makes the ticket. A second one with the same legs comes back as the first (`duplicate`). */
  const make = () => postJSON<J>("/api/stage/tickets", { ...body, combos: combos.map((c, i) => ({ name: c.name, legs: c.legs, limit: parseLimit(sent[i]) })), max_loss: maxLoss ?? null, ...(!closing && !rolling && !hedge && { plan }) })
    .then((t) => { window.dispatchEvent(new Event("hub:badges")); return t; });
  const send = () => {
    if (why || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    make().then((t) => setMsg({ tone: "g", id: t.id, text: t.duplicate ? `Already on Stage as ticket #${t.id}: no second ticket was made.` : `Ticket #${t.id} is on Stage. It waits for your confirm.` }))
      .catch((e) => setMsg({ tone: "r", text: e.message }))
      .finally(() => { inFlight.current = false; setBusy(false); });
  };
  const again = () => { setCheck(null); setNudge((n) => n + 1); };
  return { key, account, lots, setLots, most, hedge, one, unit, start, limits, setLimit: (i: number, v: string) => setTyped((t) => ({ ...t, [i]: v })), sent, lines, ask, asked, seen, setSeen, check, err, why, send, make, busy, msg, plan, setPlan, again };
}

export function SendToStage({ bare, ...p }: SendProps & { bare?: boolean }) {
  const { combos, symbol, account, strategy, source = "index", closing, rolling, standing, lots0 = 1, note, maxLoss } = p;
  const { closeDrawer } = useHub();
  const [planOpen, setPlanOpen] = useState(false), [bookOpen, setBookOpen] = useState(false), checks = !planOpen && !bookOpen;
  const { lots, setLots, most, hedge, one, unit, start, limits, setLimit, lines, ask, asked, seen, setSeen, check, err, why, send, busy, msg, plan, setPlan } = useSend(p);
  return (
    <div className="stage-send" style={{ marginTop: bare ? 0 : 12, padding: 8, border: "1px solid var(--amber)", borderRadius: 6 }}>
      {!bare && <h3>{standing ? "Target order on Stage" : closing ? "Close on Stage" : rolling ? "Roll on Stage" : "Send to Stage"} <Tag kind="read-only" /></h3>}
      <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 16px", alignItems: "center" }}>
      {!closing && <label className="muted">{unit} <input type="number" min={1} max={most} value={lots} title={rolling ? `You hold ${lots0}` : undefined} onChange={(e) => setLots(Math.min(most, Math.max(1, Math.floor(+e.target.value || 1))))} style={{ width: 60 }} /></label>}
      {combos.map((c, i) => (
        <div key={`${i}${c.name}`} style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <span>{c.name}</span>
          <label className="muted">{one ? (c.legs[0].qty > 0 ? "buy at" : "sell at") : "limit"} <input value={limits[i]} onChange={(e) => setLimit(i, e.target.value)} placeholder={one ? "price" : "+ debit / − credit"} style={{ width: 90 }} /></label>
          {check && start[i] === "" && <span className="muted" style={{ fontSize: 11.5 }}>no price on every leg: set it</span>}
        </div>
      ))}
      </div>
      {!checks ? null : check ? <CheckList lines={lines} keep={standing && "limit"} />
        : <p className="muted" style={{ fontSize: 12, margin: "6px 0 0" }}>{err ? `Not checked: ${err}` : "Checking prices, clashes and the verdict…"}</p>}
      {checks && check && !check.block && check.prices.weak.length > 0 && <WeakLegs weak={check.prices.weak} />}
      {!planOpen && check?.impact && <ImpactStrip d={check.impact} lots={closing ? 1 : lots} open={bookOpen} setOpen={setBookOpen} />}
      {checks && check && !check.block && asked && <label style={{ display: "flex", gap: 6, fontSize: 12.5 }}><input type="checkbox" checked={seen} onChange={(e) => setSeen(e.target.checked)} />
        {check.prices.weak.length > 0 ? "I have checked this limit against TWS and read the amber lines." : `I have read the amber line${ask.length > 1 ? "s" : ""}. Let me send it.`}</label>}
      {!closing && !rolling && !hedge && !bookOpen && <TicketPlan body={{ source, symbol, account, strategy, quantity: lots, max_loss: maxLoss, combos }} own={plan.own} why={plan.why} put={(own, why) => setPlan({ own, why })} open={planOpen} setOpen={setPlanOpen} />}
      <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
        <button className="btn primary" style={{ flex: "none" }} onClick={send} disabled={!!why || busy} title={why ?? undefined}>{busy ? "Sending…" : sendLabel(account)}</button>
        {why && <span className="muted" style={{ fontSize: 12, alignSelf: "center" }}>{why}</span>}
        {msg?.tone === "g" && <button className="go grn" onClick={() => { closeDrawer(); goWith("today", "ticket", { id: String(msg.id) }); }}>Confirm it now →</button>}
      </div>
      {msg && <Banner tone={msg.tone} title={msg.text} />}
      {checks && <p className={`muted${note ? "" : " clip1"}`} style={{ fontSize: 12, margin: "6px 0 0" }} title={`Stage asks you to tick a box and type ${symbol}; the order is then created in TWS with transmit off (${account}).`}>{note ? `${note} ` : ""}Makes a ticket only: you confirm it on Stage, transmit stays off.{standing ? " It waits only once you press Transmit in TWS." : ""}</p>}
    </div>
  );
}
