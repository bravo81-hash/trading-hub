// Small phone kit: cards, segmented pills, paged lists (no scrolling: lists page by swipe), bullet and limit bars.
import { ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { closeNote } from "../ui/fmt";
import type { J } from "./data";
import { ideaPrice } from "../tabs/stocks/built";

export const MISSING = "—";
export const tone = (s?: string | null) =>
  ({ ok: "g", pass: "g", good: "g", go: "g", green: "g", g: "g", hold: "g", calm: "g",
     warn: "a", wait: "a", review: "a", amber: "a", a: "a", watch: "a", partial: "a", stale: "a",
     fail: "r", bad: "r", act: "r", red: "r", r: "r", block: "r", failed: "r", stop: "r" } as Record<string, string>)[String(s ?? "").toLowerCase()] ?? "n";

export function Dot({ t }: { t?: string | null }) { return <i className={`pdot ${tone(t)}`} />; }

export function Chip({ t, children, onClick }: { t?: string | null; children: ReactNode; onClick?: () => void }) {
  return <span className={`pchip ${tone(t)}`} onClick={onClick}>{children}</span>;
}

/** Says so beside a stock price that isn't the day's close. */
/** A stock idea's one price and when it is from, as on the PC. `bare`: the time only, the price stands beside it. */
export function IdeaPrice({ r, bare }: { r: J; bare?: boolean }) {
  const p = ideaPrice(r, Date.now());
  return <>{!bare && <>{p.px ?? MISSING} </>}<span className={`tiny ${p.wa ? "am" : "dim"}`}>{p.when}</span>{p.chart && <span className="tiny am">, {p.chart}</span>}</>;
}
export function CloseNote({ kind }: { kind?: string | null }) {
  const s = closeNote(kind);
  return s ? <span className={`tiny ${kind === "forming" ? "dim" : "am"}`}> {s}</span> : null;
}

export function Card({ title, right, children, className, onClick, grow }: { title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; onClick?: () => void; grow?: boolean }) {
  return (
    <section className={`pcard${grow ? " grow" : ""}${className ? " " + className : ""}`} onClick={onClick}>
      {(title || right) && <header className="pch"><h3>{title}</h3>{right}</header>}
      {children}
    </section>
  );
}

export function Pills<T extends string>({ value, options, on, small }: { value: T; options: { id: T; label: string; n?: number }[]; on: (v: T) => void; small?: boolean }) {
  return (
    <nav className={`ppills${small ? " small" : ""}`} role="tablist">
      {options.map((o) => (
        <button key={o.id} role="tab" aria-selected={o.id === value} className={o.id === value ? "on" : ""} onClick={() => on(o.id)}>
          {o.label}{o.n ? <b className="pbadge">{o.n}</b> : null}
        </button>
      ))}
    </nav>
  );
}

/** Remembered sub-tab per screen. A remembered one that no longer exists falls back to the first. */
export function useSub<T extends string>(screen: string, ids: readonly T[]): [T, (v: T) => void] {
  const [v, setV] = useState<T>(() => subOf(screen, ids));
  return [v, (x: T) => { localStorage.setItem(`hubPhone.sub.${screen}`, x); setV(x); window.dispatchEvent(new Event("hubphone:sub")); }];
}
export function subOf<T extends string>(screen: string, ids: readonly T[]): T {
  const v = localStorage.getItem(`hubPhone.sub.${screen}`) as T;
  return ids.includes(v) ? v : ids[0];
}

/** A list that fills its box and pages instead of scrolling. Swipe left/right or tap the dots. */
export function Paged<T>({ items, rowH, render, empty, gap = 6, cols = 1 }: { items: T[]; rowH: number; render: (x: T, i: number) => ReactNode; empty?: ReactNode; gap?: number; cols?: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [per, setPer] = useState(4);
  const [page, setPage] = useState(0);
  const x0 = useRef<number | null>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setPer(Math.max(1, Math.floor((el.clientHeight + gap) / (rowH + gap))) * cols));
    ro.observe(el);
    return () => ro.disconnect();
  }, [rowH, gap, cols]);
  const pages = Math.max(1, Math.ceil(items.length / per));
  useEffect(() => { if (page >= pages) setPage(pages - 1); }, [page, pages]);
  const shown = items.slice(page * per, page * per + per);
  return (
    <div className="ppaged">
      <div ref={box} className="ppaged-box" style={{ gap, gridTemplateColumns: `repeat(${cols}, minmax(0,1fr))`, gridAutoRows: rowH }}
        onTouchStart={(e) => { x0.current = e.touches[0].clientX; }}
        onTouchEnd={(e) => {
          if (x0.current == null) return;
          const dx = e.changedTouches[0].clientX - x0.current;
          x0.current = null;
          if (dx < -40) setPage((p) => Math.min(pages - 1, p + 1));
          if (dx > 40) setPage((p) => Math.max(0, p - 1));
        }}>
        {items.length === 0 ? <div className="pempty">{empty ?? "Nothing here."}</div> : shown.map((x, i) => render(x, page * per + i))}
      </div>
      {pages > 1 && (
        <div className="ppager">
          <button onClick={() => setPage(Math.max(0, page - 1))} disabled={page === 0} aria-label="Previous">‹</button>
          {Array.from({ length: pages }, (_, i) => <i key={i} className={i === page ? "on" : ""} onClick={() => setPage(i)} />)}
          <button onClick={() => setPage(Math.min(pages - 1, page + 1))} disabled={page === pages - 1} aria-label="Next">›</button>
          <span className="pcount">{page * per + 1}–{Math.min(items.length, page * per + per)} of {items.length}</span>
        </div>
      )}
    </div>
  );
}

