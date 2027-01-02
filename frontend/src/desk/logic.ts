// The plain rules of the new layout (C32, 30 Dec 2026, Bhavik: "build it"): which of the five places an address belongs to,
// how Today's list is grouped, what an order costs in words, and what hold, roll and close compare. No React here, so
// `npm test` runs it (tests/desk.test.ts). The jobs themselves come from tabs/today/list.ts: one list, two layouts.
import type { RowId } from "../shell/line";
import { VIEWS } from "../shell/nav.ts";      // the extension lets `npm test` run this file as it is
import type { Item, Section, Tone } from "../tabs/today/list";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
export type Place = "desk" | "book" | "find" | "market" | "log" | "setup";
export const PLACES: { id: Place; label: string; key: string; say: string; at: string }[] = [
  { id: "desk", label: "Desk", key: "t", say: "What needs you now, and every open trade.", at: "today" },
  { id: "book", label: "Book", key: "b", say: "What you hold: risk, limits and what-ifs.", at: "risk/book" },
  { id: "find", label: "Find", key: "i", say: "What you could trade.", at: "stocks/ideas" },
  { id: "market", label: "Market", key: "m", say: "The market behind it.", at: "market/spy" },
  { id: "log", label: "Log", key: "v", say: "What worked: results, lessons, tests and the ONE check.", at: "risk/history" },
];

/** An area of the first layout by its bare name ("#ideas", g then i) is a place here, with its own first page (BUG-216). The first layout opens the
 *  page he left the area on; its Ideas holds the market pages too, so in this one Find would open Market. */
