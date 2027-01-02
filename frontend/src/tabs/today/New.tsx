// Today › new trades: one best structure per strategy (Index board rows), marked pass / wait / fail with the reason. The
// overview shows them all; a passing one is a task of its own with its risk graph (five T+ lines), its gates and numbers.
// Send to Stage makes a ticket; with staging off, "Add to today's orders" keeps its TWS text for Finish the day.
import { useMemo, useState } from "react";
import { postJSON } from "../../ui/api";
import { Dot, Missing, Pill, Tag } from "../../ui/components";
import type { Tone } from "../../ui/components";
import { num, pct } from "../../ui/fmt";
import { go } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useGet, type J } from "../market/data";
import type { TradeGraph as TG } from "../risk/trades/data";
import { Graph } from "../risk/trades/TradeGraph";
import { FillLine } from "../../ui/fill";
import { SendToStage } from "../index/send";
import { combosFor } from "../index/stage";
import { ageMin, ageWords, rowWord } from "../../shell/line";
import { useLine } from "../../shell/useLine";
import { Foot, useToday, type Q } from "./ctx";
import { entryKey, entryLog, inTws, newAt, openingTicket, ticketAt } from "./list";

const STATE: Record<string, { tone: Tone; label: string }> = {
  pass: { tone: "g", label: "PASS" }, wait: { tone: "a", label: "WAIT" }, fail: { tone: "r", label: "FAIL" }, none: { tone: "n", label: "NONE" }, watch: { tone: "n", label: "WATCH ONLY" } };
const ORDER: Record<string, number> = { pass: 0, wait: 1, fail: 2, watch: 3, none: 4 };
const usd0 = (x: number | null | undefined) => (x == null || !Number.isFinite(x) ? "—" : `$${num(Math.abs(x), 0)}`);
const MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
const exp = (e: string) => (e && e.length >= 8 ? `${MON[+e.slice(4, 6) - 1]}${e.slice(6, 8)}'${e.slice(2, 4)}` : e);

/** Plain TWS text for a new structure: legs, net at mid (+ debit / − credit) and the account. Read-only. */
export function orderText(row: J, account: string): string {
  const legs: J[] = row.legs ?? [];
  const net = legs.every((l) => l.mid != null) ? legs.reduce((s, l) => s + l.qty * l.mid, 0) : null;
  const ls = legs.map((l) => `${l.qty > 0 ? "+" : "−"}${Math.abs(l.qty)} ${exp(l.expiry)} ${num(l.strike)}${l.right}`).join("  ");
  return `${row.sym} combo · ${ls}\nLMT ${net == null ? "(set: a leg has no mid)" : `${num(Math.abs(net), 2)} ${net >= 0 ? "debit" : "credit"}`} · DAY · ${account}`;
}

/** How old the quotes under this structure are, on the card itself: SPX or RUT chain, or the FLY chain. */
function Stamp({ r }: { r: J }) {
  const { line, now } = useLine();
  const id = ["fly", "put_bwb", "cal"].includes(r.family) && line?.rows.some((x) => x.id === "fly" && x.state !== "missing") && r.source === "live" && r.family !== "cal" ? "fly" : String(r.sym).toLowerCase() === "rut" ? "rut" : "spx";
  const row = line?.rows.find((x) => x.id === id), own = r.chain_ts ? ageMin(r.chain_ts, now) : null;
  const max = line?.quote_max_min ?? 30, old = own != null && line?.live ? own > max : row ? row.state !== "ok" : r.stale;
  const none = !r.chain_ts && r.source !== "live";   // priced from a model: there is no quote to be old
  if (none) return <span className="stamp wa" title={r.stale_why ?? r.stale_short}>⚠ no quotes</span>;
  const text = own != null && line?.live ? ageWords(own) : row && line ? rowWord(row, line, now) : "age unknown";
  return <span className={`stamp ${old || r.stale ? "wa" : "up"}`} title={r.stale_why ?? `Quotes read ${r.chain_ts ? `${String(r.chain_ts).slice(11, 16)} ET` : "at an unknown time"}. They count as current for ${max} minutes.`}>{old || r.stale ? "⚠" : "●"} quotes {text}</span>;
}

const Wait = ({ q }: { q: Q }) => <div className="td-body" style={{ gridTemplateRows: "minmax(0, 1fr) auto" }}><div className="panel"><Missing why={q.err ?? "loading"} /> {q.err ?? "Scoring every structure (the first load after new quotes takes a few seconds)…"}</div><Foot /></div>;

