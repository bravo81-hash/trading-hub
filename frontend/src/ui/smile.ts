// The volatility page (E7), shared by the PC and the phone: volatility by strike, and how skewed it is over time. It describes, it isn't a signal.
import type { EChartsOption } from "echarts";
import { day } from "./fmt.ts";

export type Key = "skew" | "tail" | "call" | "atm";
type Past = { label: string; date: string; iv: (number | null)[] | null; spot: number | null; off: boolean };
type Read = { now: number | null; usual: number | null; above: number | null };
type Hist = { date: string; off: boolean; old: boolean; spot: number | null } & Record<Key, number | null>;
export type Smile = {
  symbol: string; tenor: number; tenors?: number[]; days: number; why?: string; x: number[]; usual_days: number; imported: number; taken: string; late: string[];
  today: { date: string; off: boolean; spot: number; iv: (number | null)[] }; past: Past[]; band: ([number, number, number] | null)[]; read: Record<Key, Read>; hist: Hist[];
};

export const MEASURES: { key: Key; label: string; what: string; high: string; low: string }[] = [
  { key: "skew", label: "Put skew", what: "What a 25-delta put costs in volatility over an at-the-money option.", high: "Puts are dear against the money.", low: "Puts are cheap against the money." },
  { key: "tail", label: "Far puts", what: "What a 10-delta put costs in volatility over a 25-delta put.", high: "Crash cover is dear against nearer puts.", low: "Crash cover is cheap against nearer puts." },
  { key: "call", label: "Call side", what: "How far a 25-delta call sits below an at-the-money option, in volatility.", high: "Calls are cheap against the money.", low: "Calls are dear against the money." },
  { key: "atm", label: "At the money", what: "The level itself: at-the-money volatility.", high: "All options are dear.", low: "All options are cheap." },
];

const pts = (v: number | null | undefined) => (v == null ? "—" : v.toFixed(1));
export const strike = (x: number) => (x === 0 ? "now" : `${x > 0 ? "+" : "−"}${Math.abs(x)}%`);

/** Where today stands among the recorded days, in words. */
export function reading(r: Read | undefined, k: Key): { text: string; far: boolean } {
  const m = MEASURES.find((x) => x.key === k)!;
  if (r?.now == null) return { text: "Not in this recording.", far: false };
  if (r.above == null) return { text: "Too few recorded days to call anything usual yet.", far: false };
  if (r.above >= 80) return { text: `Higher than on ${r.above}% of the recorded days. ${m.high}`, far: true };
  if (r.above <= 20) return { text: `Lower than on ${100 - r.above}% of the recorded days. ${m.low}`, far: true };
  return { text: "Within its usual range.", far: false };
}

type Css = (name: string) => string;
const LINES = [["--teal", "solid"], ["--amber", "dashed"], ["--violet", "dotted"]] as const;

/** Today by strike, the three earlier days, and the range eight in ten recorded days fell in. */
export function strikeOption(d: Smile, c: Css, small = false): EChartsOption {
  const range = d.band.some(Boolean), quiet = { type: "line" as const, silent: true, symbol: "none", stack: "usual", lineStyle: { opacity: 0 }, tooltip: { show: false } };
  const past = d.past.filter((p) => p.iv?.some((v) => v != null));
  return {
    grid: { left: 38, right: 12, top: small ? 50 : 30, bottom: small ? 20 : 36 },
    legend: { top: 0, left: 0, itemWidth: 16, itemHeight: 7, textStyle: { fontSize: small ? 10 : 12 }, data: [`${day(d.today.date)} (latest)`, ...past.map((p) => p.label), ...(range ? ["Usual range"] : [])] },
    tooltip: { trigger: "axis", formatter: (ps: unknown) => {
      const i = (ps as { dataIndex: number }[])[0]?.dataIndex ?? 0, b = d.band[i];
      return [`<b>Strike ${strike(d.x[i])}${d.x[i] ? " from the forward" : ""}</b>`, `${day(d.today.date)}: ${pts(d.today.iv[i])}`, ...past.map((p) => `${p.label} (${day(p.date)}): ${pts(p.iv![i])}`), ...(b ? [`Usual: ${pts(b[0])} to ${pts(b[2])}`] : [])].join("<br>");
    } },
    xAxis: { type: "category", data: d.x.map(strike), boundaryGap: false, name: small ? undefined : "Strike, against the forward price", nameLocation: "middle", nameGap: 22, axisLabel: { interval: small ? 3 : 1 } },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: "{value}" } },
    series: [
      { ...quiet, name: "low", data: d.band.map((b) => b?.[0] ?? null) },
      { ...quiet, name: "Usual range", data: d.band.map((b) => (b ? b[2] - b[0] : null)), itemStyle: { color: c("--dim") }, areaStyle: { color: c("--dim"), opacity: 0.22 } },
      ...past.map((p, i) => ({ name: p.label, type: "line" as const, symbol: "none", data: p.iv!, itemStyle: { color: c(LINES[i][0]) }, lineStyle: { color: c(LINES[i][0]), width: 1.6, type: LINES[i][1] } })),
      { name: `${day(d.today.date)} (latest)`, type: "line", symbol: "none", data: d.today.iv, z: 5, itemStyle: { color: c("--blue") }, lineStyle: { color: c("--blue"), width: 3 } },
    ],
  };
}

/** One reading over every recorded day. A ring: taken hours from the close, so read it with care. */
export function histOption(d: Smile, k: Key, c: Css, small = false): EChartsOption {
  const color = c("--blue"), usual = d.read[k]?.usual;
  return {
    grid: { left: 38, right: 24, top: 12, bottom: 22 },
    tooltip: { trigger: "axis", formatter: (ps: unknown) => {
      const h = d.hist[(ps as { dataIndex: number }[])[0]?.dataIndex ?? 0];
      return [`<b>${day(h.date)}</b>`, `${pts(h[k])} points`, h.spot ? `${d.symbol} ${h.spot.toFixed(0)}` : "", h.off ? "taken hours from the close" : "", h.old ? "recorded by options-desk" : ""].filter(Boolean).join("<br>");
    } },
    xAxis: { type: "category", data: d.hist.map((h) => h.date), axisLabel: { hideOverlap: true, formatter: (s: string) => day(s)?.replace(/^\w+\s/, "") ?? s } },
    yAxis: { type: "value", scale: true },
    series: [{
      type: "line", name: k, data: d.hist.map((h) => ({ value: h[k], symbol: h.off ? "emptyCircle" : "circle", symbolSize: h.off ? 7 : small ? 3 : 5 })), showSymbol: true, showAllSymbol: true, connectNulls: true,
      itemStyle: { color }, lineStyle: { color, width: 2 },
      markLine: usual == null ? undefined : { silent: true, symbol: "none", lineStyle: { color: c("--dim"), type: "dashed" }, label: { formatter: `usual ${pts(usual)}`, position: "insideEndTop", color: c("--muted"), fontSize: 10 }, data: [{ yAxis: usual }] },
    }],
  };
}
