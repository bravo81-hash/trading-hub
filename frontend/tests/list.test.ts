// Today's list (src/tabs/today/list.ts): nothing he must act on is left out, "Next" always goes to what is still open.
import assert from "node:assert/strict";
import { test } from "node:test";
import { allItems, buildList, closingTicket, entryKey, entryLog, fitList, inTws, leftOf, newAt, nextOf, rowOf, targetName, targetTicket, ticketLogged, tradeAt, type Inputs } from "../src/tabs/today/list.ts";

const trade = (id: number, act: string, over: object = {}) => ({ key: `MGN#${id}`, id: `MGN#${id}`, name: `Trade ${id}`, account: "MGN", pnl_now: 100 * id, plan: { act, label: act, why: `why ${id}` }, log: null, ...over });
const card = (id: string, state: string, over: object = {}) => ({ id, label: id.toUpperCase(), state, why: "gate", size: "Half size", row: { id: `${id}-1`, sym: "SPX", kind: "BWB", expiry: "22 Jan 27", strikes: "1 / 2 / 3", score: 70 }, ...over });
const base = (over: Partial<Inputs> = {}): Inputs => ({
  account: "MGN", seen: new Set(["today/check", "today/brief"]), staging: true, notes: [], fresh: { tone: "g", text: "Everything here is current", bad: 0 },
  check: { verdict: { state: "go", tone: "g", label: "Go · half size", why: "ok" } }, manage: { status: "ok", due: [trade(1, "exit"), trade(2, "review")], hold: [trade(3, "hold"), trade(4, "marks")], unpriced: [] },
  enter: { status: "ok", cards: [card("a14", "pass"), card("f49", "fail")] }, wrap: { today: "2026-12-22", entries: [], ends: [], day: null }, tickets: { tickets: [] }, held: { rows: [] }, bounce: { rows: [] }, ...over });
const labels = (x: Inputs, n: number) => buildList(x)[n].items.map((i) => `${i.label}:${i.state}`);

test("the order is ready, open trades, new trades, finish, and every due trade is there", () => {
  const s = buildList(base());
  assert.deepEqual(s.map((x) => x.id), ["ready", "trades", "new", "finish"]);
  assert.deepEqual(labels(base(), 1), ["Trade 1:todo", "Trade 2:todo"]);
  assert.equal(s[1].foot!.text, "1 on Hold · 1 not judged: no price");
  assert.equal(leftOf(s), 4);   // two trades, one passing card, finish
});

test("old quotes and unread pages are still to do; missing answers are never done", () => {
  assert.deepEqual(labels(base({ fresh: { tone: "a", text: "2 things", bad: 2 }, seen: new Set() }), 0), ["Fresh data:todo", "Go / no-go:todo", "Book and events:todo"]);
  assert.equal(buildList(base({ fresh: null, check: null }))[0].items.filter((i) => i.state === "done").length, 1);   // only the page he read
  assert.deepEqual(labels(base({ manage: { status: "missing", why: "no option marks yet" } }), 1), ["Plans can't be worked out:todo"]);
});

test("a phone flag puts a trade on Hold on the list, says his words, and no flag is lost", () => {
  const notes = [{ id: "a", kind: "flag", ref: "MGN#3", text: "roll if weak" }, { id: "b", kind: "flag", ref: "AAPL", text: "look" }, { id: "c", kind: "note", ref: "MGN#1", text: "x" }];
  const s = buildList(base({ notes }))[1];
  const flagged = s.items.find((i) => i.at === tradeAt("MGN#3"))!;
  assert.match(flagged.why, /roll if weak/);
  assert.equal(flagged.pill!.text, "Flag");
  assert.equal(s.foot!.text, "1 not judged: no price");
  assert.equal(s.items.find((i) => i.at === "today/notes")!.label, "2 phone notes");   // the ticker's flag and the note
});

