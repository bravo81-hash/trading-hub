// Today's one list (23 Dec 2026): every job of the last hour in the order he does them, from the same answers the task
// pages use. It says what is left, what is done and what comes next; no job sits only on another screen. Rows he has to
// act on count as "left". No React here, so `npm test` runs it.
import type { OwnAlert } from "../../ui/ownalerts";
import { dipPill, dipsDue, opensAt } from "../stocks/dipwords.ts";   // the extension lets `npm test` run this file as it is
import { turnItem, type TurnData } from "./turned.ts";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
/** Rolls sent to Stage carry this name, so Today can find the ticket of a trade. */
export const rollName = (name: string) => `Roll ${name}`;
export type Tone = "g" | "r" | "a" | "b" | "n";
/** todo: his to do. done: finished today. info: something to know or a page to open, never counted. */
export type ItemState = "todo" | "done" | "info";
export type Item = {
  at: string; label: string; state: ItemState; why: string;
  pill?: { tone: Tone; text: string }; right?: { tone: Tone; text: string }; note?: boolean;
};
export type SectionId = "ready" | "trades" | "new" | "finish";
export type Section = { id: SectionId; n: number; title: string; items: Item[]; foot?: { text: string; at: string; tone?: Tone }; more?: number;
  /** Trades due today in the accounts he is not looking at. */ others?: { account: string; n: number }[] };

export type Inputs = {
  account: string;   // the manage answer covers every account; the list shows this one and names the others
  fresh: { tone: string; text: string; bad: number } | null;   // the data line's own summary, for Today's needs
  check: J | null; manage: J | null; enter: J | null; wrap: J | null; tickets: J | null; notes: J[] | null; held: J | null; bounce: J | null; turn?: TurnData | null;   // did the market turn (C37)
  alerts?: OwnAlert[] | null;   // his own conditions: the ones that came true
  now?: number;   // which orders are still in time is judged at this moment
  errs?: { check?: string | null; manage?: string | null; enter?: string | null };
  seen: ReadonlySet<string>;   // pages opened today: reading them is the whole job
  staging: boolean;
};

export const ACT: Record<string, { tone: Tone; label: string }> = {
  exit: { tone: "r", label: "Exit" }, close: { tone: "r", label: "Close" }, decide: { tone: "a", label: "Decide" }, review: { tone: "a", label: "Review" },
  marks: { tone: "a", label: "Marks" }, slow: { tone: "b", label: "Slow" }, hold: { tone: "n", label: "Hold" } };

const q = (at: string, k: string, v: string) => `${at}?${k}=${encodeURIComponent(v)}`;
export const tradeAt = (key: string) => q("today/trade", "k", key);
export const stockAt = (t: string) => q("today/stock", "t", t);
export const newAt = (id: string) => q("today/new", "c", id);
export const alertAt = (id: number | string) => q("today/alert", "id", String(id));
export const ticketAt = (id: number | string) => q("today/ticket", "id", String(id));
/** The log key of a stock exit: the ONE trades use their own ids, so the two never meet. */
export const stockKey = (ticker: string) => `stock:${ticker}`;

const hm = (ts: unknown) => String(ts ?? "").slice(11, 16);
const money = (x: number | null | undefined) => (x == null || !Number.isFinite(x) ? null : `${x > 0 ? "+" : x < 0 ? "−" : ""}$${Math.abs(Math.round(x)).toLocaleString("en-US")}`);
const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;
const LIVE = new Set(["new", "confirmed", "staging", "staged"]);

/** What became of a staged ticket, from what TWS tells the staging process about each of its orders (one per combo). The
 *  least finished one speaks for the ticket. TWS says nothing about an order it holds with transmit off, so "sent_unseen"
 *  never claims the order is there: it was sent, and he has to look. Null when nothing is known. */
type InTws = { id: string; tone: Tone; text: string; short: string };   // short: beside a trade's name in the list
const ORDER: InTws[] = [
  { id: "dropped", tone: "r", text: "not in TWS any more", short: "dropped" }, { id: "part_off", tone: "r", text: "part filled, rest cancelled", short: "part filled" },
  { id: "sent_unseen", tone: "a", text: "sent: transmit it in TWS", short: "transmit" }, { id: "waiting", tone: "a", text: "in TWS: press Transmit", short: "transmit" },
  { id: "ended", tone: "a", text: "no longer in TWS: filled or cancelled", short: "gone" }, { id: "cancelled", tone: "n", text: "cancelled in TWS", short: "cancelled" }, { id: "part", tone: "a", text: "part filled", short: "part filled" },
  { id: "working", tone: "b", text: "working in TWS", short: "working" }, { id: "filled", tone: "g", text: "filled", short: "filled" }];
