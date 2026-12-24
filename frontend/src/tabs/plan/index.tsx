// Book › Trade plans (24 Dec 2026, Bhavik: "so that I always know what is happening and what to do at any given time"): every open
// trade on one calendar. Left what to do today, in the middle the dates to come, right where its P&L stands between stop and target.
import { useMemo } from "react";
import { Banner, Missing, Pill, useSorted, type Column } from "../../ui/components";
import { day, pnl0, signClass } from "../../ui/fmt";
import { usePick } from "../../ui/pickbar";
import { Pager, useRows } from "../../ui/pagelist";
import { goWith } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useGet } from "../market/data";
import { days, ICON, TONE, type All, type Row, type Slim } from "./logic";
import { inDays, sh } from "./Parts";

const AHEAD = 45;
const COLS: Column<Row>[] = [
  { key: "do", label: "To do", sort: (r) => r.do.rank, render: () => null }, { key: "next", label: "Next date", sort: (r) => r.plan?.next?.date ?? "9", render: () => null }, { key: "t", label: "Ticker", sort: (r) => r.underlying, render: () => null },
  { key: "p", label: "P&L", sort: (r) => r.pnl, render: () => null }];
const MARK = { time: "--red", roll: "--amber", event: "--violet", expiry: "--muted", enter: "--blue", macro: "--dim" };

export default function Plans() {
  const { account, refreshTick } = useHub();
  const g = useGet("/api/plan", refreshTick), d = g.data as All | null;
  const mine = useMemo(() => (d?.status === "ok" ? d.trades.filter((r) => account === "All" || r.account === account) : null), [d, account]);
  const pick = usePick(mine, (r) => ({ name: r.name, ticker: r.underlying, strategy: r.strategy ?? r.shape, expiries: r.expiries ?? [r.expiry] }), true);
  const s = useSorted(COLS, pick.rows), rows = s.rows ?? [];
  const { ref, n, page, setPage } = useRows(rows.length, 41);
  if (!d || !mine) return <Banner tone={g.err ? "r" : "n"} title={g.err ? "Couldn't load your plans" : d ? "No trades to show" : "Loading your plans…"}>{g.err ?? d?.why}</Banner>;
  const now = mine.filter((r) => r.do.rank <= 1), week = mine.filter((r) => r.do.rank > 1 && r.plan?.next && r.plan.next.days <= 7);
  const x = (date: string) => days(d.today, date) / AHEAD, weeks = d.days.filter((e, i) => i > 0 && days(d.days[i - 1], e) > 1);
  return (
    <div className="pa fit panel">
      <div className="pa-top">
        <span className="big"><b className={now.length ? "dn" : "up"}>{now.length}</b> to act on today</span><span className="big"><b className={week.length ? "wa" : ""}>{week.length}</b> with a date in the next 7 days</span><span className="big"><b>{mine.length - now.length - week.length}</b> to leave alone</span>
        <span className="spacer" />{pick.bar}
      </div>
      <div className="pa-h num"><span className="sorts">{COLS.map((c) => <button key={c.key} className={`th-sort ${s.at?.key === c.key ? "on" : ""}`} onClick={() => s.click(c.key)}>{c.label}<i>{s.at?.key === c.key ? (s.at.desc ? "▼" : "▲") : ""}</i></button>)}</span>
        <span className="axis"><b style={{ left: 0 }}>Today</b>{weeks.filter((w) => x(w) > 0.06 && x(w) < 0.96).map((w) => <i key={w} style={{ left: `${100 * x(w)}%` }}>{sh(w)}</i>)}</span><span className="mny"><b>P&L</b><span>Stop to target</span></span></div>
      <div className="pa-rows" ref={ref}>
        {rows.slice(page * n, (page + 1) * n).map((r) => (
          <button key={r.id} className="pa-row" onClick={() => goWith("risk", "manage", { id: r.id, v: "plan" })} title={`${r.name} (${r.account})\n${r.do.why}\nClick for the whole plan`}>
            <span className="who"><Pill tone={r.do.tone}>{r.do.label}</Pill><b>{r.underlying}</b><span className="nm">{r.name}</span></span>
            <span className="lane">{weeks.filter((w) => x(w) < 0.99).map((w) => <i key={w} className="wk" style={{ left: `${100 * x(w)}%` }} />)}
              {r.plan ? <Dates r={r} x={x} today={d.today} /> : <em className="muted">{r.why_no_plan}</em>}</span>
            <span className="mny num"><Meter r={r} /></span>
          </button>))}
        {!rows.length && <p className="muted" style={{ padding: 8 }}>{pick.on ? "No trade matches the filter." : "No open trades in this account."}</p>}
      </div>
      <div className="pa-foot"><span><i style={{ color: "var(--red)" }}>{ICON.time}</i> Out by</span><span><i style={{ color: "var(--amber)" }}>{ICON.roll}</i> Roll by</span><span><i style={{ color: "var(--violet)" }}>{ICON.event}</i> Before earnings or ex-dividend</span><span><i>{ICON.expiry}</i> Expires</span><span className="spacer" /><Pager total={rows.length} n={n} page={page} setPage={setPage} /></div>
    </div>
  );
}

