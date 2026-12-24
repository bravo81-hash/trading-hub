// What the phone's Today lists: the trades whose plan says act, the ones he flagged, then the held stocks to look at.
// The same rule as the PC's Today (tabs/today/list.ts): plan priority 1 or 2 is due, the rest is a hold. Plain logic.
import type { J, Note } from "./data";
import { dipAt, dipLine, dipPill, dipsDue, type Dips } from "../tabs/stocks/dipwords.ts";
import { firedNow } from "./asof.ts";   // the extension lets `npm test` run this file as it is

const arr = (x: unknown): J[] => (Array.isArray(x) ? x : []);
export type Todo = { id: string; kind: "trade" | "stock" | "dip"; label: string; why: string; tone: "act" | "review" | "ok" | "warn" | "n"; pnl: number | null; flagged: boolean; ref: J };

export const due = (t: J) => !!t.plan?.label && (t.plan.pri ?? (t.plan.act === "hold" ? 9 : 2)) <= 2;

/** Everything flagged and not dealt with yet: still on the phone, on its way, or open on the PC. */
export function flags(d: J, queued: Note[], sent: Note[]): Set<string> {
  const pc = new Map(arr(d?.inbox).map((n) => [n.id, n]));
  const open = [...queued, ...sent.filter((n) => !pc.has(n.id)), ...arr(d?.inbox).filter((n) => !n.done_at)];
  return new Set(open.filter((n) => n.kind === "flag" && n.ref).map((n) => String(n.ref)));
}

export function todo(d: J, flagged: Set<string>, at = Date.now()): Todo[] {
  const trades = arr(d?.trades).filter((t) => due(t) || flagged.has(t.id))
    .sort((a, b) => Number(due(b)) - Number(due(a)) || (a.plan?.pri ?? 9) - (b.plan?.pri ?? 9))
    .map((t): Todo => ({ id: t.id, kind: "trade", label: t.plan?.label ?? "No plan", why: t.plan?.why ?? "", tone: due(t) ? "act" : "n", pnl: t.pnl_now ?? null, flagged: flagged.has(t.id), ref: t }));
  const fired = (r: J) => arr(r.trades).some((t) => t.state === "fired");
  // a rule that fired on prices that are old by now stays on the list, and says so
  const now = (r: J) => arr(r.trades).some((t) => firedNow(t, d.stocks?.marks_at, d, at));
  const rank = (r: J) => (r.status === "act" || now(r) ? 0 : 1);
  const stocks = arr(d?.stocks?.held).filter((r) => r.status === "act" || r.status === "review" || fired(r) || flagged.has(r.ticker)).sort((a, b) => rank(a) - rank(b))
    .map((r): Todo => ({ id: r.ticker, kind: "stock", label: r.status === "hold" && fired(r) ? (now(r) ? "Rule fired" : "Fired on old prices") : r.label ?? r.status, why: r.why && r.why.replace(/\.$/, "") !== r.label ? r.why : (r.structures ?? []).join(", "), tone: rank(r) ? "review" : "act", pnl: null, flagged: flagged.has(r.ticker), ref: r }));
  // an index dip to buy or sell at the next US open: gone from the list once that open has passed, however old the copy is
  const dips = dipsDue({ dips: { rows: arr(d?.dips?.rows).map((r) => dipAt(r, at)) } as unknown as Dips })
    .map((r): Todo => ({ id: r.ticker, kind: "dip", label: dipPill(r).text, why: dipLine(r), tone: r.action === "sell" ? "warn" : "ok", pnl: null, flagged: false, ref: r }));
  return [...trades, ...dips, ...stocks];
}
