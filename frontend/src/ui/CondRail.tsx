// One condition of his own alerts as a line: where the price (or P&L, delta, days) is, where it has to go, and the side on which the alert
// is true. The PC's page and form and the phone draw the same one (N17). With `onMove` the mark can be dragged.
import { useRef, useState } from "react";
import { num, pnl0 } from "./fmt";
import { away, KIND, railOf, type Clause, type CondRow, type Mark, type Rail } from "./ownalerts";

export const shown = (c: Clause, v: number | string | null): string => (v == null ? "?" : c.kind === "price" ? num(Number(v), Number(v) < 1000 && Number(v) % 1 ? 2 : 0)! : c.kind === "pnl" ? pnl0(Number(v)) ?? "?" : c.kind === "time" ? String(v)
  : c.kind === "date" ? new Date(`${v}T12:00:00Z`).toLocaleDateString("en-AU", { day: "numeric", month: "short", timeZone: "UTC" }) : num(Number(v), Number(v) % 1 ? 1 : 0)!);
const clock = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(Math.round(m % 60)).padStart(2, "0")}`;

/** `now` of a date is the days left to it. `big`: room for the names of the strikes. */
export function CondRail({ c, now, marks = [], big, onMove }: { c: Clause; now: number | string | null | undefined; marks?: Mark[]; big?: boolean; onMove?: (v: number) => void }) {
  const box = useRef<HTMLDivElement>(null), [held, setHeld] = useState<Rail | null>(null);
  const near = c.kind === "price" ? marks : [], r = held ? { ...held, line: Number(c.value) } : railOf(c, now, near.map((m) => m.price));
  const on = r.now != null && (r.side === "below" ? (c.kind === "dte" ? r.now <= r.line : r.now < r.line) : r.now > r.line || (r.now === r.line && c.kind !== "price" && c.kind !== "pnl" && c.kind !== "delta" && c.kind !== "leg"));
  const pc = (v: number) => `${100 * r.at(v)}%`, l = 100 * r.at(r.line);
  const move = (e: React.PointerEvent, rail: Rail) => {
    const b = box.current!.getBoundingClientRect(), v = rail.lo + (rail.hi - rail.lo) * Math.min(1, Math.max(0, (e.clientX - b.left) / b.width));
    const snap = near.find((m) => Math.abs(rail.at(m.price) - rail.at(v)) * b.width < 7), span = rail.hi - rail.lo;
    const step = c.kind === "price" ? (span > 200 ? 5 : span > 40 ? 1 : span > 8 ? 0.25 : 0.05) : c.kind === "pnl" ? 10 : 1;
    onMove!(snap ? snap.price : +(Math.round(v / step) * step).toFixed(2));
  };
  const drag = onMove && c.kind !== "date" && c.kind !== "time";
  // two strikes too close for two names: the one nearer the price keeps its own
  const names: Mark[] = [];
  if (big) for (const m of [...near].sort((a, b) => Math.abs(a.price - (r.now ?? r.line)) - Math.abs(b.price - (r.now ?? r.line)))) if (m.price >= r.lo && m.price <= r.hi && names.every((x) => Math.abs(r.at(x.price) - r.at(m.price)) > 0.17)) names.push(m);
  return (
    <div className={`cr${big ? " big" : ""}${names.length ? " names" : ""}${on ? " on" : ""}${drag ? " drag" : ""}`} style={{ "--t": `var(${KIND[c.kind].tone})` } as React.CSSProperties}>
      <div className="cr-t" ref={box} onPointerDown={drag ? (e) => { const k = railOf(c, now, near.map((m) => m.price)); setHeld(k); e.currentTarget.setPointerCapture(e.pointerId); move(e, k); } : undefined}
        onPointerMove={drag && held ? (e) => move(e, held) : undefined} onPointerUp={() => setHeld(null)} onPointerCancel={() => setHeld(null)}>
        <i className="z" style={r.side === "below" ? { left: 0, width: `${l}%` } : { left: `${l}%`, right: 0 }} title="The alert is true on this side" />
        {near.filter((m) => m.price >= r.lo && m.price <= r.hi).map((m) => <i key={m.label + m.price} className={`k ${m.kind}`} style={{ left: pc(m.price) }} title={`${m.label} ${num(m.price, m.price % 1 ? 2 : 0)}`} />)}
        {names.map((m) => <em key={m.label + m.price} className={m.kind} style={{ left: `${Math.min(94, Math.max(6, 100 * r.at(m.price)))}%` }}>{m.label}<br />{num(m.price, m.price % 1 ? 2 : 0)}</em>)}
        <i className="ln" style={{ left: pc(r.line) }}>{big && c.kind === "price" && <b className="num">{shown(c, c.value)}</b>}</i>
        {r.now != null && c.kind !== "date" && <i className="nw" style={{ left: pc(r.now) }} title={`Now ${c.kind === "time" ? clock(r.now) : shown(c, now ?? null)}`} />}
        {c.kind === "date" && <i className="nw" style={{ left: 0 }} title="Today" />}
      </div>
    </div>
  );
}

/** A condition of a saved alert: its words, how far away it is, its line. */
export function Cond({ r, marks }: { r: CondRow; marks: Mark[] }) {
  const far = r.state === "no" ? (r.kind === "date" ? r.text : away(r, r.now)) : null;
  return (
    <div className={`cond ${r.state}`} title={`${r.say}\n${r.text}`}>
      <span className="l1"><b className="clip1">{short(r)}</b><em className={r.state === "yes" ? "up" : r.state === "missing" ? "wa" : ""}>{r.state === "yes" ? "✓ true now" : r.state === "missing" ? "not known" : far ?? r.text}</em></span>
      <CondRail c={r} now={r.now} marks={marks} />
      <span className="l3 num">{r.state === "missing" ? r.text : r.kind === "date" || r.kind === "time" ? r.text : `now ${shown(r, r.now ?? null)}`}</span>
    </div>
  );
}

const leg = (c: Clause) => (c.leg ? `${c.leg.strike}${c.leg.right}` : "");
export function short(c: Clause): string {
  const v = shown(c, c.value);
  if (c.kind === "date") return `From ${v}`;
  if (c.kind === "time") return `After ${v} New York`;
  if (c.kind === "dte") return `${v} days left or fewer`;
  return `${c.kind === "price" ? "Price" : c.kind === "pnl" ? "P&L" : c.kind === "delta" ? "Delta" : `Delta of ${leg(c)}`} ${c.op} ${v}`;
}
