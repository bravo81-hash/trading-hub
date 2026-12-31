// One strategy at a time: the picture, when to use it, how it goes wrong, its plan and its test. The example is a made-up trade priced by
// the hub's model, run through the same rules a real one gets.
import { useState } from "react";
import { ITabs, Pill } from "../../ui/components";
import { day, num, pct, pnl0 } from "../../ui/fmt";
import { goWith } from "../../ui/route";
import { PlanView } from "../plan/PlanView";
import { Graph } from "../risk/trades/TradeGraph";
import { EdgeBar, Payoff, Wants } from "./draw";
import { edgeScale, strikeMarks, type Line, type Strategy } from "./logic";
import { Differences, PlaybookCard } from "./Playbook";

type Tab = "trade" | "plan" | "test";

export function HowItWorks({ rows, id }: { rows: Strategy[]; id: string | null }) {
  const s = rows.find((r) => r.id === id) ?? rows[0], [tab, setTab] = useState<Tab>("trade");
  return (
    <div className="st fit">
      <nav className="panel st-list" aria-label="Strategies">
        {(["index", "stocks"] as const).map((g) => (
          <div key={g}><h4>{g === "index" ? "Index: SPX, RUT" : "Stocks and ETFs"}</h4>
            {rows.filter((r) => r.group === g).map((r) => (
              <button key={r.id} className={r.id === s.id ? "on" : ""} aria-current={r.id === s.id} onClick={() => goWith("strategy", "how", { id: r.id })} title={`${r.say}\n${r.status_label}`}>
                <Payoff s={r} w={48} h={24} /><span>{r.name}</span><i className={`dot ${r.tone}`} /></button>))}
          </div>))}
      </nav>
      <section className="panel st-main">
        <header className="st-head">
          <div><h3>{s.name} <Pill tone={s.tone}>{s.status_label}</Pill> <Wants w={s.wants} /></h3><p>{s.say}</p></div>
          <div className="st-acts"><button className="btn" onClick={() => goWith("strategy", "plans", { id: s.id })}>Trade plan in dot points</button>{s.start && <TryIt key={s.id} s={s} />}</div>
        </header>
        <ITabs items={[{ id: "trade", label: "The trade" }, { id: "plan", label: "Its plan" }, { id: "test", label: s.playbook && s.playbook.verdict !== "own" ? "Test and video" : "Test" }]} value={tab} onChange={setTab} />
        {tab === "trade" ? <Trade s={s} /> : tab === "plan" ? <div className="st-plan"><PlanView p={s.example.plan} /></div> : <Test s={s} rows={rows.filter((r) => r.group === s.group)} />}
      </section>
    </div>
  );
}

/** Opens the Modeler with this structure on a ticker, priced from TWS. */
function TryIt({ s }: { s: Strategy }) {
  const [t, setT] = useState(s.try);
  const go = (x: string) => goWith("model", "trade", { t: x.trim().toUpperCase(), shape: s.start });
  const pick = s.group === "index" ? ["SPX", "RUT"] : s.only;
  return (
    <form className="st-try" onSubmit={(e) => { e.preventDefault(); if (t.trim()) go(t); }}>
      <span className="muted">Try it on</span>
      {pick ? pick.map((x) => <button key={x} type="button" className="btn" onClick={() => go(x)}>{x}</button>)
        : <><input className="input" value={t} onChange={(e) => setT(e.target.value.toUpperCase())} aria-label="Ticker" /><button className="btn primary" title="Opens the Modeler with this structure, priced from TWS">Open →</button></>}
    </form>);
}

const List = ({ title, xs, tone }: { title: string; xs: Line[]; tone: "g" | "r" }) => (
  <div className={`st-when ${tone}`}><h4>{title}</h4><ul>{xs.map((x) => <li key={x.text}>{x.text}{x.video && <i title="Said in the video. The hub hasn't tested it"> video</i>}</li>)}</ul></div>);

function Trade({ s }: { s: Strategy }) {
  const e = s.example, f = e.figures, sh = (d: string) => day(d)?.replace(/^\w+\s/, "");
  return (
    <div className="st-trade">
      <div className="st-pic">
        <div className="st-legs num"><span className="muted">Example on {e.ticker}</span>{e.legs.map((l) => (
          <span key={`${l.strike}${l.right}${l.expiry}`} className={l.qty > 0 ? "b" : "s"} title={`${sh(l.expiry)}, price ${num(l.mid, 2)}`}><b>{l.qty > 0 ? "Buy" : "Sell"} {Math.abs(l.qty)}</b> {num(l.strike, l.strike % 1 ? 1 : 0)} {l.right === "C" ? "call" : "put"} <i>{l.dte}d · Δ {num(l.delta, 2)}</i></span>))}</div>
        <Graph t={e.graph} compact fill em={f.em} marks={strikeMarks(s)} strikes={false} />
        <div className="st-facts num">
          <span><i>{f.fill.mid >= 0 ? "You pay" : "You get"}</i><b>${num(100 * Math.abs(f.fill.mid))}</b></span>
          <span><i>Most it can lose</i><b className="dn">{pnl0(f.max_loss) ?? "no limit"}</b></span>
          <span title={f.estimated ? "At the first expiry, an estimate: the later leg is still open then" : "At expiry"}><i>Most it can make</i><b className="up">{f.max_gain == null ? "no limit" : `${f.estimated ? "≈ " : ""}${pnl0(f.max_gain)}`}</b></span>
          <span title="Where it neither makes nor loses at the first expiry"><i>Breakeven</i><b>{f.breakevens.map((b) => num(b, b < 1000 ? 1 : 0)).join(" · ") || "—"}</b></span>
          <span title="What one day passing earns or costs now"><i>A day passing</i><b>{pnl0(f.greeks.theta)}</b></span>
          <span title="How often the price ends where the trade makes money if it is held to expiry. The plan takes profit earlier: see Its plan"><i>Profit at expiry</i><b>{pct(100 * f.pop, false, 0)}</b></span>
        </div>
      </div>
      <div className="st-say">
        <List title="Put it on when" xs={s.good} tone="g" />
        <List title="Leave it when" xs={s.bad} tone="r" />
        <div className="st-wrong"><h4>How it goes wrong</h4><p>{s.wrong}</p><i aria-hidden="true">↓</i><h4>What to do then</h4><p>{s.fix}</p></div>
      </div>
    </div>
  );
}

function Test({ s, rows }: { s: Strategy; rows: Strategy[] }) {
  const e = s.edge;
  return (
    <div className="st-test">
      <div className="st-left"><div className="card st-result"><h4>What the test said</h4><b className="big num">{e.label}</b>{e.value != null && <EdgeBar e={e} scale={edgeScale(rows)} big />}
        <p>{e.how}{e.value != null && ` Average as a share of ${e.of}, after costs.`}</p>
        {e.value != null && <p className="st-key"><span><i className="dot" /> after costs</span>{e.lo != null && <span><i className="rng" /> 95% range</span>}{e.mid != null && <span><i className="mid" /> every fill at the mid</span>}</p>}</div>{s.playbook && <Differences p={s.playbook} />}</div>
      {s.playbook ? <PlaybookCard p={s.playbook} bare /> : <p className="muted">No video covers this one: the hub's own card is the rule.</p>}
    </div>
  );
}
