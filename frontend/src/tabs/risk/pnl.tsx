// P&L views of the Risk & P&L tab (chunk C2 part 2). Ported from options-desk's P&L tab
// (Today, Weekly) with TWS Matcher's IBKR daily P&L as the check column. Read-only.
import { useCallback, useEffect, useState } from "react";
import { getJSON, postJSON } from "../../ui/api";
import { Banner, Column, FreshChip, Info, Panel, Pill, SubTabs, Table, Tag, Tile, V } from "../../ui/components";
import { FitChart, FitTable } from "../../ui/fit";
import type { FreshState } from "../../ui/components";
import { Chart } from "../../ui/Chart";
import { day, money, num, pct, pnl, signClass, timeET } from "../../ui/fmt";
import { useHub } from "../../shell/context";
import type { Cal } from "../../ui/pnlcal";
import { PnlCalendar } from "./PnlCalendar";

type Money = number | null;
type TickerPnl = { daily: Money; ibkr: Money; ibkr_missing: number; contracts: number; missing: number; open: number; closed: number; currency: string | null };
type AcctToday = {
  nav: Money; currency: string | null; nav_change: Money; prior_nav: Money; prior_date: string | null; pnl_by_ticker_total: Money;
  ibkr_daily: Money; ibkr_unrealized: Money; ibkr_realized: Money; by_ticker: Record<string, TickerPnl>;
};
type Today = { captured_at: string; session: string; marks_since: string | null; in_session: boolean; /** A newer session has begun since: not today's. */ old?: boolean; usd_rate_known: boolean; accounts: Record<string, AcctToday> };
type DayRow = { date: string; pnl: Money; nav: number; ibkr: Money; since: string | null; flow: number | null; source: string };
type Cell = { pnl: Money; pct: Money; start_nav: Money; end_nav: Money; ibkr: Money; flows: number; daily: DayRow[] };
type Bucket = { key: string; days: string[]; acct: Record<string, Cell>; notes?: string[]; complete?: boolean; trading_days?: number };
type History = { accounts: string[]; weeks: Bucket[]; months: Bucket[]; nav: Record<string, { d: string; v: number }[]>; first: string | null; last: string | null };
type FlexInfo = { configured: boolean; token_in?: string | null; through: string | null; tried: string | null; error: string | null; last: { flows: number; nav_days: number; missing: string[] } | null };
type PnlResponse = { freshness: Record<string, FreshState>; today: Today | null; history: History; calendar?: Cal; flex: FlexInfo; seeded: Record<string, { rows: number } | null> };

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const monthLabel = (k: string) => `${MONTHS[Number(k.slice(5, 7)) - 1]} ${k.slice(0, 4)}`;

export function PnlView({ sub, fresh }: { sub: "today" | "history"; /** The new layout's Log: the calendar with the month's sources and the account value beside it. */ fresh?: boolean }) {
  const { account, refreshTick } = useHub();
  const [data, setData] = useState<PnlResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<"" | "check" | "flex">("");

  const load = useCallback(() => {
    getJSON<PnlResponse>("/api/pnl").then((d) => { setData(d); setErr(null); }).catch((e) => setErr(String(e.message ?? e)));
  }, []);
  useEffect(() => { load(); const id = window.setInterval(() => { if (!document.hidden) load(); }, 60_000); return () => window.clearInterval(id); }, [load, refreshTick]);
  const run = (what: "check" | "flex") => {
    setBusy(what);
    postJSON(what === "check" ? "/api/pnl/check" : "/api/pnl/flex").then(() => { load(); setErr(null); })
      .catch((e) => setErr(String(e.message ?? e))).finally(() => setBusy(""));
  };

  const accounts = data ? (account === "All" ? Object.keys(data.today?.accounts ?? {}).concat(data.history.accounts).filter((a, i, xs) => xs.indexOf(a) === i).sort() : [account]) : [];
  const right = (
    <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
      <FreshChip f={data?.freshness?.ibkr_pnl} label="P&L" />
      <FreshChip f={data?.freshness?.ibkr_flex} label="Flex" />
      {sub === "today"
        ? <button className="btn" onClick={() => run("check")} disabled={!!busy} title="Collect today's P&L and NAV from IBKR now">{busy === "check" ? "Collecting…" : "Refresh P&L"}</button>
        : <button className="btn" onClick={() => run("flex")} disabled={!!busy || !data?.flex.configured} title={data?.flex.configured ? "Fetch the IBKR Flex statement now (official NAV, deposits)" : "Add pnl.flex.token and query_id to settings.local.yaml"}>{busy === "flex" ? "Fetching…" : "Fetch statement"}</button>}
    </span>
  );

  return (
    <>
      {err && <Banner tone="r" title="Couldn't load P&L">{err}</Banner>}
      {data && sub === "today" && <TodayView t={data.today} accounts={accounts} right={right} />}
      {data && sub === "history" && <HistoryView h={data.history} cal={data.calendar} flex={data.flex} accounts={accounts} right={right} fresh={fresh} />}
    </>
  );
}

