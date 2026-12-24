// System › Phone alerts (N16, 24 Dec 2026): when the hub may write to his phone, about what, and what it sent. The phone's bell shows the same.
import { useEffect, useState } from "react";
import { AlertForm, SentRow } from "../../ui/AlertBits";
import { postJSON } from "../../ui/api";
import { Missing, Panel } from "../../ui/components";
import { day, timeET } from "../../ui/fmt";
import type { AlertCfg, Sent } from "../../ui/hours";
import { Pager, useRows } from "../../ui/pagelist";
import { goWith } from "../../ui/route";
import { useGet } from "../market/data";

type View = { cfg: AlertCfg; phones: { id: string; added: string; last_ok: string | null; last_error: string | null }[]; recent: Sent[]; status: { last_check: string | null; why: string | null } };

export function PhoneAlerts() {
  const [gen, setGen] = useState(0), g = useGet("/api/phone/alerts", gen), [d, setD] = useState<View | null>(null);
  const [msg, setMsg] = useState<string | null>(null), [busy, setBusy] = useState(false), [now, setNow] = useState(() => new Date());
  useEffect(() => { if (g.data) setD(g.data as View); }, [g.data]);
  useEffect(() => { const t = window.setInterval(() => { setNow(new Date()); setGen((n) => n + 1); }, 60_000); return () => window.clearInterval(t); }, []);
  const rows = d?.recent ?? [], { ref, n, page, setPage } = useRows(rows.length, 50);
  if (!d) return <Panel title="Phone alerts"><Missing why={g.err ?? "loading"} /> {g.err ?? "Loading…"}</Panel>;
  const run = (path: string, body: object) => { setBusy(true); postJSON<View & { why?: string }>(path, body).then((r) => { setD(r); setMsg(r.why ?? null); }).catch((e) => setMsg(e.message)).finally(() => setBusy(false)); };
  const c = d.cfg, phones = d.phones.length;
  return (
    <div className="al-pc">
      <div className="panel al">
        <div className={`al-top ${c.on && phones ? "on" : ""}`}><i>{c.on && phones ? "🔔" : "🔕"}</i>
          <div><b>{!phones ? "No phone has asked for alerts yet" : c.on ? `Alerts are on for ${phones === 1 ? "your phone" : `${phones} phones`}` : "Alerts are off"}</b>
            <span>{!phones ? "On the phone: open the app, tap the bell, then Turn on" : d.status.why ? `Now: ${d.status.why}` : c.on ? "Checked every time the option prices are read, about every 5 minutes in the session" : "Your phone stays quiet"}</span></div>
          {phones > 0 && <button className="btn" disabled={busy} onClick={() => run("/api/phone/alerts/test", {})}>Send a test</button>}
          {phones > 0 && <button className={`btn ${c.on ? "" : "blue"}`} disabled={busy} onClick={() => run("/api/phone/alerts", { on: !c.on })}>{c.on ? "Turn off" : "Turn on"}</button>}</div>
        <AlertForm c={c} now={now} set={(x) => { setD({ ...d, cfg: x }); run("/api/phone/alerts", x); }} />
        <p className="note">An alert is one trade reaching a rule of its own plan, or a condition you set yourself on Book › My alerts. You are told once. It needs this PC, the hub and TWS running, and says nothing on old prices.
          {msg && <b className="wa"> {msg}</b>}{d.phones.map((p) => p.last_error && <b key={p.id} className="dn"> Last try failed: {p.last_error}</b>)}</p>
      </div>
      <div className="panel al al-log"><div className="ph"><h3>Sent and waiting</h3>{d.status.last_check && <span className="note">checked {day(d.status.last_check)} {timeET(d.status.last_check)}</span>}</div>
        <div ref={ref} className="al-rows">{rows.slice(page * n, (page + 1) * n).map((a) => <SentRow key={a.trade + a.title + a.at} a={a} onOpen={() => (a.grp === "own" ? goWith("risk", "alerts", {}) : a.grp === "dip" ? goWith("today", "dips", {}) : goWith("risk", "manage", { id: a.trade, v: "plan" }))} />)}
          {!rows.length && <p className="muted">Nothing yet. The first alert comes when a trade reaches its target, stop or exit date.</p>}</div>
        <Pager total={rows.length} n={n} page={page} setPage={setPage} /></div>
    </div>
  );
}
