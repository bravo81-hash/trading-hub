// Ideas → Stocks → Falling market (G32, 25 Dec 2026, docs/research/FALLING.md): the three tools that came out of the short-side test.
// The MES short has its own page (Book › Risk › Exposure & hedge) and this one reads its light. Advice only: nothing is staged from here.
import type * as echarts from "echarts";
import { useMemo } from "react";
import { useHub } from "../../shell/context";
import { Chart } from "../../ui/Chart";
import { Missing, Panel, Pill, Tag, Tile } from "../../ui/components";
import { day, num, pct } from "../../ui/fmt";
import { goWith } from "../../ui/route";
import { tok, useGet } from "./data";
import { fill, ordersText, PUT_STATE, putOrder, usd, type Falling, type Fund, type Outcome, type Slice } from "./falling";

const FULL = { flex: "1 1 0", height: "auto", minHeight: 0 } as const;
const COLORS = ["--green", "--teal", "--violet", "--blue"];

export function FallingView() {
  const { account, refreshTick } = useHub();
  const g = useGet<Falling>("/api/stocks/falling", refreshTick), d = g.data;
  if (!d) return <p className="muted">{g.err ?? "Loading…"}</p>;
  const { trend: t, slice: s, put: p, cfg } = d, below = t.side === "below", mine = <T extends { name: string }>(xs: T[]) => (account === "All" ? xs : xs.filter((x) => x.name === account));
  const state = p.state ? PUT_STATE[p.state] : null;
  return (
    <div className="fk fit">
      <div className="tiles compact">
        <Tile label="S&P 500 against its 200-day average" value={t.side ? (below ? "Under" : "Over") : null} why={t.why} valueClass={below ? "dn" : "up"}
          sub={t.side ? `since ${day(t.since)} · ${num(t.price)} against ${num(t.average)}` : t.why} info="The same light as Exposure & hedge: under at a close 1% below the average, over again at a close 1% above it." />
        <Tile label="1 · Short MES against your longs" value={t.side ? (below ? "Time to look" : "Not now") : null} why={t.why} onClick={() => goWith("risk", "exposure", {})}
          sub={<span className="link">How many: Exposure & hedge →</span>} info="On a stand-in book, a short of half its size while the S&P was under the average cut the worst fall from 47% to 27%. It cost about 0.9% a year." />
        <Tile label="2 · Managed futures slice" value={`${num(cfg.fund_pct)}% of each account`} sub="held always, in every market" />
        <Tile label="3 · Bear put spread" value={state?.label ?? null} why={t.why} sub={state?.sub} />
      </div>

      <Panel title="Managed futures: paid in the long falls" info={s.evidence} right={<Tag kind="validated" />}>
        {s.chart ? <Chart option={lines(s.chart)} style={FULL} /> : <p className="muted fk-g">No two years of prices yet: press Refresh data.</p>}
        <div className="fk-y">{s.test.years.map((y) => <div key={y.label}><b>{y.label}</b><Bar label="S&P" v={y.sp} max={40} /><Bar label="Funds" v={y.fund} max={40} /></div>)}</div>
        <p className="note">Over cash, average of six funds: {pct(s.test.avg_year_pct, true, 1)} a year since 2007, worst fall {pct(s.test.worst_fall_pct, true, 0)}. No help in the fast falls of 2020 and 2025.</p>
      </Panel>
      <Panel title="Your slice" info={`${s.funds.map((f) => `${f.ticker}: ${f.say}.`).join(" ")} A third each. Top up or trim when it is more than ${num(cfg.drift_pct)}% off its target. Change the size in System › Settings.`}>
        <div className="fk-f">{s.funds.map((f) => <FundRow key={f.ticker} f={f} />)}</div>
        <div className="fk-a">{mine(s.accounts).map((a) => <SliceRow key={a.name} a={a} />)}{!mine(s.accounts).length && <p className="muted">Account values aren't known yet: connect TWS.</p>}</div>
      </Panel>

      <Panel title="Bear put spread: only for your own bearish view" info={p.evidence} right={<Tag kind="model" />}>
        {p.plan ? <Chart option={payoff(p.plan)} style={FULL} /> : <p className="muted fk-g">Can't price it: {p.why}.</p>}
        <div className="fk-y one">{p.test.by.map((o) => <OutcomeRow key={o.key} o={o} />)}</div>
        <p className="note">What the money at risk made on average over ten days: {p.test.n} modelled trades since {p.test.from}. All together {pct(p.test.avg_pct, true, 1)}, and {pct(p.test.avg_double_cost_pct, true, 1)} at double costs: break-even, not income.</p>
      </Panel>
      <Panel title="The trade today" right={state && <Pill tone={state.tone}>{state.label}</Pill>} info="XSP is a tenth of the S&P 500 and European style, so the SMSF can hold the spread too. Prices come from the VIX: check the real mid in TWS.">
        {p.plan ? <>
          <pre className="tws" title="Copy this into TWS. The hub doesn't send it.">{putOrder(p.plan)}</pre>
          <dl className="fk-d num"><dt>Costs, and the most it loses</dt><dd>{usd(p.plan.max_loss)} each</dd><dt>Most it makes</dt><dd>{usd(p.plan.max_gain)} each</dd>
            <dt>Get out</dt><dd title="Close it on a day it shows a profit and RSI(2) of the S&P is under 10. Otherwise after ten trading days.">in profit with RSI(2) under 10{t.rsi2 != null ? ` (now ${num(t.rsi2)})` : ""}, or by {day(p.plan.exit_by)}</dd>
            {mine(p.accounts).map((a) => <Row key={a.name} a={a} risk={cfg.put_risk_pct} />)}</dl>
        </> : <p className="muted"><Missing why={p.why ?? "no price"} /> {p.why}</p>}
      </Panel>
    </div>
  );
}

const Row = ({ a, risk }: { a: Falling["put"]["accounts"][number]; risk: number }) => <><dt>{a.name}, {num(risk)}% at risk</dt>
  <dd title={a.why ?? undefined}>{a.n == null ? <Missing why={a.why ?? "size not known"} /> : <>{num(a.n)} {a.n === 1 ? "spread" : "spreads"}, {usd(a.usd)}{a.why && <em> · {a.why}</em>}</>}</dd></>;

function Bar({ label, v, max }: { label: string; v: number; max: number }) {
  const w = `${(50 * Math.min(Math.abs(v), max)) / max}%`;
  return <span className="fk-b"><em>{label}</em><i><u style={{ [v >= 0 ? "left" : "right"]: "50%", width: w, background: `var(${v >= 0 ? "--green" : "--red"})` }} /></i><b className={`num ${v >= 0 ? "up" : "dn"}`}>{pct(v, true, 0)}</b></span>;
}
const OutcomeRow = ({ o }: { o: Outcome }) => <Bar label={o.label} v={o.pct} max={100} />;

const FundRow = ({ f }: { f: Fund }) => <div title={`${f.say}.${f.as_of ? ` Close of ${day(f.as_of)}.` : ""}`}><b>{f.ticker}</b><span className="num">{f.price == null ? <Missing why={f.why ?? "no price"} /> : num(f.price, 2)}</span>
  <em className={`num ${(f.year_pct ?? 0) >= 0 ? "up" : "dn"}`}>{f.year_pct == null ? "" : `${pct(f.year_pct, true, 0)} in a year`}</em></div>;

function SliceRow({ a }: { a: Slice }) {
  const f = fill(a);
  return (
    <div className="fk-s">
      <div><b>{a.name}</b><span className="num">{a.held_usd == null || a.target_usd == null ? <Missing why={a.why ?? "not known"} /> : `${usd(a.held_usd)} of ${usd(a.target_usd)}`}</span></div>
      {f != null && <i className="fk-m"><u style={{ width: `${f}%`, background: `var(${a.act === "hold" ? "--green" : "--amber"})` }} /></i>}
      <p>{a.act ? <b>{ordersText(a)}</b> : null}{a.why && <em>{a.act ? " " : ""}{a.why}</em>}</p>
    </div>
  );
}

function lines(c: NonNullable<Falling["slice"]["chart"]>): echarts.EChartsOption {
  return { animation: false, grid: { left: 40, right: 12, top: 26, bottom: 20 }, legend: { top: 0, right: 0, itemHeight: 8 }, tooltip: { trigger: "axis", valueFormatter: (v) => num(v as number, 0) ?? "—" },
    xAxis: { type: "category", data: c.t, axisLabel: { formatter: (v: string) => day(v) ?? v } }, yAxis: { type: "value", scale: true, splitNumber: 4 },
    series: c.lines.map((l, i) => { const col = tok(l.name === "S&P 500" ? "--blue" : COLORS[i]); return { name: l.name, type: "line" as const, data: l.v, showSymbol: false, itemStyle: { color: col }, lineStyle: { width: l.name === "S&P 500" ? 2.4 : 1.6, color: col } }; }) };
}

function payoff(p: NonNullable<Falling["put"]["plan"]>): echarts.EChartsOption {
  const xy = (ys: number[]) => p.xs.map((x, i) => [x, ys[i]]), line = (x: number, name: string, col: string, position: "insideEndTop" | "insideStartTop") => ({ xAxis: x, name, label: { formatter: name, position, color: tok(col), fontSize: 11 }, lineStyle: { color: tok(col), type: "dotted" as const } });
  return { animation: false, grid: { left: 48, right: 14, top: 26, bottom: 22 }, legend: { top: 0, right: 0, itemHeight: 8 }, tooltip: { trigger: "axis", valueFormatter: (v) => usd(v as number) ?? "—" },
    xAxis: { type: "value", min: p.xs[0], max: p.xs[p.xs.length - 1], axisLabel: { formatter: (v: number) => num(v) ?? "" } }, yAxis: { type: "value", splitNumber: 4, axisLabel: { formatter: (v: number) => usd(v) ?? "" } },
    series: [
      { name: `On ${day(p.exit_by)}, when you leave`, type: "line", data: xy(p.exit_pnl), showSymbol: false, itemStyle: { color: tok("--blue") }, lineStyle: { width: 2.6, color: tok("--blue") }, areaStyle: { color: tok("--blue"), opacity: 0.1 },
        markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, label: { show: false }, lineStyle: { color: tok("--dim"), type: "solid" as const, width: 1 } }, line(p.spot, `XSP now ${num(p.spot)}`, "--amber", "insideEndTop")] } },
      { name: `At expiry, ${day(p.expiry)}`, type: "line", data: xy(p.expiry_pnl), showSymbol: false, itemStyle: { color: tok("--violet") }, lineStyle: { width: 1.6, type: "dashed", color: tok("--violet") } },
    ] };
}
