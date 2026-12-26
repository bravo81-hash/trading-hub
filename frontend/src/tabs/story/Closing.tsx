// Review › How you close (I10, 27 Dec 2026, an idea from Optiverse): how much of the most each trade could have made was kept, whether closing early or
// holding longer went better, and what holding to expiry would have made instead.
import type * as echarts from "echarts";
import { useMemo, useState } from "react";
import { Chart } from "../../ui/Chart";
import { Banner, ITabs, Panel, Pill, Tag, Tile } from "../../ui/components";
import { day, num, pct, pnl0, signClass } from "../../ui/fmt";
import { usePick } from "../../ui/pickbar";
import { goWith } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useGet } from "../market/data";
import { tok } from "../risk/trades/common";
import { zeroLine } from "../risk/trades/TradeGraph";
import { short } from "./Charts";
import { BIN, bins, byStrategy, compare, FEW, headline, measured, median, share, staying, type Closed, type Closing, type Side } from "./closeSum";

const FULL = { flex: "1 1 0", height: "auto", minHeight: 0 } as const;
const HUES = ["--blue", "--violet", "--teal", "--amber", "--green", "--red", "--muted"];
const HOW = "Kept is the result over the most the trade could have made at its best expiry price, after each change you made to it. 100% is all of it, below zero is a loss. For calendars and diagonals the most is the model's guess (≈). "
  + "A tent like an A14 or a BWB is meant to be closed far below its peak, so compare it with other tents, not with a sold put.";
const HELD = "What the last legs you closed settled at on their expiry day, against what you got. Only for trades with one expiry that has passed. It leaves out the extra weeks of risk and the money tied up.";
const VERDICT = { few: ["n", "too few to compare"], weak: ["a", "could be luck"], strong: ["g", "a clear gap"] } as const;

