// Today › one of his own alerts that came true (N17): what it said, how it stands now, and the change he planned, one click away.
import { Cond } from "../../ui/CondRail";
import { Banner } from "../../ui/components";
import { day, timeET } from "../../ui/fmt";
import { goWith } from "../../ui/route";
import { openPlan } from "../alerts/open";
import type { useOwnAlerts } from "../alerts";
import { legWords } from "../model/logic";
import { Foot, useToday } from "./ctx";

export function OwnAlertTask({ q, id }: { q: ReturnType<typeof useOwnAlerts>; id: string }) {
  const { goNext } = useToday(), a = q.d?.alerts.find((x) => String(x.id) === id);
  if (!a) return <Banner tone={q.err ? "r" : "n"} title={q.err ? "Couldn't load this alert" : q.d ? "This alert is gone" : "Loading…"}>{q.err}</Banner>;
  const still = a.rows.every((r) => r.state === "yes"), met = a.status === "met";
  return (
    <div className="td-body" style={{ gridTemplateRows: "minmax(0, 1fr) auto" }}>
      <div className="panel oa">
        <div className="oa-h"><i>🔔</i><div><h2>{a.say}</h2><span className="muted">{a.trade_name ? `${a.trade_name} · ${a.account}` : a.symbol}{a.met_at ? ` · came true ${day(a.met_at)} ${timeET(a.met_at, true)}` : ""}</span></div></div>
        {met && <p className={still ? "wa" : "muted"}>{still ? "Still true now." : "Not true any more, or not known right now. See each line."}</p>}
        <div className="oa-c">{a.rows.map((r, i) => <Cond key={i} r={r} marks={a.marks} />)}</div>
        {a.note && <p className="oa-n">“{a.note}”</p>}
        {a.plan && <div className="ae-plan"><i>⇄</i><div><b>{a.plan.name}{a.plan.lots > 1 ? ` ×${a.plan.lots}` : ""}</b><span className="num">{legWords(a.plan.legs)}</span><em>{a.plan.changed ? "The trade has changed since you planned this: check it" : "Your planned change. It is priced again when you open it."}</em></div></div>}
        <div className="oa-b">
          {a.plan && !a.gone && <button className="go grn" onClick={() => openPlan(a)}>Open the planned change</button>}
          {a.trade && <button className="btn" onClick={() => goWith("risk", "manage", { id: a.trade })}>Hold, roll or close</button>}
          {met && <button className="btn" onClick={() => { void q.run(a.id, "set", "done"); goNext(); }}>Done</button>}
          {!a.gone && <button className="btn" onClick={() => q.run(a.id, "set", "on")} disabled={!met}>Watch it again</button>}
        </div>
      </div>
      <Foot />
    </div>
  );
}
