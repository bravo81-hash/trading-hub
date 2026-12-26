// A target order that waits in TWS (J13, 26 Dec 2026): the button beside a trade with no closing order, and its ticket, drawn on the same line from stop to
// target. It makes a Stage ticket only: he ticks, types the symbol, and presses Transmit in TWS himself.
import { useState } from "react";
import { Missing } from "../../../ui/components";
import { pnl0 } from "../../../ui/fmt";
import { goWith } from "../../../ui/route";
import { useHub } from "../../../shell/context";
import { SendToStage } from "../../index/send";
import { rootOf, sourceOf, standingUsd, type Standing } from "../../index/stage";
import { inTws, targetName, targetTicket } from "../../today/list";
import { detail, line, shortWhy, standCombos, toType, type ExitRow } from "./exits";

/** One trade's money line: its stop (or the most it can lose) on the left, its target on the right, P&L now, and every order where it would leave. */
export function Rail({ r, plan }: { r: ExitRow; /** where the order he is about to send would leave it */ plan?: number | null }) {
  const l = line(plan == null ? r : { ...r, orders: [...r.orders, { usd: plan } as ExitRow["orders"][number]] });
  if (!l) return <span className="eo-rail"><Missing why={r.why_no_pnl ?? "no stop, target or price"} /></span>;
  return (
    <span className="eo-rail">
      <span className="num dn end">{r.stop != null ? pnl0(r.stop) : r.max_loss != null ? <i title="No stop: the most it can lose">{pnl0(r.max_loss)}</i> : <Missing why="no stop and no known largest loss" />}</span>
      <span className="track"><i className="zero" style={{ left: `${100 * l.at(0)}%` }} />
        {r.stop != null && <i className="tick" style={{ left: `${100 * l.at(r.stop)}%`, background: "var(--red)" }} title={`Stop ${pnl0(r.stop)}`} />}{r.target != null && <i className="tick" style={{ left: `${100 * l.at(r.target)}%`, background: "var(--green)" }} title={`Target ${pnl0(r.target)}`} />}
        {r.pnl != null && <><i className="run" style={{ left: `${100 * Math.min(l.at(0), l.at(r.pnl))}%`, width: `${100 * Math.abs(l.at(r.pnl) - l.at(0))}%`, background: r.pnl >= 0 ? "var(--green)" : "var(--red)" }} /><i className="eo-dot" style={{ left: `${100 * l.at(r.pnl)}%` }} title={`Now ${pnl0(r.pnl)}`} /></>}
        {r.orders.filter((o) => o.usd != null).map((o, i) => <i key={i} className={`eo-o ${o.working ? "" : "off"}`} style={{ left: `${100 * l.at(o.usd!)}%` }} title={detail(o)} />)}
        {plan != null && <i className="eo-o off" style={{ left: `${100 * l.at(plan)}%` }} title={`This order: the trade ends at about ${pnl0(plan)}`} />}</span>
      <span className="num up end r">{r.target != null ? pnl0(r.target) : <span className="muted" title="No fixed target on this card">none</span>}</span>
    </span>
  );
}

function TargetTicket({ r, s }: { r: ExitRow; s: Standing }) {
  const [limit, setLimit] = useState<number | null>(s.limit);
  return (
    <>
      <div className="eo-t"><Rail r={r} plan={standingUsd(s, limit)} /><p className="muted"><i className="eo-dot" /> P&L now <i className="eo-o off" /> This order</p></div>
      <SendToStage bare closing standing={s} onLimit={setLimit} source={sourceOf(r.underlying)} symbol={rootOf(r.underlying)} account={r.account} strategy={r.strategy ?? "close"} name={targetName(r.name)}
        combos={standCombos(r)} note="To close or roll this trade another way later, cancel this order in TWS first." />
    </>
  );
}

/** Beside a trade with nothing waiting: make its target order, open the ticket that is on its way, or say why there is none. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function SetTarget({ r, tickets, demo }: { r: ExitRow; tickets: any[]; demo: boolean }) {
  const { openDrawer, shell } = useHub();
  const [copied, setCopied] = useState(false);
  const s = r.stand, text = toType(r), t = targetTicket(tickets, r);
  if (t) return <button className="link clip1" onClick={() => goWith("today", "ticket", { id: String(t.id) })} title="Its target order is on Stage: open the ticket">#{t.id}: {t.status === "new" ? "confirm it" : inTws(t)?.text ?? t.status}</button>;
  if (!s || !text) return null;
  const copy = () => { navigator.clipboard?.writeText(text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }); };
  const byHand = <button className="link" onClick={copy} title={`The order that takes the target, to type in TWS:\n${text}`}>{copied ? "Copied" : "Copy target order"}</button>;
  if (s.why) return s.legs.length > 4 ? <span title={`No target order from Stage: ${s.why}`}>{byHand}</span> : <span className="muted clip1" title={`No target order: ${s.why}`}>· {shortWhy(s.why)}</span>;
  if (!shell?.staging_enabled && !demo) return byHand;
  return <button className="btn eo-b" onClick={() => openDrawer({ title: `Target order for ${r.name}`, sub: `${r.account} · ${r.underlying}`, body: demo
    ? <><div className="eo-t"><Rail r={r} plan={s.usd} /></div><p className="muted">Demo book: there is nothing real to close.</p></> : <TargetTicket key={r.id} r={r} s={{ limit: s.limit, usd: s.usd }} /> })}
    title={`A closing order at the target that waits in TWS until it fills or you cancel it:\n${text}`}>Target order {pnl0(s.usd)}</button>;
}
