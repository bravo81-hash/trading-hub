// "Is this from today's session?" (23 Dec 2026). The bar on top answers it in two parts: how old the PC's copy is, and when
// what this screen shows was read. The copy can be minutes old and still hold yesterday's positions: after a restart with
// TWS closed the hub sends its last good reading (phone/service.py keep_last). Plain logic, tested in tests/asof.test.ts.
import type { J } from "./data";
import { dayWord } from "../shell/line.ts";   // the extension lets `npm test` run this file as it is

/** The TWS-fed views each page shows. A page that isn't here holds no positions, P&L or Greeks. */
export const PAGE_VIEWS: Record<string, string[]> = {
  "today/do": ["pnl", "risk", "risk/trades", "risk/plans", "risk/capital", "stocks/held-plans"],
  "today/check": ["risk", "risk/book"],
  "book/now": ["pnl", "stage/after", "risk/limits", "risk/trades"],
  "book/trades": ["risk/trades", "risk/together/all", "risk/plans", "plan", "plan/odds", "story/open", "exits"],
  "book/greeks": ["risk"],
  "book/whatif": ["risk/book", "risk/book?days=7", "risk/stress", "risk/stress/past", "risk/exposure", "risk/outcomes", "risk/hedges"],
  "book/limits": ["risk/limits"],
  "book/stocks": ["stocks/held-plans"],
};
/** The other views a page is made of: nothing read from an account, but an empty list still has to say why. */
const OTHER_VIEWS: Record<string, string[]> = {
  "today/do": ["stocks/bounce?live=false"], "today/check": ["decision", "session/check"], "ideas/dips": ["stocks/bounce?live=false"], "today/events": ["desk/heads"], "ideas/index": ["index/pick"], "ideas/stocks": ["stocks/ideas"], "ideas/ranked": ["decision", "stocks/ideas", "stocks/bounce?live=false"],
  "ideas/market": ["market/breadth", "market/cross-asset", "market/sectors", "market/watchlist", "desk/heads", "market/expected", "market/regime", "market/term", "market/smile?symbol=SPX", "market/smile?symbol=RUT"], "ideas/strategies": ["strategies"], "ideas/leaders": ["stocks/leaders"], "review/": ["review/journal"],
};
const VIEW_NAME: Record<string, string> = {
  pnl: "today's P&L", risk: "Greeks and margin", "risk/trades": "open trades", "risk/together/all": "trades on one graph", "risk/plans": "exit plans", "risk/capital": "capital use", "risk/book": "the what-if",
  "risk/book?days=7": "the 7-day what-if", "stocks/held-plans": "held stocks", plan: "whole plans", "plan/odds": "chance of target", "story/open": "trade stories", ahead: "ideas", exits: "orders in TWS", "risk/exposure": "your exposure", "risk/outcomes": "likely results", "risk/hedges": "the hedge finder", "risk/stress": "the stress test", "risk/stress/past": "past market days",
  "risk/limits": "limits", "stage/after": "what the book makes", decision: "the verdict", "session/check": "the checks",
  "desk/heads": "events", "index/pick": "Index candidates", "stocks/ideas": "stock ideas", "stocks/falling": "the falling-market tools", "stocks/trend-funds": "the fund trend", "stocks/bounce?live=false": "the index dips", "market/regime": "the market regime", "market/term": "the VIX curve", "market/smile?symbol=SPX": "SPX volatility by strike", "market/smile?symbol=RUT": "RUT volatility by strike",
  "market/breadth": "breadth", "market/cross-asset": "bonds and gold", "market/sectors": "the sectors", "market/watchlist": "your watchlist", "market/expected": "expected moves", strategies: "the strategies", "stocks/leaders": "the Leaders list", "review/journal": "the journal", positions: "ONE against IBKR",
};

/** What this page can't show, in words, with the hub's own reason: "Missing: open trades, exit plans (the hub is showing its
 *  demo book, not yours)". Null when everything came. An empty list alone would read as "you hold nothing". */
export function lostLine(d: J, page: string): string | null {
  const views = [...new Set([...(PAGE_VIEWS[page] ?? []), ...(OTHER_VIEWS[page] ?? [])])].filter((v) => typeof d?.missing?.[v] === "string");
  if (!views.length) return null;
  const why = [...new Set(views.map((v) => d.missing[v] as string))];
  return `Missing: ${views.map((v) => VIEW_NAME[v] ?? v).join(", ")} (${why[0]}${why.length > 1 ? ", and other reasons: tap the time above" : ""})`;
}
/** The text for an empty list: `fine` only when the view it is made from really came. */
export const emptyText = (d: J, view: string, fine: string): string =>
  typeof d?.missing?.[view] === "string" ? `Not known: ${d.missing[view]}.` : fine;