export function inTws(t: J): InTws | null {
  const os: (string | null)[] = t.status === "staged" ? t.result?.orders ?? [] : [];
  if (!os.length || os.some((o) => o == null)) return null;
  const worst = ORDER.find((o) => os.includes(o.id));
  if (!worst) return null;
  const n = os.filter((o) => o === worst.id).length;
  return n < os.length ? { ...worst, text: `${worst.text} (${n} of ${os.length})` } : worst;
}
const ordersOf = (t: J): (string | null)[] => (t.status === "staged" ? t.result?.orders ?? [] : []);
/** Nothing of this ticket will still trade: it no longer stands for the trade, so he can send the rest again. */
const dead = (t: J) => { const os = ordersOf(t); return os.length > 0 && os.every((o) => o === "cancelled" || o === "dropped" || o === "part_off" || o === "ended"); };
/** Something of this ticket may be in TWS or in his account: it went out, and not every order of it is known to have come to nothing; one that failed counts until he has dealt with it. */
const maySit = (t: J, entries: J[]) => { const os = ordersOf(t); return t.status === "failed" ? !t.result?.retried_as && !ticketLogged(t, entries) : LIVE.has(t.status) && !(os.length > 0 && os.every((o) => o === "cancelled" || o === "dropped")); };
/** TWS has said nothing about an order of this ticket: only he can see whether it is there. */
export const unseen = (t: J) => ordersOf(t).includes("sent_unseen");
export const partOff = (t: J) => ordersOf(t).includes("part_off");
/** The log key of "I've dealt with it" on a ticket. */
export const ticketKey = (t: J) => `ticket:${t.id}`;
/** Whether the day's log says this ticket is dealt with: its own line, or the line of the trade it closes or opens. */
export const ticketLogged = (t: J, entries: J[]) => entries.some((e) => e.status !== "open" && e.status !== "to_place" && (e.key === ticketKey(t)
  || (heldStock(t) && e.kind === "manage" && e.key === stockKey(t.symbol) && String(e.ts) > String(t.created))   // the stock rows carry no account
  || (e.account === t.account && String(e.ts) > String(t.created) && (t.closing || t.rolling ? e.kind === "manage" && /^(Close|Roll) /.test(t.name) && String(e.label).endsWith(` ${t.name.replace(/^(Close|Roll) /, "")}`) : e.kind === "entry" && e.data?.ticket === t.name))));
const heldStock = (t: J) => t.source === "stocks" && (t.closing || t.rolling);
export const onStage = (t: J) => LIVE.has(t.status) && !dead(t);
const where = (t: J): { tone: Tone; text: string } => { const w = inTws(t); return w ? { tone: w.tone, text: w.short } : { tone: "a", text: "on Stage" }; };

/** The ticket of a trade's target order, from the day he sends it until it filled or is gone. */
export const targetName = (name: string) => `Target ${name}`;
export const targetTicket = (tickets: J[], r: { name: string; account: string }): J | null =>
  tickets.find((t) => t.standing && t.account === r.account && t.name === targetName(r.name) && onStage(t) && inTws(t)?.id !== "filled") ?? null;
/** The live Stage ticket that closes or rolls this trade, or opens this structure (the names send.tsx gives them). */
export const closingTicket = (tickets: J[], r: J): J | null => tickets.find((t) => t.account === r.account && ((t.closing && t.name === `Close ${r.name}`) || (t.rolling && t.name === rollName(r.name))) && onStage(t)) ?? null;
/** The live ticket that closes or rolls one of the trades he holds on this stock. */
export const stockTicket = (tickets: J[], r: J): J | null => tickets.find((t) => heldStock(t) && onStage(t)
  && ((r.trades ?? []) as J[]).some((x) => x.account === t.account && (t.name === `Close ${x.name}` || t.name === rollName(x.name)))) ?? null;
export const openingTicket = (tickets: J[], row: J, account: string): J | null =>
  tickets.find((t) => !t.closing && !t.rolling && t.account === account && t.symbol === row.sym && t.name === `${row.kind} ${row.sym} ${row.strikes}` && onStage(t)) ?? null;
/** Tickets made in this session: yesterday's staged orders are gone from TWS and are not today's work. */
export const todays = (tickets: J | null, day: string | null): J[] => ((tickets?.tickets ?? []) as J[]).filter((t) => t.status === "new" || t.status === "confirmed" || t.status === "staging" || (day != null && String(t.created).slice(0, 10) === day));

