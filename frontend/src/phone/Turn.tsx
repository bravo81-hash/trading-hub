// "Market turned" on the phone (C37): the PC's own list out of the hub's copy. To read on the way to the desk; the closes and the hedge are made there.
import { useState } from "react";
import { day } from "../ui/fmt";
import { mine, type TurnData, type TurnRow } from "../tabs/today/turned";
import { Choices, Order, Signals, Strip } from "../tabs/today/TurnBits";
import { reading } from "./asof";
import type { J } from "./data";
import { Pills } from "./ui";

export const turnOf = (d: J): TurnData | null => (d?.turn?.switch ? (d.turn as TurnData) : null);

export function TurnPage({ d, wide, rows, onTrade }: { d: J; wide: boolean; /** Trades that fit. */ rows: number; onTrade: (r: TurnRow) => void }) {
  const t = turnOf(d), [tab, setTab] = useState<"do" | "why" | "new">("do");
  if (!t) return <div className="pempty">The hub's copy doesn't say whether the market turned.</div>;
  const s = t.switch, b = t.book, m = mine(t, "All"), names = (xs: TurnRow[]) => xs.map((r) => r.name).join(", "), old = b.as_of && !Number.isNaN(Date.parse(b.as_of)) ? reading(b.as_of, d, Date.now()) : null;
  const why = s.signals ? <Signals xs={s.signals} /> : <p className="am">{s.why}</p>;
  const order = b.status === "ok" ? <Order groups={m.groups} rows={rows} step={s.step} open={onTrade} hedge={{ rows: m.hedge, why: b.hedge?.status === "ok" ? null : b.hedge?.why ?? "The exposure can't be worked out" }} more={(n) => <span className="am">And {n} more: see the hub</span>} /> : <p className="am">Your trades can't be listed: {b.why}</p>;
  const fresh = <><Choices xs={t.choices} />{m.unread.length > 0 && <p className="tiny am">Not checked, some rule couldn't be read: {names(m.unread)}.</p>}{b.status === "ok" && <p className="dim tiny">Leave alone: {names(m.leave) || "nothing else is open"}.</p>}{m.look.length > 0 && <p className="dim tiny">Decide on: {names(m.look)}.</p>}</>;
  return (
    <div className="tn pt">
      <h2><b>{s.label}</b>{s.since && <span className="dim tiny"> since the close of {day(s.since)}</span>}</h2><p className="tiny">{s.do}</p>
      <Strip step={s.step} />
      {wide ? <>{why}<h3>Close in this order</h3>{order}<h3>New trades</h3>{fresh}</> : <><Pills small value={tab} on={setTab} options={[{ id: "do", label: "Close, in order", n: m.n }, { id: "why", label: "Why" }, { id: "new", label: "New trades" }]} />{tab === "do" ? order : tab === "why" ? why : fresh}</>}
      <p className="dim tiny end">{old && b.status === "ok" ? `Prices: ${old.text}. ` : ""}View only: close and hedge at the hub.</p>
    </div>
  );
}
