// Journal (I1a–j, L5): your real trades from ONE, scored against your own rules.
import { useMemo, useState } from "react";
import { getJSON, postJSON } from "../../ui/api";
import { Banner, Column, Panel, Pill, SubTabs, Table, Tag, Tile, Tone, Missing } from "../../ui/components";
import { FitChart, FitTable } from "../../ui/fit";
import { Chart } from "../../ui/Chart";
import { day, money, num, pct, pnl, signClass } from "../../ui/fmt";
import { useHub } from "../../shell/context";
import { Explain, Grid, Obj, Payload, SourceChips, MissingBanner, rate, rr, tok, useFresh, useReview } from "./common";

type Part = "overview" | "trades" | "edge" | "behaviour" | "risk" | "notes" | "rules";
const PARTS: { id: Part; label: string }[] = [{ id: "overview", label: "Overview" }, { id: "trades", label: "Trades" }, { id: "edge", label: "Edge & confidence" }, { id: "behaviour", label: "Discipline & behaviour" },
  { id: "risk", label: "Open risk & to write up" }, { id: "notes", label: "Tickets & post-mortems" }, { id: "rules", label: "Thresholds" }];

export default function Journal({ demo, setDemo, tick }: { demo: boolean; setDemo: (d: boolean) => void; tick: number }) {
  const { openDrawer, closeDrawer } = useHub();
  const [v, setV] = useState(0);
  const { data: p, err } = useReview<Obj>("journal", demo, tick, [v]);
  const fresh = useFresh(tick);
  const [msg, setMsg] = useState<{ tone: Tone; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [part, setPart] = useState<Part>("overview");

  const J: Obj | null = p?.status === "ok" ? p.journal : null;
  const V: Obj | null = p?.status === "ok" ? p.views : null;
  const book: Obj[] = J?.book ?? [];
  const byKey = useMemo(() => new Map(book.flatMap((b) => (b.keys as string[]).map((k) => [k, b] as const))), [book]);
  const trades: Obj[] = J?.trades ?? [];
  const newest = useMemo(() => [...trades].reverse(), [J]); // eslint-disable-line react-hooks/exhaustive-deps

  const exportJson = () => getJSON<Obj>(`/api/review/journal/export${demo ? "?demo=true" : ""}`).then((d) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(d, null, 2)], { type: "application/json" }));
    a.download = `journal-export-${demo ? "demo" : "live"}.json`;
    a.click();
    setMsg({ tone: "g", text: "Exported everything you typed into the Journal (notes, tags, tickets, reviews, settings)." });
  }).catch((e) => setMsg({ tone: "r", text: String(e.message ?? e) }));

  const importOS = () => {
    const path = window.prompt("Path to the OptionStrat 'all expired' .xlsx on this PC (one-time import of history before June):");
    if (!path) return;
    setBusy(true);
    postJSON<Obj>("/api/review/optionstrat/import", { path })
      .then((r) => { setMsg({ tone: "g", text: `Imported ${r.rows} OptionStrat trades from ${r.file}. Evidence now uses them for pre-June history.` }); setV((x) => x + 1); })
      .catch((e) => setMsg({ tone: "r", text: String(e.message ?? e) })).finally(() => setBusy(false));
  };

  const open = (t: Obj) => openDrawer({
    title: t.name, sub: `${t.strategy} · ${day(t.entry_us)} → ${t.exit_us ? day(t.exit_us) : "open"}`,
    body: <TradeDrawer t={t} b={byKey.get(t.key) ?? null} demo={demo} onSaved={() => { setV((x) => x + 1); }} onClose={closeDrawer} />,
  });

  const openDue = (r: Obj) => { const keys = book.find((b) => b.decision === r.decision)?.keys as string[] | undefined; const t = trades.find((x) => keys?.includes(x.key)); if (t) open(t); };

  const cols: Column<Obj>[] = [
    { key: "d", label: "Entry (US)", render: (t) => <span className="num">{day(t.entry_us) ?? <Missing why="no entry fill" />}</span> },
    { key: "n", label: "Trade", render: (t) => <>{t.name}<span className="dim" style={{ marginLeft: 6 }}>{t.ticker}</span></> },
    { key: "s", label: "Strategy", render: (t) => t.strategy },
    { key: "dit", label: "Days", align: "r", render: (t) => <span className="num">{num(t.dit)}</span> },
    { key: "a", label: "Adj", align: "r", title: "Adjustments after the entry", render: (t) => <span className="num">{t.adjustments}</span> },
    { key: "p", label: "P&L", align: "r", render: (t) => t.close ? <span className={`num ${signClass(t.pnl)}`}>{pnl(t.pnl)}</span> : <Pill tone="b">open</Pill> },
    { key: "r", label: "R", align: "r", title: "P&L divided by the worst case at entry (1R)", render: (t) => { const b = byKey.get(t.key); return b?.r != null ? <span className={`num ${signClass(b.r)}`}>{rr(b.r)}</span> : <Missing why="1R needs the Detail Report fills; open trades have no R yet" />; } },
    { key: "f", label: "Rules", title: "Did the trade follow the rules that existed when it was entered?", render: (t) => { const b = byKey.get(t.key); return b?.followed == null ? <Missing why="no rule applied on this date, or no fills to check" /> : b.followed ? <Pill tone="g">followed</Pill> : <Pill tone="r">broken</Pill>; } },
    { key: "note", label: "Note", render: (t) => <span className="muted" style={{ display: "inline-block", maxWidth: 360, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", verticalAlign: "bottom" }} title={t.note}>{t.note_edited ? "✎ " : ""}{t.note}</span> },
  ];

  const ov = V?.overview, due: Obj[] = (p as Obj | null)?.due?.due ?? [];
  return (
    <>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        {J && <SubTabs<Part> items={PARTS} value={part} onChange={setPart} />}
        <span className="spacer" />
        <SourceChips p={p} fresh={fresh("one_report")} label="ONE report" />
        <button className="btn" onClick={exportJson} title={`Everything you typed into the Journal, as one JSON file${J ? ` (trades read from ${J.file})` : ""}`}>Export</button>
        <button className="btn" disabled={busy || demo} onClick={importOS} title={demo ? "Turn demo data off to import" : "One-time import of OptionStrat history; there is no live OptionStrat link"}>{busy ? "Importing…" : "Import history"}</button>
      </div>
      {msg && <Banner tone={msg.tone} title={msg.text} />}
      <MissingBanner p={p} err={err} demo={demo} onDemo={() => setDemo(true)} />
      {J && V && ov && (
        <>
          {part === "overview" && <>
          <div className="tiles">
            <Tile label="Trades" info="Closed and open trades ONE has, twins in two accounts counted once." value={num(ov.n)} sub={`${ov.open} open`} />
            <Tile label="Win rate" info="Wins ÷ closed trades. See Confidence below for the honest range." value={rate(ov.win_rate)} why="no closed trades" sub={`${ov.wins} wins`} />
            <Tile label="Total P&L" info="Realised, after commissions, USD." value={pnl(ov.pnl)} valueClass={signClass(ov.pnl)} sub={<>avg {pnl(ov.avg_pnl)}</>} />
            <Tile label="Avg loss" info="Average losing trade in R (1R = the worst case at entry)." value={rr(J.avg_loss_r == null ? null : -J.avg_loss_r)} why="no losing trades with fills" />
            <Tile label="Rules followed" info="Of trades where a rule applied, the share that followed all of them (stop, time, gate, cap, A14 rules)." value={rate(V.discipline.rate)} why="no trade has a live rule yet" sub={`${V.discipline.followed} of ${V.discipline.scored}`} />
            <Tile label="Streak" info="Losses in a row right now; the Behaviour panel flags a long streak." value={num(J.streak_now)} sub="losses in a row" />
            <Tile label="NAV now" info={`Account value on the US session date ${J.nav_day} (BUG-7: never the computer's date).`} value={Object.keys(J.nav_now).length ? Object.entries(J.nav_now).map(([a, n]) => `${a} ${money(n as number)}`).join(" · ") : null} why="Account NAV needs C2's account_daily table (not loaded)" sub={<>as of {day(J.nav_day)}</>} />
          </div>
          <Grid cols="minmax(0,1.5fr) minmax(0,1fr)">
            <Panel title="Cumulative P&L" info="Closed trades in the order they closed. Each point is one trade.">
              <FitChart height={380} option={{
                tooltip: { trigger: "axis" }, grid: { left: 52, right: 34, top: 12, bottom: 24 },
                xAxis: { type: "category", data: ov.curve.map((c: Obj) => c.d), axisLabel: { hideOverlap: true } },
                yAxis: { type: "value", axisLabel: { formatter: (x: number) => `$${Math.round(x / 1000)}k` } },
                series: [{ type: "line", step: "end", data: ov.curve.map((c: Obj) => c.v), areaStyle: { opacity: 0.08 } }],
              }} />
            </Panel>
            <Panel title="By strategy" info="Closed trades only; strategy names come from the trade name and ONE group.">
              <FitTable rowKey={(r: Obj) => r.strategy} rows={ov.by_strategy} columns={[
                { key: "s", label: "Strategy", render: (r: Obj) => r.strategy },
                { key: "n", label: "Trades", align: "r", render: (r: Obj) => <span className="num">{r.n}</span> },
                { key: "w", label: "Win", align: "r", render: (r: Obj) => <span className="num">{rate(r.wins / r.n)}</span> },
                { key: "p", label: "P&L", align: "r", render: (r: Obj) => <span className={`num ${signClass(r.pnl)}`}>{pnl(r.pnl)}</span> },
              ]} />
            </Panel>
          </Grid>
          </>}
          {part === "edge" && <Grid min={520}>
            <Panel title={<>Edge <Tag kind="heuristic" /></>} info="Expectancy in R per trade by strategy: what an average trade of that kind has made, in units of its own worst case. Needs at least 20 trades to mean anything.">
              <FitTable rowKey={(r: Obj) => r.strategy} rows={V.edge} empty="No closed trades with fills yet." columns={[
                { key: "s", label: "Strategy", render: (r: Obj) => r.strategy },
                { key: "n", label: "Trades", align: "r", render: (r: Obj) => <span className="num">{r.n}</span> },
                { key: "e", label: "Expectancy", align: "r", render: (r: Obj) => <span className={`num ${signClass(r.expectancy_r)}`}>{rr(r.expectancy_r)}</span> },
                { key: "aw", label: "Avg win", align: "r", render: (r: Obj) => <span className="num">{rr(r.avg_win_r)}</span> },
                { key: "al", label: "Avg loss", align: "r", render: (r: Obj) => <span className="num">{rr(r.avg_loss_r)}</span> },
                { key: "pf", label: "Payoff", align: "r", title: "Average win ÷ average loss", render: (r: Obj) => <span className="num">{num(r.payoff, 2)}</span> },
                { key: "wr", label: "Win", align: "r", render: (r: Obj) => <span className="num">{rate(r.win_rate)}</span> },
                { key: "j", label: "", render: (r: Obj) => <Pill tone={r.n < V.min_n ? "n" : "b"}>{r.n < V.min_n ? `needs ${V.min_n}+` : "enough"}</Pill> },
              ]} />
            </Panel>
            <Confidence rows={V.confidence} min={V.min_n} />
          </Grid>}
          {part === "behaviour" && <Grid min={420}>
            <Panel title="Discipline" info="Of trades where at least one rule was live on the entry date: how many followed every rule, and what each group made.">
              <div className="tiles" style={{ gridTemplateColumns: "repeat(2, 1fr)" }}>
                <Tile label="Followed" value={rr(V.discipline.mean_r_followed)} why="no followed trades yet" sub="average R" />
                <Tile label="Broken" value={rr(V.discipline.mean_r_broken)} why="no broken trades yet" sub="average R" />
              </div>
              <div style={{ marginTop: 8, display: "flex", gap: 6, flexWrap: "wrap" }}>
                {Object.entries(V.discipline.broken as Obj).map(([k, n]) => <Pill key={k} tone="r">{k} broken × {n as number}</Pill>)}
                {!Object.keys(V.discipline.broken).length && (V.discipline.scored ? <Pill tone="g">no rule broken</Pill> : <Pill tone="n">missing: no trade had a live rule check</Pill>)}
              </div>
            </Panel>
            <Panel title="Risk taken" info="How much of NAV each trade put at risk (worst case at entry) against what your stop planned to lose. Heat = all open trades together.">
              <div className="tiles" style={{ gridTemplateColumns: "repeat(3, 1fr)" }}>
                <Tile label="Planned loss" value={pct(V.risk.median_plan_pct, false, 2)} why="needs NAV" sub="median % NAV" />
                <Tile label="Risk at entry" value={pct(V.risk.median_risk_pct, false, 2)} why="needs NAV" sub="median % NAV" />
                <Tile label="Peak risk" value={pct(V.risk.median_peak_pct, false, 2)} why="needs NAV" sub={`${V.risk.creep_n} crept`} />
              </div>
            </Panel>
            <Panel title="Behaviour" info="Does the way you traded change the result? R per trade after the situation shown, against all trades.">
              <Table rowKey={(r: Obj) => r.k} rows={[
                { k: "All trades", ...V.behaviour.baseline }, { k: "After a loss", ...V.behaviour.after_loss }, { k: "Hot streak", ...V.behaviour.hot },
                { k: "Revenge (quick re-entry)", ...V.behaviour.revenge }, { k: "Sized up", ...V.behaviour.size_up },
              ]} columns={[
                { key: "k", label: "Situation", render: (r: Obj) => r.k },
                { key: "n", label: "Trades", align: "r", render: (r: Obj) => <span className="num">{r.n}</span> },
                { key: "m", label: "Avg R", align: "r", render: (r: Obj) => r.mean_r == null ? <Missing why="no trades in this situation" /> : <span className={`num ${signClass(r.mean_r)}`}>{rr(r.mean_r)}</span> },
              ]} />
            </Panel>
          </Grid>}
          {part === "risk" && <Grid cols="minmax(0,1.4fr) minmax(0,1fr)">
            <Panel title="Open risk (heat)" info="Plan = what the stops would lose; Risk = worst case; both as % of NAV, summed over trades open that week.">
              {Object.entries(V.risk.heat as Obj).map(([a, rows]) => (
                <FitChart key={a} height={360} min={120} share={1 / Object.keys(V.risk.heat as Obj).length} option={{
                  tooltip: { trigger: "axis" }, title: { text: a, left: 0, top: 0, textStyle: { fontSize: 12, color: tok("muted") } }, legend: { data: ["Planned loss", "Worst case"], top: 0, right: 0 }, grid: { left: 40, right: 34, top: 26, bottom: 24 },
                  xAxis: { type: "category", data: (rows as Obj[]).map((r) => r.d), axisLabel: { hideOverlap: true } }, yAxis: { type: "value", axisLabel: { formatter: "{value}%" } },
                  series: [{ name: "Planned loss", type: "line", data: (rows as Obj[]).map((r) => r.plan), color: tok("amber") }, { name: "Worst case", type: "line", data: (rows as Obj[]).map((r) => r.risk), color: tok("red") }],
                }} />
              ))}
            </Panel>
            <Panel title="Post-mortems to write" info="Closed trades that hit a stop or were oversized and have no post-mortem yet. Click one to write it; it leaves this list and the Review badge.">
              <FitTable rowKey={(r: Obj) => r.decision} rows={due} empty="Nothing to write up." onRowClick={openDue} columns={[
                { key: "t", label: "Trade", render: (r: Obj) => <>{r.ticker} {r.strategy}</> },
                { key: "w", label: "Why", render: (r: Obj) => (r.why as string[]).map((w) => <Pill key={w} tone="r">{w}</Pill>) },
                { key: "e", label: "Closed", align: "r", render: (r: Obj) => <span className="num">{day(r.exit)}</span> },
              ]} />
            </Panel>
          </Grid>}
          {part === "trades" && <Panel title={`Trades (${trades.length})`} info="Click a trade for its note, realised path, rule score and post-mortem.">
            <FitTable rowKey={(t: Obj) => t.key} rows={newest} columns={cols} onRowClick={open} />
          </Panel>}
          {(part === "notes" || part === "rules") && <Manual J={J} part={part} />}
          {part === "overview" && <Explain title="How the Journal reads your trades">
            Trades come from the newest ONE Detail Report (fills) or Summary Report. 1R is the worst case at entry, frozen there. Times are ONE's Sydney times shifted to the US session date.
            Rules are scored only from the date each rule started (cards {day(J.rules_from.card)}, gates {day(J.rules_from.gate)}, cap {day(J.rules_from.cap)}, A14 {day(J.rules_from.a14)}).
            Win-rate and mean-R ranges are Wilson and bootstrap intervals, rebuilt from the spec; fewer than {V.min_n} trades is "too few to judge".
          </Explain>}
        </>
      )}
    </>
  );
}

function Confidence({ rows, min }: { rows: Obj[]; min: number }) {
  const names = rows.map((r) => r.strategy);
  return (
    <Panel title={<>Confidence <Tag kind="validated" /></>} info="How sure can you be? Win rate has a Wilson 95% range; mean R has a bootstrap 95% range. If the range crosses zero the edge is not proven.">
      <Chart style={{ height: 120 }} option={{
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" } }, grid: { left: 80, right: 20, top: 8, bottom: 22 },
        yAxis: { type: "category", data: names }, xAxis: { type: "value", axisLabel: { formatter: (x: number) => `${x}R` } },
        series: [
          { name: "low", type: "bar", stack: "ci", itemStyle: { color: "transparent" }, data: rows.map((r) => r.mean_r_lo), silent: true },
          { name: "range", type: "bar", stack: "ci", barWidth: 8, itemStyle: { color: tok("blue"), opacity: 0.45 }, data: rows.map((r) => (r.mean_r_hi == null || r.mean_r_lo == null ? null : r.mean_r_hi - r.mean_r_lo)) },
          { name: "mean R", type: "scatter", symbolSize: 9, itemStyle: { color: tok("text") }, data: rows.map((r) => r.mean_r) },
        ],
      }} />
      <Table rowKey={(r: Obj) => r.strategy} rows={rows} columns={[
        { key: "s", label: "Strategy", render: (r: Obj) => r.strategy },
        { key: "n", label: "Trades", align: "r", render: (r: Obj) => <span className="num">{r.n}</span> },
        { key: "w", label: "Win rate (95%)", align: "r", render: (r: Obj) => r.win_lo == null ? <Missing why="no closed trades" /> : <span className="num">{rate(r.win_rate)} <span className="dim">({rate(r.win_lo)}–{rate(r.win_hi)})</span></span> },
        { key: "m", label: "Mean R (95%)", align: "r", render: (r: Obj) => r.mean_r_lo == null ? <Missing why={`needs R from fills; ${min}+ trades to judge`} /> : <span className="num">{rr(r.mean_r)} <span className="dim">({rr(r.mean_r_lo)} to {rr(r.mean_r_hi)})</span></span> },
        { key: "e", label: "Edge", render: (r: Obj) => r.n < min ? <Pill tone="n">too few to judge</Pill> : r.edge_proven ? <Pill tone="g">proven</Pill> : <Pill tone="a">not proven</Pill> },
      ]} />
    </Panel>
  );
}

function Manual({ J, part }: { J: Obj; part: "notes" | "rules" }) {
  const M = J.manual as Obj;
  const tk: Obj[] = M.journal_tickets, rv: Obj[] = M.journal_reviews;
  return (
    <Grid min={520}>
      {part === "notes" && <><Panel title="Trade tickets" info="Pre-commitments written before the trade exists (I1i): worst case, stop, mood, confidence.">
        <FitTable rowKey={(r: Obj) => r.id} rows={tk} empty="No tickets yet." columns={[
          { key: "d", label: "Written", render: (r: Obj) => <span className="num">{day(r.created)}</span> },
          { key: "t", label: "Trade", render: (r: Obj) => <>{r.ticker} {r.strategy}</> },
          { key: "w", label: "Worst", align: "r", render: (r: Obj) => <span className="num">{money(r.worst)}</span> },
          { key: "s", label: "Stop", align: "r", render: (r: Obj) => <span className="num">{r.stop_pct != null ? `${r.stop_pct}%` : <Missing why="no stop written" />}</span> },
          { key: "m", label: "Mood", render: (r: Obj) => r.mood || <Missing why="not recorded" /> },
          { key: "n", label: "Note", render: (r: Obj) => <span className="muted">{r.note}</span> },
        ]} />
      </Panel>
      <Panel title="Post-mortems" info="What you wrote after a trade closed (I1i): cause, emotion, rule broken, lesson.">
        <FitTable rowKey={(r: Obj) => r.decision} rows={rv} empty="No post-mortems yet. Open a closed trade to write one." columns={[
          { key: "d", label: "Decision", render: (r: Obj) => <span className="mono">{String(r.decision).split("|").slice(0, 3).join(" ")}</span> },
          { key: "c", label: "Cause", render: (r: Obj) => r.cause },
          { key: "e", label: "Emotion", render: (r: Obj) => r.emotion || <Missing why="not recorded" /> },
          { key: "l", label: "Lesson", render: (r: Obj) => <span className="muted">{r.lesson}</span> },
        ]} />
      </Panel></>}
      {part === "rules" && <><Panel title="Thresholds" info="What the Journal scores against, with the defaults they started from.">
        <FitTable rowKey={(r: Obj) => r.k} rows={Object.entries(J.settings as Obj).map(([k, val]) => ({ k, val, def: (J.defaults as Obj)[k] }))} columns={[
          { key: "k", label: "Setting", render: (r: Obj) => <span className="mono">{r.k}</span> },
          { key: "v", label: "Value", align: "r", render: (r: Obj) => <span className="num">{r.val}</span> },
          { key: "d", label: "Default", align: "r", render: (r: Obj) => <span className="num dim">{r.def}{r.val !== r.def ? " (changed)" : ""}</span> },
        ]} />
      </Panel>
      <Panel title="A14 rule card" info="The A14 rules the checks use, with the date they began (I1i).">
        <FitTable rowKey={(r: Obj) => r.k} rows={Object.entries(J.a14_rule as Obj).filter(([, x]) => !Array.isArray(x)).map(([k, val]) => ({ k, val }))} columns={[
          { key: "k", label: "Rule", render: (r: Obj) => <span className="mono">{r.k}</span> },
          { key: "v", label: "Value", align: "r", render: (r: Obj) => <span className="num">{String(r.val)}</span> },
        ]} />
      </Panel></>}
    </Grid>
  );
}

const CHECK_NAMES: Record<string, string> = { stop: "Stop at the card %", time: "Time stop", adjust: "Adjustments allowed", gate: "Entry gate", cap: "Book cap", aside: "Aside (A14)", a14size: "A14 size", a14add: "A14 adds", a14dte: "A14 entry DTE", a14day: "A14 entry day" };

function TradeDrawer({ t, b, demo, onSaved, onClose }: { t: Obj; b: Obj | null; demo: boolean; onSaved: () => void; onClose: () => void }) {
  const [note, setNote] = useState<string>(t.note ?? "");
  const [state, setState] = useState<string | null>(null);
  const [pm, setPm] = useState({ cause: "", emotion: "", rule_broken: "", lesson: "" });
  const save = () => postJSON("/api/review/journal/note", { key: t.key, note, demo }).then(() => { setState("Saved."); onSaved(); }).catch((e) => setState(String(e.message ?? e)));
  const savePm = () => b?.decision ? postJSON("/api/review/journal/review", { decision: b.decision, ...pm, demo }).then(() => { setState("Post-mortem saved."); onSaved(); }).catch((e) => setState(String(e.message ?? e))) : undefined;
  const path: Obj[] = t.realised_path ?? [];
  return (
    <>
      <div className="tiles" style={{ gridTemplateColumns: "1fr 1fr" }}>
        <Tile label="P&L" value={t.close ? pnl(t.pnl) : null} why="trade is still open" valueClass={signClass(t.pnl)} />
        <Tile label="R" value={rr(b?.r)} why="needs the Detail Report fills (1R = worst case at entry)" />
      </div>
      <Panel title="Realised path" info="Cumulative realised P&L at each leg close, commissions included.">
        <Chart style={{ height: 130 }} option={{ tooltip: { trigger: "axis" }, grid: { left: 46, right: 10, top: 8, bottom: 22 }, xAxis: { type: "category", data: path.map((p) => p.t?.slice(5, 10)) }, yAxis: { type: "value" }, series: [{ type: "line", step: "end", symbol: "circle", data: path.map((p) => p.v) }] }} />
      </Panel>
      <Panel title="Rule score" info="Each rule that existed on the entry date. A grey tick was not live yet.">
        {(b?.checks as unknown[] | undefined)?.length ? (
          <div style={{ display: "grid", gap: 4 }}>
            {(b!.checks as [string, boolean, boolean][]).map(([k, ok, live]) => (
              <div key={k} style={{ display: "flex", justifyContent: "space-between" }}>
                <span>{CHECK_NAMES[k] ?? k}</span>
                {!live ? <Pill tone="n">not live yet</Pill> : ok ? <Pill tone="g">followed</Pill> : <Pill tone="r">broken</Pill>}
              </div>
            ))}
            {(b?.extreme?.length ?? 0) > 0 && <Banner tone="a" title="Extreme">{(b!.extreme as string[]).join(", ")} was well beyond the plan.</Banner>}
          </div>
        ) : <span className="muted"><Missing why="no fills, so no rule check" /> Needs fills from the Detail Report.</span>}
      </Panel>
      <Panel title="Context at entry" info="The market on the entry date.">
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 4 }}>
          <span className="muted">Risk at entry</span><span className="num">{b?.risk_pct != null ? `${pct(b.risk_pct, false, 2)} of NAV (${money(b.risk0)})` : <>{money(b?.risk0) ?? <Missing why="no fills" />} <Missing why="% of NAV needs C2's account_daily" /></>}</span>
          <span className="muted">VIX</span><span className="num">{num(t.ctx?.vix, 1) ?? <Missing why="no VIX history" />}</span>
          <span className="muted">VIX/VIX3M</span><span className="num">{num(t.ctx?.ivts, 2) ?? <Missing why="no VIX3M history" />}</span>
          <span className="muted">vs 20-day avg</span><span className="num">{pct(t.ctx?.vs_sma20, true) ?? <Missing why="no index history" />}</span>
          <span className="muted">Worst drawdown in trade</span><span className="num">{pct(t.ctx?.maxdn, true) ?? <Missing why="no index history" />}</span>
        </div>
      </Panel>
      <Panel title="Note" info="Written for you from the data. Edit it and it is kept.">
        <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={2000} style={{ width: "100%", background: "var(--code)", color: "var(--text)", border: "1px solid var(--line)", borderRadius: 8, padding: 6, font: "inherit" }} />
        <div style={{ display: "flex", gap: 8, marginTop: 6, alignItems: "center" }}><button className="btn" onClick={save}>Save note</button>{state && <span className="muted">{state}</span>}</div>
      </Panel>
      {t.close && b?.decision && (
        <Panel title="Post-mortem" info="What went wrong or right, in your words. Kept with the decision, not the trade id.">
          <div style={{ display: "grid", gap: 6 }}>
            {(["cause", "emotion", "rule_broken", "lesson"] as const).map((k) => (
              <input key={k} placeholder={k.replace("_", " ")} value={pm[k]} onChange={(e) => setPm({ ...pm, [k]: e.target.value })} style={{ background: "var(--code)", color: "var(--text)", border: "1px solid var(--line)", borderRadius: 6, padding: "5px 8px", font: "inherit" }} />
            ))}
            <button className="btn" onClick={savePm}>Save post-mortem</button>
          </div>
        </Panel>
      )}
      <button className="btn" onClick={onClose}>Close</button>
    </>
  );
}
