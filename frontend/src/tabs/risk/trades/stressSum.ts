// The stress grid's adding up (24 Dec 2026): cells of the trades in view, their share of the account, and who makes a cell. No React here.
export type StressTrade = { id: string; name: string; account: string; underlying: string; strategy: string | null; beta: number; soft?: string | null; cells: number[][] };
/** A row of the grid. The first two go with the move: `pts` is their volatility change at each move, in points of 30-day volatility. */
export type VolRow = { key: "usual" | "crash" | "iv"; pts?: number[]; iv?: number };
export type StressResp = { status: "ok" | "missing"; why?: string; moves: number[]; rows: VolRow[]; measured_to: number; navs: Record<string, number>; trades: StressTrade[]; skipped: { id: string; name: string; account: string; why: string }[]; beta_guessed: string[] };
export type PastRow = { date: string; label: string | null; move: number; vix: [number, number]; pnl: number; by: { id: string; name: string; pnl: number }[] };
export type PastResp = { status: "ok" | "missing"; why?: string; span: "day" | "week"; n: number; from: string; to: string; n_trades: number; worst: PastRow[]; named: PastRow[]; best: PastRow; in20: number; in100: number; tail: number; lost: number; median: number;
  hist: { edges: number[]; count: number[] }; cloud: [number, number, string][]; nav: number | null; skipped: { name: string; why: string }[]; beta_guessed: string[]; crash: { in20: number; in100: number; tail: number; worst: number; worst_day: string }; soft?: { id: string; name: string; account: string; soft: string }[] };

/** One table for the trades in view: [volatility][move] in US$. */
export const total = (trades: StressTrade[], rows: number, cols: number): number[][] =>
  Array.from({ length: rows }, (_, i) => Array.from({ length: cols }, (_, j) => trades.reduce((s, t) => s + t.cells[i][j], 0)));

/** The size of the accounts in view, or null when one of them isn't known: a share of part of the money would look better than it is. */
export function navOf(navs: Record<string, number>, accounts: string[]): number | null {
  const seen = [...new Set(accounts)];
  return seen.length && seen.every((a) => navs[a] > 0) ? seen.reduce((s, a) => s + navs[a], 0) : null;
}

/** The trades that make a cell, biggest effect first. */
export const makers = (trades: StressTrade[], i: number, j: number, n = 8) =>
  trades.map((t) => ({ t, v: t.cells[i][j] })).filter((x) => Math.abs(x.v) >= 1).sort((a, b) => Math.abs(b.v) - Math.abs(a.v)).slice(0, n);

export const signed = (v: number, unit = "") => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v)}${unit}`;

export const USUAL = 0, CRASH = 1;
/** The volatility change of a row at one move, in points of 30-day volatility. */
export const ptsAt = (r: VolRow, j: number) => (r.pts ? r.pts[j] : r.iv ?? 0);
export const rowName = (r: VolRow) => (r.key === "usual" ? "As measured" : r.key === "crash" ? "Crash" : r.iv ? `${signed(r.iv)} pts` : "unchanged");
export const volWords = (r: VolRow, j: number) => { const p = ptsAt(r, j); return p ? `volatility ${signed(p)}` : "volatility unchanged"; };
