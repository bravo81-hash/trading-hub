// Quick screen (22 Dec 2026, from the old separate Stocks page): a whole watchlist at a glance from the daily bars already
// saved, in about a second. Find ideas stays the real build (fresh bars, option chains, verdicts); this only shows which
// charts are worth it. The structures are the hub's own order of preference for the chart, so it can't disagree with Ideas.
import { useMemo, useState } from "react";
import { postJSON } from "../../ui/api";
import { Column, Missing, Panel, Pill, Tag, V, type Tone } from "../../ui/components";
import { FitTable } from "../../ui/fit";
import { money, num, pct, signClass } from "../../ui/fmt";
import { ivTone, ok, stateTone, useGet } from "./data";
import { Check, Err, Row, Seg, Spark, TextBox } from "./parts";

type Plan = { key: string; name: string };
type R = {
  ticker: string; state: string; reasons: string[]; close: number; date: string; before_close: boolean; undated: boolean; ret1: number | null; score: number; iv: number | null; iv_date: string | null; iv_old: boolean; iv_regime: string; iv_basis: string;
  hv20: number | null; rs20: number | null; rvol: number | null; pos20: number | null; lo20: number; hi20: number; spark: number[]; plan: Plan[];
  held: boolean | null; idea: { verdict: string; best: string | null; at: string | null } | null;
};
type Resp = { status: string; why: string | null; rows: R[]; lists: string[]; available: Record<string, number>; screened: number; with_plan: number; no_bars: string[]; bars_as_of: string | null; sessions_behind: number | null; older_bars: string[]; before_close: string[]; undated: string[]; basis: string };

const VTONE: Record<string, Tone> = { Take: "g", Watch: "a", Held: "b", Skip: "n" };
const SORTS = [
  { id: "score", label: "Best fit", title: "Names with a structure first, then the chart score Ideas uses" },
  { id: "rs", label: "Strength", title: "Strongest against SPY over the last 20 sessions" },
  { id: "vol", label: "Volume", title: "Busiest against its own 50-day average" },
  { id: "iv", label: "IV", title: "Richest implied volatility against realised" },
  { id: "az", label: "A–Z" },
] as const;
type Sort = (typeof SORTS)[number]["id"];
const LOW = -1e9;
const ORDER: Record<Sort, (a: R, b: R) => number> = {
  score: (a, b) => Number(b.plan.length > 0) - Number(a.plan.length > 0) || b.score - a.score,
  rs: (a, b) => (b.rs20 ?? LOW) - (a.rs20 ?? LOW), vol: (a, b) => (b.rvol ?? LOW) - (a.rvol ?? LOW),
  iv: (a, b) => (b.iv && b.hv20 ? b.iv / b.hv20 : LOW) - (a.iv && a.hv20 ? a.iv / a.hv20 : LOW), az: (a, b) => a.ticker.localeCompare(b.ticker),
};