function TodayView({ t, accounts, right }: { t: Today | null; accounts: string[]; right: React.ReactNode }) {
  if (!t) return (
    <Panel title="Today's P&L" right={right}>
      <Banner tone="n" title="Nothing collected yet">Press Refresh P&L once TWS is connected. It is collected every 5 minutes while the market is open, plus once after the close.</Banner>
    </Panel>
  );
  return (
    <>
      {!t.marks_since && <Banner tone="a" title="No closing values from an earlier session">Today's P&L by ticker needs each contract's value at the last close. It starts the session after the first capture.</Banner>}
      {!t.usd_rate_known && <Banner tone="a" title="No exchange rate from IBKR">US-dollar contracts can't be converted to the account's currency, so their P&L shows as missing.</Banner>}
      {!t.in_session && <Banner tone="n" title={`Session of ${day(t.session)}`}>{t.old ? "This is the last reading, not today's: open TWS and refresh." : "The market isn't open."} Figures are for the last session; IBKR's own daily figure resets overnight and isn't stored outside the session.</Banner>}
      {accounts.map((a) => <AccountToday key={a} alias={a} x={t.accounts[a]} t={t} right={a === accounts[0] ? right : undefined} />)}
    </>
  );
}

function AccountToday({ alias, x, t, right }: { alias: string; x: AcctToday | undefined; t: Today; right?: React.ReactNode }) {
  if (!x) return <Panel title={`${alias}: today`} right={right}><p className="muted">IBKR returned nothing for this account.</p></Panel>;
  const when = t.old ? day(t.session) : "today", When = t.old ? day(t.session) : "Today";
  type Row = TickerPnl & { sym: string };
  const rows: Row[] = Object.entries(x.by_ticker).map(([sym, r]) => ({ ...r, sym }));
  const cols: Column<Row>[] = [
    { key: "s", label: "Ticker", render: (r) => <b>{r.sym}</b> },
    { key: "d", label: `${When} (${x.currency ?? "base"})`, align: "r", title: "Value now − value at the last close + cash from today's fills, converted with IBKR's exchange rate", render: (r) => <V v={pnl(r.daily)} why={r.missing ? `${r.missing} contract(s) had no value now or at the last close, or a fill that can't be given to one account for sure` : "no earlier close"} className={signClass(r.daily)} /> },
    { key: "i", label: "IBKR daily (check)", align: "r", title: "Sum of IBKR's per-contract daily P&L, in contract currency", render: (r) => <V v={pnl(r.ibkr)} why="IBKR sent no daily P&L for a contract" className={signClass(r.ibkr)} /> },
    { key: "o", label: "Open", align: "r", render: (r) => num(r.open) },
    { key: "c", label: `Closed/expired ${when}`, align: "r", render: (r) => num(r.closed) },
    { key: "ccy", label: "Ccy", render: (r) => r.currency ?? "—" },
  ];
  return (
    <Panel title={`${alias}: ${when}`} info={`Session ${t.session}. Collected ${timeET(t.captured_at, true)}.`} right={right}>
      <div className="tiles">
        <Tile label={`${When}, by ticker`} info="The headline (options-desk method): every contract held or traded, valued now against the last close, plus today's fill cash." value={pnl(x.pnl_by_ticker_total)} why="a contract has no value now or at the last close" valueClass={signClass(x.pnl_by_ticker_total)} />
        <Tile label="NAV change" info={`Net liquidation now against our capture at the last session${x.prior_date ? ` (${day(x.prior_date)})` : ""}. Includes deposits and stock.`} value={pnl(x.nav_change)} why="no NAV for the last session" valueClass={signClass(x.nav_change)} sub={x.nav_change != null && x.prior_nav ? pct(100 * x.nav_change / x.prior_nav, true, 2) : undefined} />
        <Tile label="IBKR daily P&L" info="IBKR's own account figure (reqPnL). A check only: it marks options at official closes, often stale for far-OTM index puts." value={pnl(x.ibkr_daily)} why="IBKR sent no daily P&L" valueClass={signClass(x.ibkr_daily)} sub={<Pill tone="n">check</Pill>} />
        <Tile label="Net liquidation" value={money(x.nav)} why="IBKR sent no NAV" sub={x.currency ?? undefined} />
      </div>
      <FitTable columns={cols} rows={rows} rowKey={(r) => r.sym} empty="Nothing held or traded today." />
    </Panel>
  );
}

