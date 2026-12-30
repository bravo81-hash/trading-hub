// A new trade on the new Desk (C32): the best structure of one strategy, its picture, its rules one by one, and the order beside it. A rule it
// fails is said and asks for one more tick; it never stops him (his choice, 22 Dec 2026).
import { useMemo, useState } from "react";
import { useHub } from "../shell/context";
import { startRefresh } from "../shell/Refresh";
import { postJSON } from "../ui/api";
import { Missing, Pill, Tag } from "../ui/components";
import { num, pct, pnl0, signClass } from "../ui/fmt";
import { FillLine } from "../ui/fill";
import { useSend } from "../tabs/index/send";
import { combosFor } from "../tabs/index/stage";
import { useGet, type J } from "../tabs/market/data";
import { TicketPlan } from "../tabs/plan/Draft";
import type { TradeGraph } from "../tabs/risk/trades/data";
import { useToday, type Q } from "../tabs/today/ctx";
import { orderText } from "../tabs/today/New";
import { inTws, openingTicket, ticketAt } from "../tabs/today/list";
import { Head, LegTable, Prices, short, Skip, Tabs } from "./bits";
import { interp } from "./logic";
import { Checks, OrderBox, Send } from "./Order";
import { Payoff } from "./Payoff";

type Tab = "pic" | "rules" | "chart" | "plan" | "legs";
const STATE: Record<string, { tone: "g" | "a" | "r" | "n"; word: string }> = { pass: { tone: "g", word: "Passes" }, wait: { tone: "a", word: "Wait" }, fail: { tone: "r", word: "Fails a rule" }, watch: { tone: "n", word: "Watch only" }, none: { tone: "n", word: "None today" } };
const exp = (e: string) => short(iso(e)) || e.replace(/ \d\d\b/g, "");
const iso = (e: string) => (/^\d{8}$/.test(e) ? `${e.slice(0, 4)}-${e.slice(4, 6)}-${e.slice(6)}` : e);

export function NewTrade({ q, id, entries }: { q: Q; id: string; entries: J[] }) {
  const { account, shell } = useHub(), c: J = ((q.data?.cards ?? []) as J[]).find((x) => x.id === id);
  if (!q.data || !c?.row) return <><section className="panel dk-pic"><p className="muted"><Missing why={q.err ?? c?.why ?? "loading"} /> {!q.data ? q.err ?? "Scoring every structure…" : c ? `${c.label}: ${c.why}` : "This strategy has no trade today."}</p></section><section className="panel dk-act" /></>;
  const first = (shell?.accounts ?? []).find((a) => a !== "All") ?? "";
  return <One key={`${c.id}${c.row.id}`} c={c} account={account === "All" ? null : account} first={first} logged={entries.find((e) => e.key === c.row.id)} />;
}