/** The overview: every strategy's best structure today, the ones that pass first. */
export function New({ q, entries }: { q: Q; entries: J[] }) {
  const { go: open } = useToday(), { account } = useHub();
  const d: J = q.data;
  const cards: J[] = useMemo(() => [...(d?.cards ?? [])].sort((a, b) => ORDER[a.state] - ORDER[b.state]), [d]);
  if (!d) return <Wait q={q} />;
  const v = d.verdict, cols = cards.length > 4 ? 3 : 2;
  return (
    <div className="td-body" style={{ gridTemplateRows: "auto minmax(0, 1fr) auto" }}>
      <div className="panel" style={{ display: "flex", gap: 18, alignItems: "center", fontSize: 12.5, padding: "8px 12px" }}>
        <span><span className="muted">Today</span> <b className={v?.state === "go" ? "up" : "wa"}>{v?.label ?? "—"}</b></span>
        <span className="muted clip1" style={{ flex: 1 }} title={[v?.why, d.why_not_bwb].filter(Boolean).join("\n")}>{v?.why}{d.why_not_bwb ? ` · ${d.why_not_bwb}` : ""}</span>
        <span className="muted" style={{ whiteSpace: "nowrap" }}>Score <Tag kind="heuristic" /> · gates backtested · <a onClick={() => go("index", "board")}>Every structure →</a></span>
      </div>
      {d.status !== "ok" ? <div className="panel"><Missing why={d.why} /> {d.why}</div>
        : <div className="new-grid" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gridTemplateRows: `repeat(${Math.max(2, Math.ceil(cards.length / cols))}, minmax(0, 1fr))` }}>
          {cards.map((c) => <Card key={c.id} c={c} sel={false} onClick={() => open(newAt(c.id))} logged={c.row ? entryLog(entries, c.row.id, account) : undefined} />)}
        </div>}
      <Foot />
    </div>
  );
}

/** One structure as a task (`id`: its card). */
export function Entry({ q, id, entries }: { q: Q; id: string; entries: J[] }) {
  const { account, shell } = useHub();
  const { go: open } = useToday();
  if (!q.data) return <Wait q={q} />;
  const c = ((q.data.cards ?? []) as J[]).find((x) => x.id === id);
  if (!c?.row) return <div className="td-body" style={{ gridTemplateRows: "minmax(0, 1fr) auto" }}><div className="panel"><Missing why={c?.why ?? "no candidate"} /> {c ? `${c.label}: ${c.why}` : "This strategy has no structure today."} <a onClick={() => open("today/new")}>All new trades →</a></div><Foot /></div>;
  return <Detail key={c.id} c={c} account={account} staging={!!shell?.staging_enabled} logged={entryLog(entries, c.row.id, account)} />;
}

function Card({ c, sel, onClick, logged }: { c: J; sel: boolean; onClick: () => void; logged: J | undefined }) {
  const r = c.row;
  const s = STATE[c.state];
  return (
    <button className={`panel sx-card ${sel ? "sel" : ""} ${c.state === "pass" ? "" : "off"}`} onClick={onClick}>
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <Pill tone={s.tone}>{s.label}</Pill><span className="fam">{c.label}</span>
        {logged && <Pill tone={logged.status === "passed" ? "n" : "b"}>{logged.status === "passed" ? "not today" : "in orders"}</Pill>}
        {r && <Stamp r={r} />}
        <span className={`sc ${c.state === "pass" ? "up" : "muted"}`}>{r && !r.stale ? r.score : "—"}</span>
      </div>
      <div className="str">{r ? `${r.sym} ${r.expiry} · ${r.strikes} · ${r.dte} DTE` : "no candidate"}</div>
      <div className={`gate ${c.state === "fail" ? "dn" : c.state === "wait" ? "wa" : ""}`} title={c.why}>{c.why}{c.size && c.state === "pass" ? ` · ${c.size}` : ""}</div>
      {c.warn && <div className={`gate ${c.warn_tone === "r" ? "red" : "amber"}`} title={c.warn}>! {c.warn}</div>}
      {r && <Shape legs={r.legs} on={c.state === "pass"} />}
      <div className="nums">
        <div><b>{r && r.cost < 0 ? "Credit" : "Debit"}</b>{r ? usd0(r.cost) : "—"}</div>
        <div><b>Max risk</b>{r ? usd0(r.max_loss) : "—"}</div>
        <div><b>POP</b>{r?.pop != null ? pct(100 * r.pop, false, 0) : "—"}</div>
        <div><b>Θ / day</b>{r?.theta != null ? `$${num(r.theta, 0)}` : "—"}</div>
      </div>
    </button>
  );
}