export function homeOf(at: string): string {
  const id = ({ book: "book", ideas: "find", review: "log" } as Record<string, Place>)[at.replace(/^#/, "").split("?")[0].replace(/\/+$/, "")];
  return PLACES.find((p) => p.id === id)?.at ?? at;
}

/** The place an address lights up. Every address of the first layout keeps working: only the frame around it differs. */
export function placeOf(at: string): Place {
  const [tab, sub = ""] = at.split("?")[0].split("/");
  if (tab === "today") return "desk";
  if (tab === "market" || (tab === "stocks" && sub === "macro")) return "market";
  if (tab === "review" || tab === "positions" || (tab === "risk" && sub === "history") || (tab === "stocks" && sub === "evidence")) return "log";
  if (tab === "risk" || (tab === "stocks" && sub === "held")) return "book";
  if (tab === "system" || tab === "kit") return "setup";
  return "find";
}

const all = (...at: string[]): RowId[] => [...new Set(at.flatMap((a) => VIEWS.find((v) => v.at === a)?.needs ?? []))];
/** The pages of this layout that hold more than one of the first one's, and which: what they stand on is all of those together (BUG-222, BUG-228). */
const HOLDS: Record<string, string[]> = {
  "risk/book": ["risk/book", "risk/plans", "risk/today", "risk/limits"], "risk/stress": ["risk/stress", "risk/outcomes"], "risk/limits": ["risk/limits", "risk/budget", "risk/capital"], "risk/hedges": ["risk/hedges", "risk/exposure"],
  "stocks/ideas": ["stocks/ideas", "index/board", "stocks/bounce"], "risk/history": ["risk/history", "risk/today"],
};
/** What the page on screen is built from. The Desk always shows the verdict, the open trades and the new ones, and beside them the day's P&L and the
 *  limits, so it is only "All fresh" when all of those are; the page of a stock adds the options of what he holds. `own`: Book, Find, Market and Log drawn
 *  anew, not an older page. `path`: the address itself, where it is not a menu entry of its own (today/stock). */
export function needsOf(at: string, own: boolean, path = at): RowId[] {
  if (at === "today" || at.startsWith("today/")) return all("today/data", "today/brief", "risk/limits", ...(path.startsWith("today/stock") ? ["stocks/held"] : []));
  if (own && at.startsWith("market/")) return all(...VIEWS.filter((v) => v.at.startsWith("market/")).map((v) => v.at));      // the wall and its list show every tile
  return all(...(own ? HOLDS[at] ?? [at] : [at]));
}

export type Part = "before" | "last" | "after";
/** The part of his day it is. */
export const partOf = (session: string | undefined): Part => (session === "last_hour" ? "last" : session === "post" ? "after" : "before");

export type Row = Item & { tag?: { tone: Tone; text: string }; /** the P&L or where the order stands */ side?: { tone: Tone; text: string }; name: string; rest: string };
export type Group = { id: string; title: string; rows: Row[]; more?: string };

/** "SPX A14 6900" as a bold ticker and the rest; a name without a ticker in front stays whole. */
export function split(label: string): { name: string; rest: string } {
  const m = label.match(/^([A-Z][A-Z.]{0,5})\s+(.+)$/);
  return m ? { name: m[1], rest: m[2] } : { name: label, rest: "" };
}

const row = (i: Item): Row => ({ ...i, ...split(i.label), tag: i.pill, side: i.right });
const first = (s: string) => { const x = s.split(/(?<=[a-z0-9)%])\. /)[0].replace(/\.$/, ""); return x; };

/** Today's jobs as he meets them: is it safe to trade, what to close or roll, what is new, what only wants a look, and what is
 *  already on its way. `done` ones go last and are never counted. */
export function groups(sections: Section[], part: Part): Group[] {
  const [ready, trades, fresh, end] = sections, out: Group[] = [];
  const check = ready.items.find((i) => i.at === "today/check"), data = ready.items.find((i) => i.at === "today/data"), brief = ready.items.find((i) => i.at === "today/brief");
  const old = data && data.state === "todo" && data.right?.text !== "checking";
  const ok: Row | null = check ? { ...row(check), name: "OK to trade?", label: "OK to trade?", rest: "", tag: check.right && /^Manage only/.test(check.right.text) ? { ...check.right, text: "Nothing new" } : check.right?.text === "GO" ? { ...check.right, text: "Yes" } : check.right, side: undefined, why: old ? `${data.right?.text ?? "Some readings"}: refresh first` : check.why } : null;
  if (part === "before" && brief) out.push({ id: "plan", title: "Start here", rows: [{ ...row(brief), name: "Today's plan", label: "Today's plan", rest: "", why: "Your day, and what is close", tag: { tone: brief.state === "done" ? "n" : "b", text: brief.state === "done" ? "Read" : "New" } }] });
  if (ok) out.push({ id: "first", title: "First", rows: [ok] });
  const orders = new Set(["on Stage", "transmit", "working", "part filled", "filled"]);
  const sent = (i: Item) => !!i.right && orders.has(i.right.text);
  const look = (i: Item) => ["Flag", "Note"].includes(i.pill?.text ?? "");
  const turn = trades.items.find((i) => i.at === "today/turn");      // its own line above the trades: it says in which order to go through them (C37)
  if (turn) out.push({ id: "turn", title: "The market", rows: [{ ...row(turn), name: turn.label, rest: "" }] });
  const all = trades.items.filter((i) => i !== turn), due = all.filter((i) => i.state === "todo" && !sent(i) && !look(i)), looks = all.filter((i) => i.state === "todo" && !sent(i) && look(i));
  const calm = all.filter((i) => i.state === "info"), isAlert = (i: Item) => i.pill?.text === "Alert";      // his own condition came true: his to decide, never "only a look" (BUG-222)
  out.push({ id: "due", title: part === "before" ? "Likely to act today" : "Close, roll or decide, urgent first", rows: due.length || looks.length ? due.map((i) => (isAlert(i) ? { ...row(i), name: i.label, rest: "" } : row(i))) : calm.map((i) => ({ ...row(i), name: i.label, rest: "" })) });
  const news = fresh.items.filter((i) => i.state !== "done");
  out.push({ id: "new", title: "New trades that pass", rows: news.map((i) => ({ ...row(i), ...(i.state === "info" ? { name: i.label, rest: "" } : {}), tag: i.pill?.text === "Pass" ? { tone: "b" as Tone, text: "Open" } : i.pill })) });
  if (looks.length) out.push({ id: "look", title: "Only a look", rows: looks.map((i) => ({ ...row(i), tag: { tone: "n" as Tone, text: "Look" }, ...(i.pill?.text === "Note" ? { name: i.label, rest: "" } : {}) })) });
  const way = [...all, ...fresh.items].filter(sent), stuck = end.items.filter((i) => i.state === "todo" && (i.at.startsWith("today/ticket") || i.pill?.text === "Place"));      // "Place": orders he wrote down to put in TWS by hand
  if (way.length || stuck.length) out.push({ id: "way", title: "Orders on their way", rows: [...stuck, ...way].map((i) => (i.pill?.text === "Place" ? { ...row(i), name: i.label, rest: "" } : row(i))) });
  const done = [...all, ...fresh.items].filter((i) => i.state === "done" && !sent(i));
  if (done.length) out.push({ id: "done", title: "Done today", rows: done.map(row) });
  return out.filter((g) => g.rows.length).map((g) => ({ ...g, rows: g.rows.map((r) => ({ ...r, why: first(r.why) })) }));
}

/** After the close: what is left to write down, in the order he does it. */
export function closeRows(x: { record: number | null; files: number; review: number; finished: string | null; open: number }): Row[] {
  const r = (at: string, name: string, why: string, tag: Row["tag"], state: Item["state"]): Row => ({ at, name, rest: "", label: name, why, tag, state });
  return [
    r("today/record", "1. Record in ONE", x.record == null ? "Not checked yet" : x.record ? `${x.record} thing${x.record > 1 ? "s" : ""} changed today` : "ONE and IBKR match", x.record == null ? { tone: "n", text: "unknown" } : x.record ? { tone: "a", text: `${x.record} to do` } : { tone: "g", text: "Done" }, x.record === 0 ? "done" : "todo"),
    r("today/lesson", "2. Write the lesson", x.review ? `${x.review} trade${x.review > 1 ? "s" : ""} went past the plan` : "None is owed", x.review ? { tone: "a", text: `${x.review} to do` } : { tone: "g", text: "Done" }, x.review ? "todo" : "done"),
    r("today/finish", "3. How the day ended", x.finished ? `Finished at ${x.finished} New York` : x.open ? `${x.open} thing${x.open > 1 ? "s" : ""} still open` : "The book before and after", x.finished ? { tone: "g", text: "Done" } : { tone: "n", text: "Read" }, x.finished ? "done" : "todo"),
  ];
}

/** As many rows as fit: the row he is on and what is urgent stay, the rest is counted, never dropped in silence. */
export function fit(gs: Group[], height: number, at: string, row = 47, head = 27): { groups: Group[]; hidden: number } {
  const need = (g: Group[]) => g.reduce((n, x) => n + head + row * x.rows.length, 0);
  const out = gs.map((g) => ({ ...g, rows: [...g.rows] }));
  let hidden = 0;
  for (const id of ["done", "look", "new", "way", "due"])
    while (need(out) + (hidden ? 22 : 0) > height) {
      const g = out.find((x) => x.id === id);
      const ats: string[] = g ? g.rows.map((r) => r.at) : [], k = ats.reduce((last, a, i) => (a !== at ? i : last), -1);
      if (!g || k < 0 || (id !== "done" && g.rows.length <= 1)) break;
      g.rows.splice(k, 1); hidden += 1;
    }
  return { groups: out.filter((g) => g.rows.length), hidden };
}

/** A curve's figure at a price, between its points; null outside them. */
export function interp(levels: number[], ys: number[], x: number): number | null {
  if (!levels.length || levels.length !== ys.length || x < levels[0] || x > levels[levels.length - 1]) return null;
  const i = levels.findIndex((l) => l >= x);
  if (i <= 0) return ys[0] ?? null;
  const w = (x - levels[i - 1]) / (levels[i] - levels[i - 1] || 1);
  return ys[i - 1] + w * (ys[i] - ys[i - 1]);
}

/** The five lines in his words: today, "+17 days", "At expiry". */
/** "+3%", "−1.5%", "0%": how far the market moves. */
export const share = (v: number): string => `${v > 0.049 ? "+" : v < -0.049 ? "−" : ""}${+Math.abs(v).toFixed(1)}%`;
type Day = { label: string; days: number; ys: number[] };
/** The dates in plain words, with the day on the slider in place of today. A date on the way that says the same is left out: every line needs a name of its own. */
export function datesOf<T extends Day>(steps: T[], first: { days: number; ys: number[] } | null): T[] {
  const own = first ? stepName({ label: "", days: first.days }) : null;
  return steps.map((s, i): T => (i || !first ? { ...s, label: stepName(s) } : { ...s, ...first, label: own! })).filter((s, i) => !i || s.label !== own);
}
type Graphed = { id: string; spot: number; levels: number[]; today: number[]; dated: number[]; steps?: Day[]; trade: { pnl_now?: number | null } };
/** A trade's graph as the new layout draws it: its P&L now from the live price, or what it makes on the day of the sliders. */
export function onDay<T extends Graphed>(g: T, o: { id?: string; days: number; moved: boolean; now?: number | null }): T {
  const ys = o.moved ? g.dated : g.today, pnl = o.moved ? interp(g.levels, g.dated, g.spot) : o.now === undefined ? g.trade.pnl_now : o.now;
  return { ...g, id: o.id ?? g.id, today: ys, trade: { ...g.trade, pnl_now: pnl }, ...(g.steps && { steps: datesOf(g.steps, o.moved ? { days: o.days, ys } : null) }) };
}
export const stepName = (s: { label: string; days: number }): string => (s.label === "Expiry" ? "At expiry" : s.days === 0 ? "Today" : `+${s.days} day${s.days === 1 ? "" : "s"}`);

const usd = (x: number) => `$${Math.abs(Math.round(x)).toLocaleString("en-US")}`;
/** What the order moves in cash: "Receive $398" or "Pay $1,054". `limits` are per share, + paid. */
export function cashWords(limits: (number | null)[], lots: number): string {
  if (!limits.length || limits.some((l) => l == null)) return "Set the limit";
  const sum = limits.reduce<number>((s, l) => s + l!, 0) * 100 * lots;
  return Math.round(sum) === 0 ? "No cash either way" : sum < 0 ? `Receive ${usd(sum)}` : `Pay ${usd(sum)}`;
}

/** One line of the strip at the bottom: what became of an order, in the words he acts on. */
export type Chip = { id: number; name: string; tone: Tone; text: string; todo: boolean };
export function chipOf(t: J, tws: { id: string; tone: Tone; text: string } | null): Chip | null {
  const c = (tone: Tone, text: string, todo = false): Chip => ({ id: t.id, name: t.name, tone, text, todo });
  if (t.status === "new") return c("a", "Not sent yet, confirm it", true);
  if (t.status === "confirmed" || t.status === "staging") return c("b", "Going to TWS");
  if (t.status === "failed") return t.result?.retried_as ? null : c("r", "TWS did not take it", true);
  if (t.status !== "staged") return null;
  if (!tws) return c("a", "Sent, look in TWS", true);
  if (tws.id === "waiting" || tws.id === "sent_unseen") return c("a", "In TWS, press Transmit", true);
  if (tws.id === "working") return c("b", "Working in TWS");
  if (tws.id === "filled") return c("g", "Filled, record in ONE");
  if (tws.id === "cancelled") return c("n", "Cancelled in TWS");
  return c(tws.tone, tws.text, tws.tone === "r");
}
/** What he still has to do comes first, then what is moving, then what is finished. */
export const chips = (tickets: J[], tws: (t: J) => { id: string; tone: Tone; text: string } | null): Chip[] =>
  tickets.map((t) => chipOf(t, tws(t))).filter((c): c is Chip => !!c).sort((a, b) => Number(b.todo) - Number(a.todo) || rank(a) - rank(b) || b.id - a.id);
const rank = (c: Chip) => ({ r: 0, a: 1, b: 2, g: 3, n: 4 })[c.tone];

/** How near a trade is to its target or its stop, in one phrase, nearest first. `pct` is P&L as % of margin. */
export type Near = { key: string; name: string; text: string; tone: Tone; room: number };
export function near(rows: J[]): Near[] {
  const out: Near[] = [];
  for (const r of rows) {
    const p = r.plan, now = r.total_pct;
    if (!p || now == null || p.partial || p.unverified) continue;      // half a price is no distance
    const tp = p.tp, stop = p.stop ?? p.decide, word = p.stop != null ? "stop" : "decide line";
    const name = r.name as string, add = (text: string, tone: Tone, room: number) => out.push({ key: r.key, name, text, tone, room });
    if (stop != null && now <= stop) add(`past its ${word}`, "r", -1);
    else if (tp != null && now >= tp) add("past its target", "g", -1);
    else {
      const span = (tp ?? Math.abs(now) + 20) - (stop ?? -(Math.abs(now) + 20)), up = tp == null ? Infinity : (tp - now) / span, dn = stop == null ? Infinity : (now - stop) / span;
      if (!Number.isFinite(Math.min(up, dn))) continue;
      const money = (at: number | null | undefined) => (at != null && r.pnl_now != null ? usd(at - r.pnl_now) : null);
      add(up <= dn ? `${money(p.lv?.tp) ?? `${(tp - now).toFixed(1)} points`} to target` : `${money(p.lv?.stop ?? p.lv?.decide) ?? `${(now - stop!).toFixed(1)} points`} to ${word}`, up <= dn ? "g" : dn < 0.2 ? "a" : "n", Math.min(up, dn));
    }
  }
  return out.sort((a, b) => a.room - b.room);
}

/** Which trades would pass their stop or their target if the market moved this far now. `parts`: each trade's result at every move. */
export function wouldHit(rows: J[], parts: J[], xs: number[], move: number): { stops: string[]; targets: string[] } {
  const stops: string[] = [], targets: string[] = [];
  for (const r of rows) {
    const p = parts.find((x) => x.id === r.id), lv = r.plan?.lv;
    const then = p && interp(xs, p.today, move);
    if (then == null || !lv || r.pnl_now == null || r.plan.partial || r.plan.unverified) continue;
    const stop = lv.stop ?? lv.decide;
    if (stop != null && then <= stop && r.pnl_now > stop) stops.push(r.name);
    if (lv.tp != null && then >= lv.tp && r.pnl_now < lv.tp) targets.push(r.name);
  }
  return { stops, targets };
}

/** Five strikes and three expiries around the one he is on, so the table stays small enough to read at a glance. */
export function window<T>(all: T[], on: T | null, n: number): T[] {
  const i = on == null ? 0 : Math.max(0, all.indexOf(on)), a = Math.max(0, Math.min(i - Math.floor(n / 2), all.length - n));
  return all.slice(a, a + n);
}

/** Why an order can't go to TWS right now, or null when it can: the same facts the Stage page shows. */
export function notReady(d: J | null): string | null {
  if (!d) return "Asking whether the staging program runs…";
  if (!d.enabled) return "Sending to TWS is switched off (Set-up, Settings)";
  if (d.settings_problem) return d.settings_problem;
  if (d.port_mismatch) return "The staging program is still moving to the TWS the hub uses. Give it a few seconds";
  if (!d.process?.alive) return "The staging program isn't running. Click the Trading Hub button on your desktop";
  if (!d.process.connected) return "The staging program isn't connected to TWS";
  if (d.waits_for_github) return "New orders wait: GitHub can't be asked whether this computer still has the hub. Open Orders";
  return null;
}
