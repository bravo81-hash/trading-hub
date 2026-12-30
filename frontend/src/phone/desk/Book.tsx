// The phone's Book in the new layout (C32 step 2): Now, What if, Limits and Hedge, as on the PC. Now is new; the others are the phone's own pages,
// put where the PC has them. Everything the first layout shows is still here, in the row under the four. View only.
import { useState } from "react";
import { day, money, pct, pnl0, signClass } from "../../ui/fmt";
import { OldBook, type BookProps } from "../Book";
import { emptyText } from "../asof";
import type { J } from "../data";
import { arr, obj } from "../h";
import { limitRows, Who } from "../Stress";
import { Card, MISSING, Paged, Pills } from "../ui";
import { addressOf, carries, endsWhen, madeNow, PAGES, pageOf } from "./pages";

function Accounts({ d }: { d: J }) {
  const as = arr(d.pnl?.accounts), t = obj(d.risk?.totals), no = arr(t.missing_greeks);
  return (
    <Card title="Accounts" right={<span className="dim">{d.pnl?.session ? `session ${day(d.pnl.session)}` : ""}</span>}>
      {!as.length ? <div className="pempty">{emptyText(d, "pnl", "No account in this copy.")}</div> :
        <table className="pb-ac num"><thead><tr><th /><th>Net value</th><th>Today</th><th /></tr></thead><tbody>{as.map((a) => <tr key={a.alias}><th>{a.alias}</th><td>{money(a.nav) ?? MISSING}</td><td className={signClass(a.nav_change)}>{pnl0(a.nav_change) ?? MISSING}</td><td className="dim">{(a.prior_nav && a.nav_change != null ? pct((100 * a.nav_change) / a.prior_nav, true) : null) ?? MISSING}</td></tr>)}</tbody></table>}
      <div className="pb-all num">{([["1% up", t.move_up_1pct], ["A day", t.theta], ["Volatility +1", t.vega]] as const).map(([k, v]) => <div key={k}><span>{k}</span><b className={signClass(v)}>{pnl0(v) ?? MISSING}</b></div>)}</div>
      {no.length > 0 && <div className="am tiny one">No Greeks from IBKR for {no.join(", ")}</div>}
    </Card>);
}

