// Session step 3: one best structure per strategy (Index board rows), marked pass / wait / fail with the reason. The
// chosen card shows its risk graph (five T+ lines), its gates and the numbers; "Add to today's orders" puts its TWS
// text on step 4, "Send to Stage" (only once staging is on) makes a Stage ticket as Index does.
import { useEffect, useMemo, useState } from "react";
import { postJSON } from "../../ui/api";
import { Dot, ITabs, Missing, Pill, Tag } from "../../ui/components";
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
import { acctQ, next, useStepKeys } from "./common";
import { PlanCheck } from "./PlanCheck";

const STATE: Record<string, { tone: Tone; label: string }> = {
  pass: { tone: "g", label: "PASS" }, wait: { tone: "a", label: "WAIT" }, fail: { tone: "r", label: "FAIL" }, none: { tone: "n", label: "NONE" } };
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

export function Enter({ onLogged, entries }: { onLogged: () => void; entries: J[] }) {
  const { account, shell, openDrawer } = useHub();
  const q = useGet(`/api/session/enter${acctQ(account)}`);
  const d: J = q.data;
  const cards: J[] = useMemo(() => d?.cards ?? [], [d]);
  const [sel, setSel] = useState<string | null>(null);
  useEffect(() => { if (cards.length && !cards.some((c) => c.id === sel)) setSel((cards.find((c) => c.state === "pass") ?? cards.find((c) => c.row) ?? cards[0]).id); }, [cards]);
  const cur = cards.find((c) => c.id === sel) ?? null;
  const i = cards.findIndex((c) => c.id === sel);
  useStepKeys({ j: () => cards.length && setSel(cards[(i + 1) % cards.length].id), k: () => cards.length && setSel(cards[(i - 1 + cards.length) % cards.length].id), Enter: () => next("enter") }, [cards, i]);
  if (!d) return <div className="panel"><Missing why={q.err ?? "loading"} /> {q.err ?? "Scoring every structure (the first load after a chain fetch takes a few seconds)…"}</div>;
  const logged = Object.fromEntries(entries.map((e: J) => [e.key, e]));
  const v = d.verdict;
  return (
    <div className="sx-body" style={{ gridTemplateColumns: "minmax(0, 1fr) 460px", gridTemplateRows: "auto minmax(0, 1fr)" }}>
      <div className="panel" style={{ gridColumn: "1 / 3", display: "flex", gap: 18, alignItems: "center", fontSize: 12.5, padding: "8px 12px" }}>
        <span><span className="muted">Today</span> <b className={v?.state === "go" ? "up" : "wa"}>{v?.label ?? "—"}</b></span>
        <span><span className="muted">Chain</span> <b>{d.chain_ts ? `${String(d.chain_ts).slice(11, 16)} ET` : "not fetched"}</b>{d.context?.chain_behind && <span className="wa"> · {d.context.chain_behind_why}</span>}</span>
        {d.why_not_bwb && <span className="muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", minWidth: 0, flex: 1 }} title={d.why_not_bwb}>{d.why_not_bwb}</span>}
        <BounceChip />
        <span style={{ marginLeft: "auto" }} className="muted"><a title="Paste a plan copied from the desk study page; the hub checks it with its own rules" onClick={() => openDrawer({ title: "Check a desk-page plan", sub: "read-only · the hub wins", body: <PlanCheck account={account} /> })}>Check a desk plan</a> · Score <Tag kind="heuristic" /> · gates backtested · <a onClick={() => go("index")}>Index →</a></span>
      </div>
      {d.status !== "ok" ? <div className="panel" style={{ gridColumn: "1 / 3" }}><Missing why={d.why} /> {d.why} <a onClick={() => go("index")}>Fetch chains on Index →</a></div> : <>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gridTemplateRows: `repeat(${Math.max(2, Math.ceil(cards.length / 2))}, minmax(0, 1fr))`, gap: 10, minHeight: 0 }}>
          {cards.map((c) => <Card key={c.id} c={c} sel={c.id === sel} onClick={() => setSel(c.id)} logged={c.row ? logged[c.row.id] : undefined} />)}
        </div>
        {cur && <Detail key={cur.id} c={cur} account={account} staging={!!shell?.staging_enabled} logged={cur.row ? logged[cur.row.id] : undefined}
          onLogged={() => { onLogged(); const nx = cards.slice(i + 1).find((x) => x.state === "pass"); if (nx) setSel(nx.id); }}
          openStage={(body) => openDrawer({ title: `Send ${cur.label} to Stage`, body })} />}
      </>}
    </div>
  );
}

/** SPY/QQQ/IWM oversold bounce (Stocks → Bounce): a last-hour decision too, so Enter shows today's entries and exits. */
function BounceChip() {
  const q = useGet("/api/stocks/bounce");
  const d: J = q.data;
  const acts = ((d?.rows ?? []) as J[]).filter((r) => r.action === "enter" || r.action === "exit");
  const text = !d ? "…" : d.status !== "ok" ? "no bars" : acts.length ? acts.map((r) => `${r.ticker} ${r.action}`).join(" · ") : "nothing today";
  return <span title="Triple oversold bounce on SPY/QQQ/IWM: call debit spreads, decided on the forming daily bar">
    <span className="muted">Bounce</span> <a className={acts.some((r) => r.action === "enter") ? "up" : acts.length ? "wa" : ""} onClick={() => go("stocks", "bounce")}>{text}</a></span>;
}

