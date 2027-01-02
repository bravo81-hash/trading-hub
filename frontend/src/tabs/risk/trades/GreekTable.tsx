// The table under a risk graph, as in OptionNet Explorer (C26), the same on the PC and the phone: every column stands under its price on the
// graph, and the box shows the figures at the pointer, or at today's price while there is none. No echarts here.
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { num } from "../../../ui/fmt";
import { columns, wire, type Zoom } from "../../../ui/zoom";
import { atPrice, greekOf, perOf, WEIGHTED, type GreekId } from "./greeks";
import { cells, cellText, COL, tone, type OneRow } from "./oneTable";

const LOOK = "hub.greeks.look", hear = new Set<(on: boolean) => void>();
const kept = () => { try { return localStorage.getItem(LOOK) === "one"; } catch { return false; } };
/** Whether the Greeks stand in ONE's table (true) or as lines. One choice for every risk graph on this device. */
export function useOneLook(): [boolean, (on: boolean) => void] {
  const [on, setOn] = useState(kept);
  useEffect(() => { hear.add(setOn); return () => { hear.delete(setOn); }; }, []);
  return [on, (v) => { try { localStorage.setItem(LOOK, v ? "one" : "lines"); } catch { /* private window */ } hear.forEach((f) => f(v)); }];
}
export function OneButton({ on, set, className = "chip gk-w" }: { on: boolean; set: (on: boolean) => void; className?: string }) {
  return <button type="button" className={`${className} ${on ? "on" : ""}`} aria-pressed={on} onClick={() => set(!on)}
    title={on ? "The Greeks as in OptionNet Explorer: a number and a bar for every price.\nClick for the lines." : "Show the Greeks as in OptionNet Explorer: a number and a bar for every price, with the P&L on top."}>ONE</button>;
}

const HEAD = 15, FOOT = 14, TALLEST = 52, NEAR = 44;   // NEAR: pixels between two figures that do not touch
/** `dates`: the days it can stand on; a click on the date goes to the next one. `margin`: for the % under the P&L.
 *  `late`: the Greeks are still those of a moment ago, for another volatility or strike. `guessed`: options without a volatility from TWS. */