/** The expiry payoff of the first expiry's legs: enough to tell a tent from a calendar at a glance. */
function Shape({ legs, on }: { legs: J[]; on: boolean }) {
  if (!legs?.length) return <div style={{ flex: 1 }} />;
  const ks = legs.map((l) => l.strike as number);
  const lo = Math.min(...ks) * 0.97, hi = Math.max(...ks) * 1.03;
  const xs = Array.from({ length: 40 }, (_, i) => lo + ((hi - lo) * i) / 39);
  const first = legs.map((l) => l.expiry).sort()[0];
  const ys = xs.map((S) => legs.filter((l) => l.expiry === first).reduce((a, l) => a + l.qty * Math.max(0, l.right === "P" ? l.strike - S : S - l.strike), 0));
  const mn = Math.min(...ys), mx = Math.max(...ys), span = mx - mn || 1;
  const d = ys.map((y, i) => `${i ? "L" : "M"}${(i * 200) / 39},${46 - ((y - mn) / span) * 42}`).join(" ");
  return <svg viewBox="0 0 200 48" preserveAspectRatio="none" style={{ flex: "1 1 0", width: "100%", minHeight: 12 }} aria-hidden="true">
    <path d={`${d} L200,48 L0,48 Z`} fill={on ? "var(--blue)" : "var(--muted)"} opacity={0.1} />
    <path d={d} fill="none" stroke={on ? "var(--blue)" : "var(--muted)"} strokeWidth={1.6} vectorEffect="non-scaling-stroke" /></svg>;
}

const rank = (x: J) => (x.ok === false ? 0 : x.ok === true ? 3 : x.warn ? 1 : 2);

