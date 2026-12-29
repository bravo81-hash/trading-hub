// Today › Book and events (was Session › Brief, before that the Desk tab):
// the book in KPIs, what is due, alerts, and the heads-up lists. Rules open in a drawer. The regime / readiness / event
// readings are the shell's context strip, so they are not repeated here. Composes other tabs' routes on the client.
import type * as echarts from "echarts";
import { useMemo } from "react";
import { Chart } from "../../ui/Chart";
import { useHub } from "../../shell/context";
import { go } from "../../ui/route";
import { Banner, Column, Info, Missing, Pill, Table, Tag, Tile, V } from "../../ui/components";
import type { Tone } from "../../ui/components";
import { day, num, pct, pnl, signClass } from "../../ui/fmt";
import { J, tok, useGet } from "../market/data";
import { HeadsUpPanel } from "../desk/heads";
import { Foot } from "./ctx";
import { DeskTrade } from "../desk/trade";
import { GREEKS_NOTE, useIbkrTotals } from "../risk/trades/data";

/** Why a panel is empty: the request's error, "loading" while the first answer is on its way, else the reason given. */
const W = (q: { err: string | null; loading: boolean; data: J | null }, why: string) => q.err ?? (q.loading && !q.data ? "loading…" : why);

const ACT: Record<string, { tone: Tone; label: string }> = {
  exit: { tone: "r", label: "Exit" }, close: { tone: "r", label: "Close" }, decide: { tone: "a", label: "Decide" }, review: { tone: "a", label: "Review" },
  marks: { tone: "a", label: "Marks" }, slow: { tone: "b", label: "Slow" }, hold: { tone: "n", label: "Hold" } };
const mine = (a: string) => (r: { account?: string }) => a === "All" || r.account === a;