export function QuickScreen({ account, onOpen }: { account: string; onOpen: (t: string, prefer?: string | null) => void }) {
  const [lists, setLists] = useState<string[] | null>(null);
  const [q, setQ] = useState("");
  const [state, setState] = useState("all");
  const [fit, setFit] = useState(false);
  const [sort, setSort] = useState<Sort>("score");
  const g = useGet<Resp>(`/api/stocks/screen${lists ? `?lists=${encodeURIComponent(lists.join(","))}` : ""}`);
  const d = g.data, on = d?.lists ?? lists ?? [];
  const [upd, setUpd] = useState<{ busy?: boolean; text?: string; bad?: boolean }>({});
  const update = () => {
    setUpd({ busy: true });
    postJSON<{ asked: number; updated: number; late: string[] }>("/api/stocks/screen/update", { lists: on })
      .then((r) => { setUpd({ text: r.late.length ? `${r.updated} of ${r.asked} updated; no newer bar for ${r.late.join(", ")}` : r.asked ? `${r.updated} updated` : "already up to date", bad: r.late.length > 0 }); g.reload(); })
      .catch((e) => setUpd({ text: String(e.message ?? e), bad: true }));
  };
  const states = useMemo(() => [...new Set((d?.rows ?? []).map((r) => r.state))].sort(), [d]);
  const rows = useMemo(() => {
    const t = q.trim().toUpperCase();
    return d ? d.rows.filter((r) => (!t || r.ticker.includes(t)) && (state === "all" || r.state === state) && (!fit || r.plan.length > 0)).sort(ORDER[sort]) : null;
  }, [d, q, state, fit, sort]);
  const toggle = (n: string, v: boolean) => { const next = v ? [...on, n] : on.filter((x) => x !== n); if (next.length) setLists(next); };

  const cols: Column<R>[] = [
    { key: "t", label: "Ticker", render: (r) => <><b>{r.ticker}</b>{r.held && <span className="tag" title="You hold this name">held</span>}</> },
    { key: "sp", label: "60 days", render: (r) => <Spark vals={r.spark} /> },
    { key: "s", label: "Chart state", render: (r) => <span title={r.reasons.join("\n")}><Pill tone={stateTone(r.state)}>{r.state}</Pill></span> },
    { key: "c", label: "Close", align: "r", render: (r) => <span title={r.before_close ? `price when saved, before the close of ${r.date}` : r.undated ? `${r.date}, but nobody knows when it was saved: it may be from before the close` : `close of ${r.date}`}>{money(r.close)}{d && r.date !== d.bars_as_of ? <span className="wa"> old</span> : r.before_close ? <span className="wa"> early</span> : r.undated && <span className="wa"> time?</span>}</span> },
    { key: "d", label: "Day", align: "r", render: (r) => <V v={pct(r.ret1, true)} why="no earlier close" className={signClass(r.ret1)} /> },
    { key: "rs", label: "vs SPY 20d", align: "r", title: "20-session return minus SPY's", render: (r) => <V v={ok(r.rs20) ? `${pct(r.rs20, true)}` : null} why="needs 21 closes of this name and SPY" className={signClass(r.rs20)} /> },
    { key: "v", label: "Vol ×", align: "r", title: "Last volume against its 50-day average", render: (r) => <V v={ok(r.rvol) ? `${r.rvol.toFixed(1)}×` : null} why="no volume average" className={ok(r.rvol) && r.rvol >= 1.5 ? "up" : ""} /> },
    { key: "p", label: "20-day range", align: "r", title: "0% = at the 20-day low, 100% = at the high", render: (r) => <span title={`${num(r.lo20, 2)} – ${num(r.hi20, 2)}`}><V v={ok(r.pos20) ? `${r.pos20}%` : null} why="flat range" /></span> },
    { key: "iv", label: "IV", render: (r) => r.iv == null ? <Missing why="no saved implied volatility for this name yet: the daily IV sweep adds it" />
      : <span title={`${r.iv_basis}\nsaved ${r.iv_date}`}><Pill tone={ivTone(r.iv_regime)}>{r.iv_regime}</Pill> <span className="num">{pct(r.iv, false, 0)}</span>{r.iv_old && <span className="wa"> old</span>}</span> },
    { key: "pl", label: "Structures to look at", render: (r) => r.plan.length
      ? <span title={r.plan.map((p, i) => `${i + 1}. ${p.name}`).join("\n")}>{r.plan[0].name}{r.plan.length > 1 && <span className="muted"> +{r.plan.length - 1}</span>}</span>
      : <span className="muted" title={r.reasons.join("\n")}>none for this chart</span> },
    { key: "i", label: "Last Ideas", title: "What the last Find ideas build said about this name", render: (r) => r.idea ? <span title={r.idea.best ?? undefined}><Pill tone={VTONE[r.idea.verdict] ?? "n"}>{r.idea.verdict === "Skip" ? "No trade" : r.idea.verdict}</Pill></span> : <span className="muted">not checked</span> },
  ];
  return (
    <div className="qscreen"><Panel title={<>Quick screen <Tag kind="heuristic" /></>} info={d?.basis ?? "Saved daily bars only, no option chain."}
      right={d && <span className="note">{d.screened} names · {d.with_plan} with a structure · bars to {d.bars_as_of ?? "—"}{ok(d.sessions_behind) && d.sessions_behind > 0 && <b className="wa"> ({d.sessions_behind} session{d.sessions_behind > 1 ? "s" : ""} behind)</b>}
        {d.no_bars.length > 0 && <span className="wa" title={d.no_bars.join(", ")}> · {d.no_bars.length} without saved bars</span>}
        {d.before_close.length > 0 && <span className="wa" title={`Saved while the market was still open, so these are not the day's closes. Update bars fetches them.\n${d.before_close.join(", ")}`}> · {d.before_close.length} saved before the close</span>}
        {d.undated.length > 0 && <span className="wa" title={`Nobody knows when these were saved, so they may be from before the close. Update bars fetches them.\n${d.undated.join(", ")}`}> · {d.undated.length} of unknown time</span>}
        {d.older_bars.length > 0 && <span className="wa" title={d.older_bars.join(", ")}> · {d.older_bars.length} on older bars</span>}
        {upd.text && <span className={upd.bad ? "wa" : "muted"} title={upd.text}> · {upd.text.slice(0, 48)}{upd.text.length > 48 && "…"}</span>}
        <button className="link" style={{ marginLeft: 8 }} disabled={upd.busy || !on.length} onClick={update} title="Free daily bars (Yahoo) for the names that are behind. No option chains.">{upd.busy ? "Updating…" : "Update bars"}</button></span>}>
      <Row gap={12}>
        <details style={{ position: "relative" }}>
          <summary className="btn" style={{ cursor: "pointer", listStyle: "none" }}>Lists: {on.length ? on.join(", ") : "…"} ▾</summary>
          <div className="panel" style={{ position: "absolute", zIndex: 5, top: "110%", left: 0, display: "grid", gridTemplateColumns: "repeat(2, max-content)", gap: "6px 16px" }}>
            {Object.entries(d?.available ?? {}).map(([n, k]) => <Check key={n} checked={on.includes(n)} onChange={(v) => toggle(n, v)}>{n} <span className="dim">{k}</span></Check>)}
          </div>
        </details>
        <TextBox label="Find a ticker" value={q} onChange={setQ} placeholder="Ticker" width={90} />
        <select aria-label="Chart state" className="chip" value={state} onChange={(e) => setState(e.target.value)}>
          <option value="all">Every chart state</option>{states.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <Check checked={fit} onChange={setFit}>Only with a structure</Check>
        <span style={{ marginLeft: "auto" }}><Seg items={[...SORTS]} value={sort} onChange={setSort} /></span>
      </Row>
      <Err e={g.err} title="Quick screen not loaded" />
      {!g.err && <FitTable columns={cols} rows={rows} rowKey={(r) => r.ticker} onRowClick={(r) => onOpen(r.ticker, r.plan[0]?.key ?? null)}
        empty={d?.why ?? "No name matches these filters."} missingWhy="loading" />}
      <div className="note" style={{ marginTop: 6 }}>Click a name for its chart and its structures ({account}). Find ideas reads fresh bars and real option chains.</div>
    </Panel></div>
  );
}
