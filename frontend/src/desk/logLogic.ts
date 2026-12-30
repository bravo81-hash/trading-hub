// The plain rules of the new layout's Log (C36): four pages in place of the nineteen it had, the closed trades with what each kept and taught, what the
// tests said, and what ONE still has to learn from IBKR. The PC and the phone share it. No React here: tests/logPages.test.ts runs it.
import { num, pct, pnl0 } from "../ui/fmt.ts";   // the extensions let `npm test` run this file as it is
import type { Cal } from "../ui/pnlcal.ts";
import { FEW, measured, median, share, staying, type Closed } from "../tabs/story/closeSum.ts";
import { pageAt, type PageOf } from "./bookLogic.ts";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
export type LogId = "pnl" | "lessons" | "tests" | "one";
export const LOG: PageOf<LogId>[] = [
  { id: "pnl", label: "P&L", say: "Every day green or red, what made it, and your account value.", at: "risk/history", more: [{ at: "risk/history?v=full", label: "Weekly, monthly and statements" }] },
  { id: "lessons", label: "Lessons", say: "Your closed trades: what each made, how much of the most it kept, and what it taught you.", at: "review/journal",
    more: [{ at: "review/journal?v=full", label: "Journal" }, { at: "review/replay", label: "Trade replay" }, { at: "review/why", label: "Why it won or lost" }, { at: "review/closing", label: "How you close" }, { at: "review/track", label: "Track records" }, { at: "review/signals", label: "Signal log" }, { at: "review/scoreboard", label: "Scoreboard" }, { at: "review/quiz", label: "Quiz me" }] },
  { id: "tests", label: "Tests", say: "What has been tested on past data, and what it said.", at: "review/evidence",
    more: [{ at: "review/evidence?v=full", label: "Market at entry" }, { at: "review/backtest", label: "Backtest" }, { at: "stocks/evidence", label: "Stock setups" }, { at: "review/learn", label: "Patterns" }] },
  { id: "one", label: "ONE check", say: "Where ONE and IBKR disagree. IBKR is right.", at: "positions/recon",
    more: [{ at: "positions/recon?v=full", label: "Every leg" }, { at: "positions/held", label: "By ticker" }, { at: "positions/changes", label: "Changes today" }, { at: "positions/import", label: "Import file" }, { at: "positions/naming", label: "Names" }, { at: "positions/cost", label: "Cost basis" }, { at: "positions/legs", label: "IBKR legs" }] },
];
export const logAt = (at: string, v?: string) => pageAt(LOG, at, v);
export const isLogPage = (at: string, v?: string): boolean => { const x = logAt(at, v); return !!x && !x.more; };

const fin = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);

export type Lesson = { key: string; ticker: string; rest: string; account: string | null; closed: string | null; days: number | null; pnl: number | null; /** Share of the most it could have made. */ kept: number | null; approx: boolean; keptWhy: string;
  decision: string | null; owed: string[]; review: J | null; lesson: string | null; followed: boolean | null };
const BROKE: Record<string, string> = { stop: "it lost more than its stop allowed", size: "it lost far more than your average losing trade" };
/** The closed trades, newest first. The journal has the trades and lessons, `closing` how much each kept: joined by ONE's own key. */
export function lessons(p: J, closing: Closed[], account: string): Lesson[] {
  const j = p?.journal, book = new Map<string, J>(((j?.book ?? []) as J[]).flatMap((b) => ((b.keys ?? [b.key]) as string[]).map((k) => [k, b] as [string, J]))), kept = new Map(closing.map((c) => [c.key, c])), said = new Map<string, J>(((j?.manual?.journal_reviews ?? []) as J[]).map((r) => [r.decision, r])), due = new Map<string, J>(((p?.due?.due ?? []) as J[]).map((d) => [d.decision, d]));
  return ((j?.trades ?? []) as J[]).filter((t) => t.close).map((t): Lesson => {
    const b = book.get(t.key), c = kept.get(t.key), r = b ? said.get(b.decision) ?? null : null, name = String(t.name ?? "");
    return { key: t.key, ticker: t.ticker ?? "", rest: name.startsWith(`${t.ticker} `) ? name.slice(t.ticker.length + 1) : name, account: c?.account ?? b?.acct ?? null, closed: t.exit_us ?? null, days: fin(t.dit) ? Math.round(t.dit) : null, pnl: fin(t.pnl) ? t.pnl : null,
      kept: c?.kept ?? null, approx: !!c?.approx, keptWhy: c?.why ?? "it can't be measured", decision: b?.decision ?? null, owed: b && due.has(b.decision) ? ((due.get(b.decision).why ?? []) as string[]).map((w) => BROKE[w] ?? w) : [], review: r, lesson: r ? r.lesson || r.cause || null : null, followed: b?.followed ?? null };
  }).filter((x) => account === "All" || x.account === account).sort((a, b) => (b.closed ?? "").localeCompare(a.closed ?? "") || a.key.localeCompare(b.key));
}

