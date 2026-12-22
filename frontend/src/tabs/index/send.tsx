// "Send to Stage" (J1): the only way a Stage ticket is made, from Index (SPX/RUT) or Stocks (16 Dec 2026: single
// stocks/ETFs, routed SMART). Lots and a limit per combo, then Stage confirms.
import { useEffect, useRef, useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Tag } from "../../ui/components";
import { go } from "../../ui/route";
import { useGet, type J } from "../market/data";

type Leg = { qty: number; right: string; strike: number; expiry: string; tradingClass?: string; conId?: number | null; mid?: number | null };
export type Combo = { name: string; legs: Leg[] };

/** Net of the legs' mids (+ debit, − credit), or null when any leg has no mid. */
const net = (legs: Leg[]) => (legs.every((l) => l.mid != null) ? Math.round(legs.reduce((s, l) => s + l.qty * (l.mid as number), 0) * 100) / 100 : null);

/** A typed limit as a plain decimal, or null. Number() alone reads " " as 0 and accepts "1e2" and "0x10". */
export const parseLimit = (s: string | undefined): number | null => {
  const t = (s ?? "").trim().replace(/^−/, "-");
  return /^[+-]?(\d+(\.\d*)?|\.\d+)$/.test(t) ? Number(t) : null;
};

/** Combos with their limits at the legs' mids, or the reason they can't be priced (a missing mid is never zero). */
export function pricedCombos(combos: Combo[]): { combos: (Combo & { limit: number })[]; why?: undefined } | { combos: null; why: string } {
  const out: (Combo & { limit: number })[] = [];
  for (const c of combos) {
    const limit = net(c.legs);
    if (limit == null) {
      const l = c.legs.find((x) => x.mid == null) as Leg;
      return { combos: null, why: `no price for the ${l.strike}${l.right} ${l.expiry} leg, so there is no limit to send` };
    }
    out.push({ ...c, limit });
  }
  return { combos: out };
}

/** The shared verdict on this NEW trade, beside Send and on its ticket: red when the hub says Stand aside (or a VIX gate
 *  fails), amber when the verdict can't be read. It only warns: the ticket can still go (his choice, 22 Dec 2026). */
export function EntryWarning({ source, symbol, strategy, account, saved }: { source: string; symbol: string; strategy: string | null; account: string; saved?: J | null }) {
  const r = useGet(`/api/stage/warning?source=${source}&symbol=${encodeURIComponent(symbol)}&strategy=${encodeURIComponent(strategy ?? "")}&account=${encodeURIComponent(account)}`);
  const w: J = r.data ? r.data.warning : r.err ? { level: "unknown", text: `Not checked against the hub's verdict: ${r.err}` } : saved;
  if (!w) return r.data || r.err ? null : <p className="muted" style={{ fontSize: 12, margin: "4px 0" }}>Checking the hub's verdict…</p>;
  return w.level === "stand_aside" ? <Banner tone="r" title={w.text}>You can still send it.</Banner> : <Banner tone="a" title={w.text} />;
}