function Room({ d, onOpen }: { d: J; onOpen: () => void }) {
  const l = obj(d.limits), as = arr(l.accounts), each = as.map((a) => ({ a, rows: limitRows(l, a) }));
  // of every account, the one with the least room left under each limit; a limit that can't be checked says so
  const rows = (each[0]?.rows ?? []).slice(0, 4).map((x) => each.map((e) => ({ acct: e.a.label as string, ...e.rows.find((y) => y.r.key === x.r.key)! })).filter((y) => y.r)
    .sort((p, q) => (q.u.pct != null && q.lim ? q.u.pct / q.lim : -1) - (p.u.pct != null && p.lim ? p.u.pct / p.lim : -1))[0]);
  return (
    <Card title="Room under your limits" right={<span className="dim">% of net value ›</span>} onClick={onOpen}>
      {!rows.length ? <div className="pempty">{emptyText(d, "risk/limits", d.limits ? "No account was checked." : "Not in the PC's copy yet.")}</div> : rows.map((x) => { const p = x.u.pct, top = x.lim ? Math.max(2 * x.lim, (p ?? 0) * 1.1) : null, over = p != null && x.lim != null && p > x.lim; return (
        <div key={x.r.key} className="pb-room num"><span>{x.r.key === "stress" ? `A ${l.move ?? 5}% day` : x.r.label} {as.length > 1 && <em className="dim">{x.acct}</em>}</span>
          <span><b className={over ? "dn" : ""}>{p == null ? MISSING : `${(x.u.guessed ?? 0) > 0 ? "about " : ""}${pct(p)}`}</b> <em className="dim">{x.lim == null ? "no limit" : p == null ? "not known" : over ? `${(p - x.lim).toFixed(1)} over` : `${(x.lim - p).toFixed(1)} left`}</em></span>
          <div className="limb">{top != null && <><i className={`f ${x.state}`} style={{ width: `${(100 * (p ?? 0)) / top}%` }} /><i className="m" style={{ left: `${(100 * x.lim!) / top}%` }} /></>}</div></div>); })}
      {arr(l.accounts).some((a) => !a.checked) && rows.length > 0 && <div className="am tiny">Can't check {arr(l.accounts).filter((a) => !a.checked).map((a) => a.label).join(", ")}. Missing is not a pass.</div>}
    </Card>);
}

type Low = "risk" | "today" | "ends";
function Lists({ d, first, onTrade }: { d: J; first: Low[]; onTrade: (id: string) => void }) {
  const [low, setLow] = useState<Low>(first[0]), risk = carries(d), made = madeNow(d), ends = endsWhen(d);
  const LABEL: Record<Low, string> = { risk: "Carries the risk", today: "Made today", ends: "Ends when" }, miss = low === "risk" ? risk.missing : low === "today" ? made.missing : [];
  return (
    <Card grow title={first.length > 1 ? <Pills small value={low} on={setLow} options={first.map((id) => ({ id, label: id === "risk" ? "Per 1% up" : LABEL[id] }))} /> : LABEL[low]} right={low === "risk" && first.length === 1 ? <span className="dim">if it rises 1%</span> : undefined}>
      {low === "risk" ? <Who rows={risk.rows} empty={risk.missing.length ? "No name has Greeks in this copy." : emptyText(d, "risk", "No open options.")} />
        : low === "today" ? <Who rows={made.rows} empty={emptyText(d, "pnl", "Nothing moved.")} />
        : <Paged items={ends} rowH={32} gap={2} empty={emptyText(d, "risk/trades", "No open trade with an expiry.")} render={(e, i) => (
          <button key={e.id} className="pb-end num" onClick={() => onTrade(e.id)}><span className="when">{e.date !== ends[i - 1]?.date ? <><b>{day(e.date)?.replace(/^\w{3}\s/, "")}</b> <em>{e.dte != null ? `${e.dte} d` : ""}</em></> : null}</span><span className="one"><b>{e.name}</b> {e.rest}</span><span className={`tg ${e.tone}`}>{e.say}</span></button>)} />}
      {miss.length > 0 && <div className="am tiny one">Not known: {miss.join(", ")}</div>}
    </Card>);
}

export function Book(p: BookProps & { onTrade: (id: string) => void }) {
  const [at, setAt] = useState(() => addressOf(localStorage.getItem("hubPhone.sub.book"), localStorage.getItem("hubPhone.sub.whatif"))), cur = pageOf(at), { d, wide } = p;
  const go = (x: string) => { const [a, b] = x.split("/"); localStorage.setItem("hubPhone.sub.book", a); if (b) localStorage.setItem("hubPhone.sub.whatif", b); setAt(x); window.dispatchEvent(new Event("hubphone:sub")); };
  return (
    <div className="pd pb">
      <nav className="pd-switch four" role="tablist">{PAGES.map((x) => <button key={x.id} role="tab" aria-selected={x === cur} className={x === cur ? "on" : ""} onClick={() => go(x.at)}>{x.label}</button>)}</nav>
      {cur.more.length > 0 && <div className="pb-more">{[{ at: cur.at, label: cur.label === "Now" ? "Overview" : cur.label === "What if" ? "Any move" : "Hedges" }, ...cur.more].map((m) => <button key={m.at} className={m.at === at ? "on" : ""} onClick={() => go(m.at)}>{m.label}</button>)}</div>}
      {at !== "now" ? <OldBook key={at} {...p} at={at} />
        : wide ? <div className="grid2"><div className="col fill"><Accounts d={d} /><Room d={d} onOpen={() => go("limits")} /><Lists d={d} first={["ends"]} onTrade={p.onTrade} /></div><div className="col fill"><Lists d={d} first={["risk"]} onTrade={p.onTrade} /><Lists d={d} first={["today"]} onTrade={p.onTrade} /></div></div>
        : <div className="col fill"><Accounts d={d} /><Room d={d} onOpen={() => go("limits")} /><Lists d={d} first={["risk", "today", "ends"]} onTrade={p.onTrade} /></div>}
    </div>
  );
}