test("a trade due in another account is named, not hidden, and not counted here", () => {
  const manage = { status: "ok", due: [trade(1, "exit"), trade(2, "exit", { account: "SMSF", key: "SMSF#2" }), trade(5, "exit", { account: "SMSF", key: "SMSF#5", log: { status: "done", ts: "2026-12-22T15:01:00-05:00" } })], hold: [] };
  const s = buildList(base({ manage }));
  assert.deepEqual([s[1].items.map((i) => i.label), s[1].others], [["Trade 1"], [{ account: "SMSF", n: 1 }]]);
  assert.equal(buildList(base({ manage, account: "All" }))[1].others, undefined);
});

test("a stock whose exit fired is on the list until it is logged", () => {
  const held = { rows: [{ ticker: "XYZ", status: "act", why: "below both lines", trades: [] }, { ticker: "OK", status: "hold", trades: [] }, { ticker: "RULE", status: "hold", trades: [{ state: "fired" }] }] };
  assert.deepEqual(labels(base({ held }), 1).slice(2), ["XYZ:todo", "RULE:todo"]);
  const wrap = { today: "2026-12-22", entries: [{ kind: "manage", key: "stock:XYZ", status: "done", ts: "2026-12-22T15:20:00-05:00" }], ends: [], day: null };
  assert.deepEqual(labels(base({ held, wrap }), 1).slice(2), ["XYZ:done", "RULE:todo"]);
});

test("tickets: a waiting one is to do, a trade or card on Stage says so, yesterday's staged ticket is not today's", () => {
  const t = (o: object) => ({ id: 7, status: "new", account: "MGN", symbol: "SPX", name: "BWB SPX 1 / 2 / 3", closing: false, created: "2026-12-22T15:10:00-05:00", ...o });
  const s = buildList(base({ tickets: { tickets: [t({}), t({ id: 8, closing: true, name: "Close Trade 1", status: "staged" }), t({ id: 9, status: "staged", created: "2026-12-21T15:10:00-05:00" })] } }));
  assert.equal(s[1].items[0].right!.text, "on Stage");
  assert.equal(s[1].items[0].state, "todo");   // he still has to say it is closed
  assert.deepEqual([s[2].items[0].right!.text, s[2].items[0].state], ["on Stage", "done"]);
  assert.deepEqual(s[3].items.map((i) => i.label), ["BWB SPX 1 / 2 / 3", "Stage", "Finish the day"]);
  assert.equal(s[3].items[1].right!.text, "1 to confirm");
});

test("Stage says in red when the staging process has stopped, whatever else waits there", () => {
  const stage = (process: unknown, over = {}) => buildList(base({ tickets: { tickets: [], process }, ...over }))[3].items.find((i) => i.label === "Stage")!;
  assert.deepEqual(stage({ alive: false }).right, { tone: "r", text: "not running" });
  assert.match(stage({ alive: false }).why, /Trading Hub button/);
  assert.equal(stage({ alive: true }).right!.text, "empty");
  assert.equal(stage(undefined).right!.text, "empty");   // not read yet is not "stopped"
  assert.equal(stage({ alive: false }, { staging: false }).right!.text, "off");
});

test("an order he said he would place by hand stays until it is placed, and goes away when it went to Stage", () => {
  const entries = [{ kind: "entry", key: "a14-1", label: "A14 · SPX", status: "to_place", account: "MGN", data: { ticket: "BWB SPX 1 / 2 / 3" } }];
  const wrap = { today: "2026-12-22", entries, ends: [], day: null };
  assert.equal(buildList(base({ wrap }))[3].items[0].label, "1 order to place");
  const tickets = { tickets: [{ id: 7, status: "staged", account: "MGN", symbol: "SPX", name: "BWB SPX 1 / 2 / 3", created: "2026-12-22T15:10:00-05:00" }] };
  assert.equal(buildList(base({ wrap, tickets }))[3].items[0].label, "Stage");
});