/** Where a trade's P&L % sits between its stop and its target. */
export function Bullet({ value, stop, decide, tp }: { value?: number | null; stop?: number | null; decide?: number | null; tp?: number | null }) {
  const lo = Math.min(stop ?? -10, value ?? 0, -1) * 1.1, hi = Math.max(tp ?? 7, value ?? 0, 1) * 1.1;
  const x = (v: number) => `${((v - lo) / (hi - lo)) * 100}%`;
  const ok = typeof value === "number" && Number.isFinite(value);
  return (
    <div className="pbullet" title={ok ? `${value!.toFixed(1)}% of margin` : "P&L missing"}>
      <i className="z" style={{ left: x(0) }} />
      {stop != null && <i className="band r" style={{ left: 0, width: x(stop) }} />}
      {tp != null && <i className="band g" style={{ left: x(tp), right: 0 }} />}
      {decide != null && <i className="tick a" style={{ left: x(decide) }} />}
      {ok && <b className={value! >= 0 ? "up" : "dn"} style={{ left: x(0), width: `${(Math.abs(value!) / (hi - lo)) * 100}%`, transform: value! < 0 ? "translateX(-100%)" : undefined }} />}
      {ok && <em style={{ left: x(value!) }} />}
    </div>
  );
}

/** A reading against its gate (e.g. VIX/VIX3M 0.85 vs 0.90). */
export function Limit({ label, value, limit, hard, digits = 2, lowGood = true }: { label: string; value?: number | null; limit: number; hard?: number; digits?: number; lowGood?: boolean }) {
  const top = (hard ?? limit) * 1.15;
  const ok = typeof value === "number";
  const pass = ok && (lowGood ? value! < limit : value! > limit);
  const warn = ok && hard != null && value! >= limit && value! < hard;
  return (
    <div className="plimit">
      <div className="pl-top"><span>{label}</span><b className={ok ? (pass ? "up" : warn ? "am" : "dn") : "dim"}>{ok ? value!.toFixed(digits) : MISSING}</b></div>
      <div className="pl-bar">
        {ok && <b className={pass ? "g" : warn ? "a" : "r"} style={{ width: `${Math.min(100, (value! / top) * 100)}%` }} />}
        <i style={{ left: `${(limit / top) * 100}%` }} title={`gate ${limit}`} />
        {hard != null && <i className="hard" style={{ left: `${(hard / top) * 100}%` }} />}
      </div>
      <div className="pl-sub">gate {limit.toFixed(digits)}{hard != null ? ` · blocks ${hard.toFixed(digits)}` : ""}</div>
    </div>
  );
}

let sheets = 0;
/** Some sheet is open, on whichever page: a new version must not close it. */
export const sheetOpen = () => sheets > 0;

export function Sheet({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode }) {
  useEffect(() => { if (!open) return; sheets++; return () => { sheets--; }; }, [open]);
  if (!open) return null;
  return (
    <div className="psheet-bg" onClick={onClose}>
      <div className="psheet" onClick={(e) => e.stopPropagation()}>
        <header><h2>{title}</h2><button className="px" onClick={onClose} aria-label="Close">✕</button></header>
        <div className="psheet-body">{children}</div>
      </div>
    </div>
  );
}

export function Stat({ k, v, cls, sub }: { k: string; v: ReactNode; cls?: string; sub?: ReactNode }) {
  return <div className="pstat"><span>{k}</span><b className={cls}>{v ?? MISSING}</b>{sub && <em>{sub}</em>}</div>;
}
