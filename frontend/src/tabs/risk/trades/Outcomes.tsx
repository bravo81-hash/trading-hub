// C22 likely results (27 Dec 2026, an idea from Optiverse): what the whole book could make or lose over a day, a week or a month, how bad the bad
// end is, and which trades cause it. The next question, what to do about it, is the Hedge finder.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { Chart } from "../../../ui/Chart";
import { Banner, ITabs, Panel, Pill, Tag, Tile } from "../../../ui/components";
import { num, pct, pnl0, signClass } from "../../../ui/fmt";
import { goWith, useRoute } from "../../../ui/route";
import { useHub } from "../../../shell/context";
import { Head, tok } from "./common";
import { useRisk, type Meta } from "./data";
import { makersOf, marketSay, SPAN, type By, type Outcomes, type Span, type View } from "./hedgeFind";
import { navOf } from "./stressSum";
import { zeroLine } from "./TradeGraph";

const FULL = { flex: "1 1 0", height: "auto", minHeight: 0 } as const;
export const kUsd = (v: number) => (Math.abs(v) >= 1000 ? `${v < 0 ? "−" : ""}${(Math.abs(v) / 1000).toFixed(Math.abs(v) >= 10000 ? 0 : 1)}k` : String(Math.round(v)).replace("-", "−"));
const HOW = "Every stored past day, week or month is played on your trades as they stand now. Each past move is first made larger or smaller by today's VIX over the VIX of that time, so a calm market gives a narrow range and a wild one a wide range. "
  + "That scaling was tested on the S&P: a line drawn at the worst twentieth was passed on 1 day in 16, 1 week in 17 and 1 month in 14, so the page says those. It was weakest for months in a middling market: 1 in 11. Weeks and months overlap, so there are far fewer separate ones than counted. What each option is worth in a case is a model, and how volatility answers a move was measured from one day to the next, then stretched. It assumes you do nothing on the way. Heuristic, not a forecast.";

/** Trades left out, partly guessed, or with a guessed beta. */
export function Gaps({ skipped, soft, guessed, ends = [] }: { skipped: { name: string; why: string }[]; soft: { name: string; soft?: string | null }[]; guessed: string[]; ends?: { name: string }[] }) {
  return <>{skipped.length > 0 && <span title={skipped.map((s) => `${s.name}: ${s.why}`).join("\n")}><Pill tone="a">{skipped.length} without a price left out</Pill></span>}
    {soft.length > 0 && <span title={soft.map((s) => `${s.name}: ${s.soft}`).join("\n")}><Pill tone="a">{soft.length} partly guessed</Pill></span>}
    {guessed.length > 0 && <span title={`No year of daily prices for ${guessed.join(", ")}: they move one for one with SPX here.`}><Pill tone="n">beta 1 assumed for {guessed.length}</Pill></span>}
    {ends.length > 0 && <span title={`${ends.map((s) => s.name).join("\n")}\nAn option of these expires inside the span. It is valued at the price at the end of the span, not at the one on its own last day.`}><Pill tone="n">{ends.length} expire inside it</Pill></span>}</>;
}

/** How often each result came up, the bad end in red and the middle half marked. */
export function spread(v: View, o: Outcomes): echarts.EChartsOption {
  const { edges, count } = v.hist, mid = (i: number) => (edges[i] + edges[i + 1]) / 2, near = (x: number) => { const i = edges.findIndex((e) => e > x); return i < 0 ? count.length - 1 : Math.max(0, i - 1); };
  const line = (x: number, text: string, c: string, up = 0) => ({ xAxis: near(x), label: { formatter: text, color: tok(c), fontSize: 11, position: "end" as const, distance: 4 + up }, lineStyle: { color: tok(c), type: "dashed" as const, width: 1.4 } });
  return {
    animation: false, grid: { left: 14, right: 14, top: 36, bottom: 22 }, yAxis: { type: "value", show: false },
    xAxis: { type: "category", data: count.map((_, i) => String(Math.round(mid(i)))), axisLabel: { formatter: (x: string) => kUsd(+x), interval: Math.ceil(count.length / 9) }, axisTick: { show: false } },
    tooltip: { trigger: "axis", formatter: (p) => { const i = (Array.isArray(p) ? p[0] : p).dataIndex; return `${pnl0(edges[i])} to ${pnl0(edges[i + 1])}<br/><b>${pct((100 * count[i]) / o.n, false, 1)}</b> of ${num(o.n)} ${SPAN[o.span].many}`; } },
    series: [{ type: "bar", barCategoryGap: "8%", data: count.map((n, i) => ({ value: n, itemStyle: { color: tok(mid(i) <= v.in20 ? "--red" : mid(i) < 0 ? "--amber" : "--green"), opacity: mid(i) <= v.in20 ? 0.9 : 0.55, borderRadius: [2, 2, 0, 0] } })),
      markLine: { symbol: "none", silent: true, animation: false, data: [line(v.bad, "Average of the bad end", "--red", 14), line(v.in20, `About 1 in ${SPAN[o.span].real}`, "--red"), line(v.mid, "Middle", "--text"), { xAxis: near(0), ...zeroLine() }] },
      markArea: { silent: true, itemStyle: { color: tok("--blue"), opacity: 0.12 }, label: { show: false }, data: [[{ xAxis: near(v.low) }, { xAxis: near(v.high) }]] } }],
  };
}

