// What the Modeler and the Trade finder share: the line of facts about a ticker, and what the browser remembers.
import { day, num, pct, timeET } from "../../ui/fmt";
import { Missing } from "../../ui/components";
import type { Head } from "./logic";

const SOURCE = { tws: "TWS", yahoo: "Yahoo, about 15 min late", demo: "demo prices" };
export const read = (k: string): unknown => { try { return JSON.parse(localStorage.getItem(k) ?? "null"); } catch { return null; } };
export const write = (k: string, v: unknown) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window */ } };
/** Where the trades modeled for a ticker are kept, on their own or on top of a trade he holds. */
export const slotKey = (t: string, base: string | null) => `hub.model.${t}${base ? `.${base}` : ""}`;

export function Facts0({ head: h }: { head: Head }) {
  const e = h.events, late = h.source === "tws" && h.open_market && !h.live, old = h.source !== "tws" || late, sh = (d: string) => day(d)?.replace(/^\w+\s/, "");
  return (
    <div className="md-facts num">
      <span><b className="tk">{h.ticker}</b> <b>{num(h.spot, h.spot < 1000 ? 2 : 0)}</b></span>
      <span title="The volatility its at-the-money options are priced at"><i>IV</i> <b>{pct(h.iv == null ? null : 100 * h.iv, false, 0) ?? <Missing why="no at-the-money quote" />}</b></span>
      {!h.index && <span title="A trade open over earnings can gap past any stop"><i>Earnings</i> <b>{e.earnings ? sh(e.earnings) : <Missing why="date unknown: check it before you trade" />}</b></span>}
      {e.dividend?.date && <span><i>Ex-div</i> <b>{sh(e.dividend.date)}</b></span>}
      <span className={old ? "wa" : "muted"} title={late ? "TWS does not send a live price for it now: it is delayed, frozen or from the last close" : h.why_not_tws ?? undefined}>{SOURCE[h.source]}{late ? ", not live" : ""}{h.source !== "demo" && ` · ${timeET(h.fetched_at) ?? "?"}`}{h.source === "tws" && !h.open_market ? " · market shut" : ""}</span>
    </div>
  );
}
