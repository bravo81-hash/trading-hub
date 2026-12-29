// How well he closes (I10, 27 Dec 2026): the sums behind the page, shared by the PC and the phone. No React here, so `npm test` runs it.
export type Closed = { key: string; name: string; ticker: string; account: string; strategy: string; from: string | null; to: string | null; expiries: string[]; pnl: number | null;
  max: number | null; approx: boolean; kept: number | null; life: number | null; days: number | null; used: number | null; stay: number | null; stay_approx: boolean; expired: boolean; why: string | null; stay_why: string | null };
export type Closing = { status: "ok" | "missing"; why?: string; demo: boolean; as_of: string; file: string | null; trades: Closed[] };

const sum = (xs: number[]) => xs.reduce((s, x) => s + x, 0);
export function median(xs: number[]): number | null {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b), m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}
export const measured = (rows: Closed[]) => rows.filter((r) => r.kept != null && r.used != null);

/** Bars of how much of the maximum was kept: under −100%, then steps of 25%, then 75% and more. */
export const EDGES = [-1, -0.75, -0.5, -0.25, 0, 0.25, 0.5, 0.75];
export const BIN = ["under −100%", "−100 to −75%", "−75 to −50%", "−50 to −25%", "−25 to 0%", "0 to 25%", "25 to 50%", "50 to 75%", "75% and more"];
export function bins(rows: Closed[]): number[] {
  const out = BIN.map(() => 0);
  for (const r of measured(rows)) out[EDGES.filter((e) => r.kept! >= e).length]++;
  return out;
}

export type Side = { n: number; won: number | null; avg: number | null; kept: number | null; days: number | null; perDay: number | null };
export function side(rows: Closed[]): Side {
  const p = rows.filter((r) => r.pnl != null), win = p.filter((r) => r.pnl! > 0), d = p.filter((r) => r.days != null), total = sum(p.map((r) => r.pnl!)), days = sum(d.map((r) => Math.max(1, r.days!)));
  return { n: p.length, won: p.length ? win.length / p.length : null, avg: p.length ? total / p.length : null, kept: median(measured(win).map((r) => r.kept!)), days: median(d.map((r) => r.days!)), perDay: days ? sum(d.map((r) => r.pnl!)) / days : null };
}

/** How often shuffling the trades between the two groups gives a difference this big: a small number means plain luck seldom does it. It doesn't say why. Same answer every time. */
export function chance(a: number[], b: number[], rounds = 2000): number | null {
  if (a.length < 2 || b.length < 2) return null;
  const all = [...a, ...b], mean = (xs: number[]) => sum(xs) / xs.length, real = Math.abs(mean(a) - mean(b)), whole = sum(all);
  let seed = 7, hits = 0;
  const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
  for (let k = 0; k < rounds; k++) {
    let s = 0;
    for (let i = 0; i < a.length; i++) { const j = i + Math.floor(rnd() * (all.length - i)), x = all[j]; all[j] = all[i]; all[i] = x; s += x; }
    if (Math.abs(s / a.length - (whole - s) / b.length) >= real - 1e-12) hits++;
  }
  return (hits + 1) / (rounds + 1);
}

export const FEW = 8, ENOUGH = 15;
export type Verdict = "few" | "weak" | "strong";
export type Compare = { early: Side; late: Side; p: number | null; verdict: Verdict };
/** Closed before this share of the time to expiry was gone, against held longer. Compared on the share of the maximum, so size doesn't decide. */
export function compare(rows: Closed[], cut: number): Compare {
  const m = measured(rows), a = m.filter((r) => r.used! < cut), b = m.filter((r) => r.used! >= cut), p = chance(a.map((r) => r.kept!), b.map((r) => r.kept!)), least = Math.min(a.length, b.length);
  return { early: side(a), late: side(b), p, verdict: least < FEW ? "few" : least >= ENOUGH && p != null && p < 0.05 ? "strong" : "weak" };
}

export type Stay = { n: number; made: number; stay: number; better: number; approx: number; line: { d: string; name: string; made: number; stay: number }[] };
/** What closing did against holding the last legs to their expiry: trade by trade, added up in the order he closed them. */
export function staying(rows: Closed[]): Stay {
  const r = rows.filter((x) => x.stay != null && x.pnl != null && x.to).sort((a, b) => a.to!.localeCompare(b.to!));
  let made = 0, stay = 0;
  const line = r.map((x) => ({ d: x.to!, name: x.name, made: (made += x.pnl!), stay: (stay += x.stay!) }));
  return { n: r.length, made, stay, better: r.filter((x) => x.pnl! > x.stay!).length, approx: r.filter((x) => x.stay_approx).length, line };
}

export type Kind = { name: string; n: number; kept: number | null; won: number; gain: number | null };
/** Per strategy: the middle share of the maximum, and what closing made over holding on. The most traded first. */
export function byStrategy(rows: Closed[], most = 99): Kind[] {
  return [...new Set(rows.map((r) => r.strategy))].map((name) => { const m = rows.filter((r) => r.strategy === name && r.pnl != null), s = staying(m);
    return { name, n: m.length, kept: median(measured(m).map((r) => r.kept!)), won: m.filter((r) => r.pnl! > 0).length / Math.max(1, m.length), gain: s.n ? s.made - s.stay : null }; })
    .filter((k) => k.n).sort((a, b) => b.n - a.n).slice(0, most);
}

export const share = (v: number | null | undefined) => (v == null ? null : `${v < 0 ? "−" : ""}${Math.abs(Math.round(100 * v))}%`);
/** The one line that matters. */
export function headline(rows: Closed[], money: (v: number) => string): string {
  const s = staying(rows), g = s.made - s.stay, m = median(measured(rows).map((r) => r.kept!));
  if (!rows.length) return "No closed trades here.";
  const a = m == null ? "" : m <= 0 ? "The middle trade kept none of the most it could have made." : `Half the trades kept at least ${share(m)} of the most they could have made.`;
  const b = s.n < FEW ? "" : ` Closing ${s.n} trades before expiry made ${money(Math.abs(g))} ${g >= 0 ? "more" : "less"} than holding them to the end would have.`;
  return (a + b).trim() || "Too little is known about these trades to measure.";
}
