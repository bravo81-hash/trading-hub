// The filter above every list of held trades: ticker or name, expiry, strategy. The rules are in pick.ts.
import { useMemo, useState, type ReactNode } from "react";
import { day } from "./fmt";
import { NO_PICK, choices, matches, picked, usToday, type Held, type Pick } from "./pick";

/** Filtered rows plus the bar to draw. `held` says what a row is; `tight` leaves the strategy menu out (narrow lists). */
export function usePick<R>(rows: R[] | null | undefined, held: (r: R) => Held, tight = false): { rows: R[] | null; bar: ReactNode; on: boolean } {
  const [p, setP] = useState<Pick>(NO_PICK);
  const today = usToday();
  const all = useMemo(() => (rows ?? []).map((r) => ({ r, h: held(r) })), [rows]);   // eslint-disable-line react-hooks/exhaustive-deps
  const shown = useMemo(() => all.filter((x) => matches(x.h, p, today)).map((x) => x.r), [all, p, today]);
  const menu = useMemo(() => choices(all.map((x) => x.h)), [all]);
  const on = picked(p), set = (x: Partial<Pick>) => setP({ ...p, ...x });
  const bar = (
    <div className={`pickbar ${tight ? "tight" : ""}`}>
      <input className="input" type="search" placeholder="Ticker or name" aria-label="Filter by ticker or name" title="Every word has to match. A comma means either: PANW, DIS" value={p.text}
        onChange={(e) => set({ text: e.target.value })} onKeyDown={(e) => { if (e.key === "Escape" && p.text) { e.stopPropagation(); set({ text: "" }); } }} />
      <select className="input" aria-label="Filter by expiry" title="Trades with a leg that expires then" value={p.exp} onChange={(e) => set({ exp: e.target.value })}>
        <option value="">Any expiry</option>
        {[7, 14, 30, 60].map((n) => <option key={n} value={`d${n}`}>Within {n} days</option>)}
        {menu.expiries.map((e) => <option key={e.id} value={e.id}>{day(e.id, true)} ({e.n})</option>)}
      </select>
      {!tight && menu.strategies.length > 1 && <select className="input" aria-label="Filter by strategy" value={p.strategy} onChange={(e) => set({ strategy: e.target.value })}>
        <option value="">Any strategy</option>
        {menu.strategies.map((s) => <option key={s.id} value={s.id}>{s.id} ({s.n})</option>)}
      </select>}
      {on && <button className="link" onClick={() => setP(NO_PICK)} title="Show every trade again">{shown.length} of {all.length} ✕</button>}
    </div>
  );
  return { rows: rows ? shown : null, bar, on };
}
