// Desk on the phone (C32, 30 Dec 2026, Bhavik: "build it"): what needs him and every open trade in one list, one page per trade. Unfolded, the list
// and the trade stand side by side. The hub's copy says it all; nothing here trades.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { money, pct, pnl, pnl0, signClass } from "../../ui/fmt";
import { emptyText, freshness } from "../asof";
import { HeldSheet } from "../Book";
import type { J } from "../data";
import { DipDetail } from "../Dips";
import { arr, sum, when } from "../h";
import { GoNoGo } from "../Ideas";
import { Events } from "../Market";
import { cameTrue } from "../OwnAlerts";
import { moneyCards, nextEvents, type P } from "../Today";
import { todo } from "../todo";
import { Card, Dot, MISSING } from "../ui";
import { acts, clock, needs, pages, tradeLine, verdict, type Group, type Line } from "./logic";
import { TradePage } from "./Trade";
import { TurnPage } from "../Turn";

const melb = (now: number) => new Date(now).toLocaleString("en-AU", { hour: "numeric", minute: "2-digit", hour12: true, timeZone: "Australia/Melbourne" }).toUpperCase();

/** The two lines on top of every page of the new layout: may he trade, how old the copy is, how long until the close. */
export function Head({ d, page, from, err, now, busy, notes, onCheck, onFresh, onMore }: { d: J; page: string; from: string; err?: string; now: number; busy: boolean; notes: number; onCheck: () => void; onFresh: () => void; onMore: () => void }) {
  const f = freshness(d, page, from, err, now), old = f.pc.tone === "warn", v = verdict(d, old), c = clock(d, now), who = d?.hub?.computer?.name ?? "hub";
  return (
    <header className="pd-head">
      <div className="l"><button onClick={onCheck}><Dot t={v.tone} /><b>{v.text}</b></button>
        <button className={`s ${old || f.read?.tone === "warn" ? "am" : ""}`} onClick={onFresh}>{busy ? "Getting the newest copy…" : f.pc.text.replace(/^PC /, `Copy from the ${who}, `)}{f.read?.tone === "warn" ? `, prices ${f.read.text.toLowerCase().replace(/ et$/, " New York")}` : ""}</button></div>
      <div className="r"><b className={c.hot ? "am" : ""}>{c.text}</b><span>{melb(now)} Melbourne</span></div>
      <button className="more" onClick={onMore} aria-label="Notes, alerts, colours and the layout"><svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><circle cx="12" cy="5" r="1.8" /><circle cx="12" cy="12" r="1.8" /><circle cx="12" cy="19" r="1.8" /></svg>{notes > 0 && <b className="pbadge hot">{notes}</b>}</button>
    </header>
  );
}

export function List({ gs, sel, onPick, empty }: { gs: Group[]; sel: string | null; onPick: (l: Line) => void; empty: string }) {
  const box = useRef<HTMLDivElement>(null), [h, setH] = useState(400), [at, setAt] = useState(0), x0 = useRef<number | null>(null);
  useLayoutEffect(() => { const el = box.current; if (!el) return; const ro = new ResizeObserver(() => setH(el.clientHeight)); ro.observe(el); return () => ro.disconnect(); }, []);
  const one = pages(gs, h), ps = one.length > 1 ? pages(gs, h - 34) : one, i = Math.min(at, ps.length - 1), n = gs.reduce((s, g) => s + g.rows.length, 0);
  const move = (by: number) => setAt(Math.max(0, Math.min(ps.length - 1, i + by)));
  return (
    <div className="pd-list" ref={box} onTouchStart={(e) => { x0.current = e.touches[0].clientX; }} onTouchEnd={(e) => { const dx = x0.current == null ? 0 : e.changedTouches[0].clientX - x0.current; if (Math.abs(dx) > 40) move(dx < 0 ? 1 : -1); }}>
      {!n && <div className="pempty">{empty}</div>}
      {ps[i].map((g) => <section key={g.id}><h4>{g.title}</h4>{g.rows.map((r) => (
        <button key={`${r.kind}-${r.id}`} className={`pd-row${sel === r.id ? " sel" : ""}`} onClick={() => onPick(r)}>
          <span className="a"><b>{r.name}</b> {r.rest}</span><span className={`tg ${r.tag.tone}`}>{r.tag.text}</span>
          <span className="w">{r.why}</span>{r.pnl !== undefined && <span className={`num p ${signClass(r.pnl)}`}>{pnl0(r.pnl) ?? MISSING}</span>}</button>))}</section>)}
      {ps.length > 1 && <div className="pd-pager"><button disabled={!i} onClick={() => move(-1)}>Back</button><span>Page {i + 1} of {ps.length}, {n} in all</span><button disabled={i === ps.length - 1} onClick={() => move(1)}>More</button></div>}
    </div>
  );
}

