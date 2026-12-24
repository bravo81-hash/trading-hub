// Close an open trade as a Stage ticket, or model a change to it. Used by Today and by the
// Book drawers (22 Dec 2026, from the old separate Index and Stocks pages). It makes a ticket only: Stage still asks for a
// tick and the typed symbol, the hub checks the legs against live IBKR holdings, and the order waits in TWS, transmit off.
import { useHub } from "../../../shell/context";
import { goWith } from "../../../ui/route";
import { SendToStage } from "../../index/send";
import { closingCombos, rootOf, sourceOf } from "../../index/stage";
import { Meta, TradeGraph, useRisk } from "./data";

export function CloseToStage({ t, demo, main }: { t: TradeGraph; demo?: boolean; main?: boolean }) {
  const { openDrawer } = useHub();
  const x = t.trade;
  const source = sourceOf(x.underlying);
  // the limit, and any leg that isn't on a live bid/ask, are shown before anything is sent (23 Dec 2026)
  const open = () => openDrawer({ title: `Close ${x.name}`, sub: `${x.account} · ${x.underlying}`, body:
    <SendToStage bare closing source={source} combos={closingCombos(x.strategy ?? "", x.legs)} symbol={rootOf(x.underlying)} account={x.account} strategy={x.strategy ?? "close"} name={`Close ${x.name}`}
      note={source === "stocks" ? "Closes the options only: any shares you hold with them stay." : undefined} /> });
  return (
    <span style={{ display: "inline-flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
      <button className={main ? "go grn" : "btn amb"} disabled={demo} onClick={open}
        title={demo ? "Demo book: there is nothing real to close" : "Check the limits, then make a closing ticket. Stage asks you to confirm it; nothing transmits."}>Close on Stage</button>
      <button className="btn" title="Open it in the Modeler: ideas for this trade, priced and drawn beside it" onClick={() => goWith("model", "trade", { t: rootOf(x.underlying), base: x.id })}>Model a change</button>
    </span>
  );
}

/** The same buttons where only the trade's id is at hand (Book › Exit plans). */
export function CloseTrade({ id }: { id: string }) {
  const { refreshTick } = useHub();
  const g = useRisk<TradeGraph & Meta>(`/api/risk/trades/${encodeURIComponent(id)}`, { range: 10 }, refreshTick);
  if (g.data?.status === "ok") return <CloseToStage t={g.data} demo={g.data.demo} />;
  return <span className="muted" style={{ fontSize: 12 }}>{g.data?.why ?? g.err ?? "Loading the legs…"}</span>;
}
