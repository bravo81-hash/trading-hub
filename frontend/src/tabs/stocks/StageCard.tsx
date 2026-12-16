// 16 Dec 2026: Stocks > Ideas / the ticker's structure cards → Stage. Same ticket, confirm and staging process as Index
// (transmit off, typed-ticker confirm); single-stock and ETF options route SMART. Nothing is placed from here.
import { Banner, Pill } from "../../ui/components";
import { SendToStage } from "../index/send";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
const exp8 = (e: string) => String(e ?? "").replace(/-/g, "").slice(0, 8);

/** `card`: a structure card ({key, name, legs: [{qty, right, strike, expiry, mid}], smsf, smsf_note, caution}). */
export function StageCard({ ticker, card, account, warn }: { ticker: string; card: J; account: string; warn?: string[] }) {
  if (!card?.legs?.length) return <p className="muted">This card has no legs to stage.</p>;
  const legs = card.legs.map((l: J) => ({ qty: l.qty, right: l.right, strike: l.strike, expiry: exp8(l.expiry), mid: l.mid ?? null }));
  const smsfBlocked = account.toUpperCase() === "SMSF" && card.smsf === "Blocked";
  const strikes = legs.map((l: J) => `${l.qty > 0 ? "+" : "−"}${Math.abs(l.qty)} ${l.strike}${l.right}`).join(" / ");
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 12.5 }}>
      <div><b>{card.name}</b> <span className="muted">{ticker} · {legs[0].expiry.replace(/(\d{4})(\d\d)(\d\d)/, "$1-$2-$3")} · {strikes}</span></div>
      {card.caution && <div><Pill tone="a">not recommended</Pill> <span className="muted">{card.caution}</span></div>}
      {warn?.length ? <div className="muted"><Pill tone="a">Watch</Pill> {warn.join("; ")}</div> : null}
      {smsfBlocked ? <Banner tone="r" title={`Not allowed in SMSF: ${card.smsf_note ?? "blocked"}`} />
        : <SendToStage bare source="stocks" combos={[{ name: card.name, legs }]} symbol={ticker} account={account} strategy={card.key ?? card.kind ?? "stocks"} name={`${card.name} ${ticker} ${strikes} ${legs[0].expiry}`} />}
      <p className="muted" style={{ fontSize: 11.5 }}>The limit starts at the mids for the legs (per share, as TWS quotes the combo: + debit, − credit). Check the price in TWS before you transmit.</p>
    </div>
  );
}
