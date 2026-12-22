// Session step 2: the open trades whose plan says act today (exit, close, decide, review), most urgent first. One trade
// at a time: its risk graph (five T+ lines, All / None), the plan line, why it is due and the TWS order text. Done or
// skipped (with a note) goes to the session log and moves to the next trade. Read-only: you place the order in TWS.
import { useEffect, useMemo, useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Missing, Pill, TwsText } from "../../ui/components";
import type { Tone } from "../../ui/components";
import { num, pct, pnl, signClass } from "../../ui/fmt";
import { go } from "../../ui/route";
import { useHub } from "../../shell/context";
import type { J } from "../market/data";
import { State } from "../risk/trades/common";
import { Meta, TradeGraph, useRisk } from "../risk/trades/data";
import { CloseToStage } from "../risk/trades/CloseToStage";
import { Graph } from "../risk/trades/TradeGraph";
import { RatioPill, type IvRatio } from "../risk/trades/TimeSpreads";
import { next, useStepKeys } from "./common";

const ACT: Record<string, { tone: Tone; label: string }> = {
  exit: { tone: "r", label: "Exit" }, close: { tone: "r", label: "Close" }, decide: { tone: "a", label: "Decide" }, review: { tone: "a", label: "Review" },
  marks: { tone: "a", label: "Marks" }, slow: { tone: "b", label: "Slow" }, hold: { tone: "n", label: "Hold" } };

type Q = { data: J | null; err: string | null; loading: boolean; reload: () => void };

const MARKS: Record<string, { tone: Tone; label: string; why: string }> = {
  live: { tone: "g", label: "marks live", why: "every leg priced from TWS now" },
  snapshot: { tone: "a", label: "marks not all live", why: "every leg priced, but some from the prior close, delayed or frozen: check the price in TWS" },
  full: { tone: "a", label: "marks old", why: "the last time every leg was priced: check the price in TWS" },
  partial: { tone: "r", label: "a leg unpriced", why: "a leg has no price and is counted at its open price: don't act on this P&L" } };

