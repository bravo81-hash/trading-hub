// All open trades on one ticker as one risk graph (C29, 29 Dec 2026). The PC adds them up; picking single trades is done there.
import { useState } from "react";
import { Adds } from "../tabs/risk/trades/Adds";
import { colourOf } from "../tabs/risk/trades/together";
import { day, money, num, pct, pnl, pnl0, signClass } from "../ui/fmt";
import type { J } from "./data";
import { arr, isNum, obj } from "./h";
import { RiskGraph } from "./Trade";
import { MISSING, Paged, Pills, Stat } from "./ui";

/** The combined graphs for the account he looks at. Where one account holds every trade on a ticker, the PC sends that graph once, as ALL. */
export function groupsFor(d: J, acct: string): J[] {
  const all = arr(d.together).filter((g) => g.status === "ok" && arr(g.ids).length > 1), tickers = [...new Set(all.map((g) => g.ticker))];
  return tickers.flatMap((u) => {
    const of = all.filter((g) => g.ticker === u), whole = of.find((g) => g.for === "ALL");
    const g = acct === "All" ? whole : of.find((x) => x.for === acct) ?? (whole && arr(whole.parts).every((p) => p.account === acct) ? whole : undefined);
    return g ? [g] : [];
  });
}

/** Tickers with two or more open trades but no combined graph, since fewer than two have a price. */
export function noGraph(d: J, acct: string): string[] {
  return arr(d.together).filter((g) => arr(g.ids).length < 2 && arr(g.left_out).length > 0 && (acct === "All" ? g.for === "ALL" : g.for === acct || (g.for === "ALL" && [...arr(g.parts), ...arr(g.left_out)].every((p) => p.account === acct))))
    .map((g) => `${g.ticker}: ${arr(g.left_out).length} of ${arr(g.parts).length + arr(g.left_out).length} trades have no price, so no combined graph.`);
}

export function TogetherDetail({ g, d }: { g: J; d: J }) {
  const [tab, setTab] = useState<"graph" | "trades">("graph"), parts = arr(g.parts), left = arr(g.left_out), later = parts.filter((p) => p.first_exp !== g.first_exp).length;
  const rows = arr(d.trades).map((t) => ({ id: String(t.id), status: "ok", trade: { underlying: t.underlying } })), colour = (id: string) => colourOf(id, rows);
  return (
    <div className="tdetail">
      <div className="stats4">
        <Stat k="P&L" v={pnl(g.pnl_now)} cls={signClass(g.pnl_now)} sub={pct(g.total_pct, true)} />
        <Stat k="Margins added" v={isNum(g.margin) ? money(g.margin) : null} sub={g.account} />
        <Stat k="Theta / day" v={pnl0(obj(g.greeks).theta)} cls={signClass(obj(g.greeks).theta)} />
        <Stat k="Delta / 1%" v={pnl0(obj(g.greeks).dollar_delta_1pct)} cls={signClass(obj(g.greeks).dollar_delta_1pct)} />
      </div>
      <Pills small value={tab} on={setTab} options={[{ id: "graph", label: "Graph" }, { id: "trades", label: "What each adds", n: parts.length }]} />
      <div className="tdetail-body" key={`${g.id}-${tab}`}>
        {tab === "graph" ? <RiskGraph t={g} /> : <div className="tg-parts">
          <Adds parts={parts as never} colour={colour} />
          <Paged items={parts} rowH={42} gap={5} render={(p) => <div key={p.id} className="tg-part"><i style={{ background: `var(${colour(String(p.id))})` }} /><div><b>{p.name}</b><span>{p.account} · to {day(p.first_exp)}</span></div><b className={`num ${signClass(p.pnl_now)}`}>{pnl0(p.pnl_now) ?? MISSING}</b></div>} />
        </div>}
      </div>
      <div className="dim tiny one">{left.length > 0 && <b className="am">{left.length} left out, no price. </b>}{g.unquoted > 0 && <b className="am">P&L not verified. </b>}{later > 0 ? `Ends ${day(g.first_exp)}, at the first expiry; ${num(later)} go on after it.` : "Every trade ends on the same day."}</div>
    </div>
  );
}