const LAG_MIN = 90;   // the hub reads TWS every few minutes: a reading this much older than the copy isn't current

export type AsOf = { at: string | null; kept: boolean; late: boolean; why: string | null; lost: string[] };

/** When this page's TWS figures were read (the oldest one counts), whether they are a kept reading, and what is missing. */
export function asOf(d: J, page: string): AsOf | null {
  const views = PAGE_VIEWS[page] ?? [];
  if (!d || !views.length) return null;
  const kept = views.filter((v) => (d.kept?.views ?? []).includes(v));
  const lost = views.filter((v) => typeof d.missing?.[v] === "string");
  const times = views.map((v) => d.read_at?.[v] ?? (kept.includes(v) ? d.kept?.at : null)).filter((t): t is string => !!t && !Number.isNaN(Date.parse(t)));
  const at = times.length ? times.reduce((a, b) => (Date.parse(b) < Date.parse(a) ? b : a)) : null;
  const late = at != null && Date.parse(d.built) - Date.parse(at) > LAG_MIN * 60_000;
  const why = kept.map((v) => d.kept?.why?.[v]).find(Boolean) ?? lost.map((v) => d.missing[v]).find(Boolean) ?? null;
  return { at, kept: kept.length > 0, late, why, lost };
}

// ---------------------------------------------------------------- a held trade's exit rules
/** The PC judged a trade's rules when it wrote the copy; the phone may show it hours later. Rules about P&L then can't be
 *  checked any more (they need today's option prices), the same as on the PC. Days left and closes stand until the copy is
 *  behind a session (or a close): then "fine" is no longer known, and a warning says which day it is from. */
export function rulesNow(t: J, marksAt: string | null | undefined, d: J, now: number): { checks: J[]; old: string | null } {
  const list: J[] = Array.isArray(t?.checks) ? t.checks : [];
  const r = marksAt && !Number.isNaN(Date.parse(marksAt)) ? reading(marksAt, d, now) : null;
  const old = t?.old ?? (!r ? "the option prices have no time on them" : r.tone === "warn" ? `option prices ${r.text.replace(/^Old: /, "from ")}` : null);
  const b = d?.built && !Number.isNaN(Date.parse(d.built)) ? et(Date.parse(d.built)) : null, s = session(d, now), closed = s.open ? weekdayBefore(s.day) : s.day;
  const behind = (c: J) => !!b && (basis(c) === "close" ? b.day < closed || (b.day === closed && b.min < CLOSE) : b.day < s.day);
  return { old, checks: list.map((c) => {
    if (c.state === "missing") return c;
    if (basis(c) === "marks") return old && !t?.old ? { ...c, state: "missing", text: `Not checked on today's prices. Before: ${c.text}` } : c;
    if (!behind(c)) return c;
    return c.state === "ok" ? { ...c, state: "missing", text: `Not checked since ${closeDay(b!.day, now)}. Before: ${c.text}` } : { ...c, text: `On ${closeDay(b!.day, now)}: ${c.text}` };
  }) };
}
const basis = (c: J): string => c.basis ?? (["profit", "campaign", "roll"].includes(c.id) ? "marks" : "days");   // a copy from an older hub has no basis
/** Whether a held trade has a rule that fired and still counts. */
export const firedNow = (t: J, marksAt: string | null | undefined, d: J, now: number): boolean => rulesNow(t, marksAt, d, now).checks.some((c) => c.state === "fired");

// ---------------------------------------------------------------- the US session
const OPEN = 570, CLOSE = 960;   // 9:30 and 16:00 ET, in minutes
type Et = { day: string; min: number; wd: number };

/** A moment as a US Eastern date, minute of the day and weekday (0 = Sunday). */
export function et(ms: number): Et {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
    .formatToParts(new Date(ms)).map((x) => [x.type, x.value]));
  const day = `${p.year}-${p.month}-${p.day}`;
  return { day, min: Number(p.hour) * 60 + Number(p.minute), wd: new Date(`${day}T12:00:00Z`).getUTCDay() };
}

const weekdayBefore = (day: string): string => {
  const x = new Date(`${day}T12:00:00Z`);
  do { x.setUTCDate(x.getUTCDate() - 1); } while (x.getUTCDay() % 6 === 0);
  return x.toISOString().slice(0, 10);
};

