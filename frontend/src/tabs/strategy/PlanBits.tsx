// The pictures and dot-point boxes a trade plan and its flashcard share, on the PC and on the phone.
import type { ReactNode } from "react";
import { spark } from "./logic";
import { EXIT, gauge, near, PARTS, points, strikeTags, type Part, type Pic, type Sketch, type TradePlan } from "./plans";

const ICON: Record<Part, string> = {
  when: "M4 12.5l5 5L20 6.5", avoid: "M12 3a9 9 0 100 18 9 9 0 000-18zM5.8 5.8l12.4 12.4", entry: "M4 12h11M11 7l5 5-5 5M20 4v16", setup: "M4 7l8-4 8 4-8 4zM4 12l8 4 8-4M4 17l8 4 8-4",
  manage: "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5v5M9 14.5v5", exit: "M5 21V4M5 5h13l-3 4 3 4H5",
  turn: "M3 6l6 6 4-4 8 9M21 11v6h-6",
};
export const Icon = ({ part }: { part: Part }) => <svg className="tp-ico" viewBox="0 0 24 24" aria-hidden="true"><path d={ICON[part]} /></svg>;

/** One part of a plan as dot points. */
export function PartBox({ p, part, bare, old, mark: show }: { p: TradePlan; part: Part; bare?: boolean; /** As it was before the last change. */ old?: boolean; /** Light up what changed. */ mark?: boolean }) {
  const xs = points(p, part, old), t = PARTS.find((x) => x.id === part)!, mark = part === "when" ? "✓" : part === "avoid" ? "✕" : null;
  return (
    <section className={`tp-box p-${part}`} style={{ "--c": `var(${t.tone})` } as React.CSSProperties}>
      {!bare && <h4><Icon part={part} />{t.title}</h4>}
      {part === "exit" ? <ul className="ex">{xs.map((x) => <li key={x.text} className={show && x.fresh ? "ch" : ""}><b style={{ "--c": `var(${EXIT[x.kind!][1]})` } as React.CSSProperties}>{EXIT[x.kind!][0]}</b><span>{x.text}</span></li>)}</ul>
        : <ul>{xs.map((x, i) => <li key={x.text} className={show && x.fresh ? "ch" : ""}><i>{mark ?? (part === "entry" || (part === "turn" && p.id === "switch") ? i + 1 : "•")}</i><span>{x.text}</span></li>)}</ul>}
    </section>
  );
}

/** The result at the first expiry, with every strike named. */
function Payoff({ pic: all, tags }: { pic: Pic; tags: boolean | number }) {
  const pic = near(all), half = (typeof tags === "number" ? tags : 24) / 2;   // a tag near an edge slides in, so it stays on the picture
  const W = 400, H = 150, s = spark(pic.xs, pic.ys, W, H), t = tags ? strikeTags(pic, tags === true ? undefined : tags) : [], rows = Math.max(0, ...t.map((x) => x.row + 1)), lo = pic.xs[0], hi = pic.xs[pic.xs.length - 1];
  return (
    <div className="tp-pay" style={{ "--rows": rows } as React.CSSProperties}>
      <div className="plot">
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true"><polygon points={s.up} className="u" /><polygon points={s.down} className="d" /><path d={`M0,${s.zero} H${W}`} vectorEffect="non-scaling-stroke" /><polyline points={s.line} vectorEffect="non-scaling-stroke" /></svg>
        {pic.spot != null && <i className="now" style={{ left: `${(100 * (pic.spot - lo)) / (hi - lo)}%` }}><b style={(pic.spot - lo) / (hi - lo) > 0.7 ? { left: "auto", right: 4 } : undefined}>price now</b></i>}
        {t.map((x) => <i key={x.text} className={x.buy ? "k b" : "k s"} style={{ left: `${x.x}%` }} />)}
      </div>
      {t.map((x) => <span key={x.text} className={`num tag ${x.buy ? "b" : "s"}`} style={{ left: `${x.x}%`, top: `calc(100% - ${(rows - x.row) * 21}px)`, transform: `translateX(-${x.x < half ? (50 * x.x) / half : x.x > 100 - half ? 100 - (50 * (100 - x.x)) / half : 50}%)` }}>{x.text}</span>)}
    </div>
  );
}

