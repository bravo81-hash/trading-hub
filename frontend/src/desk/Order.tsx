// The one way an order leaves the new Desk (C32): the order in cash and legs, what the hub checked, and the typed ticker. One press makes the
// ticket and confirms it, the same two steps as Stage; the staging program then puts it in TWS with transmit off. He presses Transmit there.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { getJSON, postJSON } from "../ui/api";
import { day, num, signClass } from "../ui/fmt";
import { useGet, type J } from "../tabs/market/data";
import type { useSend } from "../tabs/index/send";
import { parseLimit, type CheckLine, type Combo } from "../tabs/index/stage";
import { useHub } from "../shell/context";
import { inTws } from "../tabs/today/list";
import { cashWords, notReady } from "./logic";

const MARK: Record<CheckLine["state"], [string, string]> = { ok: ["✓", "up"], warn: ["!", "wa"], stop: ["✕", "dn"], missing: ["?", "wa"], info: ["•", "muted"] };
const RANK: Record<CheckLine["state"], number> = { stop: 0, warn: 1, missing: 1, ok: 2, info: 3 };
const shortDay = (e: string) => (day(/^\d{8}$/.test(e) ? `${e.slice(0, 4)}-${e.slice(4, 6)}-${e.slice(6)}` : e) ?? e).replace(/^\w+\s/, "");
type S = ReturnType<typeof useSend>;

/** The order in its dark box: cash, limit, lots and legs. */
export function OrderBox({ s, combos, sizes }: { s: S; combos: Combo[]; /** He may change the lots. */ sizes?: boolean }) {
  const lim = s.limits.map((l, i) => (combos[i] ? parseLimit(s.sent[i]) : null)), old = s.check?.prices, held = s.lots;
  return (
    <div className="dk-box">
      <div className="h"><b>{cashWords(lim, held)}</b><span className="acct" title="The account this order is for">{s.account}</span>
        {sizes && <span className="lots"><button onClick={() => s.setLots(Math.max(1, held - 1))} disabled={held <= 1} aria-label="One lot less">−</button>{held} {s.unit === "Lots" ? (held > 1 ? "lots" : "lot") : s.unit.toLowerCase()}<button onClick={() => s.setLots(Math.min(s.most, held + 1))} disabled={held >= s.most} aria-label="One lot more">+</button></span>}</div>
      {combos.map((c, i) => { const one = new Set(c.legs.map((l) => l.expiry)).size === 1; return <div key={`${i}${c.name}`} className="l">
        <label title="Per share: + is a debit you pay, − is a credit you get. It starts at the middle of bid and ask.">{combos.length > 1 ? c.name : "limit"} <input className="num" value={s.limits[i]} onChange={(e) => s.setLimit(i, e.target.value)} placeholder={s.one ? "price" : "+ pay / − get"} aria-label={`Limit ${c.name}`} />{one && <em>{shortDay(c.legs[0].expiry)}</em>}</label>
        <span className="num" title={c.legs.map((l) => `${num(l.qty * held, 0, true)} ${num(l.strike)}${l.right} ${day(l.expiry) ?? l.expiry}`).join("\n")}>{c.legs.map((l, k) => <i key={k} className={signClass(l.qty)}>{num(l.qty * held, 0, true)} {num(l.strike, l.strike % 1 ? 1 : 0)}{l.right}{!one && <em> {shortDay(l.expiry)}</em>}</i>)}</span></div>; })}
      {combos.length > 1 && <div className="note">{combos.length} orders, each fills on its own</div>}
      {old && old.source !== "tws" && <div className="wa note">{old.text}</div>}
    </div>
  );
}

/** What was checked, what stops it first. A line he has to weigh is written out; a fine one is one line with the rest in its tooltip. None may
 *  be out of sight (BUG-245): where they don't all fit, the fine ones share a line by name, then the others keep to one line each and a click writes one out. */
export function Checks({ s, more = [] }: { s: S; more?: CheckLine[] }) {
  const lines = [...more, ...s.lines].sort((a, b) => RANK[a.state] - RANK[b.state]), box = useRef<HTMLDivElement>(null), said = lines.map((x) => x.state + x.label + x.text).join("\n"), [full, setFull] = useState<string | null>(null);
  useLayoutEffect(() => {
    const el = box.current, panel = el?.parentElement;
    if (!el || !panel) return;
    const fit = () => { for (const t of ["", "1", "2"]) { el.dataset.tight = t; if (el.scrollHeight <= el.clientHeight + 1) break; } };
    fit();
    // the panel's other parts take or give room too: the tick, a message under the button, the height of the window
    const ro = new ResizeObserver(fit);
    for (const c of [panel, ...panel.children]) if (c !== el) ro.observe(c);
    return () => ro.disconnect();
  }, [said, !!s.check]);
  if (!s.check) return <p className="muted dk-cks">{s.err ? `Not checked: ${s.err}` : "Checking prices, limits and what you hold…"}</p>;
  return <div className="dk-cks" ref={box}>{lines.map((x) => <div key={x.id} className={`s-${x.state}${full === x.id ? " full" : ""}`} title={`${x.label}: ${x.text}`} onClick={() => setFull(full === x.id ? null : x.id)}><b className={MARK[x.state][1]}>{MARK[x.state][0]}</b><span>{x.label}</span><em>{x.text}</em></div>)}</div>;
}

