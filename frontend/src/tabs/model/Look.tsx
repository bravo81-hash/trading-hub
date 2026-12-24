// The ticker's own chart with the chosen trade on it: a candle a day, three averages, the range its options expect, and every leg as a
// line from today to its expiry. It answers "where are my strikes against what the stock has been doing".
import type * as echarts from "echarts";
import { useMemo } from "react";
import { Chart } from "../../ui/Chart";
import { day, num } from "../../ui/fmt";
import { tok } from "../risk/trades/common";
import { axisDays, cone, inSight, type Look, type MenuItem, type Quoted } from "./logic";

const MA: [string, string][] = [["21", "--amber"], ["50", "--blue"], ["200", "--violet"]];
type Line = Pick<Quoted, "qty" | "right" | "strike" | "expiry">;

export function LookChart({ k, iv, legs, held, ends, breakevens, menu, busy, onPick }: { k: Look; iv: number | null; legs: Line[]; held: Line[]; ends: string | null; breakevens: number[]; menu: MenuItem[]; busy: boolean; onPick: (m: MenuItem) => void }) {
  const fits = menu.filter((m) => m.ok && k.fits[m.key]).sort((a, b) => k.fits[a.key] - k.fits[b.key]);
  const option = useMemo<echarts.EChartsOption>(() => {
    const all0 = [...held, ...legs], past = k.bars.map((b) => b[0]), last = past[past.length - 1], future = axisDays(last, all0.map((l) => l.expiry).sort().pop() ?? ends), days = [...past, ...future], pad = (v: (number | null)[]) => [...v, ...future.map(() => null)];
    const c = cone(k.spot, iv, last, future), gap = past.slice(1).map(() => null), end = days[days.length - 1], at = (e: string) => (e >= end ? end : days.find((d) => d >= e) ?? end);
    const ys = [...k.bars.flatMap((b) => [b[2], b[3]]), ...c.map((x) => x[0]), ...c.map((x) => x[1])], low = Math.min(...ys), high = Math.max(...ys);
    const all = [...held.map((l) => ({ l, dim: true })), ...legs.map((l) => ({ l, dim: false }))], seen = all.filter(({ l }) => inSight(l.strike, low, high)), sy = seen.map(({ l }) => l.strike);
    const line = (data: (number | null)[], color: string, name: string) => ({ name, type: "line" as const, data, showSymbol: false, lineStyle: { width: 1.3, color: tok(color) }, itemStyle: { color: tok(color) }, z: 2 });
    return {
      animation: false,
      tooltip: { trigger: "axis", axisPointer: { type: "cross" }, formatter: (ps: unknown) => {
        const arr = (Array.isArray(ps) ? ps : [ps]) as { dataIndex: number }[], i = arr[0]?.dataIndex ?? 0, b = k.bars[i];
        return b ? `<b>${day(b[0])}</b><br/>Open ${num(b[1], 2)} · High ${num(b[2], 2)}<br/>Low ${num(b[3], 2)} · Close <b>${num(b[4], 2)}</b>${MA.map(([n]) => (k.ma[n]?.[i] != null ? `<br/>${n}-day ${num(k.ma[n][i], 2)}` : "")).join("")}`
          : c[i - past.length + 1] ? `<b>${day(days[i])}</b><br/>Two times in three between<br/>${num(c[i - past.length + 1][0], 2)} and ${num(c[i - past.length + 1][1], 2)}` : day(days[i]) ?? "";
      } },
      grid: { left: 8, right: 62, top: 10, bottom: 22 },
      xAxis: { type: "category", data: days, axisLabel: { formatter: (d: string) => day(d)?.replace(/^\w+\s/, "") ?? d, hideOverlap: true }, axisTick: { show: false } },
      yAxis: { type: "value", position: "right", scale: true, min: Math.min(low, ...sy) * 0.99, max: Math.max(high, ...sy) * 1.01, axisLabel: { formatter: (v: number) => num(v, k.spot < 50 ? 1 : 0) ?? "", showMinLabel: false, showMaxLabel: false } },
      series: [
        { name: "low", type: "line", stack: "cone", data: [...gap, ...c.map((x) => x[0])], showSymbol: false, lineStyle: { opacity: 0 }, silent: true },
        { name: "range", type: "line", stack: "cone", data: [...gap, ...c.map((x) => x[1] - x[0])], showSymbol: false, lineStyle: { opacity: 0 }, areaStyle: { color: tok("--amber"), opacity: 0.14 }, silent: true },
        ...MA.map(([n, col]) => line(pad(k.ma[n] ?? []), col, `${n}-day`)),
        { name: "price", type: "candlestick", data: [...k.bars.map((b) => [b[1], b[4], b[3], b[2]]), ...future.map(() => ["-", "-", "-", "-"])] as number[][], itemStyle: { color: tok("--green"), color0: tok("--red"), borderColor: tok("--green"), borderColor0: tok("--red") }, z: 3 },
        { name: "legs", type: "line", data: [], z: 5, markLine: { silent: true, symbol: ["none", "none"], animation: false, data: [
          ...seen.map(({ l, dim }) => { const col = tok(l.qty > 0 ? "--green" : "--red"); return [{ coord: [last, l.strike], lineStyle: { color: col, width: dim ? 1.4 : 2.4, type: dim ? ("dotted" as const) : ("solid" as const), opacity: dim ? 0.7 : 1 },
            label: { show: true, position: "insideEndTop" as const, formatter: `${l.qty > 0 ? "+" : "−"}${Math.abs(l.qty)} ${+l.strike.toFixed(2)}${l.right}`, color: col, fontSize: 11, fontWeight: 700 as const } }, { coord: [at(l.expiry), l.strike] }] as [object, object]; }),
          ...(ends ? breakevens.filter((b) => inSight(b, low, high) && !seen.some(({ l }) => Math.abs(l.strike - b) < 0.025 * (high - low))).map((b) => [{ coord: [last, b], lineStyle: { color: tok("--text"), width: 1, type: "dashed" as const, opacity: 0.55 }, label: { show: true, position: "insideStartBottom" as const, formatter: "breaks even", color: tok("--muted"), fontSize: 10.5 } }, { coord: [at(ends), b] }] as [object, object]) : []),
        ] } },
      ],
    };
  }, [k, iv, legs, held, ends, breakevens]);
  return (
    <div className="md-look">
      <div className="md-look-f num">{k.facts.map((f) => <span key={f.id} className={`t-${f.tone}`} title={f.tip}><i>{f.label}</i> <b>{f.value}</b></span>)}
        <span className="fits" title={k.basis ?? "What Find ideas would offer for this chart and these option prices, first choice first. It also checks earnings, how easily the options trade, and your limits"}><i>Fits</i>
          {fits.length ? fits.map((m) => <button key={m.key} disabled={busy} title={`${m.say}. Click to add it`} onClick={() => onPick(m)}>{m.name}</button>) : <b>none now</b>}</span></div>
      {k.bars.length ? <Chart option={option} style={{ flex: 1, height: "auto", minHeight: 90 }} /> : <p className="muted" style={{ padding: 10 }}>{k.why ?? "No daily bars"}</p>}
      {k.bars.length > 0 && <div className="md-look-k">{MA.map(([n, c]) => <span key={n}><i style={{ background: `var(${c})` }} />{n}-day</span>)}<span><i className="cone" />two times in three</span><span><i style={{ background: "var(--green)" }} />bought</span><span><i style={{ background: "var(--red)" }} />sold</span>{held.length > 0 && <span><i className="dots" />you hold</span>}</div>}
    </div>
  );
}
