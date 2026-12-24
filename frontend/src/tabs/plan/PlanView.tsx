// The whole plan of one trade on one screen: what to do now, the dates, the money, the prices, every way out, and his own numbers.
// Before the trade it starts with how to enter; once it is on, with what to do today. Nothing here places an order.
import { useEffect, useState } from "react";
import { getJSON, postJSON } from "../../ui/api";
import { Banner, Pill, Tag } from "../../ui/components";
import { num, pnl0 } from "../../ui/fmt";
import { useHub } from "../../shell/context";
import type { Row as Trade } from "./logic";
import { inDays, MoneyLine, OddsBar, PriceLadder, RuleRow, sh, Timeline } from "./Parts";
import { readOwn, type Own, type Plan } from "./logic";

/** His own target, stop and date. Empty boxes show the hub's number in grey. */
export function OwnBoxes({ p, onSave, busy, err, note, setNote, saveText = "Keep these" }: { p: Plan; onSave: (o: Own) => void; busy?: boolean; err?: string | null; note?: string; setNote?: (s: string) => void; saveText?: string }) {
  const rule = (k: string) => p.exits.find((r) => r.id === k), mine = (k: string) => rule(k)?.tag === "your own value";
  const start = () => ({ target: mine("target") ? String(Math.round(rule("target")!.usd ?? 0)) : "", stop: mine("stop") ? String(Math.round(-(rule("stop")!.usd ?? 0))) : "", time: mine("time") && rule("time")?.title ? String(rule("time")!.title.match(/\d+/)?.[0] ?? "") : "" });
  const [v, setV] = useState(start);
  const key = JSON.stringify(start());
  useEffect(() => setV(start()), [key]);   // eslint-disable-line react-hooks/exhaustive-deps
  const own = readOwn(v), dirty = JSON.stringify(v) !== key;
  const box = (k: "target" | "stop" | "time", label: string, ph: string) => <label><span>{label}</span><input className="input num" inputMode="numeric" value={v[k]} placeholder={ph} onChange={(e) => setV({ ...v, [k]: e.target.value })} /></label>;
  return (
    <form className="pl-own" onSubmit={(e) => { e.preventDefault(); if (typeof own !== "string") onSave(own); }}>
      {box("target", "Target $", rule("target")?.usd != null && !mine("target") ? num(rule("target")!.usd) ?? "none" : "none")}
      {box("stop", "Stop $", rule("stop")?.usd != null && !mine("stop") ? num(-rule("stop")!.usd!) ?? "none" : "none")}
      {box("time", "Out at days left", mine("time") ? "" : rule("time")?.title.match(/\d+/)?.[0] ?? "none")}
      {setNote && <label className="why"><span>Why you are in it</span><input className="input" value={note ?? ""} maxLength={400} placeholder="Your reason, in a line" onChange={(e) => setNote(e.target.value)} /></label>}
      <button className="btn" disabled={busy || typeof own === "string" || (!dirty && !setNote)}>{busy ? "Saving…" : saveText}</button>
      {typeof own === "string" ? <span className="wa">{own}</span> : err ? <span className="dn">{err}</span> : null}
    </form>
  );
}

/** `trade`: the open trade's row; without one this is the plan of a trade he may enter. */
export function PlanView({ p, trade, children, small }: { p: Plan; trade?: Trade | null; children?: React.ReactNode; small?: boolean }) {
  const live = !!trade;
  return (
    <div className={`pl ${small ? "small" : ""}`}>
      <div className="pl-head">
        {trade ? <><Pill tone={trade.do.tone}><span style={{ fontSize: 13 }}>{trade.do.label}</span></Pill><span className="do" title={trade.do.why}>{trade.do.why}</span></>
          : <div className="pl-enter">{p.enter.map((e) => <span key={e.id} title={e.text}><b>{e.label}</b> {e.text}</span>)}</div>}
        {p.next && <span className="next num" title={`Next date on this plan: ${p.next.label}, ${sh(p.next.date)}`}>{p.next.label} {p.next.days === 0 ? <b>today</b> : <><b>{sh(p.next.date)}</b> <i>{inDays(p.next.days)}</i></>}</span>}
        {p.basis === "general" && <span className="gen" title="The hub has no tested or written rule for this structure. These numbers are a general guide: half of the most it can make, half of the most it can lose, out with 21 days left. Set your own below.">General guide</span>}
      </div>
      <Timeline p={p} />
      <MoneyLine p={p} pnl={live ? trade.pnl : null} why={trade?.why_no_pnl} />
      <div className="pl-body">
        <div className="pl-col"><h4>Ways out{live ? "" : ", whichever comes first"}</h4>{p.exits.map((r) => <RuleRow key={r.id} r={r} live={live} />)}</div>
        <div className="pl-col">{p.manage.length > 0 && <><h4>On the way</h4>{p.manage.map((r) => <RuleRow key={r.id} r={r} live={live} />)}</>}
          {p.odds && <OddsBar o={p.odds} />}
          {p.saved?.entry && <div className="pl-was num"><b>Written at entry, {sh(p.saved.created.slice(0, 10))}</b><span>{[p.saved.entry.target != null && `target ${pnl0(p.saved.entry.target)}`, p.saved.entry.stop != null && `stop ${pnl0(p.saved.entry.stop)}`, p.saved.entry.time && `out by ${sh(p.saved.entry.time)}`].filter(Boolean).join(" · ") || "no numbers"}{p.saved.why ? <> · “{p.saved.why}”</> : null}</span></div>}</div>
        <div className="pl-col pl-px"><h4>{p.ticker} prices</h4><PriceLadder p={p} /></div>
      </div>
      {children}
    </div>
  );
}

/** An open trade's plan, read from the hub and kept fresh. */
export function TradePlan({ id }: { id: string }) {
  const { refreshTick } = useHub();
  const [d, setD] = useState<{ trade: Trade; plan: Plan; demo: boolean } | null>(null), [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false), [saveErr, setSaveErr] = useState<string | null>(null), [note, setNote] = useState<string | null>(null);
  const url = `/api/plan/${encodeURIComponent(id)}`;
  useEffect(() => {
    let live = true;
    const load = () => getJSON<{ trade: Trade; plan: Plan; demo: boolean }>(url).then((x) => { if (live) { setD(x); setErr(null); } }).catch((e) => { if (live) setErr(e.message); });
    load();
    const t = window.setInterval(() => { if (!document.hidden) load(); }, 60_000);
    return () => { live = false; window.clearInterval(t); };
  }, [url, refreshTick]);
  if (!d) return <div className="panel">{err ? <Banner tone="r" title="Couldn't load the plan">{err}</Banner> : <span className="muted">Loading the plan…</span>}</div>;
  const save = (own: Own) => { setBusy(true); postJSON<typeof d>(url, { own, why: note ?? d.plan.saved?.why ?? "" }).then((x) => { setD(x); setSaveErr(null); setNote(null); window.dispatchEvent(new Event("hub:badges")); }).catch((e) => setSaveErr(e.message)).finally(() => setBusy(false)); };
  return (
    <div className="panel pl-panel"><PlanView p={d.plan} trade={d.trade}>
      <div className="pl-foot"><OwnBoxes p={d.plan} onSave={save} busy={busy} err={saveErr} note={note ?? d.plan.saved?.why ?? ""} setNote={setNote} /><Tag kind="heuristic" /></div>
    </PlanView></div>
  );
}
