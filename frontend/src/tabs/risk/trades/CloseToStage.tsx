// Close an open trade as a Stage ticket, or look at it in the Desk page's Visual Lab. Used by Session → Manage and by the
// Risk drawers (22 Dec 2026, from the old separate Index and Stocks pages). It makes a ticket only: Stage still asks for a
// tick and the typed symbol, the hub checks the legs against live IBKR holdings, and the order waits in TWS, transmit off.
import { useRef, useState } from "react";
import { postJSON } from "../../../ui/api";
import { go } from "../../../ui/route";
import { useHub } from "../../../shell/context";
import { combosFor, pricedCombos } from "../../index/send";
import type { J } from "../../market/data";
import { Meta, TradeGraph, useRisk } from "./data";

const INDEX = ["SPX", "RUT", "SPXW", "RUTW", "XSP"];   // the rest routes as a stock / ETF (backend desk/book.py)

export function CloseToStage({ t, demo }: { t: TradeGraph; demo?: boolean }) {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const { closeDrawer } = useHub();
  const inFlight = useRef(false);   // state alone lets a fast double click through before the re-render
  const x = t.trade;
  const send = () => {
    if (inFlight.current) return;
    // each leg turned round, with its own class: a weekly (SPXW) has to close as a weekly
    const legs = x.legs.map((l) => ({ qty: -l.qty, right: l.right, strike: l.strike, expiry: l.expiry, mid: l.mid, tradingClass: l.root ?? undefined }));
    const parts = combosFor(x.strategy ?? "", "Close", legs);
    const priced = pricedCombos(parts);
    if (!priced.combos) { setMsg({ ok: false, text: `Not sent: ${priced.why}. Close it in TWS.` }); return; }
    inFlight.current = true;
    setBusy(true);
    postJSON<J>("/api/stage/tickets", { source: INDEX.includes(x.underlying) ? "index" : "stocks", symbol: x.underlying, account: x.account, name: `Close ${x.name}`,
      strategy: x.strategy ?? "close", quantity: 1, closing: true, combos: priced.combos.map((c) => ({ ...c, name: parts.length > 1 ? `Close ${c.name}` : c.name })) })
      .then((r) => setMsg({ ok: true, text: `${r.duplicate ? `Already on Stage as ticket #${r.id}.` : `Ticket #${r.id} is on Stage.`}${x.basis === "live" ? "" : " Its limit is from prices that aren't live: check it in TWS."}` }))
      .catch((e) => setMsg({ ok: false, text: e.message }))
      .finally(() => { inFlight.current = false; setBusy(false); });
  };
  return (
    <span style={{ display: "inline-flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
      <button className="btn amb" disabled={busy || demo} onClick={send}
        title={demo ? "Demo book: there is nothing real to close" : "Makes a closing ticket at the legs' mids. Stage asks you to confirm it; nothing transmits."}>{busy ? "Sending…" : "Close on Stage"}</button>
      <a className="btn" href={`/desk?vislab=${encodeURIComponent(x.id)}`} title="Open this trade in the Desk page's Visual Lab">Visual Lab</a>
      {msg && <span className={msg.ok ? "muted" : "dn"} style={{ fontSize: 12 }}>{msg.text}</span>}
      {msg?.ok && <button className="btn" onClick={() => { closeDrawer(); go("stage"); }}>Open Stage</button>}
    </span>
  );
}

/** The same buttons where only the trade's id is at hand (Risk → Plans). */
export function CloseTrade({ id }: { id: string }) {
  const { refreshTick } = useHub();
  const g = useRisk<TradeGraph & Meta>(`/api/risk/trades/${encodeURIComponent(id)}`, { range: 10 }, refreshTick);
  if (g.data?.status === "ok") return <CloseToStage t={g.data} demo={g.data.demo} />;
  return <span className="muted" style={{ fontSize: 12 }}>{g.data?.why ?? g.err ?? "Loading the legs…"}</span>;
}
