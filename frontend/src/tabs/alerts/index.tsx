// Book › My alerts (N17, 24 Dec 2026, an idea from Tented): "if SPX is below 6,500 for 2 minutes, tell me", with the change he planned ready.
// One row per alert: how it stands, each condition as a line from now to where it has to go, and what to do then. It tells, it never trades.
import { useCallback, useEffect, useState } from "react";
import { Cond } from "../../ui/CondRail";
import { postJSON } from "../../ui/api";
import { Banner, Pill } from "../../ui/components";
import { day, timeET } from "../../ui/fmt";
import { standing, type OwnAlert, type OwnAlerts } from "../../ui/ownalerts";
import { Pager, useRows } from "../../ui/pagelist";
import { goWith } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useNavCounts } from "../../shell/navSlot";
import { useGet, type J } from "../market/data";
import { legWords } from "../model/logic";
import { AlertEditor, type Start } from "./Editor";
import { openPlan } from "./open";

type Show = "live" | "off" | "done";
const SHOW: [Show, string, (a: OwnAlert) => boolean][] = [["live", "Watching", (a) => (a.status === "on" || a.status === "met") && !a.gone], ["off", "Paused or closed", (a) => a.status === "off" || (a.gone && a.status !== "done")], ["done", "Done", (a) => a.status === "done"]];

/** The alerts, read again when one is saved anywhere and every 30 seconds. */
export function useOwnAlerts(tick: number) {
  const [gen, setGen] = useState(0), g = useGet("/api/own-alerts", tick * 100_000 + gen), [d, setD] = useState<OwnAlerts | null>(null), [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (g.data) setD(g.data as unknown as OwnAlerts); }, [g.data]);
  useEffect(() => {
    const again = () => setGen((n) => n + 1), t = window.setInterval(() => { if (!document.hidden) again(); }, 30_000);
    window.addEventListener("hub:alerts", again);
    return () => { window.clearInterval(t); window.removeEventListener("hub:alerts", again); };
  }, []);
  const run = useCallback((id: number, what: "set" | "delete", status?: string) => postJSON<OwnAlerts>(`/api/own-alerts/${id}/${what}`, { status }).then((x) => { setD(x); setErr(null); window.dispatchEvent(new Event("hub:badges")); }).catch((e) => setErr(e.message)), []);
  return { d, err: err ?? g.err, run };
}

export default function MyAlerts() {
  const { account, refreshTick, openDrawer } = useHub();
  const { d, err, run } = useOwnAlerts(refreshTick);
  const [show, setShow] = useState<Show>("live");
  const mine = d?.alerts.filter((a) => account === "All" || !a.account || a.account === account) ?? null, rows = mine?.filter(SHOW.find((s) => s[0] === show)![2]) ?? [];
  const { ref, n, page, setPage } = useRows(rows.length, 74);
  useNavCounts({ "risk/alerts": d?.alerts.filter((a) => a.status === "met").length });
  const edit = (s: Start) => openDrawer({ title: s.alert ? "Change this alert" : `Alert on ${s.name ?? s.ticker}`, sub: s.name && s.name !== s.ticker ? s.ticker : undefined, wide: true, body: <AlertEditor key={`${s.ticker}${s.base}${s.alert?.id}`} start={s} /> });
  const add = () => openDrawer({ title: "New alert", sub: "On a trade you hold, or on any ticker", wide: true, body: <Pick onPick={edit} /> });
  if (!d || !mine) return <Banner tone={err ? "r" : "n"} title={err ? "Couldn't load your alerts" : "Loading your alerts…"}>{err}</Banner>;
  const met = mine.filter((a) => a.status === "met").length, on = mine.filter((a) => a.status === "on" && !a.gone).length;
  return (
    <div className="pa ma fit panel">
      <div className="pa-top">
        <span className="big"><b className={met ? "dn" : ""}>{met}</b> came true</span><span className="big"><b>{on}</b> watching</span>
        <span className="seg">{SHOW.map(([k, l, f]) => <button key={k} className={`chip ${show === k ? "on" : ""}`} onClick={() => { setShow(k); setPage(0); }}>{l} {mine.filter(f).length || ""}</button>)}</span>
        <span className="spacer" />{err && <span className="dn clip1">{err}</span>}<button className="btn blue" onClick={add}>+ New alert</button>
      </div>
      <div className="pa-h"><span>Alert</span><span>What it waits for</span><span>What you planned</span></div>
      <div className="pa-rows" ref={ref}>
        {rows.slice(page * n, (page + 1) * n).map((a) => <Row key={a.id} a={a} run={run} edit={() => edit({ ticker: a.symbol, base: a.trade, name: a.trade_name, alert: a })} />)}
        {!rows.length && <Empty show={show} add={add} />}
      </div>
      <div className="pa-foot"><span><i className="ma-z" /> True on this side</span><span><i className="ma-n" /> Now</span><span title="Prices are read once a minute, a trade's P&L and delta every 5 minutes. Nothing is judged on old prices.">{d.demo ? "Demo: not watched" : !d.session ? "The US session is shut: prices are watched again when it opens" : d.look.why ? <b className="wa">Not watching prices: {d.look.why}</b> : d.look.last_look ? `Looked at ${timeET(d.look.last_look, true)}` : "First look within 2 minutes"}</span>
        <button className="link" onClick={() => goWith("system", "alerts", {})}>{d.phone.state === "on" ? `Phone told ${d.phone.from}–${d.phone.to}` : <span className="wa">Set up phone alerts →</span>}</button>
        <span className="spacer" /><Pager total={rows.length} n={n} page={page} setPage={setPage} /></div>
    </div>
  );
}