export type Said = { k: string; v: string | null; tone?: "up" | "dn" | "wa"; why?: string; tip?: string };
/** What his own trades say, over the rows shown. Under eight trades a comparison is not made. */
export function saying(rows: Lesson[], closing: Closed[]): Said[] {
  const paid = rows.filter((r) => r.pnl != null), won = paid.filter((r) => r.pnl! > 0).length, total = paid.reduce((s, r) => s + r.pnl!, 0), judged = rows.filter((r) => r.followed != null), broke = judged.filter((r) => !r.followed), cost = broke.filter((r) => r.pnl != null).reduce((s, r) => s + r.pnl!, 0);
  const keys = new Set(rows.map((r) => r.key)), mine = closing.filter((c) => keys.has(c.key)), m = median(measured(mine).map((c) => c.kept!)), s = staying(mine), tone = (v: number) => (v > 0 ? "up" : v < 0 ? "dn" : undefined);
  return [
    { k: "Made in all", v: paid.length ? pnl0(total) : null, tone: tone(total), why: "no closed trades" },
    { k: "Won", v: paid.length ? `${won} of ${paid.length}, ${pct((100 * won) / paid.length, false, 0)}` : null, why: "no closed trades" },
    { k: "Followed the plan", v: judged.length ? `${judged.length - broke.length} of ${judged.length}` : null, why: "no rule was live yet on these trades", tip: "Of the trades where at least one rule was live on the day you opened them" },
    ...(broke.length ? [{ k: `Made by the other ${broke.length}`, v: pnl0(cost), tone: tone(cost) } as Said] : []),
    { k: "Kept, the middle trade", v: share(m), why: "no trade can be measured", tip: "The result over the most the trade could have made at its best price on expiry. A tent is meant to be closed far below its peak" },
    { k: "Closing against holding on", v: s.n >= FEW ? pnl0(s.made - s.stay) : null, tone: tone(s.made - s.stay), why: `needs ${FEW} trades with one expiry that has passed, it has ${s.n}`, tip: "What you got, less what the last legs settled at on their expiry" },
  ];
}

export type Test = { id: string; name: string; on: string; tone: "g" | "a" | "r" | "n"; verdict: string; edge: string; how: string; say: string; at: string };
/** What was tested: the trades in use first, by how they stand, then those tested and left out. */
export function tested(s: J): Test[] {
  const rank = { g: 0, a: 1, n: 2, r: 3 } as Record<string, number>;
  const use = ((s?.rows ?? []) as J[]).map((r): Test => ({ id: r.id, name: r.name, on: r.group === "index" ? "Index" : "Stocks", tone: r.tone ?? "n", verdict: r.status_label ?? "Not judged", edge: r.edge?.label ?? "", how: r.edge?.how ?? "", say: r.say ?? "", at: "strategy/how" })).sort((a, b) => (rank[a.tone] ?? 2) - (rank[b.tone] ?? 2));
  return [...use, ...((s?.not_used ?? []) as J[]).map((r): Test => ({ id: `no:${r.name}`, name: r.name, on: "Not used", tone: r.result === "lost" ? "r" : "n", verdict: r.label ?? "Not used", edge: r.number ?? "", how: r.why ?? "", say: r.say ?? "", at: "strategy/out" }))];
}

export type Diff = { id: string; account: string; name: string; ibkr: string; one: string; todo: string; tone: "wa" | "muted" };
const lots = (q: number | null | undefined, px: number | null | undefined) => (fin(q) && q ? `${num(q, 0, true)}${fin(px) ? ` at ${num(px, 2)}` : ""}` : "none");
/** Everything ONE and IBKR disagree about, each with what to do in ONE. IBKR is right, so nothing is ever to be done there. */
export function differences(r: J, account: string): Diff[] | null {
  const recon = r?.recon; if (!recon) return null;
  const mine = (a: string | null | undefined) => account === "All" || a === account;
  const legs = Object.entries(recon.accounts as Record<string, J[]>).filter(([a]) => mine(a)).flatMap(([a, fs]) => fs.filter((f) => f.actionable && !f.acknowledged && !f.expected).map((f): Diff => ({ id: `${a}|${f.label}|${f.status}`, account: a, name: f.label, ibkr: lots(f.ibkr_qty, f.ibkr_px), one: lots(f.one_qty, f.one_px), tone: "wa",
    todo: f.status === "ONE_ONLY" ? "Close it in ONE" : f.status === "IBKR_ONLY" ? "Add it to ONE" : f.status === "QTY_MISMATCH" ? `Make it ${num(f.ibkr_qty, 0, true)} in ONE` : f.status === "PRICE_DRIFT" ? `Set the price to ${num(f.ibkr_px, 2)}` : "Look at it" })));
  const ended = ((recon.unsettled_trades ?? []) as J[]).filter((t) => mine(t.ibkr_account)).map((t): Diff => ({ id: `u${t.account}${t.trade_id}`, account: t.ibkr_account ?? t.account, name: t.trade_name, ibkr: "expired", one: "still open", todo: fin(t.pnl_settled) ? `Settle it, ${pnl0(t.pnl_settled)}` : "Settle it, price not known yet", tone: "wa" }));
  const ghosts = ((recon.ghost_trades ?? []) as J[]).filter((t) => mine(t.ibkr_account)).map((t): Diff => ({ id: `g${t.account}${t.trade_id}`, account: t.ibkr_account ?? t.account, name: t.trade_name, ibkr: "none", one: "open, no legs", todo: "Build it again in ONE, delete this one", tone: "wa" }));
  return [...ended, ...ghosts, ...legs];
}

/** What a month's result came from, by ticker, over the days the hub kept it. */
export function monthMoved(c: Cal, accounts: string[], key: string): { rows: { s: string; p: number }[]; days: number; of: number } {
  const by = new Map<string, number>(), days = c.days.filter((d) => d.d.startsWith(key) && accounts.some((a) => fin(d.a[a]?.p)));
  const full = days.filter((d) => accounts.every((a) => !fin(d.a[a]?.p) || d.t?.[a]?.every(([, v]) => v != null)));
  for (const d of full) for (const a of accounts) for (const [s, v] of d.t?.[a] ?? []) by.set(s, (by.get(s) ?? 0) + v!);
  return { rows: [...by].map(([s, p]) => ({ s, p })).filter((r) => Math.abs(r.p) >= 0.5).sort((a, b) => b.p - a.p), days: full.length, of: days.length };
}
