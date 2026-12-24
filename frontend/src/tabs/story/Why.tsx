// Review › Why it won or lost: every trade's result taken apart into time, price move, volatility and costs, and the same added up per strategy.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { Chart } from "../../ui/Chart";
import { Banner, Info, ITabs, Panel, Pill, Tag, V, type Column } from "../../ui/components";
import { FitTable } from "../../ui/fit";
import { day, pnl0, signClass, timeET } from "../../ui/fmt";
import { usePick } from "../../ui/pickbar";
import { goWith } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useGet } from "../market/data";
import { tok } from "../risk/trades/common";
import { zeroLine } from "../risk/trades/TradeGraph";
import { short, WhyBars } from "./Charts";
import { PARTS, plain, sum, type Overview, type Row } from "./logic";

type Which = "closed" | "open" | "day";
const SPANS = [{ id: "", label: "All time" }, { id: "30", label: "Last 30 days" }, { id: "90", label: "Last 90 days" }, { id: "365", label: "Last year" }];
const INFO = "The result of each trade shared out between the time that passed, the move of the underlying, the change in the options' volatility and commissions. The result is real, the shares are the model's: a bad fill counts as volatility, and what fits nowhere is under Not explained.";

/** One trade's parts as a small bar: gains to the right of the middle, losses to the left. */
function Mini({ r, top }: { r: Row; top: number }) {
  const part = (sign: number) => PARTS.map((p) => ({ ...p, v: (r[p.id] ?? 0) * sign })).filter((p) => p.v >= 0.5);
  const side = (sign: number) => <span className={sign > 0 ? "r" : "l"}>{part(sign).map((p) => <i key={p.id} style={{ width: `${(100 * p.v) / top}%`, background: `var(${p.color})` }} />)}</span>;
  return <span className="wy-mini" title={PARTS.map((p) => `${p.label} ${pnl0(r[p.id])}`).join("\n")}>{side(-1)}{side(1)}</span>;
}

