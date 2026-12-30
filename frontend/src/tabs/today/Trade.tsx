// Today › one open trade whose plan says act today (exit, close, decide, review) or that he flagged on the phone: its risk
// graph (five T+ lines, All / None), the plan line, why it is due and the TWS order text. Done or skipped (with a note)
// goes to the day's log and moves on. Nothing here places an order: Close on Stage makes a ticket, TWS transmits.
import { useState, type ReactNode } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Missing, Pill, TwsText } from "../../ui/components";
import type { Tone } from "../../ui/components";
import { num, pct, pnl, signClass } from "../../ui/fmt";
import { go, goWith } from "../../ui/route";
import { useHub } from "../../shell/context";
import { readAt } from "../../shell/line";
import { useGet, type J } from "../market/data";
import { State } from "../risk/trades/common";
import { livePlan, moving } from "../../shell/live";
import { useLive } from "../../shell/useLive";
import { LiveMark } from "../../ui/LiveBits";
import { LIVE_MS, Meta, TradeGraph, useRisk } from "../risk/trades/data";
import { CloseToStage } from "../risk/trades/CloseToStage";
import { Graph } from "../risk/trades/TradeGraph";
import { detail, words, type Exits } from "../risk/trades/exits";
import { SetTarget } from "../risk/trades/TargetOrder";
import { EditPlan } from "../risk/trades/Plans";
import { RatioPill, type IvRatio } from "../risk/trades/TimeSpreads";
import { Foot, useToday, type Q } from "./ctx";
import { useStepKeys } from "./keys";
import { ACT, closingTicket, inTws, targetTicket, ticketAt } from "./list";
import { Decide } from "./Stock";

const MARKS: Record<string, { tone: Tone; label: string; why: string }> = {
  live: { tone: "g", label: "marks live", why: "every leg priced from TWS now" },
  snapshot: { tone: "a", label: "marks not all live", why: "every leg priced, but some from the prior close, delayed or frozen: check the price in TWS" },
  away: { tone: "a", label: "last prices", why: "TWS is offline: these are the last prices the hub read. Check the price in TWS before you act" },
  full: { tone: "a", label: "marks old", why: "the last time every leg was priced: check the price in TWS" },
  partial: { tone: "r", label: "a leg unpriced", why: "a leg has no price and is counted at its open price: don't act on this P&L" } };

/** One trade of the list (`k`: its key). The list itself, and what comes next, sit on the left (index.tsx). */
export function Trade({ q, k }: { q: Q; k: string | null }) {
  const d: J = q.data;
  if (!d) return <Blank><Missing why={q.err ?? "loading"} /> {q.err ?? "Loading the plans…"}</Blank>;
  if (d.status !== "ok") return <Blank><Missing why={d.why} /> {d.why}. Without option prices no target or stop can be judged: missing is not a Hold.</Blank>;
  const all: J[] = [...(d.due ?? []), ...(d.hold ?? [])], r = k ? all.find((x) => x.key === k) : null;
  const warn = d.demo ? <span className="wa">Demo data: a synthetic book until the live feed has run.</span>
    : d.marks && d.marks.state !== "ok" ? <Banner tone="r" title={`Your option prices are ${d.marks.state}${d.marks.age_min != null ? `, ${Math.round(d.marks.age_min)} min old` : ""}`}>P&L and plan below may be old: check the price in TWS before you act.</Banner> : null;
  if (r) return <Work key={r.key} r={r} warn={warn} />;
  if (k) return <Blank>This trade is not open any more, or its legs have no price. <a onClick={() => go("risk", "plans")}>All exit plans →</a></Blank>;
  // Nothing due. Trades whose P&L can't be trusted are named, so "nothing to do" never hides them.
  const waiting: J[] = (d.hold ?? []).filter((x: J) => x.plan?.act === "marks"), hold: J[] = (d.hold ?? []).filter((x: J) => x.plan?.act !== "marks");
  const past = waiting.flatMap((x) => x.total_pct == null ? [] : x.plan.tp != null && x.total_pct >= x.plan.tp ? [{ x, what: "target", line: x.plan.tp }]
    : x.plan.stop != null && x.total_pct <= x.plan.stop ? [{ x, what: "stop", line: x.plan.stop }] : []);
  const nearest = [...hold].filter((x) => x.plan?.tp != null && x.total_pct != null).sort((x, y) => (x.plan.tp - x.total_pct) - (y.plan.tp - y.total_pct))[0];
  return (
    <Blank>
      {warn}
      <p className={waiting.length ? "wa" : "up"} style={{ fontSize: 16 }}>{waiting.length ? `${waiting.length} trade${waiting.length > 1 ? "s" : ""} can't be judged until every leg has a price.` : "No open trade needs you today."}</p>
      {past.slice(0, 3).map(({ x, what, line }) => <p key={x.key}><b>{x.name}</b> looks past its {what} ({pct(x.total_pct, true)} of {pct(line, true)}, not verified): check it in TWS.</p>)}
      <p className="muted">{hold.length} on Hold.{nearest && <> Nearest target: {nearest.name}, {pct(nearest.total_pct, true)} of {pct(nearest.plan.tp, true)}.</>}</p>
      {d.unpriced?.length > 0 && <p className="muted">Not priced, so not planned: {d.unpriced.map((u: J) => u.name).join(", ")}</p>}
      <a onClick={() => go("risk", "plans")}>All exit plans →</a>
    </Blank>
  );
}