/** The statement token lapses after a year at most. Paste the new one here instead of editing settings.local.yaml. */
function FlexToken({ error, where }: { error: string; where?: string | null }) {
  const [t, setT] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const save = () => {
    setBusy(true); setMsg(null);
    postJSON<{ detail?: string }>("/api/pnl/flex/token", { token: t.trim() }).then((r) => { setT(""); setMsg(`Saved. ${r.detail ?? ""}`); }).catch((e) => setMsg(e.message)).finally(() => setBusy(false));
  };
  return (
    <Banner tone="a" title="No new IBKR statements: official NAV and deposits stop at the last one">
      <span>{error} </span>
      <span className="muted">In Client Portal: Performance &amp; Reports → Flex Queries → Flex Web Service. New token{where === "keyring" || where === "file" ? ` (it replaces the one saved ${where === "file" ? "in data/phone_secrets.json: no OS keyring found" : "on this PC"})` : ""}: </span>
      <input className="input" type="password" autoComplete="off" placeholder="New Flex token" value={t} onChange={(e) => setT(e.target.value)} style={{ width: 190 }} />{" "}
      <button className="btn" disabled={busy || t.trim().length < 8} onClick={save}>{busy ? "Checking…" : "Save and fetch"}</button>
      {msg && <span className="note"> {msg}</span>}
    </Banner>
  );
}

