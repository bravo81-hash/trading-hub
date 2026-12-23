// Where a held stock option trade stands (23 Dec 2026): P&L and breakeven with past rolls in, days left, and which of the
// hub's own exit rules has fired. Numbers and rules come from stocks/trade_stand.py. Advice only: nothing here places an order.
import { useState } from "react";
import { Missing, Tag, Tile } from "../../ui/components";
import { day, num, pct, pnl, signClass } from "../../ui/fmt";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
const MARK: Record<string, { cls: string; sign: string; label: string }> = {
  fired: { cls: "dn", sign: "●", label: "rule fired" }, soon: { cls: "wa", sign: "●", label: "close" },
  ok: { cls: "muted", sign: "○", label: "not reached" }, missing: { cls: "muted", sign: "?", label: "can't be checked" } };
const prices = (xs?: number[] | null) => (xs?.length ? xs.map((x) => num(x, xs.length > 1 ? 0 : 2)).join(" / ") : null);

/** One line under the breakeven: what past rolls did to it, when that is more than half a percent. */
export function breakevenNote(t: J): string | null {
  const a = t.breakeven, b = t.breakeven_open;
  if (!a?.length || a.length !== b?.length) return null;
  return a.some((x: number, i: number) => Math.abs(x - b[i]) / b[i] > 0.005) ? `${prices(b)} before rolls` : null;
}

/** The breakeven tile: the price or prices, else what there is instead ("none", "above 275") with the reason beside it. */
export function breakevenTile(t: J): { value: string | null; why: string; sub?: string } {
  const none = t.breakeven_none;
  const model = t.breakeven_model ? (t.old ? "model, on old volatility" : "model") : undefined;
  if (none) return { value: none.short, why: none.text, sub: none.text };
  return { value: prices(t.breakeven), why: t.why ?? "the later leg has no TWS volatility", sub: breakevenNote(t) ?? model };
}

export function TradeStand({ trades, why, at }: { trades: J[]; why?: string | null; at?: string | null }) {
  const [k, setK] = useState(0);
  const t = trades[Math.min(k, trades.length - 1)];
  const be = t && breakevenTile(t);
  if (!t) return <p className="muted" style={{ fontSize: 12.5 }}><Missing why={why ?? "no open option trade"} /> {why ?? "No open option trade on this ticker in the ONE report."}</p>;
  return (
    <>
      {trades.length > 1 && <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>{trades.map((x, i) => (
        <button key={x.id ?? i} className="chip" aria-pressed={x === t} style={x === t ? { borderColor: "var(--blue)", color: "var(--text)" } : undefined} onClick={() => setK(i)}>
          <span className={MARK[x.state].cls}>{MARK[x.state].sign}</span> {x.shape} · {x.dte}d</button>))}</div>}
      <div className="muted" style={{ fontSize: 12 }}>{t.shape} · {t.account} · {t.legs}</div>
      <div className="tiles compact" style={{ gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.35fr) minmax(0, 0.75fr)" }}>
        <Tile label="Total P&L" info="Everything this trade has made or lost: open legs at the bid/ask midpoint plus closed legs and commissions. The percentage is of ONE's margin." value={pnl(t.pnl)} valueClass={signClass(t.pnl)} why={t.why ?? undefined}
          sub={t.pnl != null && t.old ? <span className="wa" title={t.old}>old prices</span> : t.pnl_pct != null ? `${pct(t.pnl_pct, true, 0)} of margin` : undefined} />
        <Tile label="Already realised" info="Closed legs (past rolls) and commissions in this ONE trade." value={pnl(t.realised)} valueClass={signClass(t.realised)} why={t.why ?? undefined} />
        <Tile label="Breakeven" info={`At the first expiry, with past rolls counted.${t.breakeven_model ? " The later leg is model-priced." : ""}${t.breakeven_none ? ` ${t.breakeven_none.text}.` : ""}`} value={be.value}
          why={be.why} sub={be.sub && <span title={be.sub}>{be.sub}</span>} />
        <Tile label="Days left" value={String(t.dte)} sub={t.long_dte != null ? `long leg ${t.long_dte}` : undefined} />
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
        {(t.checks as J[]).map((c) => <div key={c.id} style={{ fontSize: 12.5 }} title={MARK[c.state].label}><span className={MARK[c.state].cls}>{MARK[c.state].sign}</span> {c.text}</div>)}
      </div>
      <div className="muted" style={{ fontSize: 12 }}>
        <Tag kind="heuristic" /> The hub's own exit rules{at ? ` · prices ${day(at)} ${new Date(at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "America/New_York" })} ET` : ""}{t.old ? <span className="wa"> · {t.old}</span> : t.delayed ? " (not live)" : ""}
      </div>
    </>
  );
}