function Dates({ r, x, today }: { r: Row; x: (d: string) => number; today: string }) {
  const p = r.plan!, marks = p.marks.filter((m) => m.kind !== "enter" && m.kind !== "macro" && m.date >= today && x(m.date) <= 1), last = Math.min(x(p.first), 1);
  const clear = Math.max(0, ...marks.map((m) => x(m.date)).filter((v) => v < 0.16));   // the words for today start after a mark that is only days away
  return <>
    <i className="life" style={{ width: `${100 * Math.max(last, 0)}%` }} />
    {marks.filter((m) => m.start).map((m) => { const a = Math.max(x(m.start!), 0); return <i key={`w${m.date}`} className="win" style={{ left: `${100 * a}%`, width: `${100 * (x(m.date) - a)}%` }} />; })}
    {marks.map((m, i) => <i key={i} className="mk" style={{ left: `${100 * x(m.date)}%`, color: `var(${MARK[m.kind]})` }} title={`${m.label}, ${day(m.date)} (${inDays(days(today, m.date))})`}>{ICON[m.kind]}</i>)}
    {p.next?.days === 0 ? <em className="lbl dn" style={{ left: `calc(${100 * clear}% + 16px)` }}><b>{p.next.label} today</b></em>
      : p.next && x(p.next.date) <= 1 ? <em className="lbl" style={x(p.next.date) > 0.72 ? { right: `${100 * (1 - x(p.next.date)) + 1.6}%` } : { left: `${100 * x(p.next.date) + 1.6}%` }}>{p.next.label} {sh(p.next.date)}</em>
        : p.next ? <em className="lbl muted" style={{ right: 4 }}>{p.next.label} {sh(p.next.date)} →</em> : null}
  </>;
}

/** Where its P&L is between the stop (left) and the target (right); beside it the rule nearest to firing. */
function Meter({ r }: { r: Row }) {
  const rules: Slim[] = r.plan?.rules ?? [], usd = (k: string) => rules.find((q) => q.kind === k)?.usd ?? null, stop = usd("stop") ?? r.plan?.max_loss ?? null, target = usd("target");
  const money = r.pnl == null ? <b><Missing why={r.why_no_pnl ?? "not priced"} /></b> : <b className={signClass(r.pnl)}>{pnl0(r.pnl)}</b>;
  const hot = [...rules].filter((q) => q.state === "fired" || q.state === "soon").sort((a, b) => (a.state === b.state ? 0 : a.state === "fired" ? -1 : 1))[0];
  const blind = hot ? [] : rules.filter((q) => q.state === "missing");
  const at = (v: number) => (v >= 0 ? 50 + 50 * Math.min(v / target!, 1) : 50 - 50 * Math.min(v / stop!, 1));
  return <>
    {money}
    {target && stop ? <span className="bar" title={`Stop ${pnl0(stop)}, target ${pnl0(target)}`}><i className="mid" />{r.pnl != null && <i className="fill" style={{ left: `${Math.min(50, at(r.pnl))}%`, width: `${Math.abs(at(r.pnl) - 50)}%`, background: `var(${r.pnl >= 0 ? "--green" : "--red"})` }} />}</span>
      : <span className="bar none" title={target ? "No stop on this card" : "No fixed target on this card"} />}
    <span className="hot" style={{ color: hot ? `var(${TONE[hot.state!]})` : blind.length ? "var(--amber)" : "var(--dim)" }} title={hot?.now ?? (blind.length ? `Not checked: ${blind.map((q) => `${q.title} (${q.now})`).join("; ")}` : undefined)}>{hot ? `${ICON[hot.kind]} ${hot.state === "fired" ? "reached" : "near"}` : blind.length ? "? unchecked" : "clear"}</span>
  </>;
}