export type Sub = "check" | "events" | "money";
type Pick = { kind: "trade" | "stock" | "dip" | "turn" | Sub; id: string };
const TITLE: Record<Sub, string> = { check: "OK to trade?", events: "Events", money: "Money and the book" };

export function Desk(p: P & { trade: string | null; sub: Sub | null; onSub: (s: Sub | null) => void; onBack: () => void }) {
  const { d, wide, go, flagged, onNote, onOwn, trade, sub, onSub, onBack } = p;
  const [view, setView] = useState<"needs" | "all">(() => (localStorage.getItem("hubPhone.sub.desk") === "all" ? "all" : "needs")), [acct, setAcct] = useState("All");
  const [sel, setSel] = useState<Pick | null>(trade ? { kind: "trade", id: trade } : null);
  useEffect(() => { if (trade) setSel({ kind: "trade", id: trade }); }, [trade]);
  const ts = arr(d.trades), list = todo(d, flagged), gs = needs(d, list, cameTrue(d)), n = gs.reduce((s, g) => s + g.rows.length, 0);
  const accts = ["All", ...new Set(ts.map((t) => String(t.account)).filter(Boolean))], a = accts.includes(acct) ? acct : "All", mine = ts.filter((t) => a === "All" || t.account === a);
  const by = (x: J, y: J) => (x.plan?.pri ?? 9) - (y.plan?.pri ?? 9) || (x.total_pct ?? 0) - (y.total_pct ?? 0), unpriced = arr(d.unpriced).filter((u) => a === "All" || u.account === a);
  const all: Group[] = [{ id: "act", title: "To act on", rows: mine.filter(acts).sort(by).map(tradeLine) }, { id: "hold", title: "On hold", rows: mine.filter((t) => !acts(t)).sort(by).map(tradeLine) },
    { id: "no", title: "Without a price", rows: unpriced.map((u): Line => ({ id: String(u.id), kind: "trade", name: String(u.name ?? "Trade"), rest: "", why: String(u.why ?? "The hub has no price for it"), tag: { tone: "a", text: "No price" }, pnl: null })) }].filter((g) => g.rows.length);
  const back = () => { setSel(null); if (sub) onSub(null); if (trade) onBack(); };
  const pick = (l: Line) => { if (sub) onSub(null); if (l.kind === "alerts") onOwn(); else if (l.kind === "card") go("ideas", "index"); else if (l.kind === "expiring") go("book", "greeks"); else setSel({ kind: l.kind, id: l.id }); };
  // unfolded there is always a trade beside the list: the first that needs him
  const firstTrade = gs.flatMap((g) => g.rows).find((r) => r.kind === "trade")?.id ?? (ts[0] ? String(ts[0].id) : null);
  const cur: Pick | null = sub ? { kind: sub, id: sub } : sel ?? (wide && firstTrade ? { kind: "trade", id: firstTrade } : null);
  const t = cur?.kind === "trade" ? ts.find((x) => String(x.id) === cur.id) : null, stock = cur?.kind === "stock" ? arr(d.stocks?.held).find((r) => r.ticker === cur.id) : null, dip = cur?.kind === "dip" ? arr(d.dips?.rows).find((r) => r.ticker === cur.id) : null;
  const cards = moneyCards(d, wide, go), pageOf = cur && (
    t ? <TradePage key={String(t.id)} t={t} d={d} onNote={onNote} flagged={flagged.has(t.id)} />
      : cur.kind === "trade" ? <div className="pempty">{arr(d.unpriced).find((u) => String(u.id) === cur.id)?.why ?? emptyText(d, "risk/trades", "This trade is no longer open in the hub's copy.")}</div>
      : stock ? <Card title={cur.id} grow><HeldSheet r={stock} d={d} onNote={onNote} flagged={flagged} /></Card>
      : dip ? <Card title={`${cur.id} dip`} grow><DipDetail r={dip} /></Card>
      : cur.kind === "turn" ? <TurnPage d={d} wide={wide} rows={wide ? 7 : 6} onTrade={(r) => setSel(r.kind === "shares" ? { kind: "stock", id: r.underlying } : { kind: "trade", id: String(r.id) })} />
      : cur.kind === "check" ? <GoNoGo d={d} wide={false} /> : cur.kind === "events" ? <Events d={d} wide={false} />
      : cur.kind === "money" ? <div className="col fill">{cards.hero}{cards.tiles}{cards.curve}</div> : <div className="pempty">No longer in the hub's copy.</div>);
  const accounts = arr(d.pnl?.accounts), nav = sum(accounts.map((x) => x.nav)), chg = sum(accounts.map((x) => x.nav_change)), prior = sum(accounts.map((x) => x.prior_nav)), ev = nextEvents(d)[0];
  const left = (
    <div className="pd-left">
      <nav className="pd-switch" role="tablist">{([["needs", `Needs me ${n}`], ["all", `All open ${ts.length + arr(d.unpriced).length}`]] as const).map(([id, label]) => <button key={id} role="tab" aria-selected={view === id} className={view === id ? "on" : ""} onClick={() => { localStorage.setItem("hubPhone.sub.desk", id); setView(id); }}>{label}</button>)}</nav>
      {view === "all" && accts.length > 2 && <div className="pd-acct">{accts.map((x) => <button key={x} className={x === a ? "on" : ""} onClick={() => setAcct(x)}>{x}</button>)}<span className={`num ${signClass(sum(mine.map((x) => x.pnl_now)))}`}>{pnl0(sum(mine.map((x) => x.pnl_now))) ?? MISSING}</span></div>}
      <List key={view + a} gs={view === "needs" ? gs : all} sel={wide ? cur?.id ?? null : null} onPick={pick} empty={view === "needs" ? emptyText(d, "risk/trades", emptyText(d, "risk/plans", "Nothing needs you: every plan says hold.")) : emptyText(d, "risk/trades", "No open trades.")} />
      <div className="pd-foot"><button onClick={() => onSub("money")}><span>All accounts</span><b className="num">{money(nav) ?? MISSING}</b><em className={`num ${signClass(chg)}`}>{pnl(chg) ?? MISSING}{prior && chg != null ? ` (${pct((100 * chg) / prior, true, 1)})` : ""}</em></button>
        <button onClick={() => onSub("events")}><span>Next</span><b className="one">{ev ? ev.what : "No events"}</b><em>{ev ? when(ev.at).split(" · ")[0] : ""}</em></button></div>
    </div>
  );
  const bar = cur && !(["trade"] as string[]).includes(cur.kind) && (cur.kind in TITLE) ? TITLE[cur.kind as Sub] : null;
  if (wide) return <div className="pd wide">{left}<div className="pd-right">{bar && <h2 className="pd-title">{bar}</h2>}{pageOf ?? <div className="pempty">Pick a trade on the left.</div>}</div></div>;
  return cur ? <div className="pd one-col"><button className="pd-back" onClick={back}>‹ Back to the list{bar ? <b>{bar}</b> : null}</button>{pageOf}</div> : <div className="pd one-col">{left}</div>;
}