/** The typed ticker and the one button. `against`: a rule the trade fails; it is said, never refused. */
export function Send({ s, symbol, against, demo, onBusy, onSent, main = "Put it in TWS", refresh }: { s: S; symbol: string; against?: string | null; demo?: boolean; onBusy: (b: boolean) => void; onSent: (id: number) => void; main?: string; /** Old prices: reads them again. */ refresh?: (() => void) | null }) {
  const [typed, setTyped] = useState(""), [mind, setMind] = useState(false), [err, setErr] = useState<string | null>(null), [busy, setBusy] = useState(false);
  const made = useRef<{ id: number; sig: string } | null>(null), on = useRef(false), box = useRef<HTMLInputElement>(null), stage = useGet("/api/stage/tickets", 0), [n, again] = useState(0);
  const [live, setLive] = useState<J | null>(null);
  useEffect(() => { if (stage.data) setLive(stage.data); }, [stage.data]);
  // the staging program may start or stop while the page is open
  useEffect(() => { const id = window.setInterval(() => { if (!document.hidden) getJSON<J>("/api/stage/tickets").then(setLive).catch(() => undefined); }, 10_000); return () => window.clearInterval(id); }, [n]);
  useEffect(() => { setTyped(""); setErr(null); setMind(false); made.current = null; }, [s.key]);
  useEffect(() => { const f = () => box.current?.focus(); window.addEventListener("desk:act", f); return () => window.removeEventListener("desk:act", f); }, []);
  const sig = JSON.stringify([s.key, s.lots, s.sent, s.plan]), weak = !!s.check?.prices.weak.length, right = typed.trim().toUpperCase() === symbol.toUpperCase();
  const why = demo ? "Demo book: there is nothing real to send" : s.why ?? (against && !mind ? "Tick that you want it against the rules" : null) ?? notReady(live);
  const press = async () => {
    if (why || !right || on.current) return;
    on.current = true; setBusy(true); onBusy(true); setErr(null);
    try {
      let t = made.current;
      if (t && t.sig !== sig) {      // he changed the limit or the lots after a try that failed: the first ticket must not stay behind
        await postJSON(`/api/stage/tickets/${t.id}/cancel`).catch(async (e) => {
          const was = (await getJSON<J>("/api/stage/tickets")).tickets?.find((x: J) => x.id === t!.id)?.status;
          if (!["cancelled", "expired", "failed"].includes(was)) throw new Error(`Ticket #${t!.id} may already be on its way (${e.message}). Look in TWS before you send it again.`);
        });
        t = null; made.current = null;
      }
      if (!t) { const r = await s.make(); t = { id: r.id, sig }; made.current = t; }
      await postJSON(`/api/stage/tickets/${t.id}/confirm`, { ticked: true, symbol: typed.trim() });
      made.current = null;
      window.dispatchEvent(new Event("hub:badges"));
      onSent(t.id);
    } catch (e) { setErr((e as Error).message); again((x) => x + 1); s.again(); } finally { on.current = false; setBusy(false); onBusy(false); }
  };
  const old = !!refresh && (weak || !!s.check?.block);
  return (
    <div className="dk-send">
      {s.check && !s.check.block && s.asked && <label className="tick"><input type="checkbox" checked={s.seen} onChange={(e) => s.setSeen(e.target.checked)} />{weak ? "Send on these prices anyway, I looked in TWS" : `I have read the amber line${s.ask.length > 1 ? "s" : ""}. Send it anyway`}</label>}
      {against && <label className="tick" title={against}><input type="checkbox" checked={mind} onChange={(e) => setMind(e.target.checked)} />Send it anyway, against the rules</label>}
      {old && <button className="go" onClick={refresh!}>Refresh these prices</button>}
      <div className="row">
        <input ref={box} className="input num" value={typed} placeholder={symbol} aria-label={`Type ${symbol} to confirm`} onChange={(e) => setTyped(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") void press(); if (e.key === "Escape") e.currentTarget.blur(); }} />
        <button className={right && !why ? "go grn" : "go"} disabled={!right || !!why || busy} onClick={press} title={why ?? undefined}>{busy ? "Sending…" : right ? `${main}, ${s.account}` : `Type ${symbol} to confirm`}</button>
      </div>
      {err ? <p className="dn">{err}</p> : why && s.check ? <p className={right ? "wa" : "muted"}>{why}</p> : <p className="muted">Check the legs, the lots and the limit first.</p>}
    </div>
  );
}

/** With every account in view a new trade first needs one. */
export function PickAccount() {
  const { shell, setAccount } = useHub();
  return <div className="dk-mid"><b>Which account?</b><div className="dk-pickacct">{(shell?.accounts ?? []).filter((a) => a !== "All").map((a) => <button key={a} className="btn" onClick={() => setAccount(a)}>{a}</button>)}</div></div>;
}

/** The order he already made for this trade, instead of a second form. */
export function Made({ t, account, open }: { t: J; account: string; open: () => void }) {
  const w = inTws(t);
  return <div className="dk-mid"><div className="dk-box"><div className="h"><b>{t.status === "new" ? "Made, not sent yet" : t.status !== "staged" ? "Going to TWS…" : w?.id === "filled" ? "Filled" : w?.id === "working" ? "Working in TWS" : "In TWS: press Transmit there"}</b></div><p className="muted">Ticket #{t.id}, {account}.</p></div><button className={t.status === "new" ? "go wide" : "btn wide"} onClick={open}>Open this order</button></div>;
}
