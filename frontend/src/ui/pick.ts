// Sorting and filtering the trades he holds (24 Dec 2026: "for trades I hold, I need sorting, filter by name/ticker,
// expiry"). The plain rules behind the column headers and the filter bar. No React here, so `npm test` runs it.

export type SortVal = string | number | null | undefined;
export type Sort = { key: string; desc: boolean } | null;

const blank = (v: SortVal) => v == null || v === "" || (typeof v === "number" && !Number.isFinite(v));

/** Rows by one column. A missing value always goes last, whichever way it is sorted: it is not the smallest. */
export function sortRows<R>(rows: R[], val: (r: R) => SortVal, desc: boolean): R[] {
  return rows.map((r, i) => ({ r, i, v: val(r) })).sort((a, b) => {
    if (blank(a.v) || blank(b.v)) return Number(blank(a.v)) - Number(blank(b.v)) || a.i - b.i;
    const d = typeof a.v === "number" && typeof b.v === "number" ? a.v - b.v : String(a.v).localeCompare(String(b.v), "en", { numeric: true });
    return (desc ? -d : d) || a.i - b.i;
  }).map((x) => x.r);
}

/** What a click on a header does: this column up, then down, then the page's own order again. */
export const nextSort = (s: Sort, key: string): Sort => (s?.key !== key ? { key, desc: false } : s.desc ? null : { key, desc: true });

/** What the filter bar needs to know about a trade. Expiries are ISO dates, every one of its legs. */
export type Held = { name: string; ticker: string; strategy?: string | null; expiries: string[] };
/** `exp`: "" any, "d7" a leg expires within 7 days, or one ISO date. */
export type Pick = { text: string; exp: string; strategy: string };
export const NO_PICK: Pick = { text: "", exp: "", strategy: "" };
export const picked = (p: Pick) => !!(p.text.trim() || p.exp || p.strategy);

const iso = (e: string) => { const d = e.replace(/-/g, "").slice(0, 8); return `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6)}`; };
export const daysTo = (e: string, today: string) => Math.round((Date.parse(iso(e)) - Date.parse(today)) / 86_400_000);

/** Every word typed has to be in the ticker or the name; "panw dis" with a comma or "or" means either. */
export function matches(h: Held, p: Pick, today: string): boolean {
  const hay = `${h.ticker} ${h.name}`.toLowerCase();
  const any = p.text.toLowerCase().split(/\s*,\s*|\s+or\s+/).map((s) => s.trim()).filter(Boolean);
  if (any.length && !any.some((s) => s.split(/\s+/).every((w) => hay.includes(w)))) return false;
  if (p.strategy && (h.strategy || "no strategy") !== p.strategy) return false;
  if (!p.exp) return true;
  const es = h.expiries.map(iso);
  return /^d\d+$/.test(p.exp) ? es.some((e) => { const d = daysTo(e, today); return d >= 0 && d <= Number(p.exp.slice(1)); }) : es.includes(p.exp);
}

/** The expiry and strategy menus: only what is held, each with how many trades it holds. */
export function choices(rows: Held[]): { expiries: { id: string; n: number }[]; strategies: { id: string; n: number }[] } {
  const count = (xs: string[]) => [...xs.reduce((m, x) => m.set(x, (m.get(x) ?? 0) + 1), new Map<string, number>())].sort((a, b) => a[0].localeCompare(b[0])).map(([id, n]) => ({ id, n }));
  return { expiries: count(rows.flatMap((r) => [...new Set(r.expiries.map(iso))])), strategies: count(rows.map((r) => r.strategy || "no strategy")) };
}

export const usToday = () => new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" });