export function GreekTable({ rows, spot, margin, zoom, left, right, col = COL, date, next, err, weighted, late = false, guessed = 0, follow = false, say }: { /** How a price is said, when the bottom is not a price. */ say?: (x: number) => string; rows: OneRow[]; spot: number; margin: number | null; zoom: Zoom; left: number; right: number; col?: number; date: string; next?: () => void; err?: string | null; weighted: boolean; late?: boolean; guessed?: number; follow?: boolean }) {
  const cut = `g1${useId().replace(/\W/g, "")}`, el = useRef<HTMLDivElement>(null), z = useRef(zoom), [[W, tallAll], setSize] = useState([0, 0]), [x, setX] = useState<number | null>(null), bus = zoom.bus;
  z.current = zoom;
  useLayoutEffect(() => {
    if (!el.current) return;
    const e = el.current, ro = new ResizeObserver(() => setSize([e.clientWidth, e.clientHeight]));
    setSize([e.clientWidth, e.clientHeight]); ro.observe(e);
    return () => ro.disconnect();
  }, []);
  useEffect(() => { if (!bus) return; bus.hear.add(setX); setX(bus.x); return () => { bus.hear.delete(setX); }; }, [bus]);
  useEffect(() => (el.current ? wire(el.current, () => z.current, () => [left, right], () => undefined) : undefined), [left, right]);

  const H = tallAll - (guessed > 0 ? FOOT : 0), BOX = col + 20, w = zoom.now(), plot = Math.max(W - left - right, 1), px = (p: number) => left + (plot * (p - w[0])) / (w[1] - w[0]), { step, at } = columns(w, plot, col);
  const tall = (r: OneRow) => (r.id === "pnl" && margin ? 1.6 : 1), unit = Math.min(TALLEST, Math.max(0, H - HEAD) / Math.max(1, rows.reduce((s, r) => s + tall(r), 0)));
  const p = x != null && x >= w[0] && x <= w[1] ? x : spot >= w[0] && spot <= w[1] ? spot : null, here = p === spot && x == null, bx = p == null ? 0 : Math.min(Math.max(px(p) - BOX / 2, left - 4), W - BOX);
  const pc = (v: number) => `${v < 0 && Math.round((100 * v) / margin!) !== 0 ? "−" : ""}${Math.abs(Math.round((100 * v) / margin!))}%`;
  // the box is see-through: the bars and the columns beside it stay in sight. Only figures that would lie under its own are left out.
  const mid = bx + BOX / 2, under = (cx: number) => p != null && Math.abs(cx - mid) < NEAR;
  const said = (r: OneRow, v: number, cx: number, zero: number, two: boolean) => <><text x={cx} textAnchor="middle" y={v < 0 ? zero - (two ? 14 : 3) : zero + 11}>{cellText(r.id, v)}</text>{two && <text x={cx} textAnchor="middle" y={v < 0 ? zero - 3 : zero + 22}>{pc(v)}</text>}</>;
  let y = HEAD;
  return (
    <div className="g1" ref={el} role="img" aria-label="P&L and Greeks at each price">
      {W > 0 && unit > 14 && w[1] > w[0] && <svg width={W} height={H}>
        <clipPath id={cut}><rect x={left} y={0} width={plot} height={H} /></clipPath>
        {at.map((c) => { const cx = px(c); return cx < left + 20 || cx > left + plot - 16 || under(cx) ? null : <text key={c} className="g1-p" x={cx} y={11} textAnchor="middle">{say?.(c) ?? num(c, step >= 1 ? 0 : step >= 0.1 ? 1 : 2)}</text>; })}
        {rows.map((r) => {
          const h = unit * tall(r), y0 = y, two = r.id === "pnl" && !!margin, zero = y0 + h / 2, bar = Math.max(3, h / 2 - 2), { vs, top } = cells(r, at);
          y += h;
          return (
            <g key={r.id} className={late && r.id !== "pnl" ? "late" : ""}>
              <text className="g1-l" x={left - 6} y={zero + 4} textAnchor="end">{r.label}<title>{r.id === "pnl" ? "What the trade has made at each price on this date, and in % of its margin." : `${greekOf(r.id as GreekId).say} (${perOf(r.id as GreekId, weighted)})${follow ? "\nVolatility is held still for the Greeks, as in TWS. In the P&L it moves with the price." : ""}${r.line !== r.id ? `\n${WEIGHTED}` : ""}`}</title></text>
              <g clipPath={`url(#${cut})`}>
                {at.map((c, i) => { const v = vs[i]; if (v == null || !top) return null; const t = Math.max(0.5, (bar * Math.abs(v)) / top); return <rect key={c} className={v < 0 ? "dn" : "up"} x={px(c - step / 2)} width={px(c + step / 2) - px(c - step / 2)} y={v < 0 ? zero : zero - t} height={t} />; })}
              </g>
              <line className="g1-z" x1={left} x2={left + plot} y1={zero} y2={zero} />
              {at.map((c, i) => { const v = vs[i], cx = px(c); if (v == null || cx < left + 20 || cx > left + plot - 20 || under(cx)) return null;
                return <g key={c} className={tone(r.id, v)}>{said(r, v, cx, zero, two)}</g>; })}
            </g>);
        })}
        {p != null && (() => { let by = HEAD; return (
          <g className={`g1-b ${here ? "here" : ""}`}>
            <line x1={px(p)} x2={px(p)} y1={0} y2={H} /><rect x={bx} y={0.5} width={BOX - 1} height={H - 1} rx={4} />
            <text className="p" x={mid} y={12} textAnchor="middle">{say?.(p) ?? num(p, p < 1000 ? 2 : 0)}</text>
            {rows.map((r) => { const h = unit * tall(r), zero = by + h / 2, v = atPrice(r.levels, r.ys, p); by += h;
              return <g key={r.id} className={`${v == null ? "" : tone(r.id, v)} ${late && r.id !== "pnl" ? "late" : ""}`}>{v == null ? <text x={mid} y={zero + 4} textAnchor="middle">—</text> : said(r, v, mid, zero, r.id === "pnl" && !!margin)}</g>; })}
          </g>); })()}
      </svg>}
      <button type="button" className="g1-d" style={{ width: left - 4 }} disabled={!next} onPointerDown={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()} onClick={next} title={next ? "The date these figures are for. Click for the next one." : "The figures are for today."}>{date}</button>
      {guessed > 0 && <span className="g1-g" title="The hub took the average of their expiry, or 20%, so every Greek here is partly a guess.">Volatility guessed for {guessed} leg{guessed > 1 ? "s" : ""}: these Greeks are partly a guess</span>}
      {rows.length < 2 && <span className="muted g1-w">{err ?? "Working out the Greeks…"}</span>}
    </div>
  );
}