function One({ c, account, first, logged }: { c: J; account: string | null; first: string; logged?: J }) {
  const r = c.row, { changed, goNext, next, tickets, go } = useToday(), { shell, setAccount } = useHub(), [tab, setTab] = useState<Tab>("pic"), [skip, setSkip] = useState(false), [err, setErr] = useState<string | null>(null), [sending, setSending] = useState(false), [planOpen, setPlanOpen] = useState(true);
  const t = useGet(`/api/index/board/graph?id=${encodeURIComponent(r.id)}`), g = t.data as TradeGraph | null, ready = g?.status === "ok" && !!g.steps?.length;
  const combos = useMemo(() => combosFor(r.family, r.kind, r.legs), [r.id, r.legs]);   // eslint-disable-line react-hooks/exhaustive-deps
  const name = `${r.kind} ${r.sym} ${r.strikes}`, s = useSend({ combos, symbol: r.sym, account: account ?? "All", strategy: r.family, name, maxLoss: r.max_loss });
  const w = STATE[c.state] ?? STATE.none, gates: J[] = r.gates ?? [], asked = gates.filter((x) => !x.only_warns), passed = asked.filter((x) => x.ok === true).length, tk: J | null = account ? openingTicket(tickets, r, account) : null;
  const best = ready ? Math.max(...g!.expiry) : null, falls = ready ? interp(g!.levels, g!.expiry, g!.spot * 0.93) : null, old = r.stale || r.price_source !== "LIVE";
  const log = (note: string) => postJSON("/api/session/log", { kind: "entry", key: r.id, label: `${c.label.includes(r.sym) ? c.label : `${c.label} · ${r.sym}`} ${r.expiry} ${r.strikes}`, status: "passed", note, account, data: { text: orderText(r, account ?? first), ticket: name, cost: r.cost, max_loss: r.max_loss, pop: r.pop, score: r.score, state: c.state, why: c.why } })
    .then(() => { setErr(null); setSkip(false); changed(); goNext(); }).catch((e) => setErr(e.message));
  const tile = (l: string, v: string | null, why: string, tip: string, cls = "") => <div title={tip}><span>{l}</span><b className={`num ${cls}`}>{v ?? <Missing why={why} />}</b></div>;
  const lots = s.lots, wt = tk && inTws(tk);
  return (
    <>
      <section className="panel dk-pic" aria-label={c.label}>
        <Head label={`${r.sym} ${c.label.replace(new RegExp(`\\b${r.sym}\\b\\s*(·\\s*)?`), "").trim()}`} sub={<>{exp(r.expiry)} · {r.dte} days · {r.strikes} · {old ? <span className="wa" title={r.stale_why ?? ""}>{r.price_source === "STALE" ? "old quotes" : r.price_source === "LIVE" ? r.stale_short ?? "old quotes" : "model prices"}</span> : "live quotes"}</>}
          right={<div className="r"><b className="num">{r.stale ? "—" : r.score}</b><span className="muted">score <Tag kind="heuristic" /></span></div>} />
        <Tabs value={tab} onChange={setTab} items={[{ id: "pic", label: "Picture" }, { id: "rules", label: `Rules ${passed} of ${asked.length}` }, { id: "chart", label: "Price chart" }, { id: "plan", label: "Plan" }, { id: "legs", label: "Legs" }]} />
        {tab === "pic" && (ready ? <Payoff id={r.id} levels={g!.levels} spot={g!.spot} steps={g!.steps!} view={g!.view} now={null} /> : <p className={`dk-fill ${t.err ? "wa" : "muted"}`}>{t.err ?? (g ? g.why : "Drawing the trade…")}</p>)}
        {tab === "pic" && <div className="dk-four">{tile("Chance it ends in profit", r.pop != null ? pct(100 * r.pop, false, 0) : null, "no volatility", "From the model's own spread of prices at expiry")}{tile("A day passing", pnl0(r.theta), "not priced", "Theta for one lot", signClass(r.theta))}{tile(r.cost < 0 ? "You get" : "You pay", r.cost == null ? null : `$${num(Math.abs(r.cost))}`, "a leg has no price", "For one lot, at the middle of bid and ask")}{tile("Rules passed", `${passed} of ${asked.length}`, "", c.why ?? "", passed === asked.length ? "up" : "wa")}</div>}
        {tab === "rules" && <div className="dk-fill dk-gates">{gates.map((x, i) => <div key={i}><b className={x.ok === true ? "up" : x.ok === false ? "dn" : x.warn ? "wa" : "muted"}>{x.ok === true ? "✓" : x.ok === false ? "✕" : x.warn ? "!" : "?"}</b><span><b>{x.name}</b> <span className="muted">{x.rule}</span></span><em className="num">{typeof x.value === "number" ? num(x.value, 2) : x.ok == null && !x.warn ? "no data" : ""}</em></div>)}{!gates.length && <p className="muted">No rule applies to this structure.</p>}<p className="note">The rules are backtested; the score is a rule of thumb.</p></div>}
        {tab === "chart" && <Prices symbol={r.sym} />}
        {tab === "plan" && <div className="dk-fill dk-page"><TicketPlan body={{ source: "index", symbol: r.sym, account: account ?? first, strategy: r.family, quantity: lots, max_loss: r.max_loss, combos }} own={s.plan.own} why={s.plan.why} put={(own, why) => s.setPlan({ own, why })} open={planOpen} setOpen={(o) => { setPlanOpen(true); if (!o) setTab("pic"); }} /></div>}
        {tab === "legs" && <div className="dk-fill"><LegTable legs={r.legs} /><FillLine f={r.nat} midMaxLoss={r.max_loss} /></div>}
      </section>
      <section className="panel dk-act" aria-label="The order">
        <div className="dk-why"><Pill tone={w.tone}>{w.word}</Pill><b>{c.state === "pass" ? `${c.size ?? "Open"} today` : c.label}</b></div>
        <p className={`dk-say ${c.state === "pass" ? "muted" : "wa"}`} title={c.why}>{c.why}</p>
        {c.warn && <p className="wa dk-flag" title={c.warn}>Wait after a scare? {c.warn}</p>}
        <div className="dk-four two">{tile("Best", best != null ? pnl0(best * lots) : null, "not priced", "The most it makes at its first expiry", "up")}{tile("If it falls 7%", falls != null ? pnl0(falls * lots) : null, "not priced", "Its result at expiry with the index 7% lower", signClass(falls))}{tile("Ties up", r.max_loss != null ? `$${num(Math.abs(r.max_loss) * lots)}` : null, "no worst case", "The most it can lose, about what it holds back")}{tile("Ends", exp(r.expiry), "", "Its first expiry. The Plan tab says when to be out")}</div>
        {!account ? <div className="dk-mid"><b>Which account?</b><div className="dk-pickacct">{(shell?.accounts ?? []).filter((a) => a !== "All").map((a) => <button key={a} className="btn" onClick={() => setAccount(a)}>{a}</button>)}</div></div>
          : tk && !sending ? <div className="dk-mid"><div className="dk-box"><div className="h"><b>{tk.status === "new" ? "Made, not sent yet" : tk.status !== "staged" ? "Going to TWS…" : wt?.id === "filled" ? "Filled" : wt?.id === "working" ? "Working in TWS" : "In TWS: press Transmit there"}</b></div><p className="muted">Ticket #{tk.id}, {account}.</p></div><button className={tk.status === "new" ? "go wide" : "btn wide"} onClick={() => go(ticketAt(tk.id))}>Open this order</button></div>
            : <><OrderBox s={s} combos={combos} sizes /><Checks s={s} />
              <Send s={s} symbol={r.sym} against={c.state === "pass" ? null : c.why ?? w.word} demo={r.demo} onBusy={setSending} onSent={changed} refresh={() => void startRefresh({ steps: ["index_chain", ...(["fly", "put_bwb"].includes(r.family) ? ["fly_chains"] : [])], account })} /></>}
        <div className="dk-foot">
          {err && <p className="dn">{err}</p>}
          {logged?.status === "passed" ? <p className="muted">Not today{logged.note ? `: “${logged.note}”` : ""}</p> : !tk && <Skip label="Not today" open={skip} setOpen={setSkip} put={log} />}
          <p className="note">{tk ? (next ? <button className="link" onClick={goNext}>Next: {next.label}</button> : "Nothing is left on the list") : "Nothing is sent. You press Transmit in TWS."}</p>
        </div>
      </section>
    </>
  );
}

