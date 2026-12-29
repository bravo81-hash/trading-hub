// All number, date and time formatting goes through here (style checklist item 4).
// Every function returns null for missing input; render it with <Missing/>, never as 0.

export type Maybe<T> = T | null | undefined;
const MINUS = "−";
const ok = (x: Maybe<number>): x is number => typeof x === "number" && Number.isFinite(x);

/** $12,345 (no cents at or above $1,000), $512.40 below. */
export function money(x: Maybe<number>): string | null {
  if (!ok(x)) return null;
  const a = Math.abs(x);
  const s = a >= 1000 ? Math.round(a).toLocaleString("en-US") : a.toFixed(2);
  return (x < 0 ? MINUS : "") + "$" + s;
}

/** +$1,234 / −$1,234 for P&L. Colour with signClass(). */
export function pnl(x: Maybe<number>): string | null {
  if (!ok(x)) return null;
  const m = money(Math.abs(x))!;
  return x > 0 ? "+" + m : x < 0 ? MINUS + m : m;
}

/** pnl() in whole dollars: a table of outcomes, where cents are noise. */
/** US$ in a few characters: $1.24M, $45k, $3.2k, $180. */
export const usdShort = (v: number) => { const a = Math.abs(v); return `$${a >= 1e6 ? `${(a / 1e6).toFixed(2)}M` : a >= 1000 ? `${(a / 1000).toFixed(a >= 10000 ? 0 : 1)}k` : a.toFixed(0)}`; };

export const pnl0 = (x: Maybe<number>): string | null => (ok(x) ? `${Math.round(x) > 0 ? "+" : Math.round(x) < 0 ? MINUS : ""}$${Math.abs(Math.round(x)).toLocaleString("en-US")}` : null);

/** 6.8% (one decimal). `signed` adds +/−. Input is a percent, not a fraction. */
export function pct(x: Maybe<number>, signed = false, digits = 1): string | null {
  if (!ok(x)) return null;
  const s = Math.abs(x).toFixed(digits) + "%";
  return x < 0 ? MINUS + s : signed && x > 0 ? "+" + s : s;
}

/** Plain number with thousands separators; Greeks use greek(). */
export function num(x: Maybe<number>, digits = 0, signed = false): string | null {
  if (!ok(x)) return null;
  const s = Math.abs(x).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return x < 0 ? MINUS + s : signed && x > 0 ? "+" + s : s;
}

/** Greeks: delta/gamma 2 dp below 10, whole numbers above; theta/vega in $ via pnl(). */
export function greek(x: Maybe<number>): string | null {
  if (!ok(x)) return null;
  return num(x, Math.abs(x) < 10 ? 2 : 0, true);
}

/** What a stock price is when it isn't the day's close (`close_kind` from the hub); "" when it is, or on demo rows. */
export const closeNote = (kind: Maybe<string>): string =>
  ({ early: "before the close", undated: "time unknown", forming: "today, still open" } as Record<string, string>)[kind ?? ""] ?? "";

export function signClass(x: Maybe<number>): string {
  return !ok(x) || x === 0 ? "" : x > 0 ? "up" : "dn";
}

const WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MO = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "Wed 3 Dec" from an ISO date (YYYY-MM-DD, a US trading date). Never shifted by the laptop's zone. */
export function day(iso: Maybe<string>, withYear = false): string | null {
  if (!iso) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return null;
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
  return `${WD[d.getUTCDay()]}\u00a0${d.getUTCDate()}\u00a0${MO[d.getUTCMonth()]}${withYear ? "\u00a0" + m[1] : ""}`;   // never breaks over two lines in a table
}

function hm(d: Date, tz: string): string {
  return d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: tz });
}

/** "14:30 ET", or "14:30 ET · 06:30 MEL" for decision times. */
export function timeET(iso: Maybe<string>, withMelbourne = false): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const et = hm(d, "America/New_York") + " ET";
  return withMelbourne ? `${et} · ${hm(d, "Australia/Melbourne")} MEL` : et;
}

/** "12s", "4m", "2h", "3d" from minutes. */
export function age(minutes: Maybe<number>): string | null {
  if (!ok(minutes)) return null;
  if (minutes < 1) return `${Math.max(1, Math.round(minutes * 60))}s`;
  if (minutes < 60) return `${Math.round(minutes)}m`;
  if (minutes < 60 * 24) return `${Math.round(minutes / 60)}h`;
  return `${Math.round(minutes / 1440)}d`;
}
