// Desk (C8): the landing page. H1/H3 today (KPIs, do today, regime, pick, events, alerts), D5 heads-up, J2 orders &
// alerts text, H2 + H5 rules. It composes the other tabs' routes on the client (as OD's Now/Actions did) plus /api/desk/*.
import { useMemo, useState } from "react";
import { useHub } from "../../shell/context";
import { go, useRoute } from "../../ui/route";
import { Banner, Column, Missing, Panel, Pill, SubTabs, Table, Tag, Tile, TwsText, V } from "../../ui/components";
import type { Tone } from "../../ui/components";
import { day, greek, num, pct, pnl, signClass, timeET } from "../../ui/fmt";
import { J, sizeLabel, sizeTone, useGet } from "../market/data";
import { HeadsUp } from "./heads";
import { Rules } from "./rules";
import { DeskTrade } from "./trade";

/** Why a panel is empty: the request's error, "loading" while the first answer is on its way, else the reason given. */
const W = (q: { err: string | null; loading: boolean; data: J | null }, why: string) => q.err ?? (q.loading && !q.data ? "loading…" : why);

type Sub = "today" | "heads" | "orders" | "rules";
const SUBS: { id: Sub; label: string }[] = [
  { id: "today", label: "Today" }, { id: "heads", label: "Heads-up" }, { id: "orders", label: "Orders & alerts" }, { id: "rules", label: "Rules" }];

const ACT: Record<string, { tone: Tone; label: string }> = {
  exit: { tone: "r", label: "Exit" }, close: { tone: "r", label: "Close" }, decide: { tone: "a", label: "Decide" }, review: { tone: "a", label: "Review" },
  marks: { tone: "a", label: "Marks" }, slow: { tone: "b", label: "Slow" }, hold: { tone: "n", label: "Hold" } };
const mine = (a: string) => (r: { account?: string }) => a === "All" || r.account === a;

export default function DeskTab() {
  const { sub } = useRoute();
  const s: Sub = (SUBS.find((x) => x.id === sub)?.id ?? "today");
  return (
    <>
      <SubTabs items={SUBS} value={s} onChange={(id) => go("desk", id)} />
      {s === "today" && <Today />}
      {s === "heads" && <HeadsUp />}
      {s === "orders" && <Orders />}
      {s === "rules" && <Rules />}
    </>
  );
}

