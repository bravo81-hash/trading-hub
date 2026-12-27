// C6: the whole book against market moves (per account and together) and the ±2σ what-if grid.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { Banner, Column, HeatTable, ITabs, Panel, Pill, Table, Tile, V } from "../../../ui/components";
import { FitChart } from "../../../ui/fit";
import { money, num, pct, pnl, pnl0, signClass } from "../../../ui/fmt";
import { useHub } from "../../../shell/context";
import { FollowPick, Head, Knob, SHIFT_TIP, State, grid, tok, useFollow } from "./common";
import { VegaByExpiry } from "./GreekBits";
import { WEIGHTED } from "./greeks";
import { BookResp, GREEKS_NOTE, WhatIfRow, acctParam, useIbkrTotals, useRisk } from "./data";

const SERIES = ["--blue", "--violet", "--teal", "--amber"];

export default function BookMoveView() {
  const { account, refreshTick } = useHub();
  const [days, setDays] = useState(0);
  const [dv, setDv] = useState(0);
  const [range, setRange] = useState(10);
  const [horizon, setHorizon] = useState(1);
  const [follow, setFollow] = useFollow();
  const { data, err } = useRisk<BookResp>("/api/risk/book", { days, dv, follow: String(follow), range, horizon, account: acctParam(account) }, refreshTick);
  const ok = data?.status === "ok" ? data : null;
  const ib = useIbkrTotals(account, refreshTick);
  const [pane, setPane] = useState<"grid" | "accounts" | "vega">("grid");

  const option = useMemo<echarts.EChartsOption>(() => {
    if (!ok) return {};
    const xs = ok.xs.map((x) => 100 * x);
    const acc = Object.entries(ok.accounts);
    const lines: echarts.SeriesOption[] = acc.length > 1 ? acc.map(([a, c], i) => ({
      name: a, type: "line", data: xs.map((x, j) => [x, c.dated[j]]), lineStyle: { color: tok(SERIES[(i + 1) % SERIES.length]), width: 1.4 }, itemStyle: { color: tok(SERIES[(i + 1) % SERIES.length]) },
    })) : [];
    return {
      tooltip: { trigger: "axis", valueFormatter: (v) => pnl(v as number) ?? "—" },
      legend: { top: 0, right: 0 },
      grid: { left: 60, right: 14, top: 26, bottom: 28 },
      xAxis: { type: "value", min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => `${v > 0 ? "+" : ""}${v}%` } },
      yAxis: { type: "value", axisLabel: { formatter: (v: number) => `${(v / 1000).toFixed(0)}k` } },
      series: [
        { name: days ? `Book T+${days}` : "Book today", type: "line", data: xs.map((x, j) => [x, ok.total.dated[j]]), lineStyle: { color: tok("--blue"), width: 2.4 }, itemStyle: { color: tok("--blue") }, areaStyle: { color: tok("--blue-bg") },
          markLine: { symbol: "none", silent: true, lineStyle: { color: tok("--amber"), type: "dotted" }, label: { formatter: "now", color: tok("--amber") }, data: [{ xAxis: 0 }] } },
        ...(days ? [{ name: "Book today", type: "line" as const, data: xs.map((x, j) => [x, ok.total.today[j]]), lineStyle: { color: tok("--dim"), type: "dashed" as const }, itemStyle: { color: tok("--dim") } }] : []),
        ...lines,
      ],
    };
  }, [ok, days]);

  const w = ok?.what_if;
  const accCols: Column<WhatIfRow>[] = [
    { key: "a", label: "Account", render: (r) => <b>{r.account}</b> },
    { key: "d", label: "SPX-equiv delta", align: "r", render: (r) => num(r.spx_delta, 1, true) },
    { key: "w", label: "Worst in grid", align: "r", render: (r) => <span className={signClass(r.worst)}>{pnl(r.worst)}</span> },
    { key: "n", label: "% of NAV", align: "r", render: (r) => <V v={pct(r.nav_pct, true)} why="no NAV for this account yet" className={signClass(r.nav_pct)} /> },
    { key: "e", label: "Excess liquidity", align: "r", render: (r) => <V v={money(r.excess)} why="no margin feed for this account yet" /> },
    { key: "x", label: "Left after worst", align: "r", render: (r) => <V v={money(r.excess_after)} why="needs excess liquidity" className={r.excess_after != null && r.excess_after < 0 ? "dn" : ""} /> },
    { key: "c", label: "Ccy", render: (r) => <span title="IBKR base currency of the account">{r.currency}</span> },
  ];

  return (
    <>
      <Panel title="Book against market moves" info="Every trade's curve added up; RUT and IWM move 1.2 × SPX. Pick an account in the top bar or see them all." right={<Head m={data} />}>
        <div style={{ display: "flex", gap: 18, alignItems: "center", flexWrap: "wrap" }}>
          <Knob label="Date" v={days} set={setDays} min={0} max={45} fmt={(v) => (v ? `+${v}d` : "today")} />
          <Knob label="IV shift" tip={`${SHIFT_TIP} The what-if grid below moves every option by the full amount.`} v={dv} set={setDv} min={-10} max={20} fmt={(v) => `${v > 0 ? "+" : ""}${v} pts`} />
          <Knob label="Range" v={range} set={setRange} min={3} max={25} fmt={(v) => `±${v}%`} />
          <Knob label="What-if horizon" v={horizon} set={setHorizon} min={1} max={10} fmt={(v) => `${v} day${v > 1 ? "s" : ""}`} />
          <FollowPick on={follow} set={setFollow} />
        </div>
      </Panel>
      <State m={data} err={err} />
      {ok && (
        <>
          <div className="tiles">
            <Tile label="P&L now" value={pnl(ok.pnl_now)} valueClass={signClass(ok.pnl_now)} sub={`${ok.n_trades} trades${ok.unmarked ? ` · ${ok.unmarked} partly marked` : ""}`} />
            <Tile label="Day change" value={pnl(ok.day_chg)} why={`not known for ${ok.day_chg_missing} trade${ok.day_chg_missing === 1 ? "" : "s"}`} valueClass={signClass(ok.day_chg)} />
            <Tile label="Market +1%" info={GREEKS_NOTE} value={pnl(ib.t?.move_up_1pct)} why={ib.why} valueClass={signClass(ib.t?.move_up_1pct)} sub={`IBKR · −1% ${pnl(ib.t?.move_down_1pct) ?? "—"}`} />
            <Tile label="Theta / day" info={GREEKS_NOTE} value={pnl(ib.t?.theta)} why={ib.why} valueClass={signClass(ib.t?.theta)} sub="IBKR" />
            <Tile label="Vega / IV pt" info={GREEKS_NOTE} value={pnl(ib.t?.vega)} why={ib.why} valueClass={signClass(ib.t?.vega)} sub={ok.wvega == null ? "IBKR" : <span title={ok.greeks_guessed || ok.skipped.length ? `* An estimate: some trades rest on a stand-in volatility or have no price. ${WEIGHTED}` : WEIGHTED}>IBKR · weighted <b className={signClass(ok.wvega)}>{pnl0(ok.wvega)}</b>{ok.greeks_guessed || ok.skipped.length ? " *" : ""}</span>} />
            <Tile label={`Worst in ±${range}%`} value={pnl(ok.worst?.pnl)} why="no trades" valueClass="dn" sub={ok.worst ? `at ${pct(100 * ok.worst.move, true)}` : undefined} />
          </div>
          <div style={grid("minmax(0, 1.4fr) minmax(0, 1fr)")}>
            <Panel title={`Book curve · ${ok.account}`}>
              <FitChart option={option} height={400} />
            </Panel>
            {w?.status === "ok" && w.partial.length > 0 && <Banner tone="a" title={`Partial what-if: ${w.partial.length} trade${w.partial.length > 1 ? "s" : ""} not priced and left out`}>{w.partial.join(" · ")}</Banner>}
            <Panel title={<ITabs items={[{ id: "grid", label: "What-if: SPX ±2σ × IV" }, { id: "accounts", label: "Accounts at the worst cell" }, { id: "vega", label: "Vega by expiry" }]} value={pane} onChange={setPane} />} info={w?.status === "ok" ? `σ = VIX ${num(w.vix, 1)} over ${w.horizon_days} day(s) = ${pct(w.sd_pct, false, 2)}. Rows shift IV by points; joint row moves IV with the market.` : undefined}>
              {pane === "vega" ? (ok.vega_by_expiry ? <>{(ok.greeks_guessed || ok.skipped.length) ? <p className="clip1" style={{ color: "var(--amber)", margin: "0 0 6px" }}>{[ok.greeks_guessed && `${ok.greeks_guessed} trade${ok.greeks_guessed > 1 ? "s" : ""} on a stand-in volatility`, ok.skipped.length && `${ok.skipped.length} without a price left out`].filter(Boolean).join(", ")}: the vega here is an estimate.</p> : null}<VegaByExpiry rows={ok.vega_by_expiry} max={9} /><p className="note" style={{ marginTop: 6 }}>The hub's own model, all trades in the curve added up. Weighted is a rule of thumb: hold the mouse on it to read how.</p></> : <State m={null} err="not in this answer" />) : w?.status !== "ok" ? <State m={null} err={w?.why ?? "no VIX or SPX in the inputs"} /> : pane === "accounts" ? (
                <div style={{ overflowX: "auto" }}>
                  <Table columns={accCols} rows={w.accounts} rowKey={(r) => r.account} />
                  <p className="note" style={{ marginTop: 6 }}>Left after worst = IBKR excess liquidity + the worst cell, in the account's currency when the feed gives FX.</p>
                </div>
              ) : (
                <HeatTable corner="IV"
                  cols={w.sds.map((s, i) => ({ key: String(s), title: `SPX ${num(w.spx_levels[i])}`,
                    label: <>{s === 0 ? "0σ" : `${s > 0 ? "+" : "−"}${Math.abs(s)}σ`}<div className="dim num">{num(w.spx_levels[i])}</div></> }))}
                  rows={w.grid.map((row, i) => ({ key: w.ivs[i].label, label: w.ivs[i].label, cells: row, cellTitle: (j: number) => `${w.ivs[i].label}, SPX ${num(w.spx_levels[j])}` }))} />
              )}
            </Panel>
          </div>
          {ok.skipped.length > 0 && <Panel title="Not in the curve"><span className="muted">{ok.skipped.join(" · ")}</span> <Pill tone="a">{ok.skipped.length}</Pill></Panel>}
        </>
      )}
    </>
  );
}