function Card({ c, sel, onClick, logged }: { c: J; sel: boolean; onClick: () => void; logged: J | undefined }) {
  const r = c.row;
  const s = STATE[c.state];
  return (
    <button className={`panel sx-card ${sel ? "sel" : ""} ${c.state === "pass" ? "" : "off"}`} onClick={onClick}>
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <Pill tone={s.tone}>{s.label}</Pill><span className="fam">{c.label}</span>
        {logged && <Pill tone={logged.status === "passed" ? "n" : "b"}>{logged.status === "passed" ? "not today" : "in orders"}</Pill>}
        <span className={`sc ${c.state === "pass" ? "up" : "muted"}`}>{r && !r.stale ? r.score : "—"}</span>
      </div>
      <div className="str">{r ? `${r.sym} ${r.expiry} · ${r.strikes} · ${r.dte} DTE` : "no candidate"}</div>
      <div className={`gate ${c.state === "fail" ? "dn" : c.state === "wait" ? "wa" : ""}`} title={c.why}>{c.why}{c.size && c.state === "pass" ? ` · ${c.size}` : ""}</div>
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

function Detail({ c, account, staging, logged, onLogged, openStage }: { c: J; account: string; staging: boolean; logged: J | undefined; onLogged: () => void; openStage: (b: JSX.Element) => void }) {
  const r = c.row;
  const g = useGet(r ? `/api/index/board/graph?id=${encodeURIComponent(r.id)}` : null);
  const [msg, setMsg] = useState<string | null>(null);
  const [pane, setPane] = useState<"graph" | "gates">("graph");
  const gates: J[] = [...(r?.gates ?? [])].sort((a: J, b: J) => rank(a) - rank(b));   // what stops the trade comes first
  const passed = gates.filter((x) => x.ok === true).length;
  const t = g.data as TG | null;
  const one = account === "All" ? null : account;
  const log = (status: "to_place" | "passed") => r && postJSON("/api/session/log", { kind: "entry", key: r.id, label: `${c.label.includes(r.sym) ? c.label : `${c.label} · ${r.sym}`} ${r.expiry} ${r.strikes}`, status, account: one,
    data: { text: orderText(r, one ?? "pick an account"), cost: r.cost, max_loss: r.max_loss, pop: r.pop, score: r.score, state: c.state, why: c.why } })
    .then(() => { setMsg(null); onLogged(); }).catch((e) => setMsg(e.message));
  if (!r) return <div className="panel"><Missing why={c.why} /> {c.why}</div>;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0 }}>
      <div className="panel" style={{ flex: 1, display: "flex", flexDirection: "column", minHeight: 0, overflow: "hidden" }}>
        <div className="ph" style={{ marginBottom: 2, flexWrap: "nowrap" }}><h3 className="clip1" title={`${c.label} · ${r.sym} ${r.expiry} · ${r.source === "live" ? "live chain" : "model chain"} · 1 lot`}>{r.sym} {r.expiry} <span className="muted" style={{ fontWeight: 400 }}>{r.source === "live" ? "live" : "model"} · 1 lot</span></h3>
          <ITabs items={[{ id: "graph", label: "Risk graph" }, { id: "gates", label: <>Gates <span className={passed === gates.length ? "up" : "wa"}>{passed}/{gates.length}</span></> }]} value={pane} onChange={setPane} /></div>
        {pane === "gates" ? (
          <div style={{ display: "grid", gap: 5, fontSize: 12.5, alignContent: "start" }}>
            {gates.map((x, k) => (
              <div key={k} title={x.rule ?? ""} style={{ display: "grid", gridTemplateColumns: "auto minmax(0, 1fr) auto", gap: 6, alignItems: "baseline" }}>
                <Dot tone={x.ok === true ? "g" : x.ok === false ? "r" : x.warn ? "a" : "n"} />
                <span className="clip1"><b>{x.name}</b>{x.rule && <span className="muted"> · {x.rule}</span>}</span>
                <span className="num">{typeof x.value === "number" ? num(x.value, 2) : x.ok == null && !x.warn ? "no data" : ""}</span>
              </div>))}
            {!gates.length && <span className="muted">No gates apply to this structure.</span>}
          </div>
        ) : t ? (t.status === "ok" ? <Graph t={t} compact fill /> : <p className="muted"><Missing why={(t as J).why} /> {(t as J).why}</p>) : <p className="muted">{g.err ?? "Loading the risk graph…"}</p>}
      </div>
      <FillLine f={r.nat} midMaxLoss={r.max_loss} />
      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <button className="go grn" style={{ flex: 1 }} disabled={c.state !== "pass" || !one} onClick={() => log("to_place")}
          title={!one ? "Pick one account in the top bar" : c.state !== "pass" ? c.why : "Puts the TWS text on step 4"}>{logged && logged.status !== "passed" ? "✓ In today's orders" : c.state !== "pass" ? `Blocked: ${STATE[c.state]?.label ?? c.state}` : !one ? "Pick one account" : "Add to today's orders"}</button>
        {staging && <button className="btn amb" disabled={c.state !== "pass" || !one} onClick={() => openStage(
          <SendToStage combos={combosFor(r.family, r.kind, r.legs)} symbol={r.sym} account={one ?? ""} strategy={r.family} name={`${r.kind} ${r.sym} ${r.strikes}`} />)}>Send to Stage</button>}
        <button className="btn" onClick={() => log("passed")}>Not today</button>
        <button className="go" onClick={() => next("enter")}>Next →</button>
      </div>
      {msg && <span className="dn" style={{ fontSize: 12 }}>{msg}</span>}
    </div>
  );
}