test("an order by hand is asked for once: a ticket of another account counts, and so does one that may have filled (BUG-229)", () => {
  const order = (account: string) => ({ kind: "entry", key: `a14-1@${account}`, label: "A14 · SPX", status: "to_place", account, data: { ticket: "BWB SPX 1 / 2 / 3" } });
  const tk = (over: object) => ({ id: 7, status: "staged", account: "SMSF", symbol: "SPX", name: "BWB SPX 1 / 2 / 3", created: "2026-12-22T15:10:00-05:00", ...over });
  const first = (t: object[], entries = [order("SMSF")]) => { const i = buildList(base({ account: "MGN", wrap: { today: "2026-12-22", entries, ends: [], day: null }, tickets: { tickets: t } }))[3].items.find((x) => x.pill?.text === "Place"); return i && [i.label, i.why]; };
  assert.deepEqual(first([]), ["1 order to place", "A14 · SPX, SMSF"]);
  assert.equal(first([tk({})]), undefined);
  for (const o of ["ended", "part_off", "filled", "sent_unseen"]) assert.equal(first([tk({ result: { orders: [o] } })]), undefined, o);
  for (const o of ["cancelled", "dropped"]) assert.ok(first([tk({ result: { orders: [o] } })]), o);
  assert.equal(first([tk({ status: "failed", result: { orders: [null] } })]), undefined);       // it has a line of its own until he has dealt with it
  assert.ok(first([tk({ status: "failed" })], [order("SMSF"), { kind: "manage", key: "ticket:7", label: "Ticket #7", status: "done", account: "SMSF", data: { ticket: "" } }]));
  assert.ok(first([tk({ account: "MGN" })]));       // the same trade in the other account is not this order
});

test("what he decided about a new trade is kept for each account (BUG-229)", () => {
  const e = (key: string, account: string | null, status: string, ts: string) => ({ kind: "entry", key, account, status, ts });
  const all = [e(entryKey("a14-SPX-0", "MGN"), "MGN", "passed", "1"), e(entryKey("a14-SPX-0", "SMSF"), "SMSF", "to_place", "2")];
  assert.notEqual(all[0].key, all[1].key); assert.equal(entryKey("x", "All"), "x"); assert.equal(entryKey("x", null), "x");
  assert.equal(entryLog(all, "a14-SPX-0", "MGN")!.status, "passed"); assert.equal(entryLog(all, "a14-SPX-0", "SMSF")!.status, "to_place"); assert.equal(entryLog(all, "a14-SPX-0", "All")!.status, "to_place");
  assert.equal(entryLog(all, "a14-SPX-0", "Borg"), undefined); assert.equal(entryLog([e("a14-SPX-0", "MGN", "passed", "1")], "a14-SPX-0", "MGN")!.status, "passed");      // kept before this change
});

test("next goes forward, wraps to what was skipped, and is null only when nothing is left", () => {
  const s = buildList(base());
  assert.equal(nextOf(s, "today/brief")!.label, "Trade 1");
  assert.equal(nextOf(s, tradeAt("MGN#2"))!.at, newAt("a14"));
  assert.equal(nextOf(s, "today/finish")!.label, "Trade 1");
  assert.equal(nextOf(buildList(base({ seen: new Set() })), "today/finish")!.label, "Trade 1");   // an open trade before an unread page
  assert.equal(nextOf(s, "today/new")!.label, "Finish the day");   // the overview row sits after the passing card
  const done = base({ manage: { status: "ok", due: [], hold: [] }, enter: { status: "ok", cards: [] }, wrap: { today: "d", entries: [], ends: [], day: { finished: "2026-12-22T15:50:00-05:00" } } });
  assert.equal(nextOf(buildList(done), "today/check"), null);
  assert.equal(leftOf(buildList(done)), 0);
});

