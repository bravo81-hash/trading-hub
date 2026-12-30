// How old the stock scan is, for both layouts and the phone. No React here, so `npm test` can run what uses it.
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
