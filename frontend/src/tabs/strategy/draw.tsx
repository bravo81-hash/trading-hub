// The small drawings the strategy pages share: a payoff in miniature, what the price has to do, and a test result with its range.
import { at, spark, type Edge, type Strategy, type Want } from "./logic";

export function Payoff({ s, w = 64, h = 30 }: { s: Strategy; w?: number; h?: number }) {
  const g = s.example.graph, [lo, hi] = g.view ?? [0, Infinity], on = g.levels.flatMap((x, i) => (x >= lo && x <= hi ? [i] : []));
  const p = spark(on.map((i) => g.levels[i]), on.map((i) => g.expiry[i]), w, h);
  return (
    <svg className="st-spark" viewBox={`0 0 ${w} ${h}`} style={{ width: w, height: h }} aria-hidden="true">
      <polygon points={p.up} className="u" /><polygon points={p.down} className="d" /><path d={`M0,${p.zero} H${w}`} /><polyline points={p.line} />
    </svg>);
}

const GO: Record<Want, [string, string]> = { up: ["↗", "up"], flat: ["→", "sideways"], down: ["↘", "down"] };
/** Which way the price may go for this trade to pay. */
export function Wants({ w }: { w: Want[] }) {
  return <span className="st-wants" title={`Pays when the price goes ${w.map((x) => GO[x][1]).join(" or ")}`}>{(["up", "flat", "down"] as Want[]).map((x) => <i key={x} className={w.includes(x) ? "on" : ""}>{GO[x][0]}</i>)}</span>;
}

/** A test result: the average after costs (dot), its range (bar) and the same with every fill at the mid (ring). */
export function EdgeBar({ e, scale, big }: { e: Edge; scale: [number, number]; big?: boolean }) {
  if (e.value == null) return <span className="st-edge none" title={e.how}>{big ? e.label : "no test"}</span>;
  const x = (v: number) => `${at(scale, v)}%`, tone = e.lo != null && e.lo > 0 ? "--green" : e.value > 0.05 ? "--teal" : e.value < -0.05 ? "--red" : "--amber";
  return (
    <span className={`st-edge ${big ? "big" : ""}`} style={{ "--c": `var(${tone})` } as React.CSSProperties} title={`${e.label}\n${e.how}${e.lo != null ? `\nRange ${e.lo} to ${e.hi}% (95%).` : ""}`}>
      <i className="zero" style={{ left: x(0) }} />
      {e.lo != null && e.hi != null && <i className="rng" style={{ left: x(e.lo), width: `${at(scale, e.hi) - at(scale, e.lo)}%` }} />}
      {e.mid != null && <i className="mid" style={{ left: x(e.mid) }} />}
      <i className="dot" style={{ left: x(e.value) }} />
      {big && <>{[scale[0], 0, scale[1]].map((v) => <b key={v} className="tick num" style={{ left: x(v) }}>{v > 0 ? "+" : ""}{v}%</b>)}</>}
    </span>);
}
