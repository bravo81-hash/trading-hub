// The hub's map (23 Dec 2026, Bhavik: "always struggling to know what everything is and where everything is"). Four areas
// named by what he does, the same on the phone: Today, Book, Ideas, Review; System sits behind the gear. Every screen is
// one entry here: its name, one plain line saying what it is for, and which data it is built from (the data line reads
// `needs`). The old addresses (#risk/limits, #session/enter, #stage …) still work. No React here, so `npm test` runs it.
import type { RowId } from "./line";

export type AreaId = "today" | "book" | "ideas" | "review" | "system";
/** `at` is the page's address (#at). `also`: refresh steps that feed the page but have no row of their own. */
export type View = { at: string; label: string; say: string; needs: RowId[]; also?: string[] };
export type Group = { id: string; label: string; views: View[] };
export type Area = { id: AreaId; label: string; key: string; say: string; groups: Group[] };

const TRADES: RowId[] = ["positions", "marks", "spx", "rut"];
const QUOTES: RowId[] = ["spx", "rut", "vix", "fly", "closes", "verdict"];

const v = (at: string, label: string, say: string, needs: RowId[] = [], also?: string[]): View => ({ at, label, say, needs, also });

export const AREAS: Area[] = [
  { id: "today", label: "Today", key: "t", say: "The last hour as one list: check, act on open trades, enter, finish.", groups: [
    { id: "ready", label: "Ready?", views: [
      v("today/data", "Fresh data", "Every reading the hub decides on, its age, and what refreshes it.", ["positions", "one", "marks", "greeks", "spx", "rut", "vix", "fly", "closes", "verdict"]),
      v("today/check", "Go / no-go", "Today's verdict, the checks behind it and the size each strategy is allowed.", ["positions", "one", "marks", "greeks", ...QUOTES]),
      v("today/brief", "Book and events", "Your book in one look, alerts, and the events of the next days.", ["positions", "one", "marks", "greeks", "pnl", "closes", "verdict"], ["heads"]),
    ] },
    { id: "trades", label: "Open trades", views: [v("today/trade", "Open trades", "The trades whose plan says act today, most urgent first.", ["one", ...TRADES])] },
    { id: "new", label: "New trades", views: [v("today/new", "New trades", "The best trade per strategy that passes the rules today.", QUOTES)] },
    { id: "finish", label: "Stage and finish", views: [
      v("today/stage", "Stage", "Tickets waiting for your confirm. Nothing transmits: you do that in TWS.", ["tws"]),
      v("today/finish", "Finish", "What is still open, the day's log and the book before and after.", ["one", ...TRADES]),
    ] },
  ] },
  { id: "book", label: "Book", key: "b", say: "What you hold: each trade, its risk, limits and P&L.", groups: [
    { id: "trades", label: "Trades", views: [
      v("risk/manage", "Manage", "Every open trade: hold it, roll it or close it, with each strike and expiry priced.", TRADES, ["held"]),
      v("risk/calendar", "Trade plans", "Every open trade on one calendar: what to do today, what comes next and when to be out.", TRADES, ["held"]),
      v("risk/graph", "Risk graphs", "An open trade, or several on one ticker together: the payoff today, on the way and at expiry.", TRADES),
      v("risk/plans", "Exit plans", "Every open trade's target, stop and time exit, and what to do now.", TRADES),
      v("risk/exits", "Exit orders", "Which open trades have a closing order waiting in TWS, and what it would leave.", TRADES, ["held"]),
      v("risk/alerts", "My alerts", "Tell me when: your own conditions on a trade or a ticker, each with the change you planned.", TRADES),
      v("risk/range", "Best and worst", "How high and how low each open trade has been, and how much of its best is left.", TRADES, ["held"]),
      v("risk/spreads", "Time spreads", "Front against back IV of each calendar and diagonal since you opened it.", TRADES),
    ] },
    { id: "risk", label: "Risk", views: [
      v("risk/book", "Whole book", "Total Greeks and assignment risk per account, from IBKR.", ["positions", "greeks"]),
      v("risk/exposure", "Exposure & hedge", "How long or short you are as the S&P moves, and the ES, MES or SPY that would balance it.", TRADES, ["market"]),
      v("risk/hedges", "Hedge finder", "Puts, put spreads and futures side by side: how much smaller each makes a bad month, and what it costs a day.", TRADES, ["market"]),
      v("risk/greeks", "By ticker", "Which names carry the delta, theta and vega.", ["positions", "greeks"]),
      v("risk/expiry", "Expiries", "What expires when, and which short legs need care.", ["positions", "greeks"]),
      v("risk/margin", "Margin", "Net value, margin used and cash per account.", ["greeks"]),
      v("risk/concentration", "Concentration", "How much of the book sits in one name or theme.", ["positions", "marks"]),
    ] },
    { id: "whatif", label: "What if", views: [
      v("risk/outcomes", "Likely results", "What the whole book could make or lose in a day, a week or a month, and which trades cause the bad end.", TRADES, ["market"]),
      v("risk/bookmove", "Market moves", "What the whole book makes or loses if the market moves.", TRADES),
      v("risk/gap", "Overnight gap", "The same for a gap before you can act.", TRADES),
      v("risk/stress", "Stress test", "The whole book at each market move and volatility change, and every past market day replayed on it.", TRADES, ["market"]),
    ] },
    { id: "limits", label: "Limits", views: [
      v("risk/limits", "Limits", "How much room is left under each limit. Going over one is a warning, never a stop.", ["positions", "one", "marks", "greeks"]),
      v("risk/budget", "Risk budget", "What every strategy would lose if it all went badly at once, against one line per account.", ["positions", "one", "marks", "greeks"]),
      v("risk/capital", "Capital use", "Margin tied up per strategy and what it earns.", ["positions", "marks", "greeks"]),
    ] },
    { id: "pnl", label: "P&L", views: [
      v("risk/today", "Today", "Today's profit and loss per account and position.", ["pnl", "marks"]),
      v("risk/history", "Calendar & history", "Every day, week and month green or red, and what made a day. Weekly, monthly and the equity curve too.", [], ["flex"]),
    ] },
    { id: "stocks", label: "Stocks held", views: [
      v("stocks/held", "Exit plans", "Each stock you hold: its exit line and what to do.", ["positions", "held", "closes"]),
    ] },
    { id: "one", label: "ONE check", views: [
      v("positions/recon", "Differences", "Where ONE and IBKR disagree. IBKR is right.", ["positions", "one"]),
      v("positions/held", "By ticker", "Everything held, grouped by name.", ["positions"]),
      v("positions/changes", "Changes today", "Today's fills to repeat in ONE.", ["positions"]),
      v("positions/import", "Import file", "Today's fills as a file ONE can read.", ["positions"]),
      v("positions/naming", "Names", "Trade names in ONE that don't match their legs.", ["positions", "one"]),
      v("positions/cost", "Cost basis", "Why ONE and IBKR show a different open P&L.", ["positions"]),
      v("positions/legs", "IBKR legs", "Every leg as TWS reports it.", ["positions"]),
    ] },
  ] },
  { id: "ideas", label: "Ideas", key: "i", say: "What you could trade, and the market behind it.", groups: [
    { id: "model", label: "Modeler", views: [
      v("model/trade", "Modeler", "Any ticker, priced from TWS: build a trade, compare up to four, send one to Stage.", ["positions", "verdict"]),
      v("model/find", "Trade finder", "Say where you expect a price, by when and what you'd risk: the trades that fit, best first.", ["verdict"]),
    ] },
    { id: "strategies", label: "Strategies", views: [
      v("strategy/how", "How each works", "One strategy at a time: its picture, when to use it, how it goes wrong, its plan and its test."),
      v("strategy/plans", "Trade plans", "Every index and stock strategy in dot points: when, when not, entry, setup, managing it and the exit."),
      v("strategy/cards", "Flashcards", "The trade plans as cards to learn. What you missed comes back."),
      v("strategy/compare", "Side by side", "All of them in one table: what each can lose, how it ends and what the test said."),
      v("strategy/fit", "What fits today", "Which strategy fits which market, and where today and each stock sit.", QUOTES),
      v("strategy/out", "Looked at, not used", "Strategies the hub doesn't trade, with the reason and the test."),
    ] },
    { id: "index", label: "Index", views: [
      v("index/board", "All trades", "Every SPX and RUT structure scored now, with what blocks it.", QUOTES),
      v("index/cal", "Calendars", "SPX and RUT calendars, one card per strategy.", QUOTES),
      v("index/detail", "Rule cards", "Each strategy's rules, checked one by one.", QUOTES),
    ] },
    { id: "stocks", label: "Stocks", views: [
      v("stocks/ideas", "Ideas", "Stocks that pass the rules, each with its best option structure.", ["ideas", "positions"], ["find"]),
      v("stocks/bounce", "Bounce", "Dips in SPY, QQQ and IWM: shares at the next open, or the stricter signal as a spread.", ["closes"], ["market"]),
      v("stocks/falling", "Falling market", "Three ways to do well when the market falls, and what each did in tests.", ["closes"], ["market", "macro"]),
      v("stocks/trend", "Fund trend", "Six funds held only while they beat T-bills, decided once a month. A steadier side pocket, not a money-maker.", ["closes"], ["market", "macro"]),
      v("stocks/leaders", "Leaders", "The strongest big stocks, picked again once a month: the hub's hunt for multi-baggers."),
      v("stocks/screen", "Quick screen", "Trend, IV and setup of every name on your lists.", ["ideas"], ["find"]),
      v("stocks/scanner", "All scanned", "The full table behind Ideas.", ["ideas"], ["find"]),
      v("stocks/structurer", "All structures", "Every option structure priced for the scanned names.", ["ideas"], ["find"]),
    ] },
    { id: "market", label: "Market", views: [
      v("market/spy", "SPY & warnings", "Trend, big-move warnings and the state of the market.", ["closes", "vix"], ["market", "heads"]),
      v("market/breadth", "Breadth", "How many stocks take part in the move.", ["closes"], ["market"]),
      v("market/vol", "Volatility", "VIX, its curve and the gates that use it.", ["vix", "closes"], ["market"]),
      v("market/em", "Expected moves", "How far options price each index by each expiry.", ["closes"], ["expected"]),
      v("market/sectors", "Sectors", "Which sectors lead and lag.", ["closes"], ["market"]),
      v("market/cross", "Cross-asset & calendar", "Bonds, dollar, commodities and the coming events.", ["closes"], ["market", "heads"]),
      v("market/watch", "Watchlist", "Your own names.", ["closes"], ["market"]),
      v("stocks/macro", "Macro ETFs", "Commodity, bond and currency ETFs against their rules.", ["closes"], ["macro"]),
    ] },
  ] },
  { id: "review", label: "Review", key: "v", say: "What worked: your trades, the evidence, and the lessons.", groups: [
    { id: "mine", label: "My trades", views: [
      v("review/journal", "Journal", "Closed trades and the lesson from each."),
      v("review/replay", "Trade replay", "One trade day by day: what you did, how it stood and why it made or lost money.", ["marks"]),
      v("review/why", "Why it won or lost", "Every result split into time, price move, volatility and costs.", ["marks"]),
      v("review/closing", "How you close", "How much of its best result each trade kept, and what holding on would have made.", ["marks"]),
      v("review/track", "Track records", "What the hub's stock calls and option cards did afterwards."),
      v("review/signals", "Signal log", "What the hub suggested, what you were filled at, and how both ended."),
      v("review/scoreboard", "Scoreboard", "Did you follow the rules?"),
    ] },
    { id: "tests", label: "Evidence", views: [
      v("review/evidence", "Market at entry", "Your closed index trades against the market on the day you entered."),
      v("review/backtest", "Backtest", "How a rule did on past data."),
      v("stocks/evidence", "Stock setups", "How each stock setup did in tests."),
    ] },
    { id: "learn", label: "Learn", views: [
      v("review/learn", "Patterns", "What each stock pattern did in the past."),
      v("review/quiz", "Quiz me", "Real past charts: what happened next?"),
    ] },
  ] },
  { id: "system", label: "System", key: "y", say: "Settings, data sources, the phone and the guide.", groups: [
    { id: "system", label: "System", views: [
      v("system/health", "Health & updates", "Is everything running? Test TWS, update the hub."),
      v("system/sources", "Data sources", "Every source, its date and its last error."),
      v("system/settings", "Settings", "Accounts, limits and what the hub does by itself."),
      v("system/phone", "Phone", "Pair the phone and read its notes."),
      v("system/computers", "Computers", "Which computer runs the hub, how new the other one's copy is, and moving it over."),
      v("system/alerts", "Phone alerts", "When the hub may write to your phone, and about what."),
      v("system/sharing", "Sharing", "The e-mail report and the offline file."),
      v("system/guide", "Guide", "What each screen is for and the daily routine."),
    ] },
  ] },
];

