// The plan of a trade before it is sent (24 Dec 2026, Bhavik: "I want that whole trade plan defined at the start"): in the Modeler as a
// full picture, in Send to Stage as a short one with his own numbers and reason. It is saved with the ticket.
import { useEffect, useState } from "react";
import { getJSON, postJSON } from "../../ui/api";
import { pnl0 } from "../../ui/fmt";
import { useHub } from "../../shell/context";
import { ICON, sentLegs, type Own, type Plan } from "./logic";
import { MoneyLine, OddsBar, px, RuleRow, sh, Timeline } from "./Parts";
import { OwnBoxes, PlanView } from "./PlanView";

export type Draft = { source: string; symbol: string; account: string; strategy: string; quantity: number; max_loss?: number | null; combos: { name: string; legs: { qty: number; strike: number; right: string; expiry: string; tradingClass?: string }[] }[] };

const WAIT_MS = 250;
/** The hub's plan for these legs with his numbers in it; read again when either changes or prices are refreshed. */
export function useDraft(body: Draft | null, own: Own): { p: Plan | null; err: string | null } {
  const { refreshTick } = useHub();
  const [p, setP] = useState<Plan | null>(null), [err, setErr] = useState<string | null>(null);
  const say = body && JSON.stringify({ ...body, combos: body.combos.map((c) => ({ name: c.name, legs: sentLegs(c.legs) })), own });
  useEffect(() => {
    if (!say) { setP(null); return; }
    let live = true;
    const t = window.setTimeout(() => postJSON<{ plan: Plan }>("/api/plan/draft", JSON.parse(say)).then((x) => { if (live) { setP(x.plan); setErr(null); } }).catch((e) => { if (live) { setP(null); setErr(e.message); } }), WAIT_MS);
    return () => { live = false; window.clearTimeout(t); };
  }, [say, refreshTick]);
  return { p, err };
}

/** Modeler, the Plan tab. */
export function DraftPlan({ body, own, setOwn }: { body: Draft; own: Own; setOwn: (o: Own) => void }) {
  const { p, err } = useDraft(body, own);
  if (!p) return <p className={err ? "wa" : "muted"} style={{ padding: 10 }}>{err ?? "Writing the plan…"}</p>;
  return <PlanView p={p}><div className="pl-foot"><OwnBoxes p={p} onSave={setOwn} saveText="Use these" /></div></PlanView>;
}

/** The plan in one row: target, stop, date. */
function Strip({ p }: { p: Plan }) {
  const by = (k: string) => p.exits.find((r) => r.kind === k), out = p.exits.filter((r) => r.date).sort((a, b) => a.date!.localeCompare(b.date!))[0], none = by("none");
  return <>
    <span className="up"><i>{ICON.target}</i>{by("target")?.usd != null ? <b>{pnl0(by("target")!.usd)}</b> : "no target"}</span>
    <span className="dn"><i>{ICON.stop}</i>{by("stop")?.usd != null ? <b>{pnl0(by("stop")!.usd)}</b> : none ? "size is the stop" : by("close")?.price != null ? <>close below <b>{px(by("close")!.price!)}</b></> : "no stop"}</span>
    <span><i>{ICON.time}</i>{out ? <>out by <b>{sh(out.date!)}</b></> : "no date"}</span></>;
}

/** On a Stage ticket: the plan it was sent with. A ticket from before plans were saved shows nothing. */
export function SavedPlan({ id }: { id: number }) {
  const [d, setD] = useState<{ plan: Plan; why: string | null } | null>(null);
  useEffect(() => { let live = true; getJSON<{ plan: Plan; why: string | null }>(`/api/plan/ticket/${id}`).then((x) => { if (live) setD(x); }).catch(() => { if (live) setD(null); }); return () => { live = false; }; }, [id]);
  return d && <div className="pl-ticket"><b>Trade plan saved with it</b><div className="pl-strip num"><Strip p={d.plan} /></div>{d.why && <p className="muted">“{d.why}”</p>}</div>;
}

/** Send to Stage: what goes with the ticket, as one row; `open` shows all of it. `put` gives the ticket his numbers and reason. */
export function TicketPlan({ body, own, why, put, open, setOpen }: { body: Draft; own: Own; why: string; put: (own: Own, why: string) => void; open: boolean; setOpen: (b: boolean) => void }) {
  const { p, err } = useDraft(body, own);
  if (!open) return (
    <div className="pl-ticket"><b>Your trade plan</b>{p?.basis === "general" && <span className="gen"> a general guide</span>}
      {!p ? <p className={err ? "wa" : "muted"}>{err ? `No plan yet: ${err}` : "Writing the plan…"}</p> : <button className="pl-strip num" onClick={() => setOpen(true)} title="See the whole plan and set your own numbers">
        <Strip p={p} /><em>See and change →</em></button>}
    </div>);
  return (
    <div className="pl-ticket">
      <button className="link" onClick={() => setOpen(false)}>← Back to the order</button> <b>Your trade plan{p?.basis === "general" && <span className="gen" title="The hub has no rule of its own for this structure: half of the most it can make, half of the most it can lose, out in time. Set your own."> a general guide</span>}</b>
      {!p ? <p className={err ? "wa" : "muted"}>{err ? `No plan yet: ${err}` : "Writing the plan…"}</p> : <div className="pl small">
        <Timeline p={p} />
        <MoneyLine p={p} pnl={null} />
        <div className="pl-col">{[...p.exits, ...p.manage.filter((r) => r.kind === "roll" || r.kind === "decide" || r.kind === "event")].slice(0, 6).map((r) => <RuleRow key={r.id} r={r} live={false} />)}</div>
        {p.odds && <OddsBar o={p.odds} />}
        <OwnBoxes p={p} onSave={(o) => put(o, why)} saveText="Use these" />
        <input className="input" value={why} maxLength={400} placeholder="Why you are taking it, in a line (saved with the trade)" aria-label="Why you are taking it" onChange={(e) => put(own, e.target.value)} />
      </div>}
    </div>
  );
}