test("a long list keeps what is to do and the row he is on, and counts the rest", () => {
  const due = Array.from({ length: 14 }, (_, i) => trade(i + 1, "exit", i < 8 ? { log: { status: "done", ts: "2026-12-22T15:01:00-05:00" } } : {}));
  const s = buildList(base({ manage: { status: "ok", due, hold: [] } })), at = tradeAt("MGN#2");
  const f = fitList(s, 20, at), shown = f[1].items;
  const rows = f.reduce((n, x) => n + 1 + x.items.length + (x.more ? 1 : 0) + (x.foot ? 1 : 0), 0);
  assert.ok(rows <= 20, `${rows} lines`);
  assert.equal(shown.length + f[1].more!, 14);
  assert.ok(shown.some((i) => i.at === at));
  assert.equal(shown.filter((i) => i.state === "todo").length, 6);
  assert.equal(rowOf(allItems(f), at) >= 0, true);
});

test("a staged ticket says what became of its orders, and one that was cancelled frees the trade", () => {
  const t = (orders: (string | null)[] | undefined, over = {}) => ({ id: 8, closing: true, name: "Close Trade 1", status: "staged", account: "MGN", symbol: "SPX", created: "2026-12-22T15:10:00-05:00", result: { orders }, ...over });
  assert.equal(inTws(t(["filled", "filled"]))!.text, "filled");
  assert.equal(inTws(t(["filled", "waiting"]))!.text, "in TWS: press Transmit (1 of 2)");
  assert.equal(inTws(t(["sent_unseen"]))!.text, "sent: transmit it in TWS");       // sent, never "in TWS": nothing has said so
  assert.equal(inTws(t(["filled", "working"]))!.id, "working");
  assert.equal(inTws(t(undefined)), null);
  assert.equal(inTws(t(["filled", null])), null);      // one of them unknown: no claim about the ticket
  const stage = (x: unknown) => buildList(base({ tickets: { tickets: [x] } }))[3].items.find((i) => i.label === "Stage")!.right!.text;
  assert.deepEqual([stage(t(["sent_unseen"])), stage(t(["waiting"])), stage(t(["filled"])), stage(t(undefined))], ["1 to transmit", "1 to transmit", "1 filled", "1 staged"]);
  assert.equal(buildList(base({ tickets: { tickets: [t(["filled", "waiting"])] } }))[1].items[0].right!.text, "transmit");
  const row = { name: "Trade 1", account: "MGN" };
  assert.equal(closingTicket([t(["filled"])], row)?.id, 8);
  assert.equal(closingTicket([t(["cancelled"])], row), null);
  assert.equal(closingTicket([t(["part_off"])], row), null);          // what is left can be sent again
  const look = (x: unknown) => buildList(base({ tickets: { tickets: [x] } }))[3].items.some((i) => i.pill?.text === "Look");
  assert.deepEqual([look(t(["filled"], { result: { orders: ["filled"], unconfirmed: false } })), look(t(undefined, { result: { unconfirmed: true } }))], [false, true]);
});

test("a ticket that part filled and was then cancelled stays to do until the day's log says it is dealt with", () => {
  const t = { id: 8, closing: true, name: "Close Trade 1", status: "staged", account: "MGN", symbol: "SPX", created: "2026-12-22T15:10:00-05:00", result: { orders: ["part_off"], unconfirmed: false } };
  const state = (entries: object[], over = {}) => buildList(base({ tickets: { tickets: [{ ...t, ...over }] }, wrap: { today: "2026-12-22", entries, ends: [], day: null } }))[3].items[0];
  const e = (o: object) => ({ kind: "manage", account: "MGN", status: "done", ts: "2026-12-22T15:30:00-05:00", key: "MGN#1", label: "Exit Trade 1", ...o });
  assert.deepEqual([state([]).state, state([]).pill!.text], ["todo", "Part"]);
  assert.equal(state([e({})]).state, "done");                                                   // the trade it closes was logged after it
  assert.equal(state([e({ key: "ticket:8", label: "Ticket #8" })]).state, "done");              // or the ticket itself
  for (const o of [{ ts: "2026-12-22T15:01:00-05:00" }, { status: "open" }, { account: "SMSF" }, { label: "Exit Trade 11", key: "MGN#11" }]) assert.equal(state([e(o)]).state, "todo");
  assert.equal(state([e({ key: "ticket:8" })], { status: "new", result: null }).state, "todo");  // a ticket waiting for his confirm is never logged away
});