export const VIEWS: (View & { area: Area; group: Group })[] = AREAS.flatMap((area) => area.groups.flatMap((group) => group.views.map((x) => ({ ...x, area, group }))));
const BY_AT = new Map(VIEWS.map((x) => [x.at, x]));

/** The page tabs the app can draw (each a folder in tabs/). */
export const TABS = [...new Set(VIEWS.map((x) => x.at.split("/")[0]))];

// Old addresses: the seven tabs of before 23 Dec 2026, links the backend sends (session/check.py) and saved bookmarks.
const MOVED: Record<string, string> = {
  "session": "today", "session/brief": "today/brief", "session/check": "today/check", "session/manage": "today/trade", "session/enter": "today/new", "session/wrap": "today/finish",
  "desk": "today/brief", "desk/heads": "today/brief", "stage": "today/stage",
  "stocks/detail": "stocks/scanner", "stocks/strategy-map": "strategy/fit", "stocks/map": "strategy/fit", "index/map": "strategy/fit", "stocks/playbooks": "strategy/how", "model/desk": "strategy/how", "stocks/plans": "stocks/held", "stocks/playbook": "strategy/how", "stocks/rolls": "risk/manage",
  "positions": "positions/recon", "risk": "risk/graph", "market": "market/spy", "index": "index/board", "stocks": "stocks/ideas", "model": "model/trade", "strategy": "strategy/how",
};
// Pages that are real but not in the menu: a drawer opens on top of the page they name.
const UNDER: Record<string, string> = { "stocks/ticker": "stocks/ideas", "today/ticket": "today/stage", "today/stock": "today/trade", "today/bounce": "today/new", "today/dips": "today/new", "today/notes": "today/trade", "today/alert": "today/trade", "today/turn": "today/trade",
  "today/all": "today/trade", "today/record": "today/finish", "today/lesson": "today/finish" };   // the last three: only in the new layout (desk/layout.ts says where the first one shows them)