function Today() {
  const { account, openDrawer } = useHub();
  const aq = account && account !== "All" ? `account=${encodeURIComponent(account)}` : "";
  const plans = useGet("/api/risk/plans");
  const limits = useGet(`/api/risk/limits?${aq}`);
  const book = useGet(`/api/risk/book?${aq}`);
  const pnlR = useGet("/api/pnl");
  const pos = useGet("/api/positions");
  const reg = useGet("/api/market/regime");
  const rd = useGet("/api/market/readiness");
  const pick = useGet(`/api/index/pick?${aq}`);
  const heads = useGet("/api/desk/heads");
  const text = useGet("/api/desk/tws-text");
  const fly = useGet(`/api/index/fly/overview?${aq}`);

  const rows: J[] = useMemo(() => (plans.data?.plans ?? []).filter(mine(account)), [plans.data, account]);
  const due = rows.filter((r) => r.plan.pri <= 2);
  const acctLim: J | undefined = (limits.data?.accounts ?? []).find((a: J) => account === "All" ? a.over : a.label === account) ?? (limits.data?.accounts ?? [])[0];
  const today: J | null = pnlR.data?.today ?? null;
  const pnlNow = account === "All" ? sumOf(Object.values(today?.accounts ?? {}).map((a: J) => a.nav_change)) : today?.accounts?.[account]?.nav_change;
  const ibkrDay = account === "All" ? sumOf(Object.values(today?.accounts ?? {}).map((a: J) => a.ibkr_daily)) : today?.accounts?.[account]?.ibkr_daily;
  const recon: J | null = pos.data?.result?.recon ?? null;
  const drift = recon ? Object.values(recon.accounts as Record<string, J[]>).flat().filter((f) => f.actionable && !f.acknowledged).length : null;
  const textByKey = Object.fromEntries((text.data?.rows ?? []).map((r: J) => [r.key, r]));
  const entry = (fly.data?.rows ?? []).filter((r: J) => r.status === "ok" && r.decision === "yes");
  const alerts: { tone: Tone; title: string; body: string }[] = [
    ...(acctLim?.alerts ?? []).map((a: string) => ({ tone: "r" as Tone, title: `Limits ${acctLim.label}`, body: a })),
    ...(heads.data?.alerts ?? []).map((a: string) => ({ tone: "a" as Tone, title: "Heads-up", body: a })),
    ...(recon && drift ? [{ tone: "a" as Tone, title: "Reconciliation", body: `${drift} IBKR ↔ ONE difference${drift > 1 ? "s" : ""} to look at` }] : []),
    ...(recon?.ghost_trades?.length ? [{ tone: "a" as Tone, title: "Ghost trades", body: `${recon.ghost_trades.length} trade(s) in ONE with no IBKR position` }] : []),
    ...entry.map((r: J) => ({ tone: "g" as Tone, title: "Entry window", body: `${r.label}: the FLY verdict says ${r.verdict}` })),
  ];

  const cols: Column<J>[] = [
    { key: "t", label: "Trade", render: (r) => <><b>{r.name}</b> <span className="muted">{account === "All" ? r.account : ""}</span></> },
    { key: "s", label: "Strategy", render: (r) => r.strategy ?? <Missing why="ONE name matches no strategy card" /> },
    { key: "a", label: "Action", render: (r) => <Pill tone={ACT[r.plan.act]?.tone ?? "n"}>{ACT[r.plan.act]?.label ?? r.plan.label}</Pill> },
    { key: "w", label: "Why", render: (r) => <span className="note">{r.plan.why}</span> },
    { key: "p", label: "P&L", align: "r", render: (r) => <span className={`num ${signClass(r.pnl_now)}`}>{pnl(r.pnl_now)}</span> },
    { key: "d", label: "DTE", align: "r", render: (r) => <span className="num">{num(r.plan.dte)}</span> },
    { key: "en", label: "Entry", render: (r) => <V v={day(r.entered)} why="ONE has no open date for this trade" /> },
    { key: "dit", label: "DIT", align: "r", render: (r) => <V v={r.dit != null ? String(r.dit) : null} why="ONE has no open date for this trade" /> },
  ];
  const open = (r: J) => openDrawer({ wide: true, title: r.name, sub: `${r.strategy ?? "no card"} · ${r.account} · ${r.plan.label}`,
    body: <DeskTrade key={r.key} r={r} text={textByKey[r.key]} /> });
  // A14 worst cases when an A14 id is open; otherwise the whole book on a stress day (both from /api/risk/limits)
  const risk = acctLim?.a14 ? { val: acctLim.a14.worst_pct, lim: acctLim.a14.lim, what: "A14 worst case" }
    : acctLim?.stress ? { val: acctLim.stress.pct, lim: acctLim.stress.limit, what: `${acctLim.stress.move}% day` } : null;
  const big = reg.data?.big_move, banner = reg.data?.banner, r = rd.data;
  const ev = [...(heads.data?.macro ?? []).filter((e: J) => (e.importance ?? 0) >= 1 || ["CPI", "FOMC", "Payrolls", "PCE", "GDP"].includes(e.kind)).slice(0, 4),
    ...(heads.data?.earnings ?? []).filter((e: J) => e.top).slice(0, 2).map((e: J) => ({ date: e.when, title: `${e.sym} earnings`, zones: e.zones, kind: e.session }))]
    .sort((a, b) => String(a.date).localeCompare(String(b.date))).slice(0, 5);

  return (
    <>
      {plans.data?.demo && <Banner tone="a" title="Demo data">Risk inputs are a synthetic book until the live feed has run.</Banner>}
      <div className="tiles">
        <Tile label="Open risk · % NAV" info="A14 ids at their worst case, added up, against your cap; with no open A14 trade, the book's loss on a stress day against your stress limit (Risk & P&L → Limits)."
          value={pct(risk?.val)} why={limits.err ?? acctLim?.reason ?? "limits not checked yet"}
          sub={acctLim && risk ? `${acctLim.label} · ${risk.what} · ${risk.lim != null ? `limit ${pct(risk.lim)}` : "limit not set"}` : undefined}
          meter={risk && risk.val != null && risk.lim ? { fill: Math.min(risk.val / risk.lim, 1), tone: acctLim.over ? "r" : "a", limit: 1 } : undefined}
          onClick={() => go("risk", "limits")} />
        <Tile label="Today's P&L" info="NAV change since the prior close (P&L tab); IBKR's own daily figure underneath."
          value={pnl(pnlNow)} why={W(pnlR, "no NAV capture today yet")} valueClass={signClass(pnlNow)}
          sub={ibkrDay != null ? `IBKR ${pnl(ibkrDay)}` : undefined} onClick={() => go("risk", "today")} />
        <Tile label="Δ 1% / Θ" info="Book dollar delta for a 1% index move, and theta per day (model)."
          value={book.data?.status === "ok" ? `${pnl(book.data.delta_1pct)} / ${pnl(book.data.theta)}` : null} why={W(book, book.data?.why ?? "no option marks yet")}
          sub={book.data?.status === "ok" ? <><Tag kind="model" /> vega {greek(book.data.vega)}</> : undefined} />
        <Tile label="Due today" info="Open trades whose plan says exit, close, decide or review."
          value={plans.data?.status === "ok" ? String(due.length) : null} why={W(plans, plans.data?.why ?? "no plans yet")}
          sub={plans.data?.status === "ok" ? Object.entries(countBy(due, (x) => x.plan.act)).map(([k, n]) => `${n} ${k}`).join(" · ") || "nothing due" : undefined} />
        <Tile label="Reconciliation" info="IBKR is the source of truth; ONE is checked against it (Positions)."
          value={recon ? (drift ? `${drift} to check` : "Matched") : null} why={W(pos, "positions not checked yet")} valueClass={recon && !drift ? "up" : undefined}
          sub={recon ? <>{recon.ghost_trades?.length ? <Pill tone="a">{recon.ghost_trades.length} ghost</Pill> : <Pill tone="g">0 ghost</Pill>} {recon.unsettled_trades?.length ? <Pill tone="a">{recon.unsettled_trades.length} unsettled</Pill> : null}</> : undefined}
          onClick={() => go("positions")} />
      </div>
      <div className="grid2">
        <Panel title="Do today" link={{ label: "All plans →", onClick: () => go("risk", "plans") }}>
          {plans.data?.unpriced?.length > 0 && <Banner tone="a" title={`${plans.data.unpriced.length} open trade(s) not priced, so not planned`}>{plans.data.unpriced.map((u: J) => u.name).join(" · ")}</Banner>}
          <Table columns={cols} rows={plans.data?.status === "ok" ? rows : null} rowKey={(x) => x.key} onRowClick={open}
            empty="No open trades with a card in this account." missingWhy={W(plans, plans.data?.why ?? "no option marks yet")} />
          <div className="note">Click a row for its risk graph, plan, legs and TWS text. <a onClick={() => go("desk", "rules")}>Open the rule book</a></div>
        </Panel>
        <div style={{ display: "grid", gap: 10, alignContent: "start" }}>
          <Panel title="Market" link={{ label: "Market →", onClick: () => go("market") }}>
            <div className="tiles">
              <Tile label="Regime" value={banner?.label ?? null} why={W(reg, "no bars yet")} sub={<Tag kind="heuristic" />}
                valueClass={banner ? ({ green: "up", red: "dn" } as Record<string, string>)[banner.tone] : undefined} />
              <Tile label="Big-move signals" value={big ? `${big.n_on} on` : null} why={W(reg, "no SPX/VIX history")} sub={<Tag kind="validated" />} />
              <Tile label="Readiness" value={sizeLabel(r?.size)} why={W(rd, "no VIX conditions")} sub={r ? <Pill tone={sizeTone(r.size)}>VIX/VIX3M {num(r.ivts, 3)}</Pill> : undefined} />
              <Tile label="Event risk" value={heads.data ? heads.data.score.level.charAt(0).toUpperCase() + heads.data.score.level.slice(1) : null} why={W(heads, "heads-up not read yet")}
                valueClass={heads.data ? ({ red: "dn", green: "up" } as Record<string, string>)[heads.data.score.level] : undefined}
                sub={heads.data ? <span title={heads.data.score.why.join(" · ")}>{heads.data.score.why[0]}</span> : undefined} onClick={() => go("desk", "heads")} />
            </div>
          </Panel>
          <Panel title="Today's pick" link={{ label: "Open in Index →", onClick: () => go("index") }} right={<Tag kind="heuristic" />}>
            {pick.data?.pick ? <><b>{pick.data.pick.sym} {pick.data.pick.structure === "bwb" ? "put BWB" : "put calendar"}</b>{" "}
              <Pill tone={pick.data.pick.checks_ok ? "g" : "a"}>{pick.data.pick.checks_ok ? "every check passes" : "best partial"}</Pill></>
              : <Missing why={pick.data?.error ?? W(pick, "no candidate on the chain")} />}
          </Panel>
        </div>
      </div>
      <div className="grid2">
        <Panel title="Events ahead (ET · Melbourne)" link={{ label: "Heads-up →", onClick: () => go("desk", "heads") }}>
          {heads.data?.feed_note && <div className="note">{heads.data.feed_note}</div>}
          <Table rows={heads.data ? ev : null} rowKey={(e) => `${e.date}${e.title}`} empty="No top-tier release or top-10 earnings in the window."
            missingWhy={W(heads, "calendar not read yet")} columns={[
              { key: "w", label: "When", render: (e) => <span className="note">{e.zones ?? timeET(e.date, true)}</span> },
              { key: "t", label: "What", render: (e) => <b>{e.title}</b> },
              { key: "k", label: "", render: (e) => <span className="muted">{e.kind ?? ""}</span> }]} />
        </Panel>
        <Panel title="Alerts">
          {alerts.length ? alerts.map((a, i) => <div key={i} className="card"><Pill tone={a.tone}>{a.title}</Pill> {a.body}</div>)
            : <div className="muted">{heads.data && limits.data ? "No alerts." : <Missing why="alert sources not read yet" />}</div>}
        </Panel>
      </div>
    </>
  );
}

