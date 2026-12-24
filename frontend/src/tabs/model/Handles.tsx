// Strikes he can drag on the Modeler's graph (G29, 24 Dec 2026, an idea from OptionStrat): a flag per modeled option, green bought and red sold. It
// jumps from one listed strike to the next, and the graph follows. Nothing is sent anywhere: it edits the model, as the leg list does.
import { useRef, useState } from "react";
import type { Zoom } from "../../ui/zoom";
import { closes, rowsOf, slide, type Leg, type Listed } from "./logic";
import { day } from "../../ui/fmt";

/** `held`: what he holds already. A leg that closes some of it stays where it is. */
export type Drag = { held: Leg[]; legs: Leg[]; listed: Listed; onLegs: (l: Leg[]) => void };
const LEFT = 56, RIGHT = 14, sh = (d: string) => day(d)?.replace(/^\w+\s/, "") ?? d;

/** `left`, `right`: the graph's own margins, so a flag stands on its strike. */
export function Handles({ d, zoom, left = LEFT, right = RIGHT }: { d: Drag; zoom: Zoom; left?: number; right?: number }) {
  const box = useRef<HTMLDivElement>(null), from = useRef<{ legs: Leg[]; free: boolean } | null>(null), last = useRef(d.legs);
  const [held, setHeld] = useState<number | null>(null), [a, b] = zoom.now(), at = (k: number) => (k - a) / (b - a || 1), two = new Set(d.legs.map((l) => l.expiry)).size > 1;
  last.current = d.legs;
  const price = (x: number) => { const r = box.current!.getBoundingClientRect(), [p, q] = zoom.now(); return p + ((x - r.left) / r.width) * (q - p); };
  const go = (i: number, k: number, all: boolean) => { const n = slide(from.current?.legs ?? last.current, i, k, d.listed, all, (l) => closes(d.held, l)); if (n && JSON.stringify(n) !== JSON.stringify(last.current)) { last.current = n; d.onLegs(n); } };
  const end = () => { if (from.current?.free) zoom.set(null); from.current = null; setHeld(null); };
  const rows = rowsOf(d.legs.map((l) => at(l.strike)));
  return (
    <div className="sdr" ref={box} style={{ left, right }}>
      {d.legs.map((l, i) => at(l.strike) >= -0.002 && at(l.strike) <= 1.002 && (closes(d.held, l) ? <button key={i} type="button" className="fix" tabIndex={-1} style={{ left: `${100 * at(l.strike)}%`, "--r": rows[i] } as React.CSSProperties} title={`Closes ${Math.abs(l.qty)} of the ${sh(l.expiry)} ${l.strike}${l.right} you hold, so it stays where it is`}><span>Close {+l.strike.toFixed(2)}{l.right}</span></button> :
        <button key={i} type="button" className={`${l.qty > 0 ? "buy" : "sell"} ${held === i ? "on" : ""}`} style={{ left: `${100 * at(l.strike)}%`, "--r": rows[i] } as React.CSSProperties}
          aria-label={`${l.qty > 0 ? "Bought" : "Sold"} ${l.strike} ${l.right === "C" ? "call" : "put"}, ${sh(l.expiry)}. Arrow keys move it one strike`} title={`${sh(l.expiry)} ${l.strike}${l.right}. Drag it to another strike. Hold Shift to move all of them`}
          onPointerDown={(e) => { if (e.button) return; e.stopPropagation(); e.currentTarget.setPointerCapture(e.pointerId); from.current = { legs: d.legs, free: !zoom.win }; zoom.set(zoom.now()); setHeld(i); }}
          onPointerMove={(e) => { if (from.current && held === i) go(i, price(e.clientX), e.shiftKey); }} onPointerUp={end} onPointerCancel={end} onDoubleClick={(e) => e.stopPropagation()}
          onKeyDown={(e) => { const by = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0; if (!by) return; e.preventDefault(); e.stopPropagation(); const ks = e.shiftKey ? d.listed(l.expiry, l.right) : d.listed(l.expiry, l.right).filter((k) => !d.legs.some((m, n) => n !== i && m.expiry === l.expiry && m.right === l.right && Math.abs(m.strike - k) < 1e-9)), next = by > 0 ? ks.find((k) => k > l.strike + 1e-9) : [...ks].reverse().find((k) => k < l.strike - 1e-9); if (next != null) go(i, next, e.shiftKey); }}>
          <span>{l.qty > 0 ? "+" : "−"}{Math.abs(l.qty)} {+l.strike.toFixed(2)}{l.right}{two && <i> {sh(l.expiry)}</i>}</span></button>))}
    </div>
  );
}
