// C5: per-trade risk graph (expiry, T+0, T+N) with date / IV / range controls.
import type * as echarts from "echarts";
import { useEffect, useMemo, useState } from "react";
import { Chart } from "../../../ui/Chart";
import { Column, Panel, Pill, SubTabs, Table, Tile, V } from "../../../ui/components";
import { day, greek, money, num, pct, pnl, signClass } from "../../../ui/fmt";
import { useHub } from "../../../shell/context";
import { Head, Knob, State, grid, tok } from "./common";
import { TradeGraph as TG, TradesResp, acctParam, ok, useRisk } from "./data";

/** Underlying levels where a curve crosses zero (linear between grid points). */
function breakevens(levels: number[], ys: number[]): number[] {
  const out: number[] = [];
  for (let i = 1; i < ys.length; i++) {
    if ((ys[i - 1] < 0) !== (ys[i] < 0)) out.push(levels[i - 1] + (levels[i] - levels[i - 1]) * (-ys[i - 1]) / (ys[i] - ys[i - 1]));
  }
  return out;
}

export const BASIS = { live: "live marks", snapshot: "every leg priced, but not all live (prior close, delayed or frozen)", full: "last fully priced total", partial: "a leg has no price: counted at its open price" };

export default function TradeGraphView() {
  const { account, refreshTick, openDrawer } = useHub();
  const [days, setDays] = useState(7);
  const [dv, setDv] = useState(0);
  const [range, setRange] = useState(10);
  const [sel, setSel] = useState<string | null>(null);
  const { data, err } = useRisk<TradesResp>("/api/risk/trades", { days, dv, range, account: acctParam(account) }, refreshTick);
  const trades = data?.status === "ok" ? data.trades : null;
  const cur = trades?.find((t) => t.id === sel) ?? trades?.[0] ?? null;

  const cols: Column<TG>[] = [
    { key: "n", label: "Trade", render: (t) => <b>{t.trade.name}</b> },
    { key: "a", label: "Acct", render: (t) => t.trade.account },
    { key: "s", label: "Strategy", render: (t) => t.trade.strategy ?? <span className="dim">—</span> },
    { key: "en", label: "Entry", render: (t) => <V v={day(t.trade.entered)} why="ONE has no open date for this trade" /> },
    { key: "dit", label: "DIT", align: "r", render: (t) => <V v={ok(t.trade.dit_now) ? String(t.trade.dit_now) : null} why="ONE has no open date for this trade" /> },
    { key: "p", label: "P&L now", align: "r", render: (t) => <V v={pnl(t.trade.pnl_now)} why="no spot or marks" className={signClass(t.trade.pnl_now)} /> },
    { key: "pc", label: "% margin", align: "r", render: (t) => <V v={pct(t.trade.total_pct, true)} why="no ONE margin for this trade" className={signClass(t.trade.total_pct)} /> },
    { key: "d", label: "Delta / 1%", align: "r", render: (t) => <V v={pnl(t.greeks?.dollar_delta_1pct)} why="not priced" /> },
    { key: "th", label: "Theta / day", align: "r", render: (t) => <V v={pnl(t.greeks?.theta)} why="not priced" className={signClass(t.greeks?.theta)} /> },
    { key: "w", label: `Worst in ±${range}%`, align: "r", render: (t) => <V v={pnl(t.worst?.dated.pnl)} why="not priced" className="dn" /> },
    { key: "b", label: "Marks", render: (t) => <span title={t.trade.quotes?.join(", ")}><Pill tone={t.trade.basis === "live" ? "g" : t.trade.basis === "full" || t.trade.basis === "snapshot" ? "a" : "r"}>{t.trade.basis}</Pill></span> },
  ];

  return (
    <>
      <Panel title="Risk graph per trade" info="Every open ONE trade repriced with Black-Scholes at its legs' own IVs (model). T+N is frozen at the trade's first expiry. RUT moves 1.2 × the % on the axis." right={<Head m={data} />}>
        <div style={{ display: "flex", gap: 18, alignItems: "center", flexWrap: "wrap" }}>
          <Knob label="Date" v={days} set={setDays} min={0} max={60} fmt={(v) => (v === 0 ? "today" : `+${v}d`)} />
          <Knob label="IV shift" v={dv} set={setDv} min={-10} max={20} fmt={(v) => `${v > 0 ? "+" : ""}${v} pts`} />
          <Knob label="Range" v={range} set={setRange} min={3} max={25} fmt={(v) => `±${v}%`} />
        </div>
      </Panel>
      <State m={data} err={err} />
      {trades && (
        <div style={grid("minmax(0, 1.25fr) minmax(0, 1fr)")}>
          <Panel title="Open trades" info="Click a trade to draw it; the ⓘ drawer shows its legs.">
            <Table columns={cols} rows={trades} rowKey={(t) => t.id} selected={cur?.id ?? null}
              onRowClick={(t) => { setSel(t.id); openDrawer({ title: t.trade.name, sub: `${t.trade.account} · ${t.trade.underlying} · ${BASIS[t.trade.basis]}`, body: <Legs t={t} /> }); }} />
          </Panel>
          {cur && <Graph t={cur} days={days} />}
        </div>
      )}
    </>
  );
}