function Orders() {
  const { account } = useHub();
  const t = useGet("/api/desk/tws-text");
  const rows: J[] = (t.data?.rows ?? []).filter(mine(account));
  return (
    <Panel title="Orders & alerts to have in TWS" right={<Tag kind="read-only" />} info="One GTC target close and two price alerts for each open trade with card rules. Text to type; nothing is sent.">
      {t.data?.unpriced?.length > 0 && <Banner tone="a" title={`${t.data.unpriced.length} trade(s) not priced: no text for them`}>{t.data.unpriced.map((u: J) => u.name).join(" · ")}</Banner>}
      <Table rows={t.data?.status === "ok" ? rows : null} rowKey={(r) => r.key} empty="No open trades with card rules in this account."
        missingWhy={W(t, t.data?.why ?? "no plans yet")} columns={[
          { key: "t", label: "Trade", render: (r) => <><b>{r.trade}</b> <span className="muted">{r.account}</span></> },
          { key: "en", label: "Entry", render: (r) => <V v={day(r.entered)} why="ONE has no open date for this trade" /> },
          { key: "dit", label: "DIT", align: "r", render: (r) => <V v={r.dit != null ? String(r.dit) : null} why="ONE has no open date for this trade" /> },
          { key: "o", label: "GTC target close", render: (r) => r.order ? <TwsText text={r.order} /> : <Missing why="no target price for this trade" /> },
          { key: "a", label: "Alerts", render: (r) => r.alerts.length ? <TwsText text={r.alerts.join("\n")} /> : <Missing why="no decide or stop line on this card" /> }]} />
      <div className="note">{t.data?.note}</div>
    </Panel>
  );
}

function sumOf(xs: (number | null | undefined)[]): number | null {
  return xs.length && xs.every((x) => typeof x === "number") ? (xs as number[]).reduce((a, b) => a + b, 0) : null;
}

function countBy<T>(xs: T[], f: (x: T) => string): Record<string, number> {
  return xs.reduce((m, x) => { const k = f(x); m[k] = (m[k] ?? 0) + 1; return m; }, {} as Record<string, number>);
}

