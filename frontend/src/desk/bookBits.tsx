// Small shared parts of the new Book: bars in a list that shows as many as fit, and an account's money in its own currency.
import type { ReactNode } from "react";
import { pnl0, signClass } from "../ui/fmt";
import { useRows } from "../ui/pagelist";
import type { Bar } from "./bookLogic";

export const go = (at: string) => { window.location.hash = at; };
export const openTrade = (id: string) => go(/^(held|extra):/.test(id) ? "stocks/held" : `today/trade?id=${encodeURIComponent(id)}`);
/** US$ shows as $, another currency with its name, so two accounts can't be read as the same money. */
export const inCcy = (s: string | null, ccy: string | null | undefined) => (s && ccy && ccy !== "USD" ? s.replace("$", ccy === "AUD" ? "A$" : `${ccy} `) : s);

/** One bar a row. `both`: from the middle, losses left and gains right. What doesn't fit is counted, with the way to all of them. */
export function Bars({ rows, both, show, pick, more, rowH = 29, empty, plain }: { rows: (Bar & { ccy?: string | null })[]; both?: boolean; show?: (v: number) => string | null; pick?: (r: Bar) => void; more?: () => void; rowH?: number; empty: ReactNode; /** Blue: the size matters, not good or bad. */ plain?: boolean }) {
  const { ref, n } = useRows(rows.length, rowH), cut = rows.length > n ? n - 1 : rows.length, top = Math.max(1e-9, ...rows.map((r) => Math.abs(r.v)));
  const colour = (v: number) => (plain ? "var(--blue)" : v < 0 ? "var(--red)" : "var(--green)");
  return (
    <div className="bk-bars" ref={ref}>
      {rows.slice(0, cut).map((r) => (
        <button key={r.id} style={{ height: rowH }} disabled={!pick} onClick={() => pick?.(r)} title={r.tip ?? r.name}>
          <span className="clip1"><b>{r.name}</b>{r.sub && <em className="muted"> {r.sub}</em>}</span>
          <i className={both ? "both" : ""}><i style={both ? { [r.v < 0 ? "right" : "left"]: "50%", width: `${(50 * Math.abs(r.v)) / top}%`, background: colour(r.v) } : { left: 0, width: `${(100 * Math.abs(r.v)) / top}%`, background: colour(r.v) }} /></i>
          <b className={`num ${plain && r.v >= 0 ? "" : signClass(r.v)}`}>{show ? show(r.v) : inCcy(pnl0(r.v), r.ccy)}</b>
        </button>))}
      {rows.length > cut && <button className="more" style={{ height: rowH }} disabled={!more} onClick={more}><span className="muted">{rows.length - cut} smaller{more ? ", see all" : ""}</span></button>}
      {!rows.length && <p className="muted">{empty}</p>}
    </div>
  );
}