/** What he decided about a new trade, kept per account: the same trade can be noted for MGN and SMSF on one day, and one must not take the other's place (BUG-229). */
export const entryKey = (id: string, account: string | null) => (account && account !== "All" ? `${id}@${account}` : id);
export const entryLog = (entries: J[], id: string, account: string): J | undefined =>
  entries.filter((e) => e.kind === "entry" && String(e.key).split("@")[0] === id && (account === "All" || !e.account || e.account === account)).sort((a, b) => String(b.ts ?? "").localeCompare(String(a.ts ?? "")))[0];
const logState = (log: J | null | undefined): ItemState => (log && log.status !== "open" ? "done" : "todo");
const flagsFor = (notes: J[], key: string) => notes.filter((n) => n.kind === "flag" && n.ref === key);

function ready(x: Inputs): Section {
  const items: Item[] = [];
  const f = x.fresh;
  items.push({ at: "today/data", label: "Fresh data", state: f == null || f.bad > 0 ? "todo" : "done", why: f?.text ?? "Asking the hub how old each reading is.",
    right: f == null ? { tone: "n", text: "checking" } : f.bad ? { tone: f.tone === "r" ? "r" : "a", text: `${f.bad} old` } : { tone: f.tone === "g" ? "g" : "n", text: f.tone === "g" ? "current" : "closed" } });
  const v = x.check?.verdict;
  items.push({ at: "today/check", label: "Go / no-go", state: v && x.seen.has("today/check") ? "done" : "todo", why: v ? `${v.label}: ${v.why}` : x.errs?.check ?? "Running the checks…",
    right: v ? { tone: v.tone ?? "n", text: String(v.label).split(" · ")[0] } : { tone: x.errs?.check ? "r" : "n", text: x.errs?.check ? "no answer" : "checking" } });
  items.push({ at: "today/brief", label: "Book and events", state: x.seen.has("today/brief") ? "done" : "todo", why: "Your whole book in one look, the alerts, and the events of the next days." });
  return { id: "ready", n: 1, title: "Ready?", items };
}

