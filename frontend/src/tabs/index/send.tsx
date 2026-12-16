// "Send to Stage" (J1): the only way a Stage ticket is made, from Index (SPX/RUT) or Stocks (16 Dec 2026: single
// stocks/ETFs, routed SMART). Lots and a limit per combo, then Stage confirms.
import { useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Tag } from "../../ui/components";
import { go } from "../../ui/route";
import type { J } from "../market/data";

type Leg = { qty: number; right: string; strike: number; expiry: string; tradingClass?: string; conId?: number | null; mid?: number | null };
export type Combo = { name: string; legs: Leg[] };

/** Net of the legs' mids (+ debit, − credit), or null when any leg has no mid. */
const net = (legs: Leg[]) => (legs.every((l) => l.mid != null) ? Math.round(legs.reduce((s, l) => s + l.qty * (l.mid as number), 0) * 100) / 100 : null);

export function SendToStage({ combos, symbol, account, strategy, name, source = "index", bare }: { combos: Combo[]; symbol: string; account: string; strategy: string; name: string; source?: "index" | "stocks"; bare?: boolean }) {
  const [lots, setLots] = useState(1);
  const [limits, setLimits] = useState<string[]>(combos.map((c) => (net(c.legs) ?? "").toString()));
  const [msg, setMsg] = useState<{ tone: "g" | "r"; text: string } | null>(null);
  const send = () => {
    const body = { source, symbol, account, strategy, name, quantity: lots,
      combos: combos.map((c, i) => ({ name: c.name, legs: c.legs, limit: limits[i] === "" ? null : Number(limits[i]) })) };
    postJSON<J>("/api/stage/tickets", body)
      .then((t) => setMsg({ tone: "g", text: `Ticket #${t.id} is on Stage, waiting for your confirm there.` }))
      .catch((e) => setMsg({ tone: "r", text: e.message }));
  };
  return (
    <div className="stage-send" style={{ marginTop: bare ? 0 : 12, padding: 8, border: "1px solid var(--amber)", borderRadius: 6 }}>
      {!bare && <h3>Send to Stage <Tag kind="read-only" /></h3>}
      <p className="muted" style={{ fontSize: 12 }}>Makes a ticket only. Stage asks you to tick a box and type {symbol}; the order is then created in TWS with transmit off ({account}).</p>
      <label className="muted">Lots <input type="number" min={1} max={50} value={lots} onChange={(e) => setLots(Math.max(1, Math.floor(+e.target.value || 1)))} style={{ width: 60 }} /></label>
      {combos.map((c, i) => (
        <div key={c.name} style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 4 }}>
          <span style={{ minWidth: 120 }}>{c.name}</span>
          <label className="muted">limit <input value={limits[i]} onChange={(e) => setLimits(limits.map((x, j) => (j === i ? e.target.value : x)))} placeholder="+ debit / − credit" style={{ width: 90 }} /></label>
          {net(c.legs) == null && <span className="muted" style={{ fontSize: 11.5 }}>no mid on every leg: set it</span>}
        </div>
      ))}
      <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
        <button className="btn primary" onClick={send} disabled={account === "All"} title={account === "All" ? "Pick one account in the top bar" : undefined}>Send to Stage</button>
        {msg?.tone === "g" && <button className="btn" onClick={() => go("stage")}>Open Stage</button>}
      </div>
      {msg && <Banner tone={msg.tone} title={msg.text} />}
    </div>
  );
}

/** FLY structure → two combos (put fly, then the hedge), like FLY's split mode; anything else → one combo. */
export function combosFor(strategy: string, label: string, legs: Leg[]): Combo[] {
  if (strategy === "fly" && legs.length === 5) return [{ name: "Put fly", legs: legs.slice(0, 3) }, { name: legs[3].right === "C" ? "Call hedge" : "Put hedge", legs: legs.slice(3) }];
  return [{ name: label, legs }];
}
