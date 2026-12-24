// Process scoreboard (B6): did you follow your own process? Calls, rules, drawdown.
import { useEffect, useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Column, Missing, Panel, SubTabs, Pill, Table, Tag, Tile, Tone } from "../../ui/components";
import { FitChart, FitTable } from "../../ui/fit";
import { Chart } from "../../ui/Chart";
import { day, pct, signClass } from "../../ui/fmt";
import { Explain, Grid, MissingBanner, Obj, SourceChips, rate, tok, useReview } from "./common";

const OUT: Record<string, Tone> = { quiet: "g", normal: "b", rough: "r" };

export default function Scoreboard({ demo, setDemo, tick }: { demo: boolean; setDemo: (d: boolean) => void; tick: number }) {
  const [v, setV] = useState(0);
  const { data: p, err } = useReview<Obj>("scoreboard", demo, tick, [v]);
  const [msg, setMsg] = useState<string | null>(null);
  const [part, setPart] = useState<"calls" | "log">("calls");
  const S: Obj | null = p?.status === "ok" ? p.scoreboard : null;
  const C: Obj | null = S?.calls ?? null;
  const call = (mine: string) => postJSON("/api/review/scoreboard/call", { mine, demo }).then(() => { setMsg(`Your call for ${day(C?.today)}: ${mine}.`); setV((x) => x + 1); }).catch((e) => setMsg(String(e.message ?? e)));
  const sc = C?.score as Obj | undefined;

  const callCols: Column<Obj>[] = [
    { key: "d", label: "Session", render: (r) => <span className="num">{day(r.date)}</span> },
    { key: "m", label: "Your call", render: (r) => r.mine ? <Pill tone={OUT[r.mine]}>{r.mine}</Pill> : <Missing why="you did not make a call that day" /> },
    { key: "a", label: "Readiness call", render: (r) => r.app ? <Pill tone={OUT[r.app]}>{r.app}</Pill> : <Missing why="readiness bar had no odds that day" /> },
    { key: "w", label: "Worst close", align: "r", render: (r) => r.worst == null ? <Missing why="no index closes after this date yet" /> : <span className={`num ${signClass(r.worst)}`}>{pct(r.worst, true, 2)}</span> },
    { key: "s", label: "Days seen", align: "r", render: (r) => <span className="num">{r.seen}/{C?.defs.ahead}</span> },
    { key: "o", label: "Outcome", render: (r) => r.outcome ? <Pill tone={OUT[r.outcome]}>{r.outcome}</Pill> : <Pill tone="n">pending</Pill> },
  ];
  const logCols: Column<Obj>[] = [
    { key: "e", label: "Entered", render: (r) => <span className="num">{day(r.entry)}</span> },
    { key: "n", label: "Trade", render: (r) => <>{r.name}<span className="dim" style={{ marginLeft: 6 }}>{(r.accts as string[]).join(" ")}</span></> },
    { key: "s", label: "Strategy", render: (r) => r.strategy },
    { key: "p", label: "Process", render: (r) => r.planned ? <Pill tone="g">as planned</Pill> : <Pill tone="r">differed</Pill> },
    { key: "w", label: "How it differed", render: (r) => (r.why as string[]).length ? <span className="muted">{(r.why as string[]).join("; ")}</span> : <span className="dim">{r.checks} checks passed</span> },
  ];
  // drawdown is {label: {now, worst, series}} per account, or {status: "missing", why} before any NAV history
  const ddRaw = (S?.drawdown ?? {}) as Obj;
  const ddWhy: string = ddRaw.status === "missing" ? ddRaw.why ?? "no NAV history yet" : "account_daily (C2) is not loaded";
  const dd = ddRaw.status === "missing" ? [] : Object.entries(ddRaw).filter(([, w]) => Array.isArray((w as Obj)?.series));
  // his own fall-from-peak level per account; the demo has none, because the level belongs to real accounts
  const fall = (S?.fall ?? null) as Record<string, Fall> | null;
  return (
    <>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        {S && C && sc && <SubTabs<"calls" | "log"> items={[{ id: "calls", label: "Calls & drawdown" }, { id: "log", label: `Decision log (${S.log.rows.length})` }]} value={part} onChange={setPart} />}
        <span className="spacer" />
        <SourceChips p={p} label="Scoreboard" />
        <Tag kind="heuristic" />
        {S && <span className="muted">rules counted from {day(S.log.since)}</span>}
      </div>
      <MissingBanner p={p} err={err} demo={demo} onDemo={() => setDemo(true)} />
      {msg && <Banner tone="b" title={msg} />}
      {S && C && sc && (
        <>
          <div className="tiles compact">
            <Tile label="As planned" info="Of decisions since the rules began, the share that followed the Journal's own checks. Nothing is typed in; it is built from the fills." value={S.log.n ? rate(S.log.planned / S.log.n) : null} why="no decisions since the rules began" sub={`${S.log.planned} of ${S.log.n} decisions`} />
            <Tile label="Your calls" info="How often your read of the week ahead (quiet, normal or rough) was right." value={sc.mine_n ? `${sc.mine} of ${sc.mine_n}` : null} why="you have no scored calls" sub={sc.mine_n ? rate(sc.mine / sc.mine_n) : undefined} />
            <Tile label="Readiness calls" info="The readiness bar's odds of a 5% drop turned into the same three calls." value={sc.app_n ? `${sc.app} of ${sc.app_n}` : null} why="no scored readiness calls" sub={sc.app_n ? rate(sc.app / sc.app_n) : undefined} />
            <Tile label="Always 'quiet'" info="The bar to beat: saying 'quiet' every time, the commonest week." value={sc.n ? `${sc.quiet} of ${sc.n}` : null} why="no scored weeks" sub={sc.n ? rate(sc.quiet / sc.n) : undefined} />
            <Tile label="Today's call" info={`Your read of the next ${C.defs.ahead} sessions' worst close: quiet is better than ${C.defs.quiet}%, rough is ${C.defs.rough}% or worse. Changeable until the session ends.`} value={C.mine ?? null} why="not made yet" sub={`session ${day(C.today)}`}>
              <div style={{ display: "flex", gap: 6, marginTop: 8 }}>
                {["quiet", "normal", "rough"].map((k) => <button key={k} className="btn" style={{ padding: "3px 9px" }} onClick={() => call(k)}>{k}</button>)}
              </div>
            </Tile>
          </div>
          {part === "calls" && <Grid cols="minmax(0,1.2fr) minmax(0,1fr)">
            <Panel title="Call log" info="Each call, what the next week then did, and whether it was right. A rough week is known as soon as it happens.">
              <FitTable rowKey={(r: Obj) => r.date} rows={C.rows} columns={callCols} empty="No calls yet." />
              {C.base && <p className="note" style={{ marginTop: 6 }}>Over all history: {Object.entries(C.base as Obj).map(([k, n]) => `${k} ${n}%`).join(" · ")} of weeks.</p>}
            </Panel>
            <Panel title="Drawdown from peak" info="Weekly account value against its high, in the account's own currency, with deposits and withdrawals taken out. The level is yours to type: it only warns, blocks nothing, and no test stands behind any number. A lower level counts at once; a higher one, or emptying the box, from the next US session.">
              {dd.length ? dd.map(([a, w]) => (
                <div key={a}>
                  <div className="fallh"><span className="muted">{a}: now {pct((w as Obj).now, true, 1)} · worst {pct((w as Obj).worst, true, 1)}</span>
                    {fall?.[a] && <FallBox acct={a} f={fall[a]} saved={() => setV((x) => x + 1)} />}</div>
                  <FitChart height={180} min={56} share={1 / dd.length} option={{ tooltip: { trigger: "axis" }, grid: { left: 40, right: 34, top: 6, bottom: 18 }, xAxis: { type: "category", data: ((w as Obj).series as Obj[]).map((x) => x.d), axisLabel: { hideOverlap: true } }, yAxis: { type: "value", max: 0, min: fall?.[a]?.level != null ? (r: { min: number }) => Math.floor(Math.min(r.min, -fall[a].level!) * 1.1) : undefined, axisLabel: { formatter: "{value}%" } },
                    series: [{ type: "line", data: ((w as Obj).series as Obj[]).map((x) => x.v), color: tok("red"), areaStyle: { opacity: 0.1 },
                      ...(fall?.[a]?.level != null ? { markLine: { symbol: "none", silent: true, animation: false, label: { show: false }, lineStyle: { color: tok("amber"), type: "dashed" as const, width: 1.5 }, data: [{ yAxis: -fall[a].level! }] } } : {}) }] }} />
                </div>
              )) : <span className="muted"><Missing why={ddWhy} /> No drawdown without account history.</span>}
            </Panel>
          </Grid>}
          {part === "log" && <Panel title={`Decision log (${S.log.rows.length})`} info="One line per decision, twins in two accounts together: as planned, or how it differed.">
            <FitTable rowKey={(r: Obj) => r.key} rows={S.log.rows} columns={logCols} empty="No decisions since the rules began." />
          </Panel>}
          <Explain title="How the scoreboard is built">
            The decision log is automatic: it reads the Journal's rule checks on your fills and counts only rules that existed at the time. Calls are scored against SPX closes over the next {C.defs.ahead} sessions.
            Limits-based checks (over the cap or stress limit that day) need C3's daily snapshot and are shown only when it has been recorded.
          </Explain>
        </>
      )}
    </>
  );
}