export function SendToStage({ combos, symbol, account, strategy, name, source = "index", bare, priceSource }: { combos: Combo[]; symbol: string; account: string; strategy: string; name: string; source?: "index" | "stocks"; bare?: boolean; priceSource?: string | null }) {
  const [lots, setLots] = useState(1);
  const comboKey = `${name}|${combos.map((c) => `${c.name}:${c.legs.map((l) => `${l.qty}${l.strike}${l.right}${l.expiry}`).join(",")}`).join("|")}`;
  const [limits, setLimits] = useState<string[]>(() => combos.map((c) => (net(c.legs) ?? "").toString()));
  const [msg, setMsg] = useState<{ tone: "g" | "r"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);   // state alone lets a fast double click through before the re-render
  const modelled = (priceSource ?? "").toUpperCase().startsWith("MODEL");
  const parsed = combos.map((_, i) => parseLimit(limits[i]));
  const why = modelled ? "Model prices: connect TWS and fetch the live chain first"
    : account === "All" || !account ? "Pick one account in the top bar"
    : parsed.some((v) => v == null) ? "Set a limit on every combo, as a plain number such as -1.25" : null;
  useEffect(() => {
    setLimits(combos.map((c) => (net(c.legs) ?? "").toString()));
    setMsg(null);
  }, [comboKey, account]);
  const send = () => {
    if (why || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    const body = { source, symbol, account, strategy, name, quantity: lots, price_source: priceSource ?? undefined,
      combos: combos.map((c, i) => ({ name: c.name, legs: c.legs, limit: parsed[i] })) };
    postJSON<J>("/api/stage/tickets", body)
      .then((t) => setMsg({ tone: "g", text: t.duplicate ? `Already on Stage as ticket #${t.id}: no second ticket was made.` : `Ticket #${t.id} is on Stage, waiting for your confirm there.` }))
      .catch((e) => setMsg({ tone: "r", text: e.message }))
      .finally(() => { inFlight.current = false; setBusy(false); });
  };
  return (
    <div className="stage-send" style={{ marginTop: bare ? 0 : 12, padding: 8, border: "1px solid var(--amber)", borderRadius: 6 }}>
      {!bare && <h3>Send to Stage <Tag kind="read-only" /></h3>}
      <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 16px", alignItems: "center" }}>
      <label className="muted">Lots <input type="number" min={1} max={50} value={lots} onChange={(e) => setLots(Math.min(50, Math.max(1, Math.floor(+e.target.value || 1))))} style={{ width: 60 }} /></label>
      {combos.map((c, i) => (
        <div key={c.name} style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <span>{c.name}</span>
          <label className="muted">limit <input value={limits[i] ?? ""} onChange={(e) => setLimits(combos.map((c, j) => (j === i ? e.target.value : (limits[j] ?? (net(c.legs) ?? "").toString()))))} placeholder="+ debit / − credit" style={{ width: 90 }} /></label>
          {net(c.legs) == null && <span className="muted" style={{ fontSize: 11.5 }}>no mid on every leg: set it</span>}
        </div>
      ))}
      </div>
      <EntryWarning source={source} symbol={symbol} strategy={strategy} account={account} />
      <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
        <button className="btn primary" onClick={send} disabled={!!why || busy} title={why ?? undefined}>{busy ? "Sending…" : "Send to Stage"}</button>
        {why && <span className="muted" style={{ fontSize: 12, alignSelf: "center" }}>{why}</span>}
        {msg?.tone === "g" && <button className="btn" onClick={() => go("stage")}>Open Stage</button>}
      </div>
      {msg && <Banner tone={msg.tone} title={msg.text} />}
      <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>Makes a ticket only. Stage asks you to tick a box and type {symbol}; the order is then created in TWS with transmit off ({account}).</p>
    </div>
  );
}

function hedgeLabel(legs: Leg[]): string {
  const side = legs.every((l) => l.right === "C") ? "Call" : legs.every((l) => l.right === "P") ? "Put" : "Hedge";
  const exps = new Set(legs.map((l) => String(l.expiry).replace(/-/g, "").slice(0, 8)));
  const strikes = new Set(legs.map((l) => Number(l.strike)));
  if (exps.size === 2) return `${side} ${strikes.size === 1 ? "calendar" : "diagonal"}`;
  if (exps.size === 1) return `${side} vertical`;
  return `${side} hedge`;
}

const expKey = (l: Leg) => String(l.expiry).replace(/-/g, "").slice(0, 8);

/** Name one piece by what it is: fly/BWB (3 legs, one expiry), calendar/diagonal/vertical (2 legs), else by side. */
function pieceLabel(legs: Leg[]): string {
  const side = legs.every((l) => l.right === "C") ? "Call" : legs.every((l) => l.right === "P") ? "Put" : "Mixed";
  if (legs.length === 2) return hedgeLabel(legs);
  if (legs.length === 3 && new Set(legs.map(expKey)).size === 1) {
    const k = [...legs].sort((a, b) => a.strike - b.strike);
    const ratio = k[0].qty === k[2].qty && k[1].qty === -2 * k[0].qty;
    return `${side} ${ratio && k[1].strike - k[0].strike === k[2].strike - k[1].strike ? "fly" : ratio ? "BWB" : "3-leg"}`;
  }
  return legs.length === 1 ? `${side} ${legs[0].strike}` : `${side} side`;
}

function findFly3(sameExp: Leg[]): Leg[] | null {
  const k = [...sameExp].sort((a, b) => a.strike - b.strike);
  for (let i = 0; i < k.length; i++)
    for (let j = i + 1; j < k.length; j++)
      for (let m = j + 1; m < k.length; m++)
        if (k[i].qty === k[m].qty && k[j].qty === -2 * k[i].qty) return [k[i], k[j], k[m]];
  return null;
}

/** Split legs so no piece has more than 4 (the Stage/TWS cap). Puts and calls go apart first; a side with more than
 *  4 legs gives up a 1:-2:1 fly/BWB at one expiry; anything left over goes in chunks of 4. */
function splitLegs(legs: Leg[]): Leg[][] {
  if (legs.length <= 4) return [legs];
  const bySide = ["P", "C"].map((r) => legs.filter((l) => l.right === r)).filter((g) => g.length);
  if (bySide.length > 1) return bySide.flatMap(splitLegs);
  // A 1:-2:1 fly/BWB at one expiry, even when that expiry holds more legs (SMSF put fly + put calendar puts the
  // calendar's short put on the fly's expiry: 4 front puts + 1 back put, 19 Dec 2026, Gemini).
  for (const e of new Set(legs.map(expKey))) {
    const fly = findFly3(legs.filter((l) => expKey(l) === e));
    if (fly) return [fly, ...splitLegs(legs.filter((l) => !fly.includes(l)))];
  }
  const out: Leg[][] = [];
  for (let i = 0; i < legs.length; i += 4) out.push(legs.slice(i, i + 4));
  return out;
}

/** Up to 4 legs → 1 combo. More → one combo per piece, e.g. hub FLY (put fly + call diagonal), Flyagonal
 *  (put calendar + call BWB), SMSF put fly + put calendar, or a 6+ leg position being closed. */
export function combosFor(_strategy: string, label: string, legs: Leg[]): Combo[] {
  const parts = splitLegs(legs);
  if (parts.length === 1) return [{ name: label, legs }];
  const names = parts.map(pieceLabel);
  return parts.map((p, i) => ({ name: names.filter((n) => n === names[i]).length > 1 ? `${names[i]} ${i + 1}` : names[i], legs: p }));
}