/** Every strategy's best trade today, for "nothing passes" and "others don't pass". */
export function NewList({ q }: { q: Q }) {
  const { go } = useToday(), cards: J[] = q.data?.cards ?? [], rank = (c: J) => ["pass", "wait", "fail", "watch", "none"].indexOf(c.state);
  return (
    <section className="panel dk-pic wide"><div className="dk-head"><div><h2><b>New trades</b></h2><span className="muted">{q.data?.verdict?.why ?? q.err ?? "Scoring every structure…"}</span></div></div>
      <div className="dk-cards">{[...cards].sort((a, b) => rank(a) - rank(b)).slice(0, 12).map((c) => { const w = STATE[c.state] ?? STATE.none, r = c.row; return (
        <button key={c.id} disabled={!r} onClick={() => go(`today/new?c=${encodeURIComponent(c.id)}`)}><span className="h"><b>{c.label}</b><Pill tone={w.tone}>{w.word}</Pill></span><span className="muted clip1">{r ? `${exp(r.expiry)} · ${r.strikes}` : "no candidate"}</span><span className={`w ${c.state === "fail" ? "dn" : c.state === "wait" ? "wa" : "muted"}`} title={c.why}>{c.why}</span></button>); })}</div>
      <p className="note"><a className="dk-a" href="#index/board">Every structure, with its score</a></p></section>
  );
}
