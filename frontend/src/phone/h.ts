import type { J } from "./data";
export const isNum = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);
export const sum = (xs: unknown[]) => { const v = xs.filter(isNum); return v.length ? v.reduce((a, b) => a + b, 0) : null; };
export const arr = (x: unknown): J[] => (Array.isArray(x) ? x : []);
export const obj = (x: unknown): J => (x && typeof x === "object" && !Array.isArray(x) ? x : {});

/** "3 min ago", "7 h ago", "2 days ago". */
export function ago(iso?: string | null): string {
  if (!iso) return "never";
  const m = (Date.now() - new Date(iso).getTime()) / 60000;
  if (!Number.isFinite(m)) return "unknown";
  if (m < 1.5) return "just now";
  if (m < 90) return `${Math.round(m)} min ago`;
  if (m < 60 * 36) return `${Math.round(m / 60)} h ago`;
  return `${Math.round(m / 1440)} days ago`;
}
export const ageMin = (iso?: string | null) => (iso ? (Date.now() - new Date(iso).getTime()) / 60000 : Infinity);

const mel = (d: Date, o: Intl.DateTimeFormatOptions) => d.toLocaleString("en-AU", { ...o, timeZone: "Australia/Melbourne" });
const et = (d: Date, o: Intl.DateTimeFormatOptions) => d.toLocaleString("en-US", { ...o, timeZone: "America/New_York" });
/** "Tue 22 Dec · 08:30 ET · 00:30 Melb" */
export function when(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  const day = d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "America/New_York" }).replace(",", "");
  return `${day} · ${et(d, { hour: "2-digit", minute: "2-digit", hour12: false })} ET · ${mel(d, { hour: "2-digit", minute: "2-digit", hour12: false })} Melb`;
}
export function melbNow(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return mel(d, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
}

/** Strategy · underlying · account from a ONE name like "8 JAN.F49.MGN.RUT - 2 LOTS". */
export function tradeTitle(t: J): string {
  const shape = String(t.whole?.name ?? "Trade");
  return [t.strategy || shape[0].toUpperCase() + shape.slice(1), t.underlying, t.account].filter(Boolean).join(" · ");
}
export function lots(name?: string): string | null {
  const m = /(\d+)\s*LOTS?/i.exec(name || "");
  return m ? `${m[1]} lot${m[1] === "1" ? "" : "s"}` : null;
}
export const short = (s: string | null | undefined, n: number) => (!s ? "" : s.length > n ? s.slice(0, n - 1) + "…" : s);