/** The session now running or last run. The phone knows weekdays, not holidays: a copy built today says which day the
 *  hub counts as the session. */
export function session(d: J, now: number): { day: string; open: boolean } {
  const n = et(now), week = n.wd > 0 && n.wd < 6;
  let day = n.day;
  if (!week || n.min < OPEN) day = weekdayBefore(n.day);
  const hub = d?.pnl?.session, b = d?.built ? et(Date.parse(d.built)) : null;
  if (hub && hub < day && b && b.day === n.day && b.min >= OPEN && d.pnl.in_session === false) return { day: hub, open: false };
  return { day, open: week && n.min >= OPEN && n.min < CLOSE };
}

const WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const hm = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const wd = (day: string) => WD[new Date(`${day}T12:00:00Z`).getUTCDay()];

export type Part = { text: string; tone: "ok" | "warn" | "n" };
/** Tone of a reading taken at `at`: green when it is this session's (or, once shut, at or after its close). */
export function reading(at: string, d: J, now: number): Part {
  const t = et(Date.parse(at)), s = session(d, now);
  const old: Part = { text: `Old: ${dayWord(t.day, et(now).day)} ${hm(t.min)} ET`, tone: "warn" };
  if (s.open) {
    if (t.day !== s.day || t.min < OPEN) return old;
    return now - Date.parse(at) <= 45 * 60_000 ? { text: `Today ${hm(t.min)} ET`, tone: "ok" } : { text: `Old: ${hm(t.min)} ET`, tone: "warn" };
  }
  if (t.day > s.day || (t.day === s.day && t.min >= CLOSE - 30)) return { text: `${wd(s.day)}'s close`, tone: "ok" };
  return old;
}

/** How old the reading behind one view is; null when the copy doesn't say. */
export function readOf(d: J, view: string, now = Date.now()): Part | null {
  const at = d?.read_at?.[view] ?? ((d?.kept?.views ?? []).includes(view) ? d.kept.at : null);
  return at && !Number.isNaN(Date.parse(at)) ? reading(at, d, now) : null;
}

/** "Tue 22", and "15 Dec" once a week has passed: "Tue 15" alone read as this week's (third review, 23 Dec 2026). */
const closeDay = (day: string, now: number) => { const w = dayWord(day, et(now).day); return w.length === 3 ? `${w} ${Number(day.slice(8, 10))}` : w; };
const agoWord = (ms: number) => { const m = ms / 60_000; return m < 1.5 ? "just now" : m < 90 ? `${Math.round(m)} min ago` : m < 2160 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`; };

/** The bar's two parts. `read` is null on a page that shows nothing read from a market or an account. */
export function freshness(d: J, page: string, from: string, err: string | undefined, now: number): { pc: Part; read: Part | null } {
  if (from === "demo") return { pc: { text: "Demo data, not paired", tone: "n" }, read: null };
  const built = Date.parse(d?.built ?? ""), age = now - built, open = session(d, now).open;
  const pc: Part = Number.isNaN(built) ? { text: "No copy from the PC", tone: "warn" }
    : { text: `PC ${agoWord(age)}${err ? " · offline" : ""}`, tone: err || age > (open ? 45 : 26 * 60) * 60_000 ? "warn" : "ok" };
  const a = asOf(d, page);
  if (a) {
    if (!a.at) return { pc, read: a.lost.length ? { text: "Some missing", tone: "warn" } : { text: "Time unknown", tone: "warn" } };
    const r = reading(a.at, d, now);
    return { pc, read: a.lost.length ? { text: r.text, tone: "warn" } : r };
  }
  if (page === "ideas/index" || page === "ideas/ranked") return { pc, read: d?.index?.chain_ts ? { ...reading(d.index.chain_ts, d, now) } : { text: "No quotes read", tone: "warn" } };
  if (page === "ideas/stocks") return { pc, read: d?.stocks?.ideas_at && !Number.isNaN(Date.parse(d.stocks.ideas_at)) ? reading(d.stocks.ideas_at, d, now) : null };
  if (page === "ideas/market" && d?.market?.term?.date) return { pc, read: { text: `Closes of ${closeDay(d.market.term.date, now)}`, tone: "n" } };
  if (page === "ideas/leaders" && d?.leaders?.bars_to) return { pc, read: { text: `Closes of ${closeDay(d.leaders.bars_to, now)}`, tone: d.leaders.due ? "warn" : "n" } };
  return { pc, read: null };
}