function HistoryView({ h, cal, flex, accounts, right, fresh }: { fresh?: boolean; h: History; cal?: Cal; flex: FlexInfo; accounts: string[]; right: React.ReactNode }) {
  const [unit, setUnit] = useState<"$" | "%">("$");
  const [period, setPeriod] = useState<"cal" | "weeks" | "months" | "curve">("cal");
  const shown = accounts.filter((a) => h.accounts.includes(a));
  const cell = (c: Cell | undefined) => {
    const v = unit === "$" ? pnl(c?.pnl) : pct(c?.pct, true, 2);
    return <V v={v} why={c ? "first capture: nothing earlier to compare" : "no NAV recorded"} className={signClass(c?.pnl)} />;
  };
  const cols: Column<Bucket>[] = [
    { key: "k", label: period === "weeks" ? "Week of" : "Month", render: (b) => <b>{period === "weeks" ? day(b.key, true) : monthLabel(b.key)}</b> },
    ...shown.flatMap((a): Column<Bucket>[] => [
      { key: `p-${a}`, label: shown.length > 1 ? a : `P&L ${unit}`, align: "r", render: (b) => cell(b.acct[a]) },
      { key: `i-${a}`, label: shown.length > 1 ? `${a} IBKR` : "IBKR sum (check)", align: "r", title: "Sum of IBKR's daily P&L over the period: a check, known to overstate", render: (b) => <V v={pnl(b.acct[a]?.ibkr)} why="a day has no IBKR figure" /> },
      { key: `f-${a}`, label: shown.length > 1 ? `${a} flows` : "Deposits", align: "r", render: (b) => (b.acct[a]?.flows ? pnl(b.acct[a].flows) : "") },
    ]),
    ...(period === "weeks" ? [{ key: "n", label: "Notes", render: (b: Bucket) => <span className="muted">{(b.notes ?? []).join(" · ")}</span> }] : []),
  ];
  const nav = shown.map((a) => ({ name: a, type: "line" as const, showSymbol: false, data: (h.nav[a] ?? []).map((p) => [p.d, p.v]) }));
  const tabs = <SubTabs<"cal" | "weeks" | "months" | "curve"> value={period} onChange={setPeriod} items={[{ id: "cal", label: "Calendar" }, { id: "weeks", label: "Weekly" }, { id: "months", label: "Monthly" }, { id: "curve", label: "Equity curve" }]} />;
  const since = <span className="muted">{h.first ? `History ${day(h.first, true)} – ${day(h.last, true)}` : "No NAV history yet"}{flex.through ? ` · official NAV through ${day(flex.through, true)}` : ""}</span>;
  const notes = (
    <>
      {!flex.configured && <Banner tone="n" title="IBKR Flex not set up">Without a statement, deposits must be listed in settings (pnl.cash_flows) or they count as profit, and NAV stays our own capture. Add pnl.flex.token and pnl.flex.query_id to settings.local.yaml.</Banner>}
      {flex.error && <FlexToken error={flex.error} where={flex.token_in} />}
    </>
  );
  if (period === "cal" && cal?.days.length && shown.length) return (
    <>
      {notes}
      <PnlCalendar c={cal} accounts={shown} nav={fresh ? h.nav : undefined} bar={(unit) => (
        <>
          <div className="ph" style={{ margin: 0 }}><h3>P&L calendar <Info text="A day's P&L is the change in net liquidation since the session before, less deposits and transfers. The stronger the colour, the bigger the day against your own last year. US trading dates." /></h3>{right}</div>
          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>{!fresh && tabs}{unit}{since}</div>
        </>)} />
    </>
  );
  return (
    <>
      {notes}
      <Panel title="P&L history" right={right} info="P&L = change in net liquidation between recorded sessions, less deposits and transfers. IBKR's summed daily P&L is shown as a check: OD found it overstated growth about threefold.">
        <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 8, flexWrap: "wrap" }}>
          {tabs}
          {(period === "weeks" || period === "months") && <SubTabs<"$" | "%"> value={unit} onChange={setUnit} items={[{ id: "$", label: "$" }, { id: "%", label: "% of NAV" }]} />}
          {since}
          <Tag kind="validated" />
        </div>
        {period === "cal" && <p className="muted">No daily P&L yet. It starts with the second session the hub records.</p>}
        {(period === "weeks" || period === "months") && <FitTable key={period} columns={cols} rows={period === "weeks" ? h.weeks : h.months} rowKey={(b) => b.key} empty="No NAV recorded yet. It starts with the first P&L collection, or set pnl.seed_* to import the old apps' history." />}
        {period === "curve" && (nav.some((s) => s.data.length) ? <FitChart height={420} option={{
          grid: { left: 70, right: 20, top: 30, bottom: 30 }, legend: { top: 0 },
          xAxis: { type: "time" }, yAxis: { type: "value", scale: true },
          tooltip: { trigger: "axis", valueFormatter: (v) => money(Number(v)) ?? "" }, series: nav,
        }} /> : <p className="muted">No NAV history yet.</p>)}
        {period === "curve" && <div className="note">Net liquidation at each recorded session. Deposits move this line; the tables take them out.</div>}
      </Panel>
    </>
  );
}
