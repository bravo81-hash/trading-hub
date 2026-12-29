// The Greeks in figures (C20), the same on the PC and the phone: a strip under the risk graph, and where the vega sits by expiry.
import { day, signClass } from "../../../ui/fmt";
import type { Greeks, VegaRow } from "./data";
import { GREEKS, greekText, WEIGHTED, type GreekId, type Show } from "./greeks";

const signed = (v: number) => `${v > 0 ? "+" : ""}${greekText(v)}`;
type Cell = { id: GreekId; label: string; v: number | null | undefined; tip: string; /** Vega stands twice: as it is, and weighted. */ weighted?: boolean };
/** Every Greek at today's price, second degree and weighted vega with them. */
export function cellsOf(g: Greeks, weighted = true): Cell[] {
  return GREEKS.flatMap((x): Cell[] => {
    const tip = `${x.label}, ${x.per}. ${x.say}`;
    if (x.id === "vega") return [{ id: "vega", label: "Vega", v: g.vega, tip: `${tip} Every expiry counts the same here.`, weighted: false }, { id: "vega", label: "Weighted vega", v: g.wvega, tip: WEIGHTED, weighted: true }];
    const w = weighted && x.w && g[x.w] != null ? x.w : null;
    return [{ id: x.id, label: w ? `W ${x.label.toLowerCase()}` : x.label, v: g[w ?? x.id], tip: w ? `${tip} Weighted to 30-day volatility, so it differs from TWS.` : tip }];
  });
}

/** `on`: a tap on one draws it over the price; for vega it says which of the two. */
export function GreekStrip({ g, show, weighted, guessed = 0, on }: { g: Greeks; guessed?: number; show?: Show; weighted?: boolean; on?: (id: GreekId, weighted?: boolean) => void }) {
  if (g.wvega == null) return null;
  return <div className="gs num">{cellsOf(g, weighted).map((c) => {
    const body = <><span>{c.label}</span><b className={signClass(c.v)}>{c.v == null ? "—" : signed(c.v)}</b></>, cls = `${c.weighted ? "lead" : ""} ${show === c.id && (c.weighted == null || c.weighted === weighted) ? "on" : ""}`;
    return on ? <button key={c.label} type="button" className={cls} title={`${c.tip}\nClick to draw it over the price.`} onClick={() => on(c.id, c.weighted)}>{body}</button> : <div key={c.label} className={cls} title={c.tip}>{body}</div>;
  })}{guessed > 0 && <div title="TWS sent no volatility for them. The hub took the average of their expiry, or 20%, so every Greek here is partly a guess."><span>Guessed IV</span><b className="warnc">{guessed} leg{guessed > 1 ? "s" : ""}</b></div>}</div>;
}

/** A bar per expiry: the vega as it is (pale) and what is left of it once it is weighted (full). */
export function VegaByExpiry({ rows, max = 8 }: { rows: VegaRow[]; max?: number }) {
  if (!rows.length) return <p className="muted">No option with time left.</p>;
  const shown = rows.slice(0, max), rest = rows.slice(max), more = rest.length ? [{ expiry: "", days: rest[0].days, weight: 0, vega: rest.reduce((s, r) => s + r.vega, 0), wvega: rest.reduce((s, r) => s + r.wvega, 0) }] : [];
  const top = Math.max(1e-9, ...[...shown, ...more].flatMap((r) => [Math.abs(r.vega), Math.abs(r.wvega)]));
  const bar = (v: number, cls: string) => <i className={`${cls} ${v < 0 ? "neg" : ""}`} style={{ [v < 0 ? "right" : "left"]: "50%", width: `${(49 * Math.abs(v)) / top}%` }} />;
  const sum = (k: "vega" | "wvega") => rows.reduce((s, r) => s + r[k], 0);
  return (
    <div className="vx num" title={WEIGHTED}>
      <div className="h"><span>Expiry</span><span>Days</span><span>Weight</span><span /><span>Vega</span><span>Weighted</span></div>
      {[...shown, ...more].map((r) => <div key={r.expiry || "rest"}><span>{r.expiry ? day(r.expiry)?.replace(/^\w+\s/, "") : `${rest.length} later`}</span><span>{r.expiry ? Math.round(r.days) : `${Math.round(r.days)}+`}</span><span>{r.expiry ? r.weight.toFixed(2) : ""}</span>
        <span className="b">{bar(r.vega, "raw")}{bar(r.wvega, "w")}</span><span className="muted">{signed(r.vega)}</span><b className={signClass(r.wvega)}>{signed(r.wvega)}</b></div>)}
      <div className="t"><span>All</span><span /><span /><span className="k"><i className="raw" /> vega <i className="w" /> weighted</span><span className="muted">{signed(sum("vega"))}</span><b className={signClass(sum("wvega"))}>{signed(sum("wvega"))}</b></div>
    </div>
  );
}
