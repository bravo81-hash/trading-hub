// How old the stock scan is, for both layouts and the phone. No React here, so `npm test` can run what uses it.
import { closeNote, num } from "../../ui/fmt.ts";
import { dayWord, etDay, readAt } from "../../shell/line.ts";
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
/** When the ideas were built, New York time, and why that is too old when it is. In market hours they must hold today's forming bar (11 Dec 2026). */
export function builtWords(d: J): { when: string | null; why: string | null } {
  const t = d.built_at ? new Date(d.built_at) : null, bar = d.last_bar ? String(d.last_bar).slice(5, 10) : null;
  return {
    when: t ? t.toLocaleString("en-GB", { timeZone: "America/New_York", weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) + " ET" : null,
    why: !d.stale ? null : d.restored ? "kept from before the hub restart" : d.today_missing ? `no bar for today: newest candle ${bar}. The hub re-runs Find ideas in the session`
      : d.sessions_behind ? `newest candle ${bar}, ${d.sessions_behind} session${d.sessions_behind === 1 ? "" : "s"} behind` : `older than the last session (${d.last_session})`,
  };
}
/** "121 of 502 charts are old", or null. The scan's own age is its newest candle's, so names whose download failed don't show in it (BUG-214). */
export const chartsOld = (d: J): string | null => (d?.charts_old?.n ? `${d.charts_old.n} of ${d.charts_old.of} charts are old` : null);
/** The one price of a stock idea and when it is from (BUG-213): the stock as its options were read, else the chart's last close. `wa`: worth a second look. */
export function ideaPrice(r: J, now: number): { px: string | null; when: string; wa: boolean; chart: string | null } {
  const today = etDay(now);
  if (r.spot_at && r.spot != null) return { px: num(r.spot, 2), when: `on ${readAt(r.spot_at, now)}`, wa: false, chart: r.chart_to ? `chart only to ${dayWord(r.chart_to, today)}` : null };
  const day = r.date ? dayWord(String(r.date).slice(0, 10), today) : null, note = closeNote(r.close_kind);
  return { px: num(r.close, 2), when: r.close_kind === "forming" ? note : `${day ?? "day not known"}${note ? `, ${note}` : day ? " close" : ""}`, wa: !!note && r.close_kind !== "forming", chart: null };
}