function Blank({ children }: { children: ReactNode }) {
  return <div className="td-body" style={{ gridTemplateRows: "minmax(0, 1fr) auto" }}><div className="panel td-col" style={{ gap: 8 }}>{children}</div><Foot /></div>;
}

function Work({ r: book, warn }: { r: J; warn: ReactNode }) {
  const ids = book.id == null ? [] : [String(book.id)], live = useLive(ids), row = live?.on ? live.trades[ids[0]] : undefined;
  // the P&L as it streams (C30); what to do about it stays the plan's, which is judged on the last whole reading
  const r: J = livePlan(book, live);
  const { refreshTick, shell, openDrawer, closeDrawer } = useHub();
  const { notes, clearFlags, changed, goNext, go: open, tickets } = useToday();
  const p = r.plan;
  const [note, setNote] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const g = useRisk<TradeGraph & Meta>(`/api/risk/trades/${encodeURIComponent(String(r.id ?? ""))}`, { live: "true" }, refreshTick, moving(live, ids) ? LIVE_MS : undefined);
  const log = (status: "done" | "skipped" | "open", n?: string) =>
    postJSON("/api/session/log", { kind: "manage", key: r.key, label: `${ACT[p.act]?.label ?? p.label} ${r.name}`, status, note: n, account: r.account,
      data: { act: p.act, pnl: r.pnl_now, why: p.why } })
      .then(() => { setMsg(null); setNote(null); if (status !== "open") clearFlags(r.key); changed(); if (status !== "open") goNext(); }).catch((e) => setMsg(e.message));
  useStepKeys({ d: () => log("done"), s: () => setNote("") }, [r.key, goNext, clearFlags]);
  const flags = notes.filter((n) => n.kind === "flag" && n.ref === r.key), t = closingTicket(tickets, r);
  const act = ACT[p.act] ?? { tone: "n" as Tone, label: p.label };
  const canStage = !!shell?.staging_enabled && g.data?.status === "ok" && !g.data.demo && !t;
  const away = shell?.tws.connected === false && !g.data?.demo && (p.basis === "live" || p.basis === "snapshot");
  const marks = away ? "away" : p.basis, readTime = p.as_of ?? (away ? g.data?.as_of : null);
  const text = r.tws?.order ? [r.tws.order, ...(r.tws.alerts ?? [])].join("\n") : null;
  return (
    <div className="td-body td-work">
      <div className="panel" style={{ gridColumn: "1 / -1", display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap", rowGap: 4 }}>
        <span style={{ fontSize: 17, fontWeight: 700 }}>{r.name}</span>
        <span className="muted">{r.account} · {r.strategy ?? "no card"} · {num(p.dte)} DTE{r.dit != null ? ` · day ${r.dit}` : ""}</span>
        <span style={{ flex: 1 }} />
        {p.unverified && <span title={`legs without a bid/ask quote: ${(r.unquoted ?? []).join("; ")}`}><Pill tone="a">P&L not verified</Pill></span>}
        {p.basis && <span title={MARKS[marks]?.why}><Pill tone={MARKS[marks]?.tone ?? "n"}>{MARKS[marks]?.label ?? marks}{readTime ? ` · ${readAt(readTime, Date.now())}` : ""}</Pill></span>}
        <Pill tone={act.tone}><span style={{ fontSize: 13 }}>{act.label.toUpperCase()}{p.act === "hold" ? "" : " TODAY"}</span></Pill>
        {flags.map((n) => <span key={n.id} className="td-flag">✎ <b>From your phone</b> {n.text || "look at this in the last hour"} <button className="link" onClick={() => clearFlags(r.key)}>Clear</button></span>)}
        {warn && <div style={{ flexBasis: "100%" }}>{warn}</div>}
      </div>
      <div className="panel" style={{ display: "flex", flexDirection: "column", minHeight: 0, overflow: "hidden" }}>
        {r.id == null ? <Missing why="this trade has no id, so its risk graph can't be loaded" />
          : g.data ? (g.data.status === "ok" ? <Graph t={g.data} compact fill /> : <State m={null} err={g.data.why ?? "not priced"} />) : <State m={null} err={g.err} />}
      </div>
      <div className="td-side" style={{ display: "flex", flexDirection: "column", gap: 10, minHeight: 0, overflow: "hidden" }}>
        <div className="panel"><div className="ph"><h3>Plan</h3><span className="tag">card</span></div><PlanBar r={r} />
          <div className="sx-pt" style={{ marginTop: 8 }}>
            <div><b>P&L now</b><span className={signClass(r.pnl_now)}>{pnl(r.pnl_now)} ({pct(r.total_pct, true) ?? "—"})</span> <LiveMark r={row} d={live} /></div>
            <div><b>Target</b>{pct(p.tp, true) ?? "none"} {p.lv?.tp != null ? `· ${pnl(p.lv.tp)}` : ""}</div>
            <div><b>{p.stop != null ? "Stop" : "Exits"}</b>{p.stop != null ? `${pct(p.stop, true)} · ${pnl(p.lv?.stop) ?? "—"}` : (p.exits ?? []).join(" · ") || "none"}</div>
            <div><b>Time stop</b>{p.time_dte != null ? `${p.time_dte} DTE` : "none"}</div>
          </div>
        </div>
        <div className="panel"><div className="ph"><h3>Why {act.label.toLowerCase()}</h3></div>
          <div style={{ fontSize: 12.5 }}>{p.why}</div>{p.how && <div className="note" style={{ marginTop: 4 }}>{p.how}</div>}</div>
        <div className="panel" style={{ flex: "0 0 auto" }}>
          <div className="ph"><h3>TWS order</h3>{text && <a style={{ fontSize: 11.5 }} onClick={() => navigator.clipboard?.writeText(text)}>Copy</a>}</div>
          {r.id != null && <Waiting id={String(r.id)} tick={refreshTick} />}
          {text ? <TwsText text={text} /> : <Missing why="no target price: a leg has no open price or the trade no margin" />}
        </div>
        {r.id != null && <SpreadRatio id={String(r.id)} tick={refreshTick} />}
      </div>
      <div style={{ gridColumn: "1 / -1" }}><Foot>
        {note == null && t && <button className="go grn" onClick={() => open(ticketAt(t.id))}>Ticket #{t.id} is on Stage: {t.status === "new" ? "confirm it" : inTws(t)?.text ?? t.status} →</button>}
        {note == null && canStage && !(r.log && r.log.status !== "open") && <CloseToStage key={r.key} t={g.data!} main={act.tone === "r"} />}
        <Decide was={r.log && r.log.status !== "open" ? r.log : null} note={note} setNote={setNote} put={log} main={!t && !(canStage && act.tone === "r")} doneText={p.act === "exit" || p.act === "close" ? "✓ Closed in TWS" : "✓ Dealt with"} />
        {note == null && r.id != null && <button className="btn" onClick={() => goWith("risk", "manage", { id: String(r.id), v: "plan" })} title="Every rule of this trade on one page: how near each one is, and the dates to come">Whole plan</button>}
        {note == null && <button className="btn" onClick={() => openDrawer({ title: r.name, sub: "its exit plan", body: <EditPlan k={r.key} onSaved={() => { closeDrawer(); changed(); }} /> })}>Change plan</button>}
        {msg && <span className="dn" style={{ fontSize: 12 }}>{msg}</span>}
      </Foot></div>
    </div>
  );
}

/** Whether a closing order for this trade already waits in TWS (C17), so it isn't typed twice. */
export function Waiting({ id, tick }: { id: string; tick: number }) {
  const { tickets } = useToday();
  const g = useGet("/api/exits", tick), d = g.data as Exits | null, t = d?.status === "ok" ? d.trades.find((x) => x.id === id) : null;
  if (!d || !t) return g.err ? <div className="td-wait"><Missing why={g.err} /> Orders in TWS unknown</div> : null;
  if (d.read.status !== "ok") return <div className="td-wait"><Missing why={d.read.why ?? "not read yet"} /> Orders in TWS unknown</div>;
  const [o, ...more] = t.orders;
  return <div className={`td-wait ${o && !o.working ? "wa" : ""}`} title={t.orders.map(detail).join("\n\n") || "An order staged but not transmitted doesn't show here"}>{o ? <><i className={`eo-o ${o.working ? "" : "off"}`} /><span className="clip1">Already in TWS: {words(o)}{more.length ? ` +${more.length}` : ""}</span></> : <>{!targetTicket(tickets, t) && <span className="muted">No closing order in TWS{d.read.old ? " (read a while ago)" : ""}</span>}<SetTarget r={t} tickets={tickets} demo={d.demo} /></>}</div>;
}

/** Where P&L sits between the stop (or decide line) and the target, % of margin. */
function PlanBar({ r }: { r: J }) {
  const p = r.plan;
  const lo = p.stop ?? p.decide ?? Math.min(-10, r.total_pct ?? 0), hi = p.tp ?? 10;
  if (r.total_pct == null || hi <= lo) return <div className="muted" style={{ fontSize: 12 }}><Missing why="no P&L % (no margin)" /> P&L % of margin unknown</div>;
  const span = hi - lo, pos = (x: number) => `${6 + 88 * Math.max(0, Math.min(1, (x - lo) / span))}%`;
  const nowTone = r.total_pct <= (p.decide ?? lo) ? "var(--red)" : r.total_pct >= hi ? "var(--green)" : "var(--text)";
  return (
    <div className="sx-prog" style={{ background: "linear-gradient(90deg, rgba(240,96,90,.45), var(--track) 35%, var(--track) 65%, rgba(63,185,80,.45))" }}>
      <span className="m" style={{ left: pos(lo) }}>{p.stop != null ? "stop" : p.decide != null ? "decide" : ""} {pct(lo, true, 0)}</span>
      {p.decide != null && p.stop != null && <><span className="z" style={{ left: pos(p.decide), background: "var(--amber)" }} /><span className="m" style={{ left: pos(p.decide) }}>decide</span></>}
      <span className="m" style={{ left: pos(hi) }}>{p.tp != null ? "target " : ""}{pct(hi, true, 0)}</span>
      <span className="z" style={{ left: pos(lo), background: "var(--red)" }} /><span className="z" style={{ left: pos(hi), background: "var(--green)" }} />
      <span className="now" style={{ left: pos(r.total_pct), background: nowTone }} title={`now ${pct(r.total_pct, true)}`} />
    </div>
  );
}

/** 8 Dec: a held calendar/diagonal shows its front/back IV ratio since entry (Book › Time spreads has the chart). */
function SpreadRatio({ id, tick }: { id: string; tick: number }) {
  const g = useRisk<Meta & { trades?: IvRatio[] }>("/api/risk/ivratio", { id }, tick);
  const x = g.data?.trades?.[0];
  if (!x) return null;
  return (
    <div className="panel" title={x.reading} style={{ fontSize: 12.5 }}>
      <div className="ph" style={{ marginBottom: 3 }}><h3>IV ratio front ÷ back</h3><a style={{ fontSize: 11.5 }} onClick={() => go("risk", "spreads")}>Chart →</a></div>
      Now {x.now ? <b>{num(x.now.ratio, 3)}</b> : <Missing why={x.why ?? "no mark"} />} · at entry {x.entry ? <b>{num(x.entry.ratio, 3)}</b> : <Missing why={x.why ?? "no recorded surface since entry"} />} <RatioPill r={x} />
    </div>
  );
}
