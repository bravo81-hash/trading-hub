// The bell (N16, 24 Dec 2026): turn the hub's alerts on for this phone, choose the hours, see what was sent. View only for the trades.
import { useState } from "react";
import { AlertForm, SentRow } from "../ui/AlertBits";
import type { AlertCfg, Sent } from "../ui/hours";
import { ask, asked, can, standing } from "./alerts";
import type { J } from "./data";
import { arr } from "./h";
import { Paged } from "./ui";

const START: AlertCfg = { on: false, from: "06:00", to: "22:00", target: true, stop: true, date: true, own: true, dip: true };
const same = (a: AlertCfg, b: AlertCfg) => (["on", "from", "to", "target", "stop", "date", "own"] as const).every((k) => a[k] === b[k]);

export function Alerts({ d, paired, onSent, onTrade }: { d: J; paired: boolean; onSent: () => Promise<void>; onTrade: (id: string) => void }) {
  const push = d?.push, s = standing(push, paired ? asked() : null), base = s.cfg ?? START;
  const [mine, setMine] = useState<AlertCfg | null>(null), [err, setErr] = useState<string | null>(null), [busy, setBusy] = useState(false);
  const c = mine ?? base, now = new Date(), sent = arr(push?.recent) as Sent[];
  if (!push || (!push.key && paired)) return <p>{push?.why ? `Not available: ${push.why}.` : "The hub on your PC doesn't send alerts yet: it needs its next update."}</p>;
  const put = async (next: AlertCfg) => {
    setErr(null);
    if (!paired) { setMine(next); return; }
    setBusy(true);
    try { await ask(next, push.key); setMine(null); await onSent(); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const here = can(), quiet = base.on && paired && here !== "yes";      // on for the hub, but this phone can't show them
  return (
    <div className="col fill al">
      <div className={`al-top ${base.on && !quiet ? "on" : ""}`}><i>{base.on && !quiet ? "🔔" : "🔕"}</i>
        <div><b>{quiet ? "On, but not on this phone" : base.on ? "Alerts are on" : "Alerts are off"}</b><span>{s.pending ? "Sent to the PC, which reads it within about 10 minutes" : quiet ? "Turn them on here too" : base.on ? "While the PC, the hub and TWS are running" : "The PC can tell this phone when a trade needs you"}</span></div>
        <button className={`pbtn ${base.on && !quiet ? "" : "primary"} grow0`} disabled={busy} onClick={() => put({ ...c, on: quiet || !base.on })}>{base.on && !quiet ? "Turn off" : "Turn on"}</button></div>
      {err && <p className="am tiny">{err}</p>}
      <AlertForm c={c} now={now} set={(n) => setMine(n)} />
      {mine && !same(mine, base) && <button className="pbtn primary grow0" disabled={busy} onClick={() => put(mine)}>{paired ? "Save these" : "Save (demo: nothing is sent)"}</button>}
      <h4>Last alerts</h4>
      <Paged items={sent} rowH={52} render={(a) => <SentRow key={a.trade + a.title + a.at} a={a} onOpen={/^(own|dip):/.test(a.trade) ? undefined : () => onTrade(a.trade)} />} empty="None yet." />
    </div>
  );
}
