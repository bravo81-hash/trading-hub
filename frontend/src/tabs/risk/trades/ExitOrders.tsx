// Book › Exit orders (24 Dec 2026, an idea from Optiverse): which open trades have a closing order waiting in TWS. Each trade is a line from its stop to
// its target, with its P&L now and every order where it would leave the trade. "Target order" makes a Stage ticket; the hub never changes or cancels an order.
import { useMemo, useState } from "react";
import { Banner, Missing, Pill } from "../../../ui/components";
import { day, pnl0, signClass, timeET } from "../../../ui/fmt";
import { Pager, useRows } from "../../../ui/pagelist";
import { usePick } from "../../../ui/pickbar";
import { goWith } from "../../../ui/route";
import { useHub } from "../../../shell/context";
import { useGet } from "../../market/data";
import { detail, words, type ExitRow, type Exits } from "./exits";
import { Rail, SetTarget } from "./TargetOrder";
import { targetTicket } from "../../today/list";

type Show = "all" | "none" | "some";
const has = (r: ExitRow) => r.cover != null && r.cover !== "none";

export default function ExitOrders() {
  const { account, refreshTick } = useHub();
  const g = useGet("/api/exits", refreshTick), d = g.data as Exits | null;
  const tix = useGet("/api/stage/tickets", refreshTick).data?.tickets ?? [];
  const [show, setShow] = useState<Show>("all");
  const mine = useMemo(() => (d?.status === "ok" ? d.trades.filter((r) => account === "All" || r.account === account) : null), [d, account]);
  const read = d?.read, known = read?.status === "ok";
  const some = useMemo(() => mine?.filter((r) => show === "all" || !known || has(r) === (show === "some")) ?? null, [mine, show, known]);
  const pick = usePick(some, (r) => ({ name: r.name, ticker: r.underlying, strategy: r.strategy ?? r.shape, expiries: r.expiries ?? [r.expiry] }), true), rows = pick.rows ?? [];
  const { ref, n, page, setPage } = useRows(rows.length, 41);
  if (!d || !mine) return <Banner tone={g.err ? "r" : "n"} title={g.err ? "Couldn't load the exit orders" : d ? "No trades to show" : "Loading…"}>{g.err ?? d?.why}</Banner>;
  const withOne = mine.filter(has).length, loose = d.loose.filter((o) => account === "All" || o.account === account || !o.account);
  return (
    <div className="pa eo fit panel">
      <div className="pa-top">
        {known ? <><span className="big"><b className={withOne ? "up" : ""}>{withOne}</b> with a closing order</span><span className="big"><b className={mine.length - withOne ? "wa" : ""}>{mine.length - withOne}</b> without</span>
          <span className="seg">{([["all", "All"], ["none", "Without"], ["some", "With"]] as [Show, string][]).map(([k, l]) => <button key={k} className={`chip ${show === k ? "on" : ""}`} onClick={() => { setShow(k); setPage(0); }}>{l}</button>)}</span></>
          : <span className="wa">Your TWS orders are unknown: {read?.why}</span>}
        <span className="spacer" />{pick.bar}
      </div>
      <div className="pa-h"><span>Trade</span><span className="axis"><b style={{ left: 0, color: "var(--red)" }}>Stop, or the most it can lose</b><b style={{ right: 0, color: "var(--green)" }}>Target</b></span><span>Waiting in TWS</span></div>
      <div className="pa-rows" ref={ref}>
        {rows.slice(page * n, (page + 1) * n).map((r) => <Row key={r.id} r={r} known={known} tickets={tix} demo={!!d.demo} />)}
        {!rows.length && <p className="muted" style={{ padding: 8 }}>{pick.on || show !== "all" ? "No trade matches the filter." : "No open trades in this account."}</p>}
      </div>
      <div className="pa-foot"><span><i className="eo-dot" /> P&L now</span><span><i className="eo-o" style={{ position: "static", display: "inline-block", margin: 0 }} /> An order, where it would leave the trade</span>
        {loose.length > 0 && <span title={loose.map((o) => `${o.account || "?"} ${o.side} ${o.units} ${o.symbol} ${o.type}${o.price != null ? ` ${o.price}` : ""}`).join("\n")}>{loose.length} other order{loose.length > 1 ? "s" : ""} close{loose.length > 1 ? "" : "s"} no trade here</span>}
        <span className={read?.old ? "wa" : ""} title="An order you staged but have not transmitted is not in the list: TWS doesn't show those to other programs">{read?.read_at ? `Orders read ${day(read.read_at)} ${timeET(read.read_at) ?? ""}${read.old ? ", press Refresh" : ""}` : "Orders not read yet"}</span>
        <span className="spacer" /><Pager total={rows.length} n={n} page={page} setPage={setPage} /></div>
    </div>
  );
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function Row({ r, known, tickets, demo }: { r: ExitRow; known: boolean; tickets: any[]; demo: boolean }) {
  const main = r.orders[0];
  return (
    <div className="pa-row">
      <button className="who" onClick={() => goWith("risk", "manage", { id: r.id, v: "plan" })} title={`${r.name} (${r.account})\n${r.do.why}\nClick for the whole plan`}><Pill tone={r.do.tone}>{r.do.label}</Pill><b>{r.underlying}</b><span className="nm">{r.name}</span></button>
      <Rail r={r} />
      <span className="eo-w"><b className={`num ${signClass(r.pnl)}`} title="P&L now">{pnl0(r.pnl) ?? <Missing why={r.why_no_pnl ?? "not priced"} />}</b>
        {!known ? <Missing why="TWS's orders are unknown" /> : main ? <span className={`clip1 ${main.working ? "" : "wa"}`} title={r.orders.map(detail).join("\n\n")}>{words(main)}{r.orders.length > 1 ? ` +${r.orders.length - 1}` : ""}</span>
          : <>{!targetTicket(tickets, r) && <span className="muted">No order</span>}<SetTarget r={r} tickets={tickets} demo={demo} /></>}</span>
    </div>
  );
}