function Detail({ c, account, staging, logged }: { c: J; account: string; staging: boolean; logged: J | undefined }) {
  const { openDrawer } = useHub();
  const { goNext, changed, tickets, go: open } = useToday();
  const r = c.row;
  const g = useGet(`/api/index/board/graph?id=${encodeURIComponent(r.id)}`);
  const [msg, setMsg] = useState<string | null>(null);
  const gates: J[] = [...(r.gates ?? [])].sort((a: J, b: J) => rank(a) - rank(b));   // what stops the trade comes first
  const passed = gates.filter((x) => x.ok === true).length, asked = gates.filter((x) => !x.only_warns).length;   // a warning is not a gate to pass
  const t = g.data as TG | null;
  const one = account === "All" ? null : account, s = STATE[c.state], ok = c.state === "pass" && !!one;
  const tk = one ? openingTicket(tickets, r, one) : null, ticketName = `${r.kind} ${r.sym} ${r.strikes}`;
  const inOrders = logged && logged.status !== "passed" && logged.status !== "dropped";
  const why = !one ? "Pick one account in the top bar" : c.state !== "pass" ? c.why : undefined;
  const log = (status: "to_place" | "passed" | "dropped") => postJSON("/api/session/log", { kind: "entry", key: entryKey(r.id, one), label: `${c.label.includes(r.sym) ? c.label : `${c.label} · ${r.sym}`} ${r.expiry} ${r.strikes}`, status, account: one,
    data: { text: orderText(r, one ?? "pick an account"), ticket: ticketName, cost: r.cost, max_loss: r.max_loss, pop: r.pop, score: r.score, state: c.state, why: c.why } })
    .then(() => { setMsg(null); changed(); if (status !== "dropped") goNext(); }).catch((e) => setMsg(e.message));
  const send = () => openDrawer({ title: "Send to Stage", sub: `${c.label} · ${one}`, body:
    <SendToStage bare combos={combosFor(r.family, r.kind, r.legs)} symbol={r.sym} account={one ?? ""} strategy={r.family} name={ticketName} maxLoss={r.max_loss} /> });
  const num1 = (l: string, v: string, tip?: string) => <div title={tip}><b>{l}</b>{v}</div>;
  return (
    <div className="td-body td-work">
      <div className="panel" style={{ gridColumn: "1 / -1", display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap", rowGap: 4 }}>
        <span style={{ fontSize: 17, fontWeight: 700 }}>{c.label}</span>
        <span className="muted">{r.sym} {r.expiry} · {r.strikes} · {r.dte} DTE · {r.price_source === "LIVE" ? "live quotes" : r.price_source === "STALE" ? "old quotes" : "model prices"} · 1 lot</span>
        <span style={{ flex: 1 }} />
        <Stamp r={r} />
        <span className="muted">score <b style={{ color: "var(--text)" }}>{r.stale ? "—" : r.score}</b> <Tag kind="heuristic" /></span>
        <Pill tone={s.tone}><span style={{ fontSize: 13 }}>{s.label}{c.size && c.state === "pass" ? ` · ${String(c.size).toUpperCase()}` : ""}</span></Pill>
        {c.state !== "pass" && <div className={c.state === "fail" ? "dn" : c.state === "watch" ? "muted" : "wa"} style={{ flexBasis: "100%" }}>{c.why}</div>}
        {c.warn && <div className={c.warn_tone === "r" ? "dn" : "wa"} style={{ flexBasis: "100%" }}>{c.warn} It only warns.</div>}
      </div>
      <div className="panel" style={{ display: "flex", flexDirection: "column", minHeight: 0, overflow: "hidden" }}>
        {t ? (t.status === "ok" ? <Graph t={t} compact fill /> : <p className="muted"><Missing why={(t as J).why} /> {(t as J).why}</p>) : <p className="muted">{g.err ?? "Loading the risk graph…"}</p>}
      </div>
      <div className="td-side" style={{ display: "flex", flexDirection: "column", gap: 10, minHeight: 0, overflow: "hidden" }}>
        <div className="panel"><div className="sx-pt">
          {num1(r.cost < 0 ? "Credit" : "Debit", usd0(r.cost))}{num1("Max risk", usd0(r.max_loss))}{num1("Chance of profit", r.pop != null ? pct(100 * r.pop, false, 0) ?? "—" : "—", "From the model's own distribution, at expiry")}{num1("Θ / day", r.theta != null ? `$${num(r.theta, 0)}` : "—")}
        </div></div>
        <FillLine f={r.nat} midMaxLoss={r.max_loss} />
        <div className="panel" style={{ flex: 1, minHeight: 0, overflow: "hidden" }}>
          <div className="ph"><h3>Gates</h3><span className={passed === asked ? "up" : "wa"}>{passed} of {asked}</span></div>
          <div style={{ display: "grid", gap: 5, fontSize: 12.5, alignContent: "start" }}>
            {gates.map((x, k) => (
              <div key={k} title={x.rule ?? ""} style={{ display: "grid", gridTemplateColumns: "auto minmax(0, 1fr) auto", gap: 6, alignItems: "baseline" }}>
                <Dot tone={x.ok === true ? "g" : x.ok === false || (x.warn && x.red) ? "r" : x.warn ? "a" : "n"} />
                <span className="clip1"><b>{x.name}</b>{x.rule && <span className="muted"> · {x.rule}</span>}</span>
                <span className="num">{typeof x.value === "number" ? num(x.value, 2) : x.ok == null && !x.warn ? "no data" : ""}</span>
              </div>))}
            {!gates.length && <span className="muted">No gates apply to this structure.</span>}
          </div>
        </div>
      </div>
      <div style={{ gridColumn: "1 / -1" }}><Foot>
        {tk ? <button className="go grn" onClick={() => open(ticketAt(tk.id))}>Ticket #{tk.id} is on Stage: {tk.status === "new" ? "confirm it" : inTws(tk)?.text ?? tk.status} →</button>
          : staging && <button className="go grn" disabled={!ok} title={why} onClick={send}>Send to Stage…</button>}
        {!tk && (inOrders ? <button className="btn" onClick={() => log("dropped")}>✓ In today's orders: take it out</button>
          : <button className={staging ? "btn" : "go grn"} disabled={!ok} title={why ?? "Keeps the TWS text under Finish the day"} onClick={() => log("to_place")}>{staging ? "I place it by hand" : "Add to today's orders"}</button>)}
        {!tk && !inOrders && <button className="btn" onClick={() => log("passed")}>Not today</button>}
        <button className="link" onClick={() => open("today/new")}>All new trades</button>
        {why && <span className="wa clip1" style={{ fontSize: 12 }} title={why}>{!one ? why : ""}</span>}
        {msg && <span className="dn" style={{ fontSize: 12 }}>{msg}</span>}
      </Foot></div>
    </div>
  );
}
