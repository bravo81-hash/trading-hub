// What a graph he can zoom needs around its canvas (C15), the same on the PC and the phone: the state, the three buttons, and the bar that
// shows which part of the prices is on screen.
import { useCallback, useEffect, useReducer, useRef } from "react";
import { Bus, Win, Zoom, clamp, pan, step, zoomAt } from "./zoom";

/** Where one graph is zoomed to. It stays put through a price refresh, and starts over when `key` (the trade) changes. */
export function useZoom(key: string, levels: number[], view?: number[] | null, home?: number): Zoom {
  const [, again] = useReducer((n: number) => n + 1, 0);
  const s = useRef<{ key: string; win: Win | null; raf: number; bus: Bus }>({ key, win: null, raf: 0, bus: { x: null, hear: new Set() } }).current;
  if (s.key !== key) { s.key = key; s.win = null; s.bus = { x: null, hear: new Set() }; }      // a new one, so whoever listens lets go of the last price
  const full: Win = levels.length ? [levels[0], levels[levels.length - 1]] : [0, 1], open: Win = view?.length === 2 ? [view[0], view[1]] : full;
  const set = useCallback((w: Win | null) => {
    s.win = w;
    if (!s.raf) s.raf = requestAnimationFrame(() => { s.raf = 0; again(); });
  }, [s]);
  useEffect(() => () => { cancelAnimationFrame(s.raf); s.raf = 0; }, [s]);
  const now = () => (s.win ? clamp(s.win, full) : open);
  return { full, view: open, win: s.win && now(), now, set, home, bus: s.bus };
}

export function ZoomBits({ z }: { z: Zoom }) {
  const [a, b] = z.now(), [lo, hi] = z.full, w = hi - lo || 1, bar = useRef<HTMLDivElement>(null), x0 = useRef<number | null>(null);
  const share = (v: number) => `${(100 * v) / w}%`;
  return (
    <>
      <div className="zm-b" onDoubleClick={(e) => e.stopPropagation()}>
        {z.win && <button className="zm-home" onClick={() => z.set(null)} title="Back to the whole trade (or double-click the graph)">Whole trade</button>}
        <button onClick={() => z.set(step(z, 1.35))} disabled={b - a >= w * 0.999} aria-label="Zoom out" title="Zoom out (or turn the mouse wheel)">−</button>
        <button onClick={() => z.set(step(z, 1 / 1.35))} disabled={b - a <= w * 0.0101} aria-label="Zoom in" title="Zoom in (or turn the mouse wheel). Drag the graph to move along the prices">+</button>
      </div>
      <div className="zm-bar" ref={bar} title="The part of the prices on screen. Drag to move"
        onPointerDown={(e) => {
          const r = e.currentTarget.getBoundingClientRect(), p = lo + (w * (e.clientX - r.left)) / r.width;
          if (p < a || p > b) z.set(zoomAt([p - (b - a) / 2, p + (b - a) / 2], 1, 0.5, z.full));     // beside the handle: go there
          x0.current = e.clientX; e.currentTarget.setPointerCapture(e.pointerId);
        }}
        onPointerMove={(e) => {
          if (x0.current == null || !bar.current) return;
          const [p, q] = z.now();
          z.set(pan([p, q], (((e.clientX - x0.current) / bar.current.clientWidth) * w) / (q - p), z.full));
          x0.current = e.clientX;
        }}
        onPointerUp={() => { x0.current = null; }} onPointerCancel={() => { x0.current = null; }}>
        <i style={{ left: share(a - lo), width: share(b - a) }} />
        {z.home != null && <b style={{ left: share(z.home - lo) }} />}
      </div>
    </>
  );
}
