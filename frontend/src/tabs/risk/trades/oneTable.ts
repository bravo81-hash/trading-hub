// The Greeks as OptionNet Explorer shows them under its risk graph (C26, 28 Dec 2026, Bhavik: "give me an option to have it like how
// optionnet explorer (ONE) shows"): a row for the P&L and each Greek, a number and a bar for every column of prices. The sums; no React here.
import { atPrice, greekOf, idsOf, lineKey, type GreekId, type GreekLine, type LineKey, type Show } from "./greeks.ts";

/** The narrowest a column gets, in pixels: "−1,748" still fits. */
export const COL = 46, COL_PHONE = 40;
export type OneRow = { id: "pnl" | GreekId; label: string; levels: number[]; ys: number[]; line?: LineKey };

/** The P&L first, then the Greeks he picked. A row whose line the hub didn't send is left out, never drawn as nothing. */
export function rowsOf(show: Show, weighted: boolean, pnl: { levels: number[]; ys: number[] }, greeks: { levels: number[]; line: Partial<GreekLine> } | null): OneRow[] {
  return [{ id: "pnl", label: "P&L", ...pnl }, ...idsOf(show).flatMap((id): OneRow[] => {
    const line = lineKey(id, weighted), ys = greeks?.line[line];
    return ys?.length ? [{ id, line, label: `${line !== id ? "W " : ""}${line !== id ? greekOf(id).label.toLowerCase() : greekOf(id).label}`, levels: greeks!.levels, ys }] : [];
  })];
}

/** A row's figure in each column, null where its line doesn't reach, and the biggest of them on screen: the full height of a bar. */
export function cells(r: OneRow, at: number[]): { vs: (number | null)[]; top: number } {
  const vs = at.map((x) => atPrice(r.levels, r.ys, x));
  return { vs, top: Math.max(0, ...vs.map((v) => Math.abs(v ?? 0))) };
}

/** As ONE writes them: whole dollars, and a Greek with two decimals; gamma on an index is far below that and gets up to four. */
export function cellText(id: OneRow["id"], v: number): string {
  const a = Math.abs(v), d = id === "pnl" || a >= 999.5 ? 0 : a >= 99.95 ? 1 : a >= 0.095 ? 2 : a >= 0.0095 ? 3 : 4;
  if (Number(a.toFixed(d)) === 0) return "0";
  return `${v < 0 ? "−" : ""}${a.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d })}`;
}
