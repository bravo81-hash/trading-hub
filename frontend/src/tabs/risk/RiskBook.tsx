// Risk & P&L (chunk C2, risk book part). Ported from TWS Matcher's Risk & Greeks page. Read-only.
// The shell of the Risk tab: one header panel with the pill row for every sub-tab (C2 book, C2 P&L, C3), and the
// assignment alert above every one of them. It renders C2's four book views and the P&L views itself; for a C3
// view index.tsx passes it as `children`. index.tsx owns the registry and the route; C2's data loading and state
// are unchanged.
import { ReactNode, useCallback, useEffect, useState } from "react";
import { getJSON, postJSON } from "../../ui/api";
import { Banner, Column, FreshChip, Info, Panel, Pill, SubTabs, Table, Tag, Tile, V } from "../../ui/components";
import { FitTable } from "../../ui/fit";
import { usePaged } from "../../ui/paged";
import { Chart } from "../../ui/Chart";
import { greek, money, num, pct, pnl, signClass, timeET } from "../../ui/fmt";
import { go } from "../../ui/route";
import { useHub } from "../../shell/context";
import { PnlView } from "./pnl";
import type { Balances, ExpiryRow, RadarRow, RiskResponse, RiskResult, TickerRow, View } from "./types";

export type Sub = "book" | "greeks" | "expiry" | "margin" | "today" | "history";
const PNL_SUBS: string[] = ["today", "history"];
const BOOK_SUBS: string[] = ["book", "greeks", "expiry", "margin"];

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const contract = (r: RadarRow) => `${r.underlying} ${r.expiry_label} ${num(r.strike, r.strike != null && r.strike % 1 ? 1 : 0)}${r.right}`;
const MISSING_GREEKS = "a leg has no Greeks or underlying price";
const totalWhy = (t: { currency: string | null }) => (t.currency == null ? "options in more than one currency" : MISSING_GREEKS);

type Group = { id: string; label: string; views: { id: string; label: string }[] };
const lastView = (g: string) => { try { return localStorage.getItem(`hub.risk.${g}`); } catch { return null; } };

/** `sub` is the current view id; `groups` are the six sub-tabs and their views. `children` is the C3 view when `sub` is not a C2 one. */
export default function RiskBook({ sub, groups, children }: { sub: string; groups: Group[]; children?: ReactNode }) {
  const { account, refreshTick } = useHub();
  const [data, setData] = useState<RiskResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    getJSON<RiskResponse>("/api/risk").then((d) => { setData(d); setErr(null); }).catch((e) => setErr(String(e.message ?? e)));
  }, []);
  useEffect(() => { load(); const id = window.setInterval(() => { if (!document.hidden) load(); }, 60_000); return () => window.clearInterval(id); }, [load, refreshTick]);

  const checkNow = () => {
    setBusy(true);
    postJSON("/api/risk/check").then(() => { load(); setErr(null); })
      .catch((e) => setErr(String(e.message ?? e))).finally(() => setBusy(false));
  };

  const group = groups.find((g) => g.views.some((x) => x.id === sub)) ?? groups[0];
  const r = data?.result ?? null;
  const v: View | null = r ? (account === "All" ? r.book : r.per_account[account] ?? null) : null;
  const header = (
    <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
      <FreshChip f={data?.freshness?.ibkr_risk} label="Greeks" />
      <button className="btn" onClick={checkNow} disabled={busy} title="Collect Greeks, IV, balances and P&L from IBKR now (takes ~20 s)">{busy ? "Collecting…" : "Refresh risk"}</button>
    </span>
  );

  return (
    <>
      {/* one row: the six sub-tabs, the views inside the current one, then freshness and refresh (fits one screen) */}
      <div className="panel" style={{ display: "flex", alignItems: "center", gap: 14, padding: "7px 12px" }}>
        <SubTabs<string> value={group.id} onChange={(id) => {
          const g = groups.find((x) => x.id === id)!;
          const last = lastView(id);
          go("risk", g.views.some((x) => x.id === last) ? last! : g.views[0].id);
        }} items={groups.map((g) => ({
          id: g.id, label: g.label, badge: g.id === "book" ? v?.radar.assignment_risk.length : g.id === "greeks" ? v?.radar.expiring.length : undefined,
        }))} />
        {group.views.length > 1 && <div className="itabs" role="tablist" style={{ borderBottom: "none", borderLeft: "1px solid var(--line)", paddingLeft: 10 }}>
          {group.views.map((x) => <button key={x.id} role="tab" aria-selected={x.id === sub} className={x.id === sub ? "on" : ""}
            onClick={() => { try { localStorage.setItem(`hub.risk.${group.id}`, x.id); } catch { /* private window */ } go("risk", x.id); }}>{x.label}</button>)}
        </div>}
        <span style={{ marginLeft: "auto", display: "inline-flex", gap: 6, alignItems: "center" }}>
          <Info text="Open options per account, from IBKR. Collected every 5 minutes while the market is open. Nothing on this page can place an order." />
          {header}
        </span>
      </div>

      {r && v && <AssignmentAlert rows={v.radar.assignment_risk} threshold={v.radar.extrinsic_threshold} />}
      {PNL_SUBS.includes(sub) && <PnlView sub={sub as "today" | "history"} />}
      {BOOK_SUBS.includes(sub) && <>
        {err && <Banner tone="r" title="Couldn't load risk">{err}</Banner>}
        {!r && !err && <Banner tone="n" title="No risk data yet">Press Refresh risk once TWS is connected. It needs option market data, so the first collection takes about 20 seconds.</Banner>}
        {r && !v && <Banner tone="a" title={`No risk data for ${account}`}>IBKR returned no positions or balances for this account in the last collection.</Banner>}
        {r && v && <Warnings r={r} v={v} />}

        {r && v && sub === "book" && <BookView r={r} v={v} />}
        {r && v && sub === "greeks" && <GreeksView rows={v.by_ticker} />}
        {r && v && sub === "expiry" && <ExpiryView v={v} />}
        {r && sub === "margin" && <MarginView r={r} />}
      </>}
      {children}
    </>
  );
}