/** A made-up price line with where to buy, sell and stop. */
function Chart({ s, tall }: { s: Sketch; tall: number }) {
  const up = (pts: string) => pts.trim().split(/\s+/).map((q) => { const [x, y] = q.split(",").map(Number); return `${x},${y * tall}`; }).join(" "), H = 64 * tall;
  const ends = s.line.trim().split(/[ ,]+/), left = s.marks.some((m) => m[0] > 82);   // a mark at the right end would cover the name of the line
  return (
    <svg className="tp-sketch" viewBox={`0 0 100 ${H}`} aria-hidden="true">
      {s.bars != null && Array.from({ length: 24 }, (_, i) => { const x = 3 + i * 4, big = Math.abs(x - s.bars!) < 2.1, h = big ? 11 : 2 + ((i * 7) % 5) * 0.7; return <rect key={i} x={x - 1.2} y={H - 1 - h} width={2.4} height={h} className={big ? "big" : ""} />; })}
      <polyline points={up(s.line)} className="avg" /><polyline points={up(s.price)} className="px" />
      <text x={left ? 4 : 99} y={+ends[left ? 1 : ends.length - 1] * tall + (left ? 5 : -1.6)} textAnchor={left ? "start" : "end"} className="lb">{s.label}</text>
      {s.marks.map(([x, y, k, w]) => <g key={w} className={k}><circle cx={x} cy={y * tall} r="2.1" /><text x={x} y={y > 52 ? y * tall - 3.6 : y * tall + 6.6} textAnchor="middle">{w}</text></g>)}
    </svg>
  );
}

export function Picture({ p, pic, tags = true, tall = 1 }: { p: TradePlan; pic: Pic | null; /** Strike names, and how much of the width one takes (%). */ tags?: boolean | number; tall?: number }) {
  if (pic && pic.xs.length > 1) return <Payoff pic={pic} tags={tags} />;
  if (p.sketch) return <Chart s={p.sketch} tall={tall} />;
  if (p.shape) { const pts = p.shape.split(" ").map((x) => x.split(",").map(Number)); return <Payoff pic={{ xs: pts.map((x) => x[0]), ys: pts.map((x) => 27 - x[1]), legs: [], spot: null }} tags={false} />; }
  return null;
}

/** Stop, review line and target on one bar. */
export function Gauge({ p }: { p: TradePlan }) {
  if (!p.gauge) return null;
  const g = p.gauge, at = gauge(g);
  return (
    <div className="tp-gauge num" title={`In % of ${g.of}`}>
      <div><i className="l" style={{ width: `${at.zero}%` }} /><i className="w" style={{ left: `${at.zero}%` }} />{at.decide != null && <i className="m" style={{ left: `${at.decide}%` }} />}</div>
      <span className="dn">{g.stop_of ? g.stop_of : "Stop"} −{Math.abs(g.stop)}%</span>{at.decide != null && <span className="mid" style={{ left: `${Math.min(66, Math.max(34, at.decide))}%` }}>Review −{Math.abs(g.decide!)}%</span>}<span className="up">Target +{g.target}%</span>
    </div>
  );
}

/** The small picture of a list row. */
export function Mini({ p, pic, w = 48, h = 26 }: { p: TradePlan; pic: Pic | null; w?: number; h?: number }): ReactNode {
  const pts = p.shape ? p.shape.split(" ").map((x) => x.split(",").map(Number)) : null, q = pic && pic.xs.length > 1 ? pic : pts ? { xs: pts.map((x) => x[0]), ys: pts.map((x) => 27 - x[1]) } : null;
  if (!q) return p.sketch ? <svg className="tp-mini" viewBox="0 0 100 60" preserveAspectRatio="none" style={{ width: w, height: h }} aria-hidden="true"><polyline points={p.sketch.line} className="avg" /><polyline points={p.sketch.price} className="px" /></svg> : null;
  const s = spark(q.xs, q.ys, w, h);
  return <svg className="st-spark" viewBox={`0 0 ${w} ${h}`} style={{ width: w, height: h }} aria-hidden="true"><polygon points={s.up} className="u" /><polygon points={s.down} className="d" /><path d={`M0,${s.zero} H${w}`} /><polyline points={s.line} /></svg>;
}
