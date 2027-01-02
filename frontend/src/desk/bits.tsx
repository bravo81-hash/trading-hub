// Small shared parts of the new Desk's trade pages: the header, the tabs, the price chart and the note he leaves with a skip.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Missing } from "../ui/components";
import { day, num, pct, pnl0, signClass } from "../ui/fmt";
import { useGet, type J } from "../tabs/market/data";
import { PriceChart } from "../tabs/stocks/parts";
import { ReplayChart } from "../tabs/stocks/Detail";
import { split } from "./logic";

export const short = (iso: string | null | undefined) => (day(iso ?? null) ?? "").replace(/^\w+\s/, "");

export function Head({ label, sub, pnl, share, why, right }: { label: string; sub: ReactNode; pnl?: number | null; share?: number | null; why?: string; right?: ReactNode }) {
  const n = split(label);
  return (
    <div className="dk-head">
      <div><h2 title={label}><b>{n.name}</b> {n.rest}</h2><span className="muted">{sub}</span></div>
      {right ?? <div className="r"><b className={`num ${signClass(pnl)}`}>{pnl0(pnl) ?? <Missing why={why ?? "not priced"} />}</b><span className="muted num">{share != null ? `${pct(share, true)} of margin` : ""}</span></div>}
    </div>
  );
}

export function Tabs<T extends string>({ items, value, onChange }: { items: { id: T; label: string }[]; value: T; onChange: (x: T) => void }) {
  return <div className="dk-tabs" role="tablist">{items.map((x) => <button key={x.id} role="tab" aria-selected={x.id === value} className={x.id === value ? "on" : ""} onClick={() => onChange(x.id)}>{x.label}</button>)}</div>;
}

/** Hold, roll or close; also the parts of his day. */
export function Seg<T extends string>({ items, value, onChange, label }: { items: { id: T; label: string; off?: string | null }[]; value: T; onChange: (x: T) => void; label: string }) {
  return <div className="dk-seg" role="group" aria-label={label}>{items.map((x) => <button key={x.id} className={x.id === value ? "on" : ""} aria-pressed={x.id === value} disabled={!!x.off} title={x.off ?? undefined} onClick={() => onChange(x.id)}>{x.label}</button>)}</div>;
}

/** Daily candles: an index from the hub's own closes, a stock from the scan with TWS's newest bar. */
export function Prices({ symbol }: { symbol: string }) {
  const ref = useRef<HTMLDivElement>(null), [h, setH] = useState(420), index = ["SPX", "RUT"].includes(symbol);
  useEffect(() => { if (!ref.current) return; const ro = new ResizeObserver(([e]) => setH(Math.max(200, Math.round(e.contentRect.height) - 40))); ro.observe(ref.current); return () => ro.disconnect(); }, []);
  const q = useGet(index ? `/api/market/ohlcv?symbol=${symbol === "RUT" ? "%5ERUT" : "%5EGSPC"}&count=180` : null), b = q.data?.bars as J | undefined;
  return <div className="dk-fill" ref={ref}>{!index ? <ReplayChart ticker={symbol} back={0} height={h} />
    : b ? <PriceChart height={h} bars={b.d.map((d: string, i: number) => ({ date: d, open: b.o[i], high: b.h[i], low: b.l[i], close: b.c[i], volume: b.v[i] }))} /> : <p className="muted">{q.err ?? "Loading the prices…"}</p>}</div>;
}

/** "Skip, with a note": he says why, so the lesson can use it. */
export function Skip({ label, put, open, setOpen }: { label: string; put: (note: string) => void; open: boolean; setOpen: (b: boolean) => void }) {
  const [t, setT] = useState("");
  if (!open) return <button className="btn wide" onClick={() => setOpen(true)}>{label}</button>;
  return <div className="dk-skip"><input className="input" autoFocus value={t} placeholder="Why? e.g. CPI first, look again tomorrow" aria-label="Why you skip it" onChange={(e) => setT(e.target.value)}
    onKeyDown={(e) => { if (e.key === "Enter" && t.trim()) put(t.trim()); if (e.key === "Escape") setOpen(false); }} /><button className="btn amb" disabled={!t.trim()} onClick={() => put(t.trim())}>Skip</button><button className="btn" onClick={() => setOpen(false)}>Cancel</button></div>;
}

export function LegTable({ legs }: { legs: { qty: number; strike: number; right: string; expiry: string; open_price?: number | null; mid?: number | null; delta?: number | null; iv?: number | null }[] }) {
  const iso = (e: string) => (/^\d{8}$/.test(e) ? `${e.slice(0, 4)}-${e.slice(4, 6)}-${e.slice(6)}` : e), held = legs.some((l) => l.open_price !== undefined);
  return (
    <table className="dk-legs num"><thead><tr><th>Option</th><th>Expiry</th>{held && <th className="r">Opened at</th>}<th className="r">Price now</th><th className="r">Delta</th><th className="r">Volatility</th></tr></thead>
      <tbody>{legs.map((l, i) => <tr key={i}><td><b className={signClass(l.qty)}>{num(l.qty, 0, true)}</b> {num(l.strike, l.strike % 1 ? 1 : 0)} {l.right === "P" ? "put" : "call"}</td><td>{day(iso(l.expiry))}</td>
        {held && <td className="r">{num(l.open_price, 2) ?? <Missing why="ONE has no open price" />}</td>}<td className="r">{num(l.mid, 2) ?? <Missing why="no bid and ask" />}</td><td className="r">{num(l.delta, 2) ?? <Missing why="not known" />}</td><td className="r">{l.iv != null ? pct(l.iv > 3 ? l.iv : 100 * l.iv, false, 0) : <Missing why="not known" />}</td></tr>)}</tbody></table>
  );
}

/** The list on the left. In a window too narrow for three columns it waits behind a button, so the picture and the order both fit (BUG-244). */
export function Side({ label, button, children }: { label: string; button: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const went = () => { if (!/^#today\/all/.test(location.hash)) setOpen(false); }, key = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };      // ticking trades keeps the list open
    window.addEventListener("hashchange", went); window.addEventListener("keydown", key);
    return () => { window.removeEventListener("hashchange", went); window.removeEventListener("keydown", key); };
  }, [open]);
  return (
    <>
      <button className={`btn dk-tog ${open ? "on" : ""}`} aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Close the list" : button} ▾</button>
      {open && <div className="dk-veil" onClick={() => setOpen(false)} />}
      <aside className={`panel dk-side ${open ? "open" : ""}`} aria-label={label}>{children}</aside>
    </>
  );
}