export default function Why({ demo }: { demo: boolean }) {
  const { account } = useHub();
  const [which, setWhich] = useState<Which | null>(null), [span, setSpan] = useState("");
  const q = new URLSearchParams({ ...(which === "day" && { since: "close" }), ...(demo && { demo: "true" }) }).toString();
  const g = useGet(`/api/story${q ? `?${q}` : ""}`), d = g.data as Overview | null;
  const what = which ?? (d?.trades.some((r) => !r.open) ? "closed" : "open");
  const mine = useMemo(() => {
    const from = d && span ? new Date(Date.parse(d.as_of) - +span * 86_400_000).toISOString().slice(0, 10) : "";
    return d?.trades.filter((r) => r.open === (what !== "closed") && (account === "All" || r.account === account) && (what !== "closed" || !from || (r.to ?? "") >= from)) ?? null;
  }, [d, what, account, span]);
  const pick = usePick(mine, (r) => ({ name: r.name, ticker: r.ticker, strategy: r.strategy, expiries: r.expiries }));
  const rows = pick.rows ?? [], t = useMemo(() => sum(rows), [rows]);
  const top = Math.max(1, ...rows.filter((r) => r.ok).map((r) => Math.max(PARTS.reduce((s, p) => s + Math.max(r[p.id] ?? 0, 0), 0), PARTS.reduce((s, p) => s + Math.max(-(r[p.id] ?? 0), 0), 0))));
  const groups = useMemo(() => [...new Set(rows.filter((r) => r.ok).map((r) => r.strategy))].map((name) => ({ name, s: sum(rows.filter((r) => r.strategy === name)) })).sort((a, b) => Math.abs(b.s.pnl) - Math.abs(a.s.pnl)).slice(0, 7), [rows]);
  const option = useMemo<echarts.EChartsOption>(() => ({
    animation: false, grid: { left: 118, right: 16, top: 6, bottom: 22 }, tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v) => pnl0(v as number) ?? "—" },
    xAxis: { type: "value", axisLabel: { formatter: short, hideOverlap: true } }, yAxis: { type: "category", inverse: true, data: groups.map((x) => `${x.name} (${x.s.n})`), axisLabel: { color: tok("--text"), width: 108, overflow: "truncate" } },
    series: [...PARTS.map((p) => ({ name: p.label, type: "bar" as const, stack: "a", barMaxWidth: 20, data: groups.map((x) => Math.round(x.s[p.id] ?? 0)), itemStyle: { color: tok(p.color) } })),
      { name: "Result", type: "scatter" as const, symbol: "diamond", symbolSize: 11, z: 5, data: groups.map((x) => Math.round(x.s.pnl)), itemStyle: { color: tok("--text"), borderColor: tok("--panel"), borderWidth: 1.5 }, markLine: { symbol: "none", silent: true, animation: false, data: [{ xAxis: 0, ...zeroLine() }] } }],
  }), [groups]);
  if (!d || d.status !== "ok") return <Banner tone={g.err ? "r" : "n"} title={g.err ? "Couldn't load the trades" : d ? "No trades yet" : "Reading ONE's report…"}>{g.err ?? d?.why}</Banner>;
  const part = (id: "time" | "price" | "vol" | "costs" | "other"): Column<Row> => { const p = PARTS.find((x) => x.id === id)!;
    return { key: id, label: <span style={{ color: `var(${p.color})` }}>{p.label}</span>, title: p.say, align: "r", sort: (r) => r[id], render: (r) => <V v={r.ok ? pnl0(r[id]) : null} why={r.why ?? "not known"} className="muted" /> }; };
  const cols: Column<Row>[] = [
    { key: "n", label: "Trade", sort: (r) => r.name, render: (r) => <span className="wy-n" title={r.name}><b>{r.ticker}</b> {r.name.replace(new RegExp(`^${r.ticker}\\s+`), "")}</span> },
    { key: "d", label: what === "closed" ? "Closed" : "Opened", sort: (r) => (what === "closed" ? r.to : r.from), render: (r) => <span className="num">{day(what === "closed" ? r.to : r.from)?.replace(/^\w+\s/, "")}</span> },
    { key: "p", label: "Result", align: "r", sort: (r) => r.pnl, render: (r) => <V v={pnl0(r.pnl)} why={r.why ?? "not known"} className={signClass(r.pnl)} /> },
    { key: "m", label: "What made it", render: (r) => (r.ok ? <Mini r={r} top={top} /> : <span className="muted wy-no" title={r.why ?? ""}>{r.why}</span>) },
    part("time"), part("price"), part("vol"), part("costs"), part("other")];
  return (
    <div className="wy fit">
      <Panel className="wy-l" title={<ITabs items={[{ id: "closed", label: "Closed trades" }, { id: "open", label: "Open, since entry" }, { id: "day", label: "Open, since last close" }]} value={what} onChange={(v) => setWhich(v)} />}
        right={what === "closed" ? <select className="input" aria-label="Closed when" value={span} onChange={(e) => setSpan(e.target.value)}>{SPANS.map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}</select> : undefined}>
        {pick.bar}
        <FitTable columns={cols} rows={pick.rows} rowKey={(r) => r.key} onRowClick={(r) => goWith("review", "replay", { key: r.key })} empty={pick.on ? "No trade matches the filter." : "No trades here."} />
      </Panel>
      <div className="wy-r">
        <section className="panel"><h4>{t.n} trade{t.n === 1 ? "" : "s"} together <em className={`num ${signClass(t.pnl)}`}>{pnl0(t.pnl)}</em><span className="spacer" />{d.prices_at && what !== "closed" && <span className="muted num" title="When the prices of the open trades were read">prices {timeET(d.prices_at)}</span>}{d.demo && !demo && <Pill tone="a">demo book</Pill>}<Info text={INFO} /><Tag kind="model" /></h4>
          <p className="sy-say">{t.n ? plain(t) : "Nothing to add up."}{what === "closed" && t.n ? ` ${t.wins} of ${t.n} won.` : ""}{t.left ? <span className="wa"> {t.left} not counted: no prices for them.</span> : null}</p>
          {t.n > 0 && <WhyBars p={t} total={t.pnl} />}</section>
        <section className="panel"><h4>By strategy <span className="muted">◆ is the result</span></h4>{groups.length > 0 && <Chart option={option} style={{ flex: "1 1 0", height: "auto", minHeight: 0 }} />}</section>
      </div>
    </div>
  );
}