export function Brief() {
  const { account, openDrawer } = useHub();
  const aq = account && account !== "All" ? `account=${encodeURIComponent(account)}` : "";
  const plans = useGet("/api/risk/plans");
  const limits = useGet(`/api/risk/limits?${aq}`);
  const book = useGet(`/api/risk/book?${aq}`);
  const pnlR = useGet("/api/pnl");
  const pos = useGet("/api/positions");
  const dec = useGet(`/api/decision?${aq}`);   // 11 Dec: the one verdict (same as Check, Enter, Index Trades, header)
  const falls = useGet("/api/review/fall");   // his own fall-from-peak level per account: said when passed, silent when off
  const heads = useGet("/api/desk/heads");
  const text = useGet("/api/desk/tws-text");
  const fly = useGet(`/api/index/fly/overview?${aq}`);
  const ib = useIbkrTotals(account, 0);
  const held = useGet("/api/stocks/held-plans");   // 22 Dec: a stock exit that already fired is a "do today" too, whatever account is picked

  const rows: J[] = useMemo(() => (plans.data?.plans ?? []).filter(mine(account)), [plans.data, account]);
  const due = rows.filter((r) => r.plan.pri <= 2);
  // out of hours most trades read "check the marks": one line for them, so the ones that need a decision are not buried
  const waiting = rows.filter((r) => r.plan.act === "marks"), list = rows.filter((r) => r.plan.act !== "marks");
  const cap = window.innerHeight < 800 ? 4 : 7;
  const acctLim: J | undefined = (limits.data?.accounts ?? []).find((a: J) => account === "All" ? a.over : a.label === account) ?? (limits.data?.accounts ?? [])[0];
  const today: J | null = pnlR.data?.today ?? null;
  const pnlNow = account === "All" ? sumOf(Object.values(today?.accounts ?? {}).map((a: J) => a.nav_change)) : today?.accounts?.[account]?.nav_change;
  const ibkrDay = account === "All" ? sumOf(Object.values(today?.accounts ?? {}).map((a: J) => a.ibkr_daily)) : today?.accounts?.[account]?.ibkr_daily;
  const recon: J | null = pos.data?.result?.recon ?? null;
  const drift = recon ? Object.values(recon.accounts as Record<string, J[]>).flat().filter((f) => f.actionable && !f.acknowledged).length : null;
  const textByKey = Object.fromEntries((text.data?.rows ?? []).map((r: J) => [r.key, r]));
  const entry = (fly.data?.rows ?? []).filter((r: J) => r.status === "ok" && r.decision === "yes");
  const alerts: { tone: Tone; title: string; body: string; to?: () => void }[] = [
    ...(acctLim?.alerts ?? []).map((a: string) => ({ tone: (acctLim.stops?.includes(a) ? "r" : "a") as Tone, title: `Limits ${acctLim.label}`, body: a })),
    ...Object.entries((falls.data?.accounts ?? {}) as Record<string, J>).filter(([a, f]) => (account === "All" || a === account) && (f.state === "over" || f.state === "unknown")).map(([a, f]) => ({
      tone: (f.state === "over" ? "r" : "a") as Tone, title: `Fall from peak ${a}`, to: () => go("review", "scoreboard"),
      body: f.state === "over" ? `${pct(Math.abs(f.now))} down, past your ${pct(f.level, false, 0)}: stop and reassess` : `can't be checked against your ${pct(f.level, false, 0)}: the last account value is from ${day(f.asof) ?? "an unknown day"}` })),
    ...(heads.data?.alerts ?? []).map((a: string) => ({ tone: "a" as Tone, title: "Heads-up", body: a })),
    ...(recon && drift ? [{ tone: "a" as Tone, title: "Reconciliation", body: `${drift} IBKR ↔ ONE difference${drift > 1 ? "s" : ""} to look at` }] : []),
    ...(recon?.ghost_trades?.length ? [{ tone: "a" as Tone, title: "Ghost trades", body: `${recon.ghost_trades.length} trade(s) in ONE with no IBKR position` }] : []),
    ...(held.data?.counts?.act ? [{ tone: "r" as Tone, title: "Stock exits", to: () => go("stocks", "held"),
      body: `${held.data.counts.act} holding${held.data.counts.act > 1 ? "s" : ""} past ${held.data.counts.act > 1 ? "their" : "its"} exit line: ${(held.data.rows as J[]).filter((r) => r.status === "act").map((r) => r.ticker).join(", ")}` }] : []),
    ...(held.data?.counts?.rules ? [{ tone: "a" as Tone, title: "Stock trades", to: () => go("stocks", "held"),
      body: `An exit rule has fired on ${(held.data.rows as J[]).filter((r) => (r.trades ?? []).some((t: J) => t.state === "fired")).map((r) => r.ticker).join(", ")}` }] : []),
    ...entry.map((r: J) => ({ tone: "g" as Tone, title: "Entry window", body: `${r.label}: the FLY verdict says ${r.verdict}` })),
  ];

  const cols: Column<J>[] = [
    { key: "t", label: "Trade", render: (r) => <span style={{ whiteSpace: "nowrap" }}><b>{r.name}</b> <span className="muted">{account === "All" ? r.account : ""}</span></span> },
    { key: "a", label: "Action", render: (r) => <Pill tone={ACT[r.plan.act]?.tone ?? "n"}>{ACT[r.plan.act]?.label ?? r.plan.label}</Pill> },
    { key: "w", label: "Why", render: (r) => <span className="note clip2" title={r.plan.why}>{r.plan.why}</span> },
    { key: "p", label: "P&L", align: "r", render: (r) => r.plan.unverified
      ? <span className="num muted" title={`Not verified: legs without a bid/ask quote (${(r.unquoted ?? []).join("; ")}). Check in TWS or ONE.`}>{pnl(r.pnl_now)} ?</span>
      : <span className={`num ${signClass(r.pnl_now)}`}>{pnl(r.pnl_now)}</span> },
    { key: "d", label: "DTE", align: "r", render: (r) => <span className="num">{num(r.plan.dte)}</span> },
    { key: "dit", label: "DIT", align: "r", render: (r) => <span title={r.entered ? `Opened ${day(r.entered)}` : undefined}><V v={r.dit != null ? String(r.dit) : null} why="ONE has no open date for this trade" /></span> },
  ];
  const open = (r: J) => openDrawer({ wide: true, title: r.name, sub: `${r.strategy ?? "no card"} · ${r.account} · ${r.plan.label}`,
    body: <DeskTrade key={r.key} r={r} text={textByKey[r.key]} /> });
  // The limit with the largest part used (BUG-73: this compared every A14's worst case together with the limit for one).
  const near = acctLim?.tightest, risk = near ? { val: near.pct, lim: near.limit, what: `${near.what}${acctLim.stress?.guessed ? ", estimate" : ""}` } : null;

  const dv = dec.data?.verdict;
  // The whole book against an index move (today's curve), so the empty half of the panel shows the book's shape.
  const bk = book.data?.status === "ok" && Array.isArray(book.data.xs) ? book.data : null;
  const bookOpt = useMemo<echarts.EChartsOption>(() => {
    if (!bk) return {};
    const pts = bk.xs.map((x: number, j: number) => [100 * x, bk.total.today[j]]);
    return {
      tooltip: { trigger: "axis", valueFormatter: (v) => pnl(v as number) ?? "—" },
      grid: { left: 52, right: 14, top: 16, bottom: 22 },
      xAxis: { type: "value", min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => `${v > 0 ? "+" : ""}${v}%` } },
      yAxis: { type: "value", axisLabel: { formatter: (v: number) => (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(0)}k` : String(v)) } },
      series: [{ name: "Book today", type: "line", showSymbol: false, data: pts, lineStyle: { color: tok("--blue"), width: 2 }, itemStyle: { color: tok("--blue") }, areaStyle: { color: tok("--blue-bg") },
        markLine: { symbol: "none", silent: true, lineStyle: { color: tok("--amber"), type: "dotted" }, label: { formatter: "now", color: tok("--amber") }, data: [{ xAxis: 0 }] } }],
    };
  }, [bk]);
  return (
    <div className="td-body" style={{ gridTemplateRows: "auto minmax(0, 1fr) auto" }}>
      <div className="tiles compact" style={{ gridTemplateColumns: "repeat(6, minmax(0, 1fr))" }}>
        <Tile label="Open risk · % NAV" info="A14 ids at their worst case, added up, against your cap; with no open A14 trade, the book's loss on a stress day against your stress limit (Book › Limits)."
          value={pct(risk?.val)} why={limits.err ?? acctLim?.reason ?? "limits not checked yet"}
          sub={acctLim && risk ? `${acctLim.label} · ${risk.what} · ${risk.lim != null ? `limit ${pct(risk.lim)}` : "limit not set"}` : undefined}
          meter={risk && risk.val != null && risk.lim ? { fill: Math.min(risk.val / risk.lim, 1), tone: acctLim.over ? "r" : "a", limit: 1 } : undefined}
          onClick={() => go("risk", "limits")} />
        <Tile label={today?.old ? `P&L of ${day(today.session)}` : "Today's P&L"} info="NAV change since the prior close (Book › P&L); IBKR's own daily figure underneath."
          value={pnl(pnlNow)} why={W(pnlR, "no NAV capture today yet")} valueClass={signClass(pnlNow)}
          sub={ibkrDay != null ? `NAV change · IBKR ${pnl(ibkrDay)}` : "NAV change"} onClick={() => go("risk", "today")} />
        <Tile label="Market +1% / Θ" info={GREEKS_NOTE}
          value={ib.t?.theta != null && ib.t.move_up_1pct != null ? `${pnl(ib.t.move_up_1pct)} / ${pnl(ib.t.theta)}` : null} why={ib.why}
          sub={ib.t ? `IBKR · −1% ${pnl(ib.t.move_down_1pct) ?? "—"} · vega ${pnl(ib.t.vega) ?? "—"}` : undefined} onClick={() => go("risk", "greeks")} />
        <Tile label="Due today" info="Open trades whose plan says exit, close, decide or review."
          value={plans.data?.status === "ok" ? String(due.length) : null} why={W(plans, plans.data?.why ?? "no plans yet")} valueClass={due.length ? "dn" : undefined}
          sub={plans.data?.status === "ok" ? Object.entries(countBy(due, (x) => x.plan.act)).map(([k, n]) => `${n} ${k}`).join(" · ") || "nothing due" : undefined}
          onClick={() => go("today", "trade")} />
        <Tile label="Reconciliation" info="IBKR is the source of truth; ONE is checked against it (Book › ONE check)."
          value={recon ? (drift ? `${drift} to check` : "Matched") : null} why={W(pos, "positions not checked yet")} valueClass={recon && !drift ? "up" : undefined}
          sub={recon ? <>{recon.ghost_trades?.length ? <Pill tone="a">{recon.ghost_trades.length} ghost</Pill> : <Pill tone="g">0 ghost</Pill>} {recon.unsettled_trades?.length ? <Pill tone="a">{recon.unsettled_trades.length} unsettled</Pill> : null}</> : undefined}
          onClick={() => go("positions")} />
        <Tile label="Today" info="The day's one verdict: the same cards, sizes and verdict every other screen shows (one decision snapshot)."
          value={dv?.label?.split(" · ")[0] ?? null} why={W(dec, "decision not built yet")}
          valueClass={({ g: "up", r: "dn", a: "wa" } as Record<string, string>)[dv?.tone ?? ""]}
          sub={dv ? <span title={`${dv.label}: ${dv.why}`}>{[...dv.label.split(" · ").slice(1), dv.why].join(" · ")}</span> : undefined} onClick={() => go("today", "new")} />
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1.25fr) minmax(0, 1fr)", gap: 10, minHeight: 0 }}>
        <div className="panel" style={{ display: "flex", flexDirection: "column", minHeight: 0, overflow: "hidden" }}>
          {plans.data?.demo && <Banner tone="a" title="Demo data">Risk inputs are a synthetic book until the live feed has run.</Banner>}
          <div className="ph"><h3>Do today<Info text="Click a trade for its risk graph, plan, legs and TWS text." /></h3>
            <button className="link" onClick={() => go("today", "trade")}>Work these →</button></div>
          {plans.data?.unpriced?.length > 0 && <div className="note wa">{plans.data.unpriced.length} open trade(s) not priced, so not planned: {plans.data.unpriced.map((u: J) => u.name).join(" · ")}</div>}
          <Table columns={cols} rows={plans.data?.status === "ok" ? list.slice(0, cap) : null} rowKey={(x) => x.key} onRowClick={open}
            empty={waiting.length ? "Nothing to decide yet." : "No open trades with a card in this account."} missingWhy={W(plans, plans.data?.why ?? "no option marks yet")} />
          {list.length > cap && <div className="note">+{list.length - cap} more in <a onClick={() => go("risk", "plans")}>Book › Exit plans</a></div>}
          {waiting.length > 0 && <div className="note" title={waiting.map((r) => `${r.name}: ${pnl(r.pnl_now) ?? "—"} (not verified)`).join("\n")}>{waiting.length} trade{waiting.length > 1 ? "s" : ""} waiting for live option quotes before a target or stop can be called. <a onClick={() => go("risk", "plans")}>See them →</a></div>}
          <div className="ph" style={{ marginTop: 10 }}><h3>Book against market moves</h3>
            <span className="muted" style={{ fontSize: 11 }}><Tag kind="model" /> {bk?.worst ? <>worst in range <span className="dn">{pnl(bk.worst.pnl)}</span> · </> : null}<a onClick={() => go("risk", "bookmove")}>What-if →</a></span></div>
          {bk ? <Chart option={bookOpt} style={{ flex: "1 1 0", height: "auto", minHeight: 90 }} />
            : <div className="muted" style={{ flex: 1 }}><Missing why={W(book, book.data?.why ?? "no option marks yet")} /> No book curve yet.</div>}
        </div>
        <div style={{ display: "grid", gridTemplateRows: "auto minmax(0, 1fr)", gap: 10, minHeight: 0 }}>
          <div className="panel">
            <div className="ph"><h3>Alerts</h3><span className="muted" style={{ fontSize: 11 }}>{alerts.length || ""}</span></div>
            <div style={{ display: "grid", gap: 4, flex: "none" }}>
              {alerts.length ? alerts.slice(0, 4).map((a, i) => <div key={i} className="clip1" title={a.body}><Pill tone={a.tone}>{a.title}</Pill> {a.to ? <a onClick={a.to}>{a.body}</a> : a.body}</div>)
                : <div className="muted">{heads.data && limits.data ? "No alerts." : <Missing why="alert sources not read yet" />}</div>}
              {alerts.length > 4 && <div className="note" title={alerts.slice(4).map((a) => `${a.title}: ${a.body}`).join("\n")}>+{alerts.length - 4} more</div>}
            </div>
          </div>
          <HeadsUpPanel />
        </div>
      </div>
      <Foot />
    </div>
  );
}

function sumOf(xs: (number | null | undefined)[]): number | null {
  return xs.length && xs.every((x) => typeof x === "number") ? (xs as number[]).reduce((a, b) => a + b, 0) : null;
}

function countBy<T>(xs: T[], f: (x: T) => string): Record<string, number> {
  return xs.reduce((m, x) => { const k = f(x); m[k] = (m[k] ?? 0) + 1; return m; }, {} as Record<string, number>);
}