const SIZES = { S: 220, M: 300, L: 460 } as const;

/** Axis tooltip: the underlying level, its % distance from spot, then each curve's P&L. */
function tip(spot: number) {
  return (ps: unknown) => {
    const arr = (Array.isArray(ps) ? ps : [ps]) as { value: [number, number]; marker: string; seriesName: string }[];
    if (!arr.length) return "";
    const lv = arr[0].value[0];
    const d = spot ? (100 * (lv - spot)) / spot : null;
    const head = `<b>${num(lv, 2)}</b> <span style="opacity:.75">${d == null ? "" : `${d >= 0 ? "+" : "−"}${Math.abs(d).toFixed(2)}% from spot`}</span>`;
    return [head, ...arr.map((p) => `${p.marker} ${p.seriesName} <b style="float:right;margin-left:14px">${pnl(p.value[1]) ?? "—"}</b>`)].join("<br/>");
  };
}

export function Graph({ t, days }: { t: TG; days: number }) {
  const [size, setSize] = useState<keyof typeof SIZES>("M");
  const [big, setBig] = useState(false);
  useEffect(() => {
    if (!big) return;
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); setBig(false); } };
    window.addEventListener("keydown", k, true);
    return () => window.removeEventListener("keydown", k, true);
  }, [big]);
  const option = useMemo<echarts.EChartsOption>(() => {
    if (t.status !== "ok") return {};
    const pts = (ys: number[]) => t.levels.map((x, i) => [x, ys[i]]);
    return {
      tooltip: { trigger: "axis", formatter: tip(t.spot) },
      legend: { top: 0, right: 0, data: ["At first expiry", `T+${days}`, "Today"] },
      grid: { left: 56, right: 14, top: 26, bottom: 28 },
      xAxis: { type: "value", min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => num(v) ?? "" },
        axisPointer: { label: { formatter: (p) => { const v = Number(p.value); return `${num(v) ?? ""} (${t.spot ? `${v >= t.spot ? "+" : "−"}${Math.abs((100 * (v - t.spot)) / t.spot).toFixed(1)}%` : "—"})`; } } } },
      yAxis: { type: "value", axisLabel: { formatter: (v: number) => (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(1)}k` : String(v)) } },
      series: [
        { name: "At first expiry", type: "line", data: pts(t.expiry), lineStyle: { color: tok("--dim"), type: "dashed" }, itemStyle: { color: tok("--dim") } },
        { name: `T+${days}`, type: "line", data: pts(t.dated), lineStyle: { color: tok("--blue"), width: 2.2 }, itemStyle: { color: tok("--blue") }, areaStyle: { color: tok("--blue-bg") } },
        { name: "Today", type: "line", data: pts(t.today), lineStyle: { color: tok("--teal"), width: 1.6 }, itemStyle: { color: tok("--teal") },
          markLine: { symbol: "none", silent: true, lineStyle: { color: tok("--amber"), type: "dotted" }, label: { formatter: "spot", color: tok("--amber") }, data: [{ xAxis: t.spot }] },
          markPoint: { symbol: "circle", symbolSize: 8, itemStyle: { color: tok("--amber") }, label: { show: false }, data: t.trade.pnl_now != null ? [{ name: "now", coord: [t.spot, t.trade.pnl_now] }] : [] } },
      ],
    };
  }, [t, days]);
  if (t.status !== "ok") return <Panel title={t.id}><State m={null} err={t.why ?? "not priced"} /></Panel>;
  const be = breakevens(t.levels, t.expiry);
  const maxE = Math.max(...t.expiry), minE = Math.min(...t.expiry);
  const tiles = (
    <div className="tiles" style={{ marginTop: 8 }}>
      <Tile label="Breakevens at expiry" value={be.length ? be.map((b) => `${num(b)} (${pct((100 * (b - t.spot)) / t.spot, true, 1)})`).join(" · ") : null} why="no zero crossing inside the range" />
      <Tile label="Max profit in range" value={pnl(maxE)} valueClass={signClass(maxE)} sub="at first expiry" />
      <Tile label="Max loss in range" value={pnl(minE)} valueClass={signClass(minE)} sub={`at ${pct(100 * t.worst.expiry.move, true)} move`} />
      <Tile label={`Worst at T+${days}`} value={pnl(t.worst.dated.pnl)} valueClass={signClass(t.worst.dated.pnl)} sub={`at ${pct(100 * t.worst.dated.move, true)} move`} />
      <Tile label="Delta / Gamma" value={`${greek(t.greeks.delta)} / ${greek(t.greeks.gamma)}`} sub="$ per point" />
      <Tile label="Vega / pt" value={pnl(t.greeks.vega)} valueClass={signClass(t.greeks.vega)} sub={`theta ${pnl(t.greeks.theta)} / day`} />
    </div>
  );
  const head = <span className="muted">{t.trade.underlying} {num(t.spot, 2)} · first expiry {day(t.trade.first_exp)}</span>;
  const controls = (
    <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
      {head}
      <SubTabs items={(["S", "M", "L"] as const).map((id) => ({ id, label: id }))} value={size} onChange={setSize} />
      <button className="btn" title="Open the graph in a large window (Esc closes)" onClick={() => setBig(true)}>⤢ Expand</button>
    </span>
  );
  return (
    <>
      <Panel title={t.trade.name} right={controls}>
        <Chart option={option} style={{ height: SIZES[size] }} />
        {tiles}
      </Panel>
      {big && (
        <div className="overlay" style={{ placeItems: "center", paddingTop: 0 }} onClick={() => setBig(false)}>
          <div className="panel" style={{ width: "92vw", height: "88vh", display: "flex", flexDirection: "column", gap: 8 }} onClick={(e) => e.stopPropagation()}>
            <div className="ph"><h3>{t.trade.name}</h3>{head}<button className="btn" onClick={() => setBig(false)}>Close ✕</button></div>
            <Chart option={option} style={{ flex: 1, height: "auto", minHeight: 300 }} />
            {tiles}
          </div>
        </div>
      )}
    </>
  );
}

export function Legs({ t }: { t: TG }) {
  const cols: Column<TG["trade"]["legs"][number]>[] = [
    { key: "q", label: "Qty", align: "r", render: (l) => num(l.qty, 0, true) },
    { key: "k", label: "Strike", align: "r", render: (l) => `${num(l.strike)}${l.right}` },
    { key: "e", label: "Expiry", render: (l) => <span title={l.am_settled ? "AM-settled: expires at the 09:30 ET open" : "PM-settled"}>{day(l.expiry)}{l.am_settled ? " AM" : ""}</span> },
    { key: "o", label: "Open", align: "r", render: (l) => <V v={num(l.open_price, 2)} why="ONE has no open price" /> },
    { key: "m", label: "Mid", align: "r", render: (l) => <V v={num(l.mid, 2)} why="TWS gave no mid for this leg" /> },
    { key: "v", label: "IV", align: "r", render: (l) => <span title={`source: ${l.iv_src}`}>{pct(100 * l.vol)}{l.iv_src !== "TWS" ? " *" : ""}</span> },
  ];
  const m = t.trade.margin;
  return (
    <>
      <div className="tiles">
        <Tile label="ONE margin" value={money(m)} why="ONE report has no margin column" />
        <Tile label="Days in trade" value={ok(t.trade.dit_now) ? String(t.trade.dit_now) : null} why="no open time" sub={[day(t.trade.entered, true) ? `entered ${day(t.trade.entered, true)} (ET)` : null, ok(t.trade.entry_dte) ? `at ${t.trade.entry_dte} DTE` : null].filter(Boolean).join(" ") || undefined} />
      </div>
      <Table columns={cols} rows={t.trade.legs} rowKey={(l) => `${l.strike}${l.right}${l.expiry}`} />
      <p className="note">* IV not from TWS: the expiry's average IV, else 20%. Values are model-priced, not live.</p>
    </>
  );
}
