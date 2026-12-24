// Book › Exit orders (24 Dec 2026, an idea from Optiverse): which open trades have a closing order waiting in TWS. Each trade is a line from its stop to
// its target, with its P&L now and every order where it would leave the trade. Read only: the hub never changes or cancels an order.
import { useMemo, useState } from "react";
import { Banner, Missing, Pill } from "../../../ui/components";
import { day, pnl0, signClass, timeET } from "../../../ui/fmt";
import { Pager, useRows } from "../../../ui/pagelist";
import { usePick } from "../../../ui/pickbar";
import { goWith } from "../../../ui/route";
import { useHub } from "../../../shell/context";
import { useGet } from "../../market/data";
import { detail, line, toType, words, type ExitRow, type Exits } from "./exits";

type Show = "all" | "none" | "some";
const has = (r: ExitRow) => r.cover != null && r.cover !== "none";

export default function ExitOrders() {
  const { account, refreshTick } = useHub();
  const g = useGet("/api/exits", refreshTick), d = g.data as Exits | null;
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
        {rows.slice(page * n, (page + 1) * n).map((r) => <Row key={r.id} r={r} known={known} />)}
        {!rows.length && <p className="muted" style={{ padding: 8 }}>{pick.on || show !== "all" ? "No trade matches the filter." : "No open trades in this account."}</p>}
      </div>
      <div className="pa-foot"><span><i className="eo-dot" /> P&L now</span><span><i className="eo-o" style={{ position: "static", display: "inline-block", margin: 0 }} /> An order, where it would leave the trade</span>
        {loose.length > 0 && <span title={loose.map((o) => `${o.account || "?"} ${o.side} ${o.units} ${o.symbol} ${o.type}${o.price != null ? ` ${o.price}` : ""}`).join("\n")}>{loose.length} other order{loose.length > 1 ? "s" : ""} close{loose.length > 1 ? "" : "s"} no trade here</span>}
        <span className={read?.old ? "wa" : ""} title="An order you staged but have not transmitted is not in the list: TWS doesn't show those to other programs">{read?.read_at ? `Orders read ${day(read.read_at)} ${timeET(read.read_at) ?? ""}${read.old ? ", press Refresh" : ""}` : "Orders not read yet"}</span>
        <span className="spacer" /><Pager total={rows.length} n={n} page={page} setPage={setPage} /></div>
    </div>
  );
}

function Row({ r, known }: { r: ExitRow; known: boolean }) {
  const [copied, setCopied] = useState(false);
  const l = line(r), text = toType(r), main = r.orders[0];
  const copy = () => { navigator.clipboard?.writeText(text!).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }); };
  return (
    <div className="pa-row">
      <button className="who" onClick={() => goWith("risk", "manage", { id: r.id, v: "plan" })} title={`${r.name} (${r.account})\n${r.do.why}\nClick for the whole plan`}><Pill tone={r.do.tone}>{r.do.label}</Pill><b>{r.underlying}</b><span className="nm">{r.name}</span></button>
      <span className="eo-rail">{l ? <>
        <span className="num dn end">{r.stop != null ? pnl0(r.stop) : r.max_loss != null ? <i title="No stop: the most it can lose">{pnl0(r.max_loss)}</i> : <Missing why="no stop and no known largest loss" />}</span>
        <span className="track"><i className="zero" style={{ left: `${100 * l.at(0)}%` }} />
          {r.stop != null && <i className="tick" style={{ left: `${100 * l.at(r.stop)}%`, background: "var(--red)" }} title={`Stop ${pnl0(r.stop)}`} />}{r.target != null && <i className="tick" style={{ left: `${100 * l.at(r.target)}%`, background: "var(--green)" }} title={`Target ${pnl0(r.target)}`} />}
          {r.pnl != null && <><i className="run" style={{ left: `${100 * Math.min(l.at(0), l.at(r.pnl))}%`, width: `${100 * Math.abs(l.at(r.pnl) - l.at(0))}%`, background: r.pnl >= 0 ? "var(--green)" : "var(--red)" }} /><i className="eo-dot" style={{ left: `${100 * l.at(r.pnl)}%` }} title={`Now ${pnl0(r.pnl)}`} /></>}
          {r.orders.filter((o) => o.usd != null).map((o, i) => <i key={i} className={`eo-o ${o.working ? "" : "off"}`} style={{ left: `${100 * l.at(o.usd!)}%` }} title={detail(o)} />)}</span>
        <span className="num up end r">{r.target != null ? pnl0(r.target) : <span className="muted" title="No fixed target on this card">none</span>}</span></> : <Missing why={r.why_no_pnl ?? "no stop, target or price"} />}</span>
      <span className="eo-w"><b className={`num ${signClass(r.pnl)}`} title="P&L now">{pnl0(r.pnl) ?? <Missing why={r.why_no_pnl ?? "not priced"} />}</b>
        {!known ? <Missing why="TWS's orders are unknown" /> : main ? <span className={`clip1 ${main.working ? "" : "wa"}`} title={r.orders.map(detail).join("\n\n")}>{words(main)}{r.orders.length > 1 ? ` +${r.orders.length - 1}` : ""}</span>
          : <><span className="muted">No order</span>{text && <button className="link" onClick={copy} title={`The order that takes the target, to type in TWS:\n${text}`}>{copied ? "Copied" : "Copy target order"}</button>}</>}</span>
    </div>
  );
}