export function Manage({ q, onLogged }: { q: Q; onLogged: () => void }) {
  const d: J = q.data;
  const due: J[] = useMemo(() => d?.due ?? [], [d]);
  const [sel, setSel] = useState<string | null>(null);
  const isOpen = (r: J) => !r.log || r.log.status === "open";
  useEffect(() => { if (due.length && !due.some((r) => r.key === sel)) setSel((due.find(isOpen) ?? due[0]).key); }, [due]);
  const i = due.findIndex((r) => r.key === sel);
  const cur = i >= 0 ? due[i] : null;
  const move = (k: number) => due.length && setSel(due[(i + k + due.length) % due.length].key);
  const after = () => { const nx = due.slice(i + 1).concat(due.slice(0, i)).find(isOpen); if (nx) setSel(nx.key); };
  useStepKeys({ j: () => move(1), k: () => move(-1), Enter: () => next("manage") }, [due, i]);
  if (!d) return <div className="panel"><Missing why={q.err ?? "loading"} /> {q.err ?? "Loading the plans…"}</div>;
  if (d.status !== "ok") return <div className="panel"><Missing why={d.why} /> {d.why} <button className="go" style={{ marginLeft: 12 }} onClick={() => next("manage")}>Next: new entries →</button></div>;
  // Not on Hold: trades whose P&L can't be trusted until their legs are quoted. The ones that look past a line on the
  // unverified number are named, so "nothing to do" never hides them.
  const waiting: J[] = (d.hold ?? []).filter((r: J) => r.plan?.act === "marks"), hold: J[] = (d.hold ?? []).filter((r: J) => r.plan?.act !== "marks");
  const past = waiting.flatMap((r) => r.total_pct == null ? [] : r.plan.tp != null && r.total_pct >= r.plan.tp ? [{ r, what: "target", line: r.plan.tp }]
    : r.plan.stop != null && r.total_pct <= r.plan.stop ? [{ r, what: "stop", line: r.plan.stop }] : []);
  const nearest = [...hold].filter((r: J) => r.plan?.tp != null && r.total_pct != null).sort((a: J, b: J) => (a.plan.tp - a.total_pct) - (b.plan.tp - b.total_pct))[0];
  return (
    <div className="sx-body" style={{ gridTemplateColumns: "340px minmax(0, 1fr)" }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 6, minHeight: 0, overflow: "hidden" }}>
        <div className="muted" style={{ fontSize: 11, textTransform: "uppercase", letterSpacing: ".5px" }}>Due today, most urgent first</div>
        {d.demo && <Banner tone="a" title="Demo data">Synthetic book until the live feed has run.</Banner>}
        {d.marks && d.marks.state !== "ok" && <Banner tone="r" title={`Option marks ${d.marks.state}${d.marks.age_min != null ? `, ${Math.round(d.marks.age_min)} min old` : ""}`}>P&L and plans below may be old: check prices in TWS before you act.</Banner>}
        {!due.length && <div className="panel up">{waiting.length ? "Nothing due on the trades with a verified P&L." : "Nothing due today. Every open trade is on Hold."}</div>}
        {due.slice(0, 9).map((r: J) => (
          <button key={r.key} className={`sx-q ${r.key === sel ? "sel" : ""} ${isOpen(r) ? "" : "done"}`} onClick={() => setSel(r.key)}>
            <Pill tone={ACT[r.plan.act]?.tone ?? "n"}>{ACT[r.plan.act]?.label ?? r.plan.label}</Pill>
            <span className="nm">{r.name}</span>
            <span className={`num ${signClass(r.pnl_now)}`}>{pnl(r.pnl_now)}</span>
            <span className="why">{r.log && r.log.status !== "open" ? `${r.log.status === "done" ? "✓ done" : "skipped"} ${String(r.log.ts).slice(11, 16)}${r.log.note ? ` · ${r.log.note}` : ""}` : r.plan.why}</span>
          </button>
        ))}
        {due.length > 9 && <div className="note">+{due.length - 9} more in Risk & P&L → Plans</div>}
        <div style={{ marginTop: "auto", padding: "8px 11px", border: "1px dashed var(--line)", borderRadius: 9, fontSize: 12 }} className="muted">
          {waiting.length > 0 && <div style={{ marginBottom: 4 }}><b className="wa">{waiting.length} not judged</b>: some legs have no live quote.
            {past.slice(0, 2).map(({ r, what, line }) => <div key={r.key}><b style={{ color: "var(--text)" }}>{r.name}</b> looks past its {what} ({pct(r.total_pct, true)} of {pct(line, true)}, not verified): check it in TWS.</div>)}</div>}
          <b style={{ color: "var(--text)" }}>{hold.length} on Hold</b>, nothing to do today.
          {nearest && <> Nearest target: {nearest.name}, {pct(nearest.total_pct, true)} of {pct(nearest.plan.tp, true)}.</>}{" "}
          <a onClick={() => go("risk", "plans")}>All plans →</a>
        </div>
        {d.unpriced?.length > 0 && <div className="note">{d.unpriced.length} trade(s) not priced, so not planned: {d.unpriced.map((u: J) => u.name).join(", ")}</div>}
        <div className="note"><span className="k">J</span>/<span className="k">K</span> move · done and skipped trades stay here, dimmed.</div>
      </div>
      {cur ? <Work key={cur.key} r={cur} onDone={() => { onLogged(); after(); }} /> : (
        <div className="panel" style={{ display: "grid", placeItems: "center" }}>
          <div style={{ textAlign: "center" }}><p className={waiting.length ? "wa" : "up"} style={{ fontSize: 16 }}>{waiting.length ? `Nothing due yet: ${waiting.length} trade${waiting.length > 1 ? "s" : ""} can't be judged until every leg is quoted.` : "No trade needs you today."}</p>
            <button className="go" style={{ marginTop: 10 }} onClick={() => next("manage")}>Next: new entries →</button></div>
        </div>)}
    </div>
  );
}

