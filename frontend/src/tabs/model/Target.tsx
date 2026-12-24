// Where he expects the price, on the ticker's own chart (G28): drag the dot, or click where you expect it. The strip beside his date shows
// which prices the chosen trade would make money at on that day. Drawn as plain SVG: the dot has to follow the pointer.
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { day, num, pnl0 } from "../../ui/fmt";
import { cone, type Look } from "./logic";
import { addDays, at, moveWords, runs, tidy, weekday, type Finds, type Found, type View } from "./findlogic";

const BARS = 90, R = 54, T = 10, B = 20, L = 8;
const DAY = 86_400_000, gap = (a: string, b: string) => (Date.parse(b) - Date.parse(a)) / DAY;
const sh = (d: string) => day(d)?.replace(/^\w+\s/, "") ?? d;

export function Target({ k, iv, today, view, x, pick, onView }: { k: Look; iv: number | null; today: string; view: View; x: Finds | null; pick: Found | null; onView: (v: View) => void }) {
  const box = useRef<HTMLDivElement>(null), [size, setSize] = useState({ w: 0, h: 0 });
  const [drag, setDrag] = useState<View | null>(null), held = useRef<ReturnType<typeof scales> | null>(null);
  useLayoutEffect(() => {
    const el = box.current!, ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el); setSize({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);
  const v = drag ?? view, fresh = useMemo(() => scales(k, iv, today, view, size.w, size.h), [k, iv, today, view, size]);
  const s = (drag && held.current) || fresh;       // the scales stand still while he drags
  const read = (e: React.PointerEvent): View => {
    const b = box.current!.getBoundingClientRect(), n = Math.round(Math.max(1, Math.min(s.ahead, ((e.clientX - b.left - s.x0) / (s.x1 - s.x0)) * s.ahead)));
    const by = weekday(addDays(today, n)), p = s.hi - ((e.clientY - b.top - T) / (s.h - T - B)) * (s.hi - s.lo);
    return { by: by > today ? by : addDays(by, 3), target: tidy(Math.max(s.lo, Math.min(s.hi, p))) };
  };
  if (size.w < 60 || size.h < 60) return <div ref={box} className="fd-target" />;
  const { X, Y, bw } = s, tx = X(gap(today, v.by)), ty = Y(v.target), now = s.x0, y0 = Y(k.spot);
  const c = s.cone, wide = `M${now},${y0} ${c.map((p) => `L${X(p.d)},${Y(p.hi)}`).join(" ")} ${[...c].reverse().map((p) => `L${X(p.d)},${Y(p.lo)}`).join(" ")} Z`;
  const strip = pick && x && !drag ? runs(x.xs, pick.curve) : [], label = `${num(v.target, v.target < 100 ? 1 : 0)} by ${sh(v.by)}`, lw = Math.max(label.length, 16) * 6.7 + 14;
  const lx = Math.max(L, Math.min(tx - lw / 2, s.w - R - lw)), above = ty - 52 > T, ly = above ? ty - 50 : ty + 14, y = (p: number) => Math.max(T, Math.min(s.h - B, Y(p)));
  return (
    <div ref={box} className="fd-target">
      <svg width={s.w} height={s.h} role="img" aria-label={`${k.ticker} daily chart. Your view: ${label}`}
        onPointerDown={(e) => { if (e.clientX - box.current!.getBoundingClientRect().left < s.x0) return; e.currentTarget.setPointerCapture(e.pointerId); held.current = s; setDrag(read(e)); }}
        onPointerMove={(e) => { if (drag) setDrag(read(e)); }} onPointerUp={() => { if (drag) { onView(drag); setDrag(null); } }} onPointerCancel={() => setDrag(null)}>
        {s.ticks.map((p) => <g key={p}><line x1={L} x2={s.w - R} y1={Y(p)} y2={Y(p)} className="gr" /><text x={s.w - R + 7} y={Y(p) + 4}>{num(p, p < 20 ? 1 : 0)}</text></g>)}
        <rect x={now} y={T} width={s.w - R - now} height={s.h - T - B} className="ahead" />
        {iv && <path d={wide} className="cone" />}
        {s.bars.map((b, i) => { const up = b[4] >= b[1], cx = L + (i + 0.5) * bw; return <g key={b[0]} className={up ? "u" : "d"}><line x1={cx} x2={cx} y1={Y(b[2])} y2={Y(b[3])} /><rect x={cx - bw * 0.35} width={Math.max(1, bw * 0.7)} y={Y(Math.max(b[1], b[4]))} height={Math.max(1, Math.abs(Y(b[1]) - Y(b[4])))} /></g>; })}
        {s.dates.map((d) => <text key={d.t} x={d.x} y={s.h - 5} textAnchor="middle">{d.t}</text>)}
        <line x1={L} x2={s.w - R} y1={y0} y2={y0} className="now" />
        {strip.map(([a, b, win]) => <rect key={a} x={tx - 5} width={10} y={y(b)} height={Math.max(0, y(a) - y(b))} className={win ? "win" : "lose"}><title>{`${pick!.name}, ${sh(v.by)}: ${win ? "makes" : "loses"} money between ${num(a, 0)} and ${num(b, 0)}`}</title></rect>)}
        <line x1={tx} x2={tx} y1={T} y2={s.h - B} className="at" /><line x1={now} y1={y0} x2={tx} y2={ty} className="path" />
        <g className="lab"><rect x={lx} y={ly} width={lw} height={35} rx={7} /><text x={lx + lw / 2} y={ly + 15} textAnchor="middle" className="a">{label}</text><text x={lx + lw / 2} y={ly + 29} textAnchor="middle">{moveWords(v.target, k.spot)}</text></g>
        <circle cx={tx} cy={ty} r={9} className="dot" />
        <g className="spot"><rect x={s.w - R + 2} y={y0 - 9} width={R - 3} height={18} rx={4} /><text x={s.w - R + 7} y={y0 + 4}>{num(k.spot, k.spot < 1000 ? 1 : 0)}</text></g>
      </svg>
    </div>
  );
}

/** The left half is what the price did, the right half the days to come. */
function scales(k: Look, iv: number | null, today: string, v: View, w: number, h: number) {
  const bars = k.bars.slice(-BARS), days = gap(today, v.by), ahead = Math.min(400, Math.max(60, Math.ceil(days * 1.3))), x0 = L + (w - R - L) * 0.52, x1 = w - R - 6;
  const c = cone(k.spot, iv, today, Array.from({ length: 24 }, (_, i) => addDays(today, Math.round(((i + 1) * ahead) / 24)))).slice(1).map(([lo, hi], i) => ({ d: ((i + 1) * ahead) / 24, lo, hi }));
  const all = [...bars.flatMap((b) => [b[2], b[3]]), k.spot, v.target, ...c.flatMap((p) => [p.lo, p.hi])], top = Math.max(...all), low = Math.min(...all), pad = 0.05 * (top - low || top), hi = top + pad, lo = Math.max(0, low - pad);
  const Y = (p: number) => T + ((hi - p) / (hi - lo)) * (h - T - B), X = (d: number) => x0 + (d / ahead) * (x1 - x0), bw = (x0 - L - 4) / Math.max(1, bars.length);
  const raw = (hi - lo) / 5, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((m) => m >= raw) ?? raw, ticks: number[] = [];
  for (let p = Math.ceil(lo / step) * step; p < hi; p += step) if (Math.abs(Y(p) - Y(k.spot)) > 15 && Y(p) > T + 4 && Y(p) < h - B - 4) ticks.push(p);
  const dates = [0.25, 0.5, 0.78].map((q) => { const i = Math.floor(q * bars.length); return { x: L + (i + 0.5) * bw, t: bars[i] ? sh(bars[i][0]) : "" }; }).filter((d) => d.t)
    .concat({ x: x0, t: "now" }, ...[0.35, 0.7, 1].map((q) => ({ x: X(q * ahead) - (q === 1 ? 18 : 0), t: sh(addDays(today, Math.round(q * ahead))) })));
  return { w, h, x0, x1, ahead, lo, hi, X, Y, bw, bars, cone: c, ticks, dates };
}

const W = 104, H = 40;
/** The P&L over price on his date, small: green where it makes money, with his price marked. */
export function Mini({ x, r }: { x: Finds; r: Found }) {
  const top = Math.max(1, ...r.curve), low = Math.min(-1, ...r.curve), X = (p: number) => ((p - x.xs[0]) / (x.xs[x.xs.length - 1] - x.xs[0])) * W, Y = (v: number) => 3 + ((top - v) / (top - low)) * (H - 6), z = Y(0);
  const line = x.xs.map((p, i) => `${X(p).toFixed(1)},${Y(r.curve[i]).toFixed(1)}`).join(" "), area = `0,${z} ${line} ${W},${z}`, id = `fd-${r.id.replace(/\W/g, "")}`, here = at(x.xs, r.curve, x.target);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="fd-mini" aria-hidden="true">
      <clipPath id={`${id}u`}><rect x="0" y="0" width={W} height={z} /></clipPath><clipPath id={`${id}d`}><rect x="0" y={z} width={W} height={H - z} /></clipPath>
      <polygon points={area} className="u" clipPath={`url(#${id}u)`} /><polygon points={area} className="d" clipPath={`url(#${id}d)`} />
      <line x1="0" x2={W} y1={z} y2={z} className="z" /><polyline points={line} />
      {here != null && <><line x1={X(x.target)} x2={X(x.target)} y1="0" y2={H} className="t" /><circle cx={X(x.target)} cy={Y(here)} r="3.2"><title>{pnl0(here)}</title></circle></>}
    </svg>
  );
}