function Warnings({ r, v }: { r: RiskResult; v: View }) {
  const t = v.totals;
  const pnlMissing = v.by_ticker.reduce((n, x) => n + (x.missing_fields.daily_pnl || 0), 0);
  const greeksMissing = v.by_ticker.reduce((n, x) => n + x.greeks_missing, 0);
  return (
    <>
      {(greeksMissing > 0 || pnlMissing > 0) && <Banner tone="a" title="Incomplete risk data">
        {greeksMissing} leg(s) with missing Greeks or underlying price ({t.missing_greeks.join(", ")}); {pnlMissing} with missing daily P&L. Totals they belong to show as missing, not zero.
      </Banner>}
      {t.estimated.length > 0 && <Banner tone="b" title="Some Greeks are estimates">
        {t.estimated.join(", ")} had no live option quote (single-stock options only quote 09:30–16:00 New York). Their Greeks are a Black-Scholes estimate from the prior closes of the option and its underlying, not IB's model.
      </Banner>}
      {t.non_live > 0 && <Banner tone="a" title="Not live market data">{t.non_live} leg(s) came in frozen or delayed mode. Treat their Greeks as a snapshot.</Banner>}
      {v.radar.unknown.length > 0 && <Banner tone="a" title="Assignment check incomplete">{v.radar.unknown.length} short leg(s) can't be assessed because the underlying price or option price is missing.</Banner>}
      {t.currency == null && t.currencies.length > 1 && <Banner tone="a" title="Options in more than one currency">Held in {t.currencies.join(", ")}. Book totals are not shown because nothing is converted between currencies; pick one account or read the per-ticker rows.</Banner>}
      {r.missing_accounts.length > 0 && <Banner tone="a" title="Missing balances">IBKR sent no balances for {r.missing_accounts.join(", ")}. NAV for the whole book is unavailable.</Banner>}
    </>
  );
}

function AssignmentAlert({ rows, threshold }: { rows: RadarRow[]; threshold: number }) {
  if (!rows.length) return null;
  const cols: Column<RadarRow>[] = [
    { key: "a", label: "Acct", render: (x) => x.account },
    { key: "c", label: "Contract", render: (x) => <b>{contract(x)}</b> },
    { key: "q", label: "Qty", align: "r", render: (x) => num(x.qty, 0, true) },
    { key: "d", label: "DTE", align: "r", render: (x) => <V v={num(x.dte)} why="no expiry date" /> },
    { key: "s", label: "Spot", align: "r", render: (x) => <V v={num(x.spot, 2)} why="no underlying price" /> },
    { key: "i", label: "Intrinsic", align: "r", render: (x) => <V v={num(x.intrinsic, 2)} why="no underlying price" /> },
    { key: "e", label: "Extrinsic", align: "r", render: (x) => <b className="dn">{num(x.extrinsic, 2)}</b> },
    { key: "dl", label: "Delta", align: "r", render: (x) => <V v={num(x.delta, 3)} why="no Greeks" /> },
  ];
  return (
    <Banner tone="r" title={`${rows.length} short option${rows.length > 1 ? "s" : ""} at early-assignment risk`}>
      In the money with under ${threshold.toFixed(2)} of extrinsic value left, so the holder gives up almost nothing by exercising. Assignment turns these into stock overnight. Index options are left out: they are cash-settled and can't be assigned early. <Tag kind="heuristic" />
      <FitTable columns={cols} rows={rows} rowKey={(x) => `${x.account}|${contract(x)}`} />
    </Banner>
  );
}

function BookView({ r, v }: { r: RiskResult; v: View }) {
  const t = v.totals;
  const ccy = t.currency ?? t.currencies.join(" + ");
  const headroom = v.balances?.headroom_pct ?? (v === r.book ? r.worst_headroom_pct : null);
  return (
    <>
      <div className="tiles">
        <Tile label="Net liquidation" info={`NAV in ${v.nav_currency ?? "account currency"}.`} value={money(v.nav)?.replace("$", v.nav_currency && v.nav_currency !== "USD" ? `${v.nav_currency} ` : "$") ?? null} sub={v.nav_currency && v.nav_currency !== "USD" ? "account currency (Greeks and P&L are US$)" : undefined} why={v.balances_missing ? "IBKR sent no balances" : "balances in different currencies"} />
        <Tile label="Open options today" info="Sum of IBKR's daily P&L for the open option legs. The full daily P&L report (all contracts, closed ones too) comes with the P&L view." value={pnl(t.daily_pnl)} why={t.currency == null ? totalWhy(t) : "a leg has no daily P&L"} valueClass={signClass(t.daily_pnl)} />
        <Tile label="Theta / day" info="IB model: what one day passing is worth, other inputs fixed. An estimate, not guaranteed income." value={pnl(t.theta)} why={totalWhy(t)} valueClass={signClass(t.theta)} sub={<Tag kind="model" />} />
        <Tile label="Net delta $" info="Delta × underlying price, so an index and a stock compare." value={pnl(t.delta_dollars)} why={totalWhy(t)} valueClass={signClass(t.delta_dollars)}
          sub={t.move_up_1pct != null ? <>+1%: <span className={signClass(t.move_up_1pct)}>{pnl(t.move_up_1pct)}</span> · −1%: <span className={signClass(t.move_down_1pct)}>{pnl(t.move_down_1pct)}</span></> : undefined} />
        <Tile label="Gamma $ / 1%" info="How much net delta $ changes for a 1% rise in every underlying." value={pnl(t.gamma_dollars)} why={totalWhy(t)} valueClass={signClass(t.gamma_dollars)} />
        <Tile label="Vega" info="Dollars per 1 vol point." value={pnl(t.vega)} why={totalWhy(t)} valueClass={signClass(t.vega)} />
        <Tile label="Liquidity headroom" info={v === r.book ? "Worst account: excess liquidity over NAV." : "Excess liquidity over NAV. Not a loss limit: margin moves with prices and volatility."} value={pct(headroom)} why="IBKR sent no excess liquidity" valueClass={headroom != null && headroom < 25 ? "dn" : ""} />
      </div>
      <p className="muted" style={{ margin: "4px 0 10px" }}>{r.scope} Greeks and P&L in {ccy}; no FX conversion. Collected {timeET(r.captured_at, true)}.</p>
      <div className="grid2">
        <Panel title="Theta per day by ticker" info="IB model sensitivity to one day passing. Missing tickers have a leg without Greeks.">
          <Bars rows={v.by_ticker} field="theta" />
        </Panel>
        <Panel title="Net delta $ by ticker" info="Sorted by size. Positive gains when the underlying rises.">
          <Bars rows={v.by_ticker} field="delta_dollars" />
        </Panel>
      </div>
    </>
  );
}

function Bars({ rows, field }: { rows: TickerRow[]; field: "theta" | "delta_dollars" }) {
  const have = rows.filter((x) => x[field] != null).sort((a, b) => Math.abs(b[field]!) - Math.abs(a[field]!));
  const missing = rows.filter((x) => x[field] == null).map((x) => x.underlying);
  if (!have.length) return <p className="muted">No ticker has complete Greeks.</p>;
  const up = css("--green"), dn = css("--red");
  return (
    <>
      <Chart style={{ height: Math.max(160, have.length * 26 + 40) }} option={{
        grid: { left: 70, right: 20, top: 10, bottom: 24 },
        xAxis: { type: "value" }, yAxis: { type: "category", data: have.map((x) => x.underlying), inverse: true },
        tooltip: { trigger: "axis", valueFormatter: (x) => pnl(Number(x)) ?? "" },
        series: [{ type: "bar", data: have.map((x) => ({ value: x[field], itemStyle: { color: x[field]! >= 0 ? up : dn } })) }],
      }} />
      {missing.length > 0 && <p className="muted">Missing: {missing.join(", ")}</p>}
    </>
  );
}

function GreeksView({ rows }: { rows: TickerRow[] }) {
  const cols: Column<TickerRow>[] = [
    { key: "u", label: "Ticker", render: (x) => <b>{x.underlying}</b> },
    { key: "n", label: "Legs", align: "r", render: (x) => <>{x.positions}{x.estimated_greeks > 0 && <> <Pill tone="b">est</Pill></>}</> },
    { key: "dd", label: "Delta $", align: "r", render: (x) => <V v={pnl(x.delta_dollars)} why={MISSING_GREEKS} className={signClass(x.delta_dollars)} /> },
    { key: "d", label: "Delta", align: "r", title: "Share-equivalents", render: (x) => <V v={greek(x.delta)} why={MISSING_GREEKS} /> },
    { key: "g", label: "Gamma $/1%", align: "r", render: (x) => <V v={pnl(x.gamma_dollars)} why={MISSING_GREEKS} /> },
    { key: "t", label: "Theta/day", align: "r", render: (x) => <V v={pnl(x.theta)} why={MISSING_GREEKS} className={signClass(x.theta)} /> },
    { key: "v", label: "Vega", align: "r", render: (x) => <V v={pnl(x.vega)} why={MISSING_GREEKS} /> },
    { key: "p", label: "Today", align: "r", render: (x) => <V v={pnl(x.daily_pnl)} why="a leg has no daily P&L" className={signClass(x.daily_pnl)} /> },
    { key: "ur", label: "Unrealised", align: "r", render: (x) => <V v={pnl(x.unrealized_pnl)} why="a leg has no P&L" className={signClass(x.unrealized_pnl)} /> },
    { key: "iv", label: "IV", align: "r", render: (x) => <V v={pct(x.iv != null ? x.iv * 100 : null)} why={x.error ?? "no IV history"} /> },
    { key: "ivr", label: "IV rank", align: "r", title: "Where today's IV sits in the 1-year high-low range", render: (x) => <V v={num(x.iv_rank)} why={x.error ?? "no IV history"} /> },
    { key: "ivp", label: "IV pctl", align: "r", title: "Share of the last year's days with lower IV", render: (x) => <V v={num(x.iv_percentile)} why={x.error ?? "no IV history"} /> },
  ];
  return (
    <Panel title="Greeks by ticker" info="Greeks are IB's model, scaled by quantity × multiplier. IV rank and percentile use a year of IBKR daily implied vol, fetched once per US trading day.">
      <FitTable columns={cols} rows={rows} rowKey={(x) => x.underlying} empty="No open options." />
    </Panel>
  );
}

function ExpiryView({ v }: { v: View }) {
  const cols: Column<ExpiryRow>[] = [
    { key: "e", label: "Expiry", render: (x) => <b>{x.expiry_label}</b> },
    { key: "u", label: "Ticker", render: (x) => x.underlying },
    { key: "n", label: "Legs", align: "r", render: (x) => x.positions },
    { key: "dd", label: "Delta $", align: "r", render: (x) => <V v={pnl(x.delta_dollars)} why={MISSING_GREEKS} className={signClass(x.delta_dollars)} /> },
    { key: "t", label: "Theta/day", align: "r", render: (x) => <V v={pnl(x.theta)} why={MISSING_GREEKS} className={signClass(x.theta)} /> },
    { key: "v", label: "Vega", align: "r", render: (x) => <V v={pnl(x.vega)} why={MISSING_GREEKS} /> },
    { key: "p", label: "Today", align: "r", render: (x) => <V v={pnl(x.daily_pnl)} why="a leg has no daily P&L" className={signClass(x.daily_pnl)} /> },
  ];
  const soon: Column<RadarRow>[] = [
    { key: "a", label: "Acct", render: (x) => x.account },
    { key: "c", label: "Contract", render: (x) => <b>{contract(x)}</b> },
    { key: "q", label: "Qty", align: "r", render: (x) => num(x.qty, 0, true) },
    { key: "d", label: "DTE", align: "r", render: (x) => num(x.dte) },
    { key: "m", label: "Moneyness", render: (x) => x.itm == null ? <V v={null} why="no underlying price" /> : x.itm ? <Pill tone="a">ITM</Pill> : <Pill tone="n">OTM</Pill> },
    { key: "x", label: "Extrinsic", align: "r", render: (x) => <V v={num(x.extrinsic, 2)} why="no option or underlying price" /> },
    { key: "s", label: "Settles", render: (x) => x.cash_settled ? "Cash" : "Shares" },
  ];
  const [near, pager] = usePaged(v.radar.expiring, 6);
  return (
    <>
      <Panel title={`Expiring within ${v.radar.within_days} days`} right={pager} info="Work to do before these disappear: roll, close or let settle. Days are US trading dates.">
        <Table columns={soon} rows={near} rowKey={(x) => `${x.account}|${contract(x)}`} empty="Nothing expires this week." />
      </Panel>
      <Panel title="Expiry ladder" info="Greeks and P&L per ticker and expiry.">
        <FitTable columns={cols} rows={v.by_expiry} rowKey={(x) => `${x.underlying}|${x.expiry}`} empty="No open options." />
      </Panel>
    </>
  );
}

function MarginView({ r }: { r: RiskResult }) {
  type Row = { alias: string; b: Balances | null };
  const rows: Row[] = r.accounts.map((a) => ({ alias: a, b: r.per_account[a]?.balances ?? null }));
  const m = (k: keyof Balances) => (x: Row) => <V v={money(x.b?.[k] as number | undefined)} why="IBKR sent no value" />;
  const cols: Column<Row>[] = [
    { key: "a", label: "Account", render: (x) => <b>{x.alias}</b> },
    { key: "c", label: "Ccy", render: (x) => x.b?.currency ?? "—" },
    { key: "nav", label: "Net liq", align: "r", render: m("NetLiquidation") },
    { key: "cash", label: "Cash", align: "r", render: m("TotalCashValue") },
    { key: "init", label: "Init margin", align: "r", render: m("FullInitMarginReq") },
    { key: "maint", label: "Maint margin", align: "r", render: m("FullMaintMarginReq") },
    { key: "ex", label: "Excess liq", align: "r", render: m("ExcessLiquidity") },
    { key: "bp", label: "Buying power", align: "r", render: m("BuyingPower") },
    { key: "h", label: "Headroom", align: "r", title: "Excess liquidity / NAV", render: (x) => <V v={pct(x.b?.headroom_pct)} why="no NAV or excess liquidity" className={x.b?.headroom_pct != null && x.b.headroom_pct < 25 ? "dn" : ""} /> },
    { key: "u", label: "Init / NAV", align: "r", render: (x) => <V v={pct(x.b?.init_margin_util_pct)} why="no NAV or margin" /> },
  ];
  return (
    <Panel title="Margin & accounts" info="IBKR account values in each account's base currency. Headroom is not a loss limit: margin requirements move with prices and volatility.">
      <FitTable columns={cols} rows={rows} rowKey={(x) => x.alias} empty="No accounts." />
    </Panel>
  );
}
