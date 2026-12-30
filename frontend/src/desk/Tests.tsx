// Log, Tests (C36): every trade the hub has tested and what the test said, with its number. The same verdicts stand beside the ideas in Find
// (strategies/library.py is their one home). His own trades against the market, the backtest, stock setups and patterns are one click behind.
import { useMemo, useState } from "react";
import { Missing, Pill } from "../ui/components";
import { Pager, useRows } from "../ui/pagelist";
import { go } from "../ui/route";
import { useGet } from "../tabs/market/data";
import { useStepKeys } from "../tabs/today/keys";
import { tested } from "./logLogic";

const ALSO = [["review/evidence?v=full", "Market at entry", "Your own index trades against the market on the day you opened them"], ["review/backtest", "Backtest", "Run a rule on past data"], ["stocks/evidence", "Stock setups", "How each setup of the stock scan did"], ["review/learn", "Patterns", "What each chart pattern did next"]] as const;
export default function Tests() {
  const q = useGet("/api/strategies"), rows = useMemo(() => tested(q.data), [q.data]), [id, setId] = useState<string | null>(null), cur = rows.find((r) => r.id === id) ?? rows[0] ?? null, at = rows.indexOf(cur!), { ref, n, page, setPage } = useRows(rows.length, 38);
  const step = (k: number) => { if (!rows.length) return; const i = (at + k + rows.length) % rows.length; setId(rows[i].id); setPage(Math.floor(i / n)); };
  useStepKeys({ j: () => step(1), k: () => step(-1) }, [rows, at, n]);
  return (
    <div className="bk lg-two fit">
      <section className="panel lg-list lg-test">
        <div className="ph"><h3>What has been tested, and what it said</h3><span className="muted">the same verdicts as in Find</span></div>
        <div className="lg-h"><span>Trade</span><span>On</span><span>Verdict</span><span>What the test made</span></div>
        <div className="lg-rows" ref={ref}>{rows.slice(page * n, (page + 1) * n).map((r) => (
          <button key={r.id} className={r === cur ? "on" : ""} aria-current={r === cur} onClick={() => setId(r.id)}><b className="clip1">{r.name}</b><span className="muted">{r.on}</span><span><Pill tone={r.tone}>{r.verdict}</Pill></span><span className="clip1 num" title={r.edge}>{r.edge || <Missing why="no number from a test" />}</span></button>))}
          {!rows.length && <p className="muted">{q.err ?? "Reading the tests…"}</p>}</div>
        <Pager total={rows.length} n={n} page={page} setPage={setPage} />
      </section>
      <section className="panel lg-side">
        {cur && <><div className="dk-head"><div><h2><b>{cur.name}</b></h2><span className="muted">{cur.on}</span></div><Pill tone={cur.tone}>{cur.verdict}</Pill></div><p>{cur.say}</p><h4>The test</h4><p className="num"><b>{cur.edge || "No number."}</b></p><p className="muted">{cur.how}</p><button className="btn wide" onClick={() => go(cur.at)}>{cur.at === "strategy/out" ? "All the trades left out" : "How each trade works"}</button></>}
        <h4>Also tested</h4><div className="lg-also">{ALSO.map(([to, l, say]) => <button key={to} onClick={() => go(to)}><b>{l}</b><span className="muted">{say}</span></button>)}</div>
      </section>
    </div>
  );
}