function Work({ r, onDone }: { r: J; onDone: () => void }) {
  const { refreshTick } = useHub();
  const p = r.plan;
  const [note, setNote] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const g = useRisk<TradeGraph & Meta>(`/api/risk/trades/${encodeURIComponent(String(r.id ?? ""))}`, { range: 10 }, refreshTick);
  const log = (status: "done" | "skipped" | "open", n?: string) =>
    postJSON("/api/session/log", { kind: "manage", key: r.key, label: `${ACT[p.act]?.label ?? p.label} ${r.name}`, status, note: n, account: r.account,
      data: { act: p.act, pnl: r.pnl_now, why: p.why } })
      .then(() => { setMsg(null); setNote(null); onDone(); }).catch((e) => setMsg(e.message));
  useStepKeys({ d: () => log("done"), s: () => setNote("") }, [r.key]);
  const text = r.tws?.order ? [r.tws.order, ...(r.tws.alerts ?? [])].join("\n") : null;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) 320px", gridTemplateRows: "auto minmax(0, 1fr) auto", gap: 10, minHeight: 0 }}>
      <div className="panel" style={{ gridColumn: "1 / 3", display: "flex", alignItems: "center", gap: 12 }}>
        <span style={{ fontSize: 17, fontWeight: 700 }}>{r.name}</span>
        <span className="muted">{r.account} · {r.strategy ?? "no card"} · {num(p.dte)} DTE{r.dit != null ? ` · day ${r.dit}` : ""}</span>
        <span style={{ flex: 1 }} />
        {p.unverified && <span title={`legs without a bid/ask quote: ${(r.unquoted ?? []).join("; ")}`}><Pill tone="a">P&L not verified</Pill></span>}
        {p.basis && <span title={MARKS[p.basis]?.why}><Pill tone={MARKS[p.basis]?.tone ?? "n"}>{MARKS[p.basis]?.label ?? p.basis}{p.as_of ? ` · ${String(p.as_of).slice(11, 16)}` : ""}</Pill></span>}
        <Pill tone={ACT[p.act]?.tone ?? "n"}><span style={{ fontSize: 13 }}>{(ACT[p.act]?.label ?? p.label).toUpperCase()} TODAY</span></Pill>
      </div>
      <div className="panel" style={{ display: "flex", flexDirection: "column", minHeight: 0, overflow: "hidden" }}>
        {r.id == null ? <Missing why="this trade has no id, so its risk graph can't be loaded" />
          : g.data ? (g.data.status === "ok" ? <Graph t={g.data} compact fill /> : <State m={null} err={g.data.why ?? "not priced"} />) : <State m={null} err={g.err} />}
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 10, minHeight: 0, overflow: "hidden" }}>
        <div className="panel"><div className="ph"><h3>Plan</h3><span className="tag">card</span></div><PlanBar r={r} />
          <div className="sx-pt" style={{ marginTop: 8 }}>
            <div><b>P&L now</b><span className={signClass(r.pnl_now)}>{pnl(r.pnl_now)} ({pct(r.total_pct, true) ?? "—"})</span></div>
            <div><b>Target</b>{pct(p.tp, true)} {p.lv?.tp != null ? `· ${pnl(p.lv.tp)}` : ""}</div>
            <div><b>{p.stop != null ? "Stop" : "Exits"}</b>{p.stop != null ? `${pct(p.stop, true)} · ${pnl(p.lv?.stop) ?? "—"}` : (p.exits ?? []).join(" · ") || "none"}</div>
            <div><b>Time stop</b>{p.time_dte != null ? `${p.time_dte} DTE` : "none"}</div>
          </div>
        </div>
        {r.id != null && <SpreadRatio id={String(r.id)} tick={refreshTick} />}
        <div className="panel"><div className="ph"><h3>Why {(ACT[p.act]?.label ?? p.label).toLowerCase()}</h3></div>
          <div style={{ fontSize: 12.5 }}>{p.why}</div>{p.how && <div className="note" style={{ marginTop: 4 }}>{p.how}</div>}</div>
        <div className="panel" style={{ flex: 1, minHeight: 0, overflow: "hidden" }}>
          <div className="ph"><h3>TWS order</h3>{text && <a style={{ fontSize: 11.5 }} onClick={() => navigator.clipboard?.writeText(text)}>Copy</a>}</div>
          {text ? <TwsText text={text} /> : <Missing why="no target price: a leg has no open price or the trade no margin" />}
        </div>
      </div>
      <div style={{ gridColumn: "1 / 3", display: "flex", gap: 8, alignItems: "center" }}>
        {note == null ? <>
          <button className="go grn" onClick={() => log("done")}>✓ Done in TWS <span className="k">D</span></button>
          <button className="btn" onClick={() => setNote("")}>Skip, with a note <span className="k">S</span></button>
          {r.log && r.log.status !== "open" && <button className="btn" onClick={() => log("open")}>Undo</button>}
          <button className="btn" onClick={() => go("risk", "plans")}>Change plan</button>
          {g.data?.status === "ok" && <CloseToStage key={r.key} t={g.data} demo={g.data.demo} />}
        </> : <>
          <input className="input" autoFocus style={{ flex: 1 }} placeholder="Why skip? e.g. hold to tomorrow's close, CPI first" value={note}
            onChange={(e) => setNote(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && note.trim()) log("skipped", note.trim()); if (e.key === "Escape") setNote(null); }} />
          <button className="btn amb" disabled={!note.trim()} onClick={() => log("skipped", note.trim())}>Skip</button>
          <button className="btn" onClick={() => setNote(null)}>Cancel</button>
        </>}
        {msg && <span className="dn" style={{ fontSize: 12 }}>{msg}</span>}
        <span style={{ flex: 1 }} />
        <span className="note">Done or skip moves to the next trade</span>
        <button className="go" onClick={() => next("manage")}>Next: new entries →</button>
      </div>
    </div>
  );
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
      <span className="m" style={{ left: pos(hi) }}>target {pct(hi, true, 0)}</span>
      <span className="z" style={{ left: pos(lo), background: "var(--red)" }} /><span className="z" style={{ left: pos(hi), background: "var(--green)" }} />
      <span className="now" style={{ left: pos(r.total_pct), background: nowTone }} title={`now ${pct(r.total_pct, true)}`} />
    </div>
  );
}

/** 8 Dec: a held calendar/diagonal shows its front/back IV ratio since entry (Risk → Time spreads has the chart). */
function SpreadRatio({ id, tick }: { id: string; tick: number }) {
  const g = useRisk<Meta & { trades?: IvRatio[] }>("/api/risk/ivratio", { id }, tick);
  const x = g.data?.trades?.[0];
  if (!x) return null;
  return (
    <div className="panel" title={x.reading}>
      <div className="ph"><h3>IV ratio front ÷ back</h3><a style={{ fontSize: 11.5 }} onClick={() => go("risk", "spreads")}>Chart →</a></div>
      <div className="sx-pt">
        <div><b>Now</b>{x.now ? `${num(x.now.ratio, 3)} (${num(x.now.front, 1)} / ${num(x.now.back, 1)})` : <Missing why={x.why ?? "no mark"} />}</div>
        <div><b>Entry</b>{x.entry ? num(x.entry.ratio, 3) : <Missing why={x.why ?? "no recorded surface since entry"} />}</div>
        <div><b>Reading</b><RatioPill r={x} /></div>
      </div>
    </div>
  );
}
