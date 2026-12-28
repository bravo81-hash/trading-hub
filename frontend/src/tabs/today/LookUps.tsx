// Look-ups for the last hour: they open beside the task, so looking something up never costs him his place.
import { useHub } from "../../shell/context";
import { Banner, Missing, Pill } from "../../ui/components";
import { money, num, pct, pnl } from "../../ui/fmt";
import { go } from "../../ui/route";
import { HeadsUpPanel } from "../desk/heads";
import { Rules } from "../desk/rules";
import { BigMoveDetail, ReadinessDetail } from "../market/Strip";
import { useGet, type J } from "../market/data";
import { PlanCheck } from "./PlanCheck";

export function LookUps() {
  const { openDrawer, account } = useHub();
  const x = [
    { l: "Market", t: "The readings behind today's size, and the big-move warnings", f: () => openDrawer({ title: "Market readings", sub: "what today's sizes come from", body: <Market /> }) },
    { l: "Events", t: "Releases and earnings in the next days, stress signals", f: () => openDrawer({ title: "Events and stress", body: <HeadsUpPanel /> }) },
    { l: "Limits", t: "How much room is left in this account", f: () => openDrawer({ title: "Limits", sub: account, body: <Limits /> }) },
    { l: "Rules", t: "The rule book", f: () => openDrawer({ wide: true, title: "Rules", sub: "the rule book, stock rules and exits", body: <Rules /> }) },
    { l: "Check a plan", t: "Paste a plan from the Desk study page; the hub checks it with its own rules", f: () => openDrawer({ title: "Check a Desk plan", sub: "read-only, the hub wins", body: <PlanCheck account={account} /> }) },
  ];
  return <div className="td-look"><span className="muted">Look up</span>{x.map((b) => <button key={b.l} className="chip clickable" title={b.t} onClick={b.f}>{b.l}</button>)}</div>;
}

function Market() {
  const rd = useGet("/api/market/readiness"), reg = useGet("/api/market/regime");
  return (
    <div style={{ display: "grid", gap: 12 }}>
      {rd.data ? <ReadinessDetail r={rd.data} /> : <span className="muted"><Missing why={rd.err ?? "loading"} /> {rd.err ?? "Loading the readings…"}</span>}
      <h3>Big-move warnings</h3>
      {reg.data?.big_move ? <BigMoveDetail b={reg.data.big_move} /> : <span className="muted"><Missing why={reg.err ?? "loading"} /> {reg.err ?? "Loading…"}</span>}
      <a onClick={() => go("market", "spy")}>All market pages →</a>
    </div>
  );
}

/** Each account's room, in the words of the Limits page; no reading is never "inside". */
function Limits() {
  const { account } = useHub();
  const q = useGet("/api/risk/limits"), d: J = q.data;
  if (!d) return <span className="muted"><Missing why={q.err ?? "loading"} /> {q.err ?? "Loading the limits…"}</span>;
  if (d.status !== "ok") return <span className="muted"><Missing why={d.why ?? "not checked"} /> {d.why ?? "The limits can't be checked yet."}</span>;
  const accts = (d.accounts as J[]).filter((a) => account === "All" || a.label === account);
  const line = (l: string, v: string | null, lim: string | null, over: boolean | null) => (
    <div className="sx-row" key={l}><b>{l}</b><span className="num"><span className={over ? "dn" : ""}>{v ?? <Missing why="not priced" />}</span> <span className="muted">{lim ? `of ${lim}` : "no limit set"}</span></span></div>);
  return (
    <div style={{ display: "grid", gap: 14 }}>
      {!accts.length && <span className="muted">No priced trade in {account}, so no limit was checked.</span>}
      {accts.map((a) => (
        <div key={a.label} style={{ display: "grid", gap: 6 }}>
          <div className="ph" style={{ marginBottom: 0 }}><h3>{a.label}</h3>{a.over ? <Pill tone="r">over a limit</Pill> : !a.checked ? <Pill tone="n">not checked</Pill> : a.alerts.length ? <Pill tone="a">{a.alerts.length} alert{a.alerts.length > 1 ? "s" : ""}</Pill> : <Pill tone="g">inside</Pill>}</div>
          {!a.checked && <Banner tone="a" title={`Can't be checked: ${a.reason ?? "no data"}`}>Missing is not a pass.</Banner>}
          {(a.alerts as string[]).map((t) => <Banner key={t} tone={a.stops?.includes(t) ? "r" : "a"} title={t} />)}
          {a.stress && line(`${num(a.stress.move, 0)}% ${a.stress.side ?? "move"} in a day${a.stress.guessed ? " (estimate)" : ""}`, pct(a.stress.pct), pct(a.stress.limit), a.stress.limit != null && a.stress.pct > a.stress.limit)}
          {a.crash && line("10% crash or jump", pct(a.crash.pct), pct(a.crash.limit), a.crash.limit != null && a.crash.pct > a.crash.limit)}
          {a.one && line("Largest trade, if it goes badly", pct(a.one.largest), pct(a.one.limit), a.one.over?.length > 0)}
          {(a.caps as J[]).filter((c) => c.cap != null).map((c) => line(c.key === "total" ? "All strategies, worst case" : `${c.key}, worst case`, pct(c.pct), pct(c.cap), c.over))}
          {a.a14 && a.a14.lim != null && line("Largest A14, worst at expiry", pct(a.a14.largest), pct(a.a14.lim), a.a14.over?.length > 0)}
          <div className="note">Net value {money(a.nav_usd) ?? "not read"}{a.stress ? ` · down day ${pnl(a.stress.down) ?? "—"}, up day ${pnl(a.stress.up) ?? "—"}` : ""}</div>
        </div>))}
      <a onClick={() => go("risk", "limits")}>Limits page →</a>
    </div>
  );
}