type Fall = { level: number | null; state: "off" | "ok" | "over" | "unknown"; asof: string | null; old: boolean; pending: { new: number | null; effective: string } | null };

/** The level he types for one account: past it the account reads "stop and reassess". Saved on Enter or when he leaves the box. */
function FallBox({ acct, f, saved }: { acct: string; f: Fall; saved: () => void }) {
  const [text, setText] = useState(f.level == null ? "" : String(f.level));
  const [err, setErr] = useState<string | null>(null), [touched, setTouched] = useState(false);
  useEffect(() => setText(f.level == null ? "" : String(f.level)), [f.level]);
  const t = text.trim().replace(/%$/, "").trim(), v = t === "" ? null : Number(t), bad = v !== null && !(v > 0 && v <= 100);
  const save = () => {
    if (!touched) return;      // leaving the box unchanged must not take back a level that is waiting
    if (bad) { setErr("Type a number between 0 and 100, or empty the box."); return; }
    setTouched(false);
    if (v === f.level && !f.pending) { setErr(null); return; }
    postJSON("/api/risk/limits", { key: `fall@${acct}`, value: v }).then(() => { setErr(null); setText(f.level == null ? "" : String(f.level)); saved(); }).catch((e) => setErr(String(e.message ?? e)));
  };
  return (
    <span className="fallb">
      {err ? <span className="dn">{err}</span>
        : f.pending ? <span className="wa" title="Looser than the level in force, so it waits for the next US session.">{f.pending.new == null ? "off" : `${f.pending.new}%`} from {day(f.pending.effective)}</span>
        : f.state === "over" ? <Pill tone="r">stop and reassess</Pill>
        : f.state === "unknown" ? <span className="wa" title="Too old to say whether you are inside your level.">account value is from {day(f.asof) ?? "an unknown day"}</span> : null}
      <label className="muted">Stop and reassess at <input className={`num${bad ? " bad" : ""}`} inputMode="decimal" aria-label={`Fall from peak to stop and reassess, ${acct}, %`} aria-invalid={bad} placeholder="off" value={text}
        onChange={(e) => { setText(e.target.value); setTouched(true); }} onBlur={save} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />% down</label>
    </span>
  );
}