export default function OutcomesView() {
  const { account, refreshTick } = useHub(), { params } = useRoute();
  const span: Span = params.s === "day" || params.s === "month" ? params.s : "week";
  const { data, err } = useRisk<Outcomes & Meta>("/api/risk/outcomes", { span }, refreshTick);
  const [by, setBy] = useState<By>("trade");
  const d = data?.status === "ok" && data.span === span ? data : null, v = d ? d.views[account] ?? null : null;
  const option = useMemo(() => (d && v ? spread(v, d) : {}), [d, v]);
  const pick = <ITabs items={(["day", "week", "month"] as Span[]).map((s) => ({ id: s, label: SPAN[s].label }))} value={span} onChange={(s) => goWith("risk", "outcomes", { s: s === "week" ? undefined : s })} />;
  if (err || data?.status === "missing") return <Banner tone={err ? "r" : "n"} title={err ? "Couldn't work out the results" : "Nothing to work from yet"}>{err ?? data?.why}</Banner>;
  if (!d) return <Panel title={pick}><span className="muted">Playing every past {SPAN[span].one} on your trades…</span></Panel>;
  if (!v) return <Banner tone="n" title={`Nothing with a price in ${account}`}>Pick another account in the top bar.</Banner>;
  const mine = d.items.filter((i) => v.by[i.id]), nav = navOf(d.navs, mine.map((i) => i.account)), of = (x: number) => (nav ? `${pct((100 * x) / nav, true)} of net value` : undefined);
  const left = d.skipped.filter((s) => account === "All" || s.account === account), makers = makersOf(d, v, by, window.innerHeight < 780 ? 12 : 17), top = Math.max(1, ...makers.map((m) => Math.abs(m.v)));
  const parts = [["Price move", v.parts.price, "--blue"], ["Volatility", v.parts.vol, "--violet"], ["Time", v.parts.time, "--teal"]] as const, most = Math.max(1, ...parts.map((p) => Math.abs(p[1])));
  return (
    <div className="oc fit">
      <div className="tiles compact">
        <Tile label="Half of the time between" value={`${pnl0(v.low)} and ${pnl0(v.high)}`} sub={`middle ${pnl0(v.mid)}`} />
        <Tile label="Chance to be ahead" value={pct(100 * v.won, false, 0)} sub={`of ${num(d.n)} past ${SPAN[span].many}${span === "day" ? "" : ", overlapping"}`} />
        <Tile label={`About 1 ${SPAN[span].one} in ${SPAN[span].real} is worse than`} info="Drawn at the worst twentieth of the cases. In the test on the S&P it was passed a little more often than 1 in 20, so the page says how often it really was." value={pnl0(v.in20)} valueClass={signClass(v.in20)} sub={of(v.in20)} />
        <Tile label="The bad end, on average" info="The average of the worst twentieth of the cases: what a bad one costs once you are past the line on the left." value={pnl0(v.bad)} valueClass={signClass(v.bad)} sub={of(v.bad)} />
        <Tile label="With the whole VIX jump" info="A strike you already hold usually feels only part of a VIX jump: measured on 50 recorded days. This is the bad end if it felt all of it. Worse for sold options, often better for calendars." value={pnl0(v.full)} valueClass={signClass(v.full)} sub={of(v.full)} />
      </div>
      <Panel className="oc-h" title={pick} info={HOW} right={<><Gaps skipped={left} soft={mine.filter((i) => i.soft)} guessed={d.beta_guessed.filter((u) => mine.some((i) => i.underlying === u))} ends={mine.filter((i) => i.ends)} /><Head m={d} /></>}>
        <h4>How often each result came up. Red is the bad end: the worst twentieth. Shaded is the middle half. Cases since {d.from.slice(0, 4)}, scaled to a VIX of {num(d.vix, 1)}.</h4><Chart option={option} style={FULL} />
      </Panel>
      <Panel className="oc-w" title="Which trades cause the bad end" info="Each trade's average result in the worst twentieth of the cases. Together they are the bad end. Green ones cushion it." right={<ITabs items={[{ id: "trade", label: "Trade" }, { id: "ticker", label: "Ticker" }, { id: "strategy", label: "Strategy" }]} value={by} onChange={setBy} />}>
        <div className="sy-lb stw num">{makers.map((m) => (
          <button key={m.id} disabled={by !== "trade" || m.id === "rest"} onClick={() => (/^(held|extra):/.test(m.id) ? goWith("positions", "held", {}) : goWith("risk", "manage", { id: m.id }))} title={by === "trade" && m.id !== "rest" ? `${m.name}\nOpen it` : `${m.name}: ${m.n} trade${m.n === 1 ? "" : "s"}`}><span className="clip1">{m.name}</span>
            <span className="bar"><i style={{ [m.v >= 0 ? "left" : "right"]: "50%", width: `${(50 * Math.abs(m.v)) / top}%`, background: `var(${m.v >= 0 ? "--green" : "--red"})` }} /></span><b className={signClass(m.v)}>{pnl0(m.v)}</b></button>))}
          <div className="tot"><span>Together</span><span /><b className={signClass(v.bad)}>{pnl0(v.bad)}</b></div></div>
      </Panel>
      <Panel className="oc-m" title="What the bad end is made of" right={<Tag kind="model" />}>
        <div className="oc-p num">{parts.map(([name, x, c]) => <div key={name}><span>{name}</span><span className="bar"><i style={{ [x >= 0 ? "left" : "right"]: "50%", width: `${(50 * Math.abs(x)) / most}%`, background: `var(${c})` }} /></span><b className={signClass(x)}>{pnl0(x)}</b></div>)}</div>
        <div className="oc-s"><p>{marketSay(v, span)}</p><button className="btn" onClick={() => goWith("risk", "hedges", {})}>Find a hedge →</button></div>
      </Panel>
    </div>
  );
}