function trades(x: Inputs, tk: J[]): Section {
  const items: Item[] = [], notes = x.notes ?? [], every = x.manage;
  const here = (r: J) => x.account === "All" || r.account === x.account;
  const m = every && { ...every, due: ((every.due ?? []) as J[]).filter(here), hold: ((every.hold ?? []) as J[]).filter(here), unpriced: ((every.unpriced ?? []) as J[]).filter((u) => !u.account || here(u)) };
  const away = ((every?.due ?? []) as J[]).filter((r) => !here(r) && logState(r.log) === "todo");
  const others = [...new Set(away.map((r) => String(r.account)))].map((a) => ({ account: a, n: away.filter((r) => r.account === a).length }));
  const one = (r: J, flagged: J[]): Item => {
    const st = logState(r.log), t = closingTicket(tk, r), act = ACT[r.plan.act] ?? { tone: "n" as Tone, label: r.plan.label };
    const said = flagged.length ? `From your phone: “${flagged[0].text || "look at this in the last hour"}”. ` : "";
    return { at: tradeAt(r.key), label: `${r.name}${x.account === "All" ? ` · ${r.account}` : ""}`, state: st, note: flagged.length > 0,
      pill: flagged.length && r.plan.act === "hold" ? { tone: "b", text: "Flag" } : { tone: act.tone, text: act.label },
      right: st === "done" ? { tone: "n", text: `${r.log.status === "done" ? "done" : "skipped"} ${hm(r.log.ts)}` } : t ? where(t)
        : { tone: r.plan.unverified ? "n" : r.pnl_now > 0 ? "g" : r.pnl_now < 0 ? "r" : "n", text: `${money(r.pnl_now) ?? "no P&L"}${r.plan.unverified ? " ?" : ""}` },
      why: `${said}${st === "done" && r.log.note ? `${r.log.note}` : r.plan.why}` };
  };
  for (const a of (x.alerts ?? []).filter((a) => a.status === "met" && (x.account === "All" || !a.account || a.account === x.account)))
    items.push({ at: alertAt(a.id), label: a.say, state: "todo", why: `${a.trade_name ?? a.symbol}. ${a.plan ? `You planned: ${a.plan.name}.` : ""} ${a.note ?? ""}`.trim(), pill: { tone: "r", text: "Alert" }, right: a.plan ? { tone: "n", text: "plan ready" } : undefined });
  const due: J[] = m?.due ?? [], hold: J[] = m?.hold ?? [];
  due.forEach((r) => items.push(one(r, flagsFor(notes, r.key))));
  hold.filter((r) => flagsFor(notes, r.key).length).forEach((r) => items.push(one(r, flagsFor(notes, r.key))));
  // stock exits: whatever account is picked, as in Book and events (the stock rows carry no account)
  const logs = Object.fromEntries(((x.wrap?.entries ?? []) as J[]).filter((e) => e.kind === "manage").map((e) => [e.key, e]));
  for (const r of (x.held?.rows ?? []) as J[]) {
    const rules = ((r.trades ?? []) as J[]).filter((t) => t.state === "fired").length;
    if (r.status !== "act" && !rules) continue;
    const log = logs[stockKey(r.ticker)], st = logState(log), t = stockTicket(tk, r);
    items.push({ at: stockAt(r.ticker), label: r.ticker, state: st, why: r.status === "act" ? r.why : `${plural(rules, "exit rule")} fired on this trade.`, pill: { tone: r.status === "act" ? "r" : "a", text: r.status === "act" ? "Exit" : "Rule" },
      right: st === "done" ? { tone: "n", text: `${log.status === "done" ? "done" : "skipped"} ${hm(log.ts)}` } : t ? where(t) : { tone: "n", text: "stock" } });
  }
  const shown = new Set([...(every?.due ?? []), ...(every?.hold ?? [])].map((r: J) => r.key));   // a flag on another account's trade shows there
  const loose = notes.filter((n) => !(n.kind === "flag" && shown.has(n.ref)));
  if (loose.length) items.push({ at: "today/notes", label: plural(loose.length, "phone note"), state: "todo", note: true, why: loose[0].text || `About ${loose[0].ref ?? "nothing named"}`, pill: { tone: "b", text: "Note" } });
  if (!m) items.unshift({ at: "today/trade", label: x.errs?.manage ? "Plans not loaded" : "Loading the plans…", state: "info", why: x.errs?.manage ?? "" });
  else if (m.status !== "ok") items.unshift({ at: "today/trade", label: "Plans can't be worked out", state: "todo", why: m.why ?? "no option prices yet", right: { tone: "a", text: "no data" } });
  else if (!items.length) items.push({ at: "today/trade", label: "Nothing due today", state: "info", why: hold.length ? "Every open trade that could be judged is on Hold." : "No open trade in this account.", right: { tone: "g", text: "✓" } });
  const judged = hold.filter((r) => r.plan.act !== "marks" && !flagsFor(notes, r.key).length).length, not = hold.filter((r) => r.plan.act === "marks").length + (m?.unpriced?.length ?? 0);
  const foot = m?.status === "ok" ? { at: "risk/plans", tone: (not ? "a" : "n") as Tone, text: judged || !not ? `${judged ? `${judged} on Hold` : "All exit plans"}${not ? ` · ${not} not judged: no price` : ""}` : `${not} not judged: no price` } : undefined;
  return { id: "trades", n: 2, title: "Open trades", items, foot, others: others.length ? others : undefined };
}

