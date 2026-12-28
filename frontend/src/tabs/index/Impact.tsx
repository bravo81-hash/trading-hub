// The strip in Send to Stage that shows the whole book before and after the order (C25). A click opens the profit or loss curves in
// place of the checks, so the drawer never scrolls.
import { useMemo, useState } from "react";
import { Chart } from "../../ui/Chart";
import { ITabs, Tag } from "../../ui/components";
import { num, pct, pnl0, usdShort } from "../../ui/fmt";
import { tok } from "../risk/trades/common";
import { curves, notes, rows, type Impact, type Row } from "./bookImpact";

const side = (v: number) => (Math.abs(v) < 100 ? "flat" : `${v > 0 ? "long" : "short"} ${usdShort(Math.abs(v))}`);
const say = (r: Row, v: number | null, x: number | null) => (v == null ? "—" : r.id === "margin" ? (x == null ? usdShort(v) : pct(100 * x, false, 0)) : x == null ? side(v) : `${num(x, 2)}×`);
const TIP: Record<Row["id"], string> = {
  now: "US$ of the S&P the whole book acts like, as a multiple of net value. The same figure as Book › Exposure & hedge.",
  down: "The same after the S&P has fallen 5%: short options get longer on the way down.",
  margin: "Net value less what IBKR calls excess liquidity: the part that isn't spare. In the SMSF that is everything invested. What this order adds is an estimate for one lot, times your lots: TWS's preview has the real figure.",
};

export function ImpactStrip({ d, lots, open, setOpen }: { d: Impact; lots: number; open: boolean; setOpen: (b: boolean) => void }) {
  const [id, setId] = useState<string | null>(null);
  const v = d.views.find((x) => x.id === id) ?? d.views[d.views.length - 1], rs = rows(d, v, lots), warn = notes(d, v), missing = [...new Set(rs.map((r) => r.why).filter(Boolean))];
  const c = useMemo(() => curves(d, v, lots), [d, v, lots]);
  return (
    <div className="im">
      <div className="im-h">{open && <button className="link" onClick={() => setOpen(false)}>← Back</button>}<b>Your book, before → after</b><Tag kind="model" />
        {d.views.length > 1 && <ITabs items={d.views.map((x) => ({ id: x.id, label: x.id })).reverse()} value={v.id} onChange={setId} />}</div>
      <button className="im-b" onClick={() => setOpen(!open)} title={open ? undefined : "See the profit or loss curves"}>
        {rs.map((r) => <Line key={r.id} r={r} />)}
      </button>
      {open && <div className="im-c"><Chart style={{ height: "100%" }} option={{ animation: false, grid: { left: 54, right: 14, top: 24, bottom: 22 }, legend: { top: 0, right: 0, itemHeight: 8 },
        tooltip: { trigger: "axis", valueFormatter: (x) => pnl0(x as number) ?? "—" }, xAxis: { type: "value", min: d.moves[0], max: d.moves[d.moves.length - 1], axisLabel: { formatter: "{value}%" } },
        yAxis: { type: "value", splitNumber: 4, axisLabel: { formatter: (x: number) => (x < 0 ? "−" : "") + usdShort(Math.abs(x)) } },
        series: [{ name: "Book now", type: "line", showSymbol: false, data: d.moves.map((m, i) => [m, c.before[i]]), itemStyle: { color: tok("--dim") }, lineStyle: { width: 2, color: tok("--dim") } },
          ...(c.after ? [{ name: "With this order", type: "line" as const, showSymbol: false, data: d.moves.map((m, i) => [m, c.after![i]]), itemStyle: { color: tok("--blue") }, lineStyle: { width: 2.6, color: tok("--blue") } }] : [])] }} /></div>}
      {(warn.length > 0 || missing.length > 0) && <p className="wa clip1" title={[...missing.map((m) => `After: ${m}`), ...warn].join("\n")}>{[...missing.map((m) => `After: ${m}`), ...warn][0]}{warn.length + missing.length > 1 ? ` +${warn.length + missing.length - 1} more` : ""}</p>}
    </div>
  );
}

/** One figure: grey is the book now, blue what the order adds, green what it takes away. */
function Line({ r }: { r: Row }) {
  const a = r.before ?? 0, b = r.after ?? a, m = r.id === "margin", top = m ? Math.max(r.x0 && r.before ? r.before / r.x0 : 0, a, b, 1) : Math.max(Math.abs(a), Math.abs(b), 1);
  const at = (v: number) => (m ? (100 * v) / top : 50 + (50 * v) / top), zero = at(0), bar = (x: number, y: number) => ({ left: `${Math.min(x, y)}%`, width: `${Math.abs(x - y)}%` });
  const more = Math.abs(b) >= Math.abs(a);
  return (
    <span className="im-r" title={`${TIP[r.id]}${r.before == null ? "" : `\nBefore: ${m ? usdShort(r.before) : side(r.before)}`}${r.after == null ? "" : `\nAfter: ${m ? usdShort(r.after) : side(r.after)}`}`}>
      <em>{r.label}</em>
      <i>{r.before != null && <><u style={{ ...bar(zero, at(a)), background: "var(--dim)" }} /><u style={{ ...bar(at(a), at(b)), background: `var(${more ? "--blue" : "--green"})` }} /></>}{!m && <s />}</i>
      <b className="num">{say(r, r.before, r.x0)} → <span className={r.after == null ? "wa" : m && (r.x1 ?? 0) > 1 ? "dn" : ""}>{say(r, r.after, r.x1)}</span></b>
    </span>
  );
}