const first = (a: Area) => a.groups[0].views[0].at;
const clean = (path: string) => path.replace(/^#/, "").split("?")[0].replace(/\/+$/, "");

/** Where an address leads: the page itself when it exists, its new place when it moved, null when nothing has that name.
 *  An area's own name (#book) goes to `last` (the page he left it on) or its first page. */
export function resolve(path: string, last: Partial<Record<AreaId, string>> = {}): string | null {
  const p = clean(path);
  if (p === "today" || p.startsWith("today/")) return BY_AT.has(p) || UNDER[p] ? p : "today";
  if (BY_AT.has(p) || UNDER[p]) return p;
  const area = AREAS.find((a) => a.id === p);
  if (area) return last[area.id] && BY_AT.get(last[area.id]!)?.area.id === area.id ? last[area.id]! : first(area);
  if (MOVED[p]) return MOVED[p];
  const tab = p.split("/")[0];   // a page that no longer exists: the tab it was on
  if (p.includes("/") && MOVED[tab]) return MOVED[tab];
  return null;
}

/** The menu entry an address belongs to. Today without a page is the list itself: its first task decides. */
export function viewOf(path: string): (typeof VIEWS)[number] | null {
  const p = clean(path);
  return BY_AT.get(p) ?? BY_AT.get(UNDER[p] ?? "") ?? BY_AT.get(MOVED[p] ?? "") ?? (p === "today" ? BY_AT.get("today/check")! : null);
}

/** g then a letter: the four areas, plus the old letters for the pages he used most. */
export const KEYS: { key: string; at: string; label: string }[] = [
  ...AREAS.map((a) => ({ key: a.key, at: a.id === "today" ? "today" : a.id as string, label: a.label })),
  { key: "l", at: "today", label: "Today" }, { key: "p", at: "positions/recon", label: "ONE check" }, { key: "r", at: "risk/graph", label: "Risk graphs" },
  { key: "m", at: "market/spy", label: "Market" }, { key: "s", at: "stocks/ideas", label: "Stock ideas" }, { key: "d", at: "today/brief", label: "Book and events" },
];

// The names these pages had before 23 Dec 2026: he may still type them.
const WAS: Record<string, string> = {
  "system/computers": "mac pc sync twin copy backup switch move holiday away",
  "strategy/how": "playbooks study desk page html app visual lab video", "strategy/plans": "trade plan rules checklist entry criteria exit management cheat sheet", "strategy/cards": "flash cards learn revise quiz study memory", "strategy/compare": "desk compare timing", "strategy/fit": "strategy map router", "strategy/out": "rejected lizard condor 111 112", "model/trade": "what if scenario compare payoff risk profile", "model/find": "optionstrat optimizer target price expect find a trade",
  "today/check": "session check verdict", "today/brief": "session brief desk heads-up", "today/trade": "session manage", "today/new": "session enter", "today/finish": "session wrap",
  "risk/graph": "risk & p&l", "risk/exposure": "beta weighted delta net long short futures spy protect insurance trigger", "stocks/trend": "six fund monthly rotation momentum diversifier etf treasuries gold commodities gemini", "risk/budget": "total risk all strategies together sizing heat", "stocks/falling": "bear short side put spread managed futures dbmf kmlm cta crash", "risk/today": "risk & p&l", "stocks/held": "held & rolls", "risk/manage": "held & rolls roll monitor strike expiry breakeven", "market/spy": "readiness size", "index/detail": "a14 f49 fly", "positions/recon": "positions reconciliation",
};

/** Search the menu by name, area, description or old name: every word typed has to appear somewhere. */
export function find(q: string): typeof VIEWS {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hay = (x: (typeof VIEWS)[number]) => `${x.label} ${x.group.label} ${x.area.label} ${x.say} ${WAS[x.at] ?? ""}`.toLowerCase();
  const score = (x: (typeof VIEWS)[number]) => (x.label.toLowerCase().startsWith(words[0] ?? "") ? 0 : x.label.toLowerCase().includes(words[0] ?? "") ? 1 : 2);
  return VIEWS.filter((x) => words.every((w) => hay(x).includes(w))).sort((a, b) => (words.length ? score(a) - score(b) : 0));
}