function fresh(x: Inputs, tk: J[]): Section {
  const items: Item[] = [], d = x.enter;
  const logOf = (id: string) => entryLog((x.wrap?.entries ?? []) as J[], id, x.account);
  const cards: J[] = d?.cards ?? [];
  // a card he already put in orders or passed stays, whatever its state is now
  const mine = cards.filter((c) => c.state === "pass" || (c.row && logOf(c.row.id)) || (c.row && openingTicket(tk, c.row, x.account)));
  for (const c of mine) {
    const log = c.row ? logOf(c.row.id) : null, t = c.row ? openingTicket(tk, c.row, x.account) : null, passed = log?.status === "passed" || log?.status === "dropped";
    items.push({ at: newAt(c.id), label: c.label, state: log || t ? "done" : "todo", why: c.row ? `${c.row.sym} ${c.row.expiry} ${c.row.strikes}${c.size ? ` · ${c.size}` : ""}` : c.why,
      pill: { tone: c.state === "pass" ? "g" : c.state === "wait" ? "a" : "r", text: c.state === "pass" ? "Pass" : c.state === "wait" ? "Wait" : "Fail" },
      right: t ? where(t) : passed ? { tone: "n", text: "not today" } : log ? { tone: "n", text: log.status === "placed" ? "placed" : "in orders" } : c.row && !c.row.stale ? { tone: "g", text: `score ${c.row.score}` } : undefined });
  }
  for (const r of ((x.bounce?.rows ?? []) as J[]).filter((r) => r.action === "enter" || r.action === "exit"))
    items.push({ at: "today/bounce", label: `${r.ticker} bounce`, state: x.seen.has("today/bounce") ? "done" : "todo", why: r.action === "enter" ? "The oversold bounce fires on today's bar. Take this spread or the double-size dip, not both." : "The bounce trade ends today: close it in the last hour.",
      pill: { tone: r.action === "enter" ? "g" : "a", text: r.action === "enter" ? "Enter" : "Exit" } });
  for (const r of dipsDue(x.bounce, x.now))
    items.push({ at: "today/dips", label: `${r.ticker} dip`, state: x.seen.has("today/dips") ? "done" : "todo", why: `${r.action === "sell" ? "The dip trade ends: if you hold the shares, sell them" : "Buy shares"} at the next US open, ${opensAt(r.due)} your time.${r.strict && r.action !== "sell" ? " Or take the bounce spread, not both." : ""}`,
      pill: { ...dipPill(r), ...(r.action === "add" ? { text: "Add" } : {}) }, right: { tone: "n", text: opensAt(r.due) } });
  const rest = cards.length - mine.length, why = x.check?.verdict?.why ?? d?.verdict?.why ?? d?.why ?? "";
  if (!d) items.push({ at: "today/new", label: x.errs?.enter ? "Not scored" : "Scoring every structure…", state: "info", why: x.errs?.enter ?? "The first time after new quotes this takes a few seconds." });
  else if (d.status !== "ok") items.push({ at: "today/new", label: "Can't be scored", state: "info", why: d.why ?? "no candidates", right: { tone: "a", text: "no data" } });
  else if (!mine.length) items.push({ at: "today/new", label: "Nothing passes today", state: "info", why, right: { tone: "n", text: `0 of ${cards.length}` } });
  else if (rest > 0) items.push({ at: "today/new", label: `${rest} other${rest > 1 ? "s" : ""} don't pass`, state: "info", why });
  return { id: "new", n: 3, title: "New trades", items };
}

function finish(x: Inputs, tk: J[]): Section {
  const items: Item[] = [];
  const said = (x.wrap?.entries ?? []) as J[];
  for (const t of tk.filter((t) => t.status === "new" || (t.status === "failed" && !t.result?.retried_as) || t.result?.unconfirmed || partOff(t))) {
    const part = partOff(t), done = t.status !== "new" && ticketLogged(t, said);
    items.push({ at: ticketAt(t.id), label: t.name, state: done ? "done" : "todo", pill: t.status === "new" ? { tone: "a", text: "Confirm" } : { tone: "r", text: t.status === "failed" ? "Failed" : part ? "Part" : "Look" },
      why: t.status === "new" ? "Waits for your tick and the typed symbol. Nothing is in TWS yet." : t.status === "failed" ? "TWS did not take every order."
        : part ? "Part of it filled and the rest was cancelled: check what you hold now." : "TWS did not confirm every order: look there first.", right: { tone: "n", text: `#${t.id}` } });
  }
  const orders = ((x.wrap?.entries ?? []) as J[]).filter((e) => e.kind === "entry" && e.status === "to_place");
  // sent to TWS after all: by the tickets of every account, because these orders are of every account too, or he is asked to place one twice (BUG-229)
  const all = todays(x.tickets, x.wrap?.today ?? null), byHand = orders.filter((e) => !all.some((t) => !t.closing && !t.rolling && t.account === e.account && t.name === e.data?.ticket && maySit(t, said)));
  if (byHand.length) items.push({ at: "today/finish", label: plural(byHand.length, "order") + " to place", state: "todo", why: byHand.map((e) => (x.account === "All" || e.account !== x.account ? `${e.label}, ${e.account}` : e.label)).join(" · "), pill: { tone: "a", text: "Place" } });
  const waits = tk.filter((t) => t.status === "new").length, staged = tk.filter((t) => t.status === "staged"), going = tk.filter((t) => t.status === "confirmed" || t.status === "staging").length;
  const press = staged.filter((t) => ordersOf(t).some((o) => o === "waiting" || o === "sent_unseen")).length;
  items.push({ at: "today/stage", label: "Stage", state: "info", why: x.staging && x.tickets?.process?.alive === false ? "The staging process has stopped, so nothing can be confirmed. Click the Trading Hub button on your desktop." : x.staging ? "Every ticket and what TWS did with it. You press Transmit in TWS." : "Staging is switched off: copy each order into TWS.",
    right: !x.staging ? { tone: "n", text: "off" } : x.tickets?.process?.alive === false ? { tone: "r", text: "not running" } : waits ? { tone: "a", text: `${waits} to confirm` } : going ? { tone: "b", text: `${going} going to TWS` } : press ? { tone: "a", text: `${press} to transmit` } : staged.length ? { tone: "g", text: staged.every((t) => inTws(t)?.id === "filled") ? `${staged.length} filled` : `${staged.length} staged` } : { tone: "n", text: "empty" } });
  const day = x.wrap?.day;
  const open = ((x.wrap?.ends ?? []) as J[]).filter((e) => e.state !== "ok").length;
  items.push({ at: "today/finish", label: "Finish the day", state: day?.finished ? "done" : "todo", why: day?.finished ? `Finished at ${hm(day.finished)} ET.` : "What is still open, the day's log, and the book before and after.",
    right: day?.finished ? { tone: "n", text: hm(day.finished) } : open ? { tone: "n", text: `${open} open` } : undefined });
  return { id: "finish", n: 4, title: "Stage and finish", items };
}