export default function ClosingView({ demo }: { demo: boolean }) {
  const { account } = useHub(), g = useGet(`/api/story/closing${demo ? "?demo=true" : ""}`), d = g.data as Closing | null;
  const [cut, setCut] = useState("0.5"), [low, setLow] = useState<"stay" | "bins">("stay");
  const mine = useMemo(() => d?.trades.filter((r) => account === "All" || r.account === account) ?? null, [d, account]);
  const pick = usePick(mine, (r) => ({ name: r.name, ticker: r.ticker, strategy: r.strategy, expiries: r.expiries }));
  const rows = pick.rows ?? [], m = useMemo(() => measured(rows), [rows]), c = useMemo(() => compare(rows, +cut), [rows, cut]), s = useMemo(() => staying(rows), [rows]), kinds = useMemo(() => byStrategy(rows, 7), [rows]);
  const cloud = useMemo<echarts.EChartsOption>(() => {
    const y = (r: Closed) => Math.max(-1.5, Math.min(1.1, r.kept!)), names = kinds.map((k) => k.name);
    return { animation: false, grid: { left: 48, right: 22, top: 26, bottom: 38 }, legend: { top: 0, left: 0, itemHeight: 8, itemWidth: 10, itemGap: 10 },
      tooltip: { trigger: "item", formatter: (p) => { const r = (p as unknown as { data: { r?: Closed } }).data.r; return r ? `<b>${r.name}</b><br/>closed ${day(r.to, true)}, ${num(r.days)} days in<br/>${pnl0(r.pnl)} of ${r.approx ? "≈" : ""}${pnl0(r.max)}: ${share(r.kept)}${r.stay != null ? `<br/>held to expiry ${r.stay_approx ? "≈" : ""}${pnl0(r.stay)}` : ""}` : ""; } },
      xAxis: { type: "value", min: 0, max: 1, name: "share of the time to expiry used", nameLocation: "middle", nameGap: 22, axisLabel: { formatter: (v: number) => `${Math.round(100 * v)}%` } }, yAxis: { type: "value", min: -1.5, max: 1.1, interval: 0.5, axisLabel: { formatter: (v: number) => (v <= -1.5 ? "≤−150%" : v > 1 ? "" : share(v) ?? "") } },
      series: [...names.map((name, i) => ({ name, type: "scatter" as const, symbolSize: 10, itemStyle: { color: tok(HUES[i % HUES.length]), opacity: 0.8 }, data: m.filter((r) => r.strategy === name).map((r) => ({ value: [Math.min(1, r.used!), y(r)], r })) })),
        { name: "", type: "scatter" as const, data: [], markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, ...zeroLine() }, { xAxis: +cut, label: { formatter: "early | held", color: tok("--amber"), fontSize: 11 }, lineStyle: { color: tok("--amber"), type: "dashed" as const } }] } }] };
  }, [m, kinds, cut]);
  const lower = useMemo<echarts.EChartsOption>(() => {
    if (low === "bins") { const n = bins(rows); return { animation: false, grid: { left: 8, right: 8, top: 20, bottom: 22 }, tooltip: { trigger: "axis", formatter: (p) => { const i = (Array.isArray(p) ? p[0] : p).dataIndex; return `kept ${BIN[i]}<br/><b>${n[i]}</b> trades`; } }, yAxis: { type: "value", show: false }, xAxis: { type: "category", data: BIN.map((b) => b.replace(/ to .*/, "%").replace("%%", "%").replace("under ", "<").replace(" and more", "+")), axisTick: { show: false }, axisLabel: { interval: 0, fontSize: 10.5 } },
      series: [{ type: "bar", barCategoryGap: "10%", label: { show: true, position: "top", formatter: (p) => (p.value ? String(p.value) : "") }, data: n.map((v, i) => ({ value: v, itemStyle: { color: tok(i < 5 ? "--red" : "--green"), opacity: i < 5 ? 0.35 + 0.1 * (4 - i) : 0.35 + 0.15 * (i - 5), borderRadius: [3, 3, 0, 0] } })) }] }; }
    const line = (name: string, k: "made" | "stay", col: string, dash = false) => ({ name, type: "line" as const, step: "end" as const, symbol: "circle", showSymbol: s.line.length < 25, symbolSize: 5, data: s.line.map((x) => Math.round(x[k])), itemStyle: { color: tok(col) }, lineStyle: { color: tok(col), width: 2.2, type: dash ? ("dashed" as const) : ("solid" as const) } });
    return { animation: false, grid: { left: 50, right: 12, top: 24, bottom: 22 }, legend: { top: 0, right: 0, itemHeight: 8 }, tooltip: { trigger: "axis", formatter: (p) => { const i = (Array.isArray(p) ? p[0] : p).dataIndex, x = s.line[i], b = s.line[i - 1]; return `<b>${x.name}</b><br/>${day(x.d, true)}<br/>closed ${pnl0(x.made - (b?.made ?? 0))}, held ${pnl0(x.stay - (b?.stay ?? 0))}<br/>so far ${pnl0(x.made)} against ${pnl0(x.stay)}`; } },
      xAxis: { type: "category", data: s.line.map((x) => day(x.d)?.replace(/^\w+\s/, "") ?? x.d), axisLabel: { hideOverlap: true } }, yAxis: { type: "value", axisLabel: { formatter: short }, splitNumber: 4 }, series: [{ ...line("What you made", "made", "--blue"), markLine: { symbol: "none", silent: true, animation: false, data: [{ yAxis: 0, ...zeroLine() }] } }, line("Held to expiry", "stay", "--amber", true)] };
  }, [low, rows, s]);
  if (!d || d.status !== "ok") return <Banner tone={g.err ? "r" : "n"} title={g.err ? "Couldn't load the closed trades" : d ? "No trades yet" : "Measuring your closed trades…"}>{g.err ?? d?.why}</Banner>;

  const out = rows.length - m.length, wins = median(m.filter((r) => (r.pnl ?? 0) > 0).map((r) => r.kept!)), gap = s.made - s.stay, [tone, word] = VERDICT[c.verdict];
  const say = (x: number | null, f: (v: number) => string | null) => (x == null ? "—" : f(x) ?? "—");
  const line = (label: string, f: (x: Side) => string, tip?: string) => <tr key={label} title={tip}><th>{label}</th><td>{f(c.early)}</td><td>{f(c.late)}</td></tr>;
  return (
    <div className="cl fit">
      <div className="cl-t">{pick.bar}<p>{headline(rows, (v) => pnl0(v)?.replace("+", "") ?? "")}</p></div>
      <div className="tiles compact">
        <Tile label="Kept, the middle trade" value={share(median(m.map((r) => r.kept!)))} why="no trade can be measured" sub={`${m.length} trades${out ? `, ${out} can't be measured` : ""}`} />
        <Tile label="Kept, winners only" value={share(wins)} why="no winners measured" sub="of the most they could have made" />
        <Tile label="Closing against holding on" info={HELD} value={s.n ? pnl0(gap) : null} why="no closed trade with one expiry that has passed" valueClass={signClass(gap)} sub={s.n ? `${s.n} trades, ${pnl0(s.made)} against ${pnl0(s.stay)}` : undefined} />
        <Tile label="Closing was the better choice" value={s.n ? `${s.better} of ${s.n}` : null} why="no closed trade with one expiry that has passed" sub={s.approx ? `${s.approx} settled at the open, so ≈` : "times"} />
      </div>
      <Panel className="cl-c" title="How long you held and how much you kept" info={HOW} right={<>{d.demo && !demo && <Pill tone="a">demo book</Pill>}{out > 0 && <span title={rows.filter((r) => r.kept == null).slice(0, 14).map((r) => `${r.name}: ${r.why ?? "no result"}`).join("\n")}><Pill tone="n">{out} left out</Pill></span>}<Tag kind="model" /></>}>
        <Chart option={cloud} style={FULL} onClick={(p) => { const r = (p as { data?: { r?: Closed } }).data?.r; if (r) goWith("review", "replay", { key: r.key }); }} /></Panel>
      <Panel className="cl-e" title="Closed early or held longer" info={'It compares, it doesn\'t prove: you may have held the hard ones longer. "A clear gap" means shuffling the trades gives one this big less than 1 time in 20. It doesn\'t say that closing early is the reason. Trades that can\'t be measured are left out, and trades still open aren\'t in it.'} right={<Pill tone={tone}>{word}</Pill>}>
        <div className="hx-r"><span>Early is before</span><ITabs items={["0.25", "0.5", "0.75"].map((x) => ({ id: x, label: `${100 * +x}% of the time` }))} value={cut} onChange={setCut} /></div>
        <table className="cl-v num"><thead><tr><th /><th>Early</th><th>Held</th></tr></thead><tbody>
          {line("Trades", (x) => String(x.n), `Under ${FEW} on a side is too few to compare`)}{line("Won", (x) => say(x.won, (v) => pct(100 * v, false, 0)))}{line("Average result", (x) => say(x.avg, pnl0))}
          {line("Kept, winners", (x) => share(x.kept) ?? "—")}{line("Days in the trade", (x) => say(x.days, (v) => num(v, 0)))}{line("Made per day held", (x) => say(x.perDay, pnl0))}</tbody></table>
      </Panel>
      <Panel className="cl-l" title={<ITabs items={[{ id: "stay", label: "If you had held on" }, { id: "bins", label: "How much you kept" }]} value={low} onChange={setLow} />} info={low === "stay" ? HELD : HOW}>
        {low === "stay" && !s.n ? <p className="muted">No closed trade with one expiry that has passed.</p> : <Chart option={lower} style={FULL} />}</Panel>
      <Panel className="cl-k" title="By strategy" info="Kept is the middle trade. The last column: what closing made over holding the last legs to expiry.">
        <table className="cl-v num"><thead><tr><th>Strategy</th><th>Won</th><th>Kept</th><th>Closing vs holding</th></tr></thead><tbody>{kinds.map((k) => <tr key={k.name}><th>{k.name} <span className="muted">{k.n}</span></th><td>{pct(100 * k.won, false, 0)}</td><td className={signClass(k.kept)}>{share(k.kept) ?? "—"}</td><td className={signClass(k.gain)}>{k.gain == null ? "—" : pnl0(k.gain)}</td></tr>)}</tbody></table>
      </Panel>
    </div>
  );
}
