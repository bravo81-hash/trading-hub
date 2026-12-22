// When were these figures read? The PC's copy can be minutes old and still hold positions from yesterday: after a restart
// with TWS closed the hub sends its last good reading (phone/service.py keep_last). Every screen that shows positions,
// P&L or Greeks says so under the top bar. Plain logic, tested in tests/asof.test.ts.
import type { J } from "./data";

export const SCREEN_VIEWS: Record<string, string[]> = {
  today: ["pnl", "risk", "risk/trades", "risk/plans", "risk/capital", "stocks/held-plans"],
  book: ["risk", "risk/trades", "risk/plans", "risk/book", "risk/book?days=7", "stocks/held-plans"],
  plan: ["risk", "risk/book"],
  desk: ["desk/live-positions"],
};
const LAG_MIN = 90;   // the hub reads TWS every few minutes: a reading this much older than the copy isn't current

export type AsOf = { at: string | null; kept: boolean; why: string | null; lost: string[] };

/** What the strip under the top bar has to say, or null when everything on this screen was read with the copy. */
export function asOf(d: J, screen: string): AsOf | null {
  const views = SCREEN_VIEWS[screen] ?? [];
  if (!d || !views.length) return null;
  const kept = views.filter((v) => (d.kept?.views ?? []).includes(v));
  const lost = views.filter((v) => typeof d.missing?.[v] === "string");
  const times = views.map((v) => d.read_at?.[v] ?? (kept.includes(v) ? d.kept?.at : null)).filter((t): t is string => !!t && !Number.isNaN(Date.parse(t)));
  const at = times.length ? times.reduce((a, b) => (Date.parse(b) < Date.parse(a) ? b : a)) : null;
  const late = at != null && Date.parse(d.built) - Date.parse(at) > LAG_MIN * 60_000;
  if (!kept.length && !late && !lost.length) return null;
  const why = kept.map((v) => d.kept?.why?.[v]).find(Boolean) ?? lost.map((v) => d.missing[v]).find(Boolean) ?? null;
  return { at: kept.length || late ? at : null, kept: kept.length > 0, why, lost };
}