test("a stock's roll or close on Stage shows on its row, and its day's log settles the ticket", () => {
  const held = { rows: [{ ticker: "XYZ", status: "act", why: "roll it", trades: [{ name: "XYZ diagonal", account: "SMSF" }] }] };
  const t = { id: 9, source: "stocks", symbol: "XYZ", account: "SMSF", name: "Roll XYZ diagonal", rolling: true, closing: false, status: "new", created: "2026-12-22T15:10:00-05:00" };
  const right = (tk: object, account = "SMSF") => buildList(base({ held, account, tickets: { tickets: [tk] } }))[1].items.find((i) => i.label === "XYZ")!.right!.text;
  assert.deepEqual([right(t), right({ ...t, rolling: false, closing: true, name: "Close XYZ diagonal" }), right({ ...t, status: "cancelled" }), right({ ...t, account: "MGN" }, "All")], ["on Stage", "on Stage", "stock", "stock"]);
  const log = (o: object) => [{ kind: "manage", key: "stock:XYZ", status: "done", ts: "2026-12-22T15:20:00-05:00", ...o }];
  assert.deepEqual([ticketLogged(t, log({})), ticketLogged(t, log({ status: "open" })), ticketLogged(t, log({ ts: "2026-12-22T15:00:00-05:00" })), ticketLogged({ ...t, rolling: false }, log({}))], [true, false, false, false]);
});

test("an index dip is on the list until its open has passed", () => {
  const due = { et: "Mon 28 Dec 09:30 ET", mel: "Tue 29 Dec 01:30 MEL", iso: "2026-12-28T09:30:00-05:00" };
  const row = (ticker: string, action: string | null, passed = false) => ({ ticker, status: action ? "ok" : "old", action, passed, due });
  const list = (rows: object[], now = Date.parse(due.iso) - 1) => buildList(base({ bounce: { rows: [], dips: { rows } }, now }))[2].items.filter((i) => i.at === "today/dips");
  const got = list([row("SPY", "buy"), row("QQQ", "add"), row("IWM", "sell")]);
  assert.deepEqual(got.map((i) => [i.label, i.pill?.text, i.right?.text]), [["SPY dip", "Buy", "Tue 29 Dec 01:30"], ["QQQ dip", "Add", "Tue 29 Dec 01:30"], ["IWM dip", "Sell", "Tue 29 Dec 01:30"]]);
  assert.equal(list([row("SPY", "buy", true), row("QQQ", "hold"), row("IWM", null)]).length, 0);
  assert.equal(list([row("SPY", "buy")], Date.parse(due.iso)).length, 0);   // the page stayed open over the open
});

test("a target order keeps its ticket for as long as it stands, and a roll counts as the trade's ticket", () => {
  const row = { name: "SPX fly", account: "MGN" }, old = "2026-11-02T10:00:00-05:00";
  const t = (orders: string[], over: object = {}) => ({ id: 7, name: targetName("SPX fly"), account: "MGN", standing: true, closing: true, status: "staged", staged: old, created: old, result: { orders }, ...over });
  assert.equal(targetTicket([t(["working"])], row)?.id, 7);
  for (const gone of ["filled", "cancelled", "ended", "dropped"]) assert.equal(targetTicket([t([gone])], row), null, gone);
  assert.equal(closingTicket([t(["working"])], row), null);                 // it waits: the trade still needs its own decision
  assert.equal(closingTicket([{ id: 8, name: "Roll SPX fly", account: "MGN", rolling: true, source: "index", status: "new" }], row)?.id, 8);
});