function Row({ a, run, edit }: { a: OwnAlert; run: (id: number, what: "set" | "delete", status?: string) => void; edit: () => void }) {
  const s = standing(a), met = a.status === "met", few = a.rows.slice(0, 3);
  return (
    <div className={`pa-row ${met ? "met" : ""}`}>
      <div className="who2"><span><Pill tone={s.tone}><span title={s.tip}>{s.text}</span></Pill><b>{a.symbol}</b><span className="nm" title={a.trade_name ?? undefined}>{a.trade_name ?? "no trade"}</span></span>
        <em className="clip1" title={[met && a.met_at ? `Came true ${day(a.met_at)} ${timeET(a.met_at, true)}: ${(a.met ?? []).join("; ")}` : null, a.note].filter(Boolean).join("\n")}>{met && a.met_at ? `${timeET(a.met_at, true)} · ${(a.met ?? []).join("; ")}` : a.note ?? (a.hold ? `true for ${a.hold} min` : "at once")}</em></div>
      <div className={`conds n${few.length}`}>{few.map((r, i) => <Cond key={i} r={r} marks={a.marks} />)}{a.rows.length > 3 && <span className="muted" title={a.rows.slice(3).map((r) => r.say).join("\n")}>+{a.rows.length - 3}</span>}</div>
      <div className="act">{a.plan ? <button className={`btn ${met ? "blue" : ""} plan`} disabled={a.gone} onClick={() => openPlan(a)} title={`${legWords(a.plan.legs)}${a.plan.changed ? "\nThe trade has changed since you planned this: check it" : ""}\nOpens in the Modeler, priced now`}><b className="clip1">{a.plan.name}{a.plan.changed ? " ⚠" : ""}</b><span className="num clip1">{legWords(a.plan.legs)}</span></button>
        : a.trade ? <button className="btn plan none" onClick={() => goWith("model", "trade", { t: a.symbol, base: a.trade })}><b>Nothing planned</b><span>Model a change →</span></button> : <span className="plan none muted">Nothing planned</span>}
        <span className="ib">{met ? <><button className="btn" onClick={() => run(a.id, "set", "done")} title="I have dealt with it">Done</button><button className="btn ic" onClick={() => run(a.id, "set", "on")} title="Watch it again" aria-label="Watch it again">↻</button></>
          : <>{a.status === "on" ? <button className="btn ic" onClick={() => run(a.id, "set", "off")} title="Pause" aria-label="Pause">❚❚</button> : !a.gone && <button className="btn ic" onClick={() => run(a.id, "set", "on")} title="Watch it again" aria-label="Watch it again">↻</button>}
            {!a.gone && <button className="btn ic" onClick={edit} title="Change it" aria-label="Change it">✎</button>}</>}
          {!met && <button className="btn ic" onClick={() => run(a.id, "delete")} title="Delete" aria-label="Delete">✕</button>}</span></div>
    </div>
  );
}

function Empty({ show, add }: { show: Show; add: () => void }) {
  if (show !== "live") return <p className="muted" style={{ padding: 8 }}>None.</p>;
  return (
    <div className="ma-e"><h3>Let the hub watch for you</h3>
      <p>Say what has to happen, such as “SPX below 6,500 for 2 minutes” or “the short put's delta above 30”. The hub tells you here and on your phone. Plan the change first in the Modeler and it waits with the alert, one click away.</p>
      <button className="go grn" onClick={add}>+ New alert</button></div>
  );
}

/** What the alert is on: a trade he holds or a ticker he types. */
function Pick({ onPick }: { onPick: (s: Start) => void }) {
  const { account } = useHub(), g = useGet("/api/manage", 0), [t, setT] = useState(""), [q, setQ] = useState("");
  const all = ((g.data?.trades ?? []) as J[]).filter((r) => (account === "All" || r.account === account) && `${r.underlying} ${r.name}`.toLowerCase().includes(q.toLowerCase()));
  const { ref, n, page, setPage } = useRows(all.length, 34);
  return (
    <div className="ma-p">
      <form onSubmit={(e) => { e.preventDefault(); if (t.trim()) onPick({ ticker: t.trim(), base: null }); }}><input className="input" autoFocus value={t} onChange={(e) => setT(e.target.value.toUpperCase())} placeholder="Any ticker: SPX, NVDA" aria-label="Ticker" /><button className="btn blue" disabled={!t.trim()}>Next</button></form>
      <div className="ph"><h4>Or a trade you hold</h4>{all.length > 8 || q ? <input className="input" value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} placeholder="Find" aria-label="Find a trade" /> : null}</div>
      <div className="rows" ref={ref}>{all.slice(page * n, (page + 1) * n).map((r) => <button key={r.id} onClick={() => onPick({ ticker: r.underlying, base: r.id, name: r.name })}><Pill tone={r.do.tone}>{r.do.label}</Pill><b>{r.underlying}</b><span className="clip1">{r.name}</span><em>{r.account}</em></button>)}
        {!all.length && <p className="muted">{g.data ? "No open trade matches." : g.err ?? "Loading…"}</p>}</div>
      <Pager total={all.length} n={n} page={page} setPage={setPage} />
    </div>
  );
}
