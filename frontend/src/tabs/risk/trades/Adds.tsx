// What each trade adds to a combined risk graph (C29). The phone draws it too, so nothing here pulls in a chart.
import { greek, pnl0, signClass } from "../../../ui/fmt";
import { shares } from "./together";

type Slim = { id: string; name: string; pnl_now: number; greeks: { dollar_delta_1pct: number; theta: number; wvega: number } };
const ROWS: { label: string; say: string; of: (p: Slim) => number; money: (v: number) => string | null }[] = [
  { label: "P&L now", say: "What each trade has made or lost so far", of: (p) => p.pnl_now, money: pnl0 },
  { label: "Delta / 1%", say: "What a 1% rise makes or costs in each trade", of: (p) => p.greeks.dollar_delta_1pct, money: pnl0 },
  { label: "Theta / day", say: "What a day passing earns or costs in each trade", of: (p) => p.greeks.theta, money: pnl0 },
  { label: "Weighted vega", say: "What a point of 30-day volatility makes or costs in each trade, far expiries counting less", of: (p) => p.greeks.wvega, money: (v) => greek(v) },
];

/** Four bars around zero: who makes the sum, and who works against it. */
export function Adds({ parts, colour }: { parts: Slim[]; colour: (id: string) => string }) {
  return (
    <div className="tog-adds">
      {ROWS.map((r) => {
        const s = shares(parts.map((p) => ({ id: p.id, v: r.of(p) }))), name = (id: string) => parts.find((p) => p.id === id)!.name;
        const all = `${r.label}: ${r.say}.\n${[...parts].sort((a, b) => Math.abs(r.of(b)) - Math.abs(r.of(a))).map((p) => `${p.name}  ${r.money(r.of(p))}`).join("\n")}`;
        return (
          <div key={r.label} title={all}>
            <span><i>{r.label}</i> <b className={`num ${signClass(s.total)}`}>{r.money(s.total)}</b></span>
            <div className="tog-bar">{s.parts.map((p) => <i key={p.id} title={`${name(p.id)}  ${r.money(p.v)}`} style={{ left: `${p.x}%`, width: `${p.w}%`, background: `var(${colour(p.id)})` }} />)}<u style={{ left: `${s.zero}%` }} /></div>
          </div>);
      })}
    </div>
  );
}