export function buildList(x: Inputs): Section[] {
  const tk = todays(x.tickets, x.wrap?.today ?? null).filter((t) => x.account === "All" || t.account === x.account);
  const open = trades(x, tk), turn = turnItem(x.turn ?? null, x.account, x.seen);
  return [ready(x), turn ? { ...open, items: [turn, ...open.items] } : open, fresh(x, tk), finish(x, tk)];
}

export const allItems = (s: Section[]) => s.flatMap((x) => x.items);
export const leftOf = (s: Section[]) => allItems(s).filter((i) => i.state === "todo").length;

/** Which row an address is on. Two rows can open the same page ("orders to place" and "Finish the day"): the first one
 *  still to do is the one that is lit. */
export function rowOf(items: Item[], at: string): number {
  const same = items.map((i, k) => (i.at === at ? k : -1)).filter((k) => k >= 0);
  return same.find((k) => items[k].state === "todo") ?? same[0] ?? -1;
}

/** What comes next: the first thing still to do after this one, else the first one before it (a trade he left open comes
 *  before a page he has not read). Null when nothing is left. */
export function nextOf(s: Section[], at: string): Item | null {
  const items = allItems(s), i = rowOf(items, at);
  const todo = (x: Item) => x.state === "todo" && x.at !== at;
  // on a page with no row of its own (an overview, the ticket he just confirmed) start from its section
  const from = i >= 0 ? i : items.findIndex((x) => x.at.split("?")[0] === at.split("?")[0]);
  const before = items.slice(0, Math.max(0, from)).filter(todo), ready = new Set(s[0].items);
  return items.slice(from + 1).find(todo) ?? before.find((x) => !ready.has(x)) ?? before[0] ?? null;
}

/** Fit the list in `rows` lines (each section takes one for its title). The longest section gives way first; what is
 *  still to do and the row he is on stay in view, and the rest is counted ("+3 more"), never dropped silently. */
export function fitList(s: Section[], rows: number, at: string): Section[] {
  const cap = s.map((x) => x.items.length);
  const need = () => s.reduce((n, x, i) => n + 1 + cap[i] + (cap[i] < x.items.length ? 1 : 0) + (x.foot ? 1 : 0) + (x.others?.length ?? 0), 0);
  while (need() > rows) {
    const k = cap.reduce((b, c, i) => (c > cap[b] ? i : b), 0);
    if (cap[k] <= 2) break;
    cap[k] -= cap[k] === s[k].items.length ? 2 : 1;   // the first cut also has to pay for the "+N more" line
  }
  const on = rowOf(allItems(s), at), start = s.map((_, i) => s.slice(0, i).reduce((n, x) => n + x.items.length, 0));
  return s.map((x, i) => {
    if (cap[i] >= x.items.length) return x;
    const rank = (it: Item, k: number) => (start[i] + k === on ? 0 : it.state === "todo" ? 1 : it.state === "info" ? 2 : 3);
    const keep = new Set(x.items.map((it, k) => ({ k, r: rank(it, k) })).sort((a, b) => a.r - b.r || a.k - b.k).slice(0, Math.max(1, cap[i])).map((y) => y.k));
    return { ...x, items: x.items.filter((_, k) => keep.has(k)), more: x.items.length - keep.size };
  });
}
