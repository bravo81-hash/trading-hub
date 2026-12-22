// The same idea at the bid/ask, beside its mid figures (22 Dec 2026). Shown only: gates, ranking and lots read the mid.
export type Fill = { why?: string; cost?: number; slip?: number; max_loss?: number | null; max_profit?: number | null; exp_pnl?: number | null; breakevens?: number[] | null };

const usd = (x: number) => `${x < 0 ? "−" : ""}$${Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
export const FILL_TIP = "Buying at the ask and selling at the bid, before commissions. The score, gates and lots still use the mid.";

/** One line: what this idea looks like if you cross the bid/ask. */
export function FillLine({ f, midMaxLoss }: { f: Fill | null | undefined; midMaxLoss?: number | null }) {
  if (!f) return null;
  if (f.cost == null) return <div className="muted" style={{ fontSize: 12 }} title={FILL_TIP}>At bid/ask: missing, {f.why ?? "no quotes"}</div>;
  const parts = [
    `${f.cost < 0 ? "credit" : "debit"} ${usd(Math.abs(f.cost))}`,
    f.max_loss != null ? `max loss ${usd(f.max_loss)}${midMaxLoss != null ? ` (mid ${usd(midMaxLoss)})` : ""}` : null,
    f.max_profit != null ? `max profit ${usd(f.max_profit)}` : null,
    f.exp_pnl != null ? `expected P&L ${usd(f.exp_pnl)}` : null,
    f.breakevens?.length ? `breakeven ${f.breakevens.map((b) => b.toLocaleString("en-US", { maximumFractionDigits: b < 1000 ? 2 : 0 })).join(" / ")}` : null,
  ].filter(Boolean).join(" · ");
  return <div style={{ fontSize: 12 }} title={FILL_TIP}><b>At bid/ask</b> {(f.slip ?? 0) >= 1 ? <span className="wa">{usd(f.slip ?? 0)} worse than mid</span> : <span>same as mid</span>} <span className="muted">· {parts}</span></div>;
}
