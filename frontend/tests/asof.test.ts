import assert from "node:assert/strict";
import { test } from "node:test";
import { asOf, emptyText, freshness, lostLine, PAGE_VIEWS, reading, rulesNow, session } from "../src/phone/asof.ts";

// Tuesday 22 Dec 2026: 14:00 UTC is 9:00 ET, 20:42 UTC on Monday is 15:42 ET
const BUILT = "2026-12-22T14:00:00+00:00", OLD = "2026-12-21T20:42:41+00:00", NEW = "2026-12-22T13:58:00+00:00";
const VIEWS = Object.values(PAGE_VIEWS).flat(), ACCOUNT = Object.keys(PAGE_VIEWS);
const live = { built: BUILT, kept: null, missing: {}, read_at: Object.fromEntries(VIEWS.map((v) => [v, NEW])) };
const at = (utc: string) => Date.parse(utc);
const copy = (read: string, built: string, more = {}) => ({ built, missing: {}, kept: null, read_at: Object.fromEntries(VIEWS.map((v) => [v, read])), ...more });

test("a page with no positions on it has no reading time; the others give theirs", () => {
  assert.equal(asOf(live, "review/"), null);
  assert.equal(asOf(live, "ideas/rules"), null);
  for (const p of ACCOUNT) { const a = asOf(live, p)!; assert.deepEqual([a.at, a.kept, a.late, a.lost], [NEW, false, false, []], p); }
});

test("every page with positions on it says a kept reading is old, with its own time and the reason", () => {
  const d = { ...live, read_at: Object.fromEntries(VIEWS.map((v) => [v, OLD])), kept: { at: OLD, views: VIEWS, why: { risk: "not read from TWS yet", "desk/live-positions": "No positions loaded yet" } } };
  for (const p of ACCOUNT) { const a = asOf(d, p)!; assert.equal(a.at, OLD, p); assert.ok(a.kept, p); }
  assert.match(asOf(d, "book/greeks")!.why!, /not read/);
});

test("one old view is enough, the oldest time counts, and only on the pages that use it", () => {
  const d = { ...live, read_at: { ...live.read_at, "risk/trades": OLD }, kept: { at: OLD, views: ["risk/trades"], why: {} } };
  assert.equal(asOf(d, "book/trades")!.at, OLD);
  assert.equal(asOf(d, "book/greeks")!.kept, false);
});

test("a hub left running with TWS closed is caught too: the copy is new, the reading isn't", () => {
  const a = asOf({ ...live, read_at: { ...live.read_at, pnl: OLD } }, "today/do")!;
  assert.deepEqual([a.at, a.kept, a.late], [OLD, false, true]);
});

test("a reading too old to stand in is named as missing with its reason", () => {
  const d = { ...live, read_at: {}, missing: { risk: "not read from TWS yet; the last reading (2026-12-10) is over 4 days old" } };
  const a = asOf(d, "book/greeks")!;
  assert.deepEqual([a.at, a.lost], [null, ["risk"]]);
  assert.match(a.why!, /over 4 days old/);
  assert.deepEqual(freshness(d, "book/greeks", "network", undefined, at("2026-12-22T14:05:00Z")).read, { text: "Some missing", tone: "warn" });
});

test("a copy from an older hub still says when its positions are from", () => {
  assert.equal(asOf({ built: BUILT, missing: {}, kept: { at: OLD, views: ["risk"] } }, "book/greeks")!.at, OLD);
});

test("the session: today once the market has opened, else the last weekday", () => {
  assert.deepEqual(session({}, at("2026-12-22T14:00:00Z")), { day: "2026-12-21", open: false });   // Tuesday 9:00 ET
  assert.deepEqual(session({}, at("2026-12-22T15:00:00Z")), { day: "2026-12-22", open: true });
  assert.deepEqual(session({}, at("2026-12-22T21:30:00Z")), { day: "2026-12-22", open: false });
  assert.deepEqual(session({}, at("2026-12-27T15:00:00Z")), { day: "2026-12-25", open: false });   // a Sunday: the last weekday
});

test("on a holiday the hub's own calendar wins: a copy built today says the market isn't open", () => {
  const d = { built: "2026-12-25T15:00:00Z", pnl: { session: "2026-12-24", in_session: false } };
  assert.deepEqual(session(d, at("2026-12-25T15:10:00Z")), { day: "2026-12-24", open: false });
  assert.equal(reading("2026-12-24T18:00:00Z", d, at("2026-12-25T15:10:00Z")).tone, "warn");   // 13:00 ET: an early close, the phone can't tell
});

test("in the session only today's reading is green, and only for 45 minutes", () => {
  const now = at("2026-12-22T20:10:00Z");   // 15:10 ET
  assert.deepEqual(reading("2026-12-22T20:02:00Z", {}, now), { text: "Today 15:02 ET", tone: "ok" });
  assert.deepEqual(reading("2026-12-22T17:00:00Z", {}, now), { text: "Old: 12:00 ET", tone: "warn" });
  assert.deepEqual(reading(OLD, {}, now), { text: "Old: Mon 15:42 ET", tone: "warn" });
  assert.equal(reading("2026-12-16T20:42:00Z", {}, now).text, "Old: Wed 15:42 ET");   // six days back: still one Wednesday
  assert.equal(reading("2026-12-15T20:42:00Z", {}, now).text, "Old: 15 Dec 15:42 ET");   // a week back "Tue" would read as today
});

test("after the close the closing reading is right, one from before it is not", () => {
  const night = at("2026-12-23T01:00:00Z");   // Tuesday 20:00 ET
  assert.deepEqual(reading("2026-12-22T20:58:00Z", {}, night), { text: "Tue's close", tone: "ok" });
  assert.equal(reading("2026-12-22T16:00:00Z", {}, night).tone, "warn");
  assert.equal(reading(OLD, {}, night).tone, "warn");
  assert.deepEqual(reading("2026-12-23T12:00:00Z", {}, at("2026-12-23T13:00:00Z")), { text: "Tue's close", tone: "ok" });   // read again before the next open
});

test("the copy's own age: amber after 45 minutes in the session, after 26 hours outside it, and when no newer one can be read", () => {
  const f = (built: string, now: string, err?: string) => freshness(copy(built, built), "today/do", "network", err, at(now)).pc;
  assert.deepEqual(f("2026-12-22T20:00:00Z", "2026-12-22T20:12:00Z"), { text: "PC 12 min ago", tone: "ok" });
  assert.equal(f("2026-12-22T19:00:00Z", "2026-12-22T20:12:00Z").tone, "warn");
  assert.equal(f("2026-12-22T21:10:00Z", "2026-12-23T08:00:00Z").tone, "ok");
  assert.equal(f("2026-12-22T21:10:00Z", "2026-12-23T08:00:00Z", "GitHub answered 502").tone, "warn");
});

test("ideas say when their own quotes were read; demo data never looks like a reading", () => {
  const now = at("2026-12-22T20:10:00Z"), d = copy(NEW, "2026-12-22T20:05:00Z", { index: { chain_ts: "2026-12-22T14:20:00-05:00" }, market: { term: { date: "2026-12-21" } } });
  assert.deepEqual(freshness(d, "ideas/index", "network", undefined, now).read, { text: "Old: 14:20 ET", tone: "warn" });
  assert.deepEqual(freshness(d, "ideas/market", "network", undefined, now).read, { text: "Closes of Mon 21", tone: "n" });
  assert.equal(freshness({ ...d, index: {} }, "ideas/index", "network", undefined, now).read!.tone, "warn");
  assert.deepEqual(freshness(d, "today/do", "demo", undefined, now), { pc: { text: "Demo data, not paired", tone: "n" }, read: null });
});

test("what a page can't show is said in words, with the hub's reason; an empty list never reads as nothing held", () => {
  const demo = "the hub is showing its demo book, not yours";
  const d = { ...live, missing: { "risk/trades": demo, "risk/plans": demo, "stocks/ideas": "the hub's last run used demo data, not the market" } };
  assert.equal(lostLine(d, "book/trades"), `Missing: open trades, exit plans (${demo})`);
  assert.equal(lostLine(d, "book/greeks"), null);
  assert.match(lostLine(d, "ideas/stocks")!, /stock ideas \(the hub's last run used demo data/);
  assert.equal(emptyText(d, "risk/trades", "No open trades."), `Not known: ${demo}.`);
  assert.equal(emptyText(live, "risk/trades", "No open trades."), "No open trades.");
  const kept = { at: OLD, views: ["risk/trades", "risk/plans"], why: {} };
  assert.equal(lostLine({ ...live, kept }, "book/trades"), null);   // a kept reading is on screen: the bar gives its time instead
  assert.equal(emptyText({ ...d, kept }, "risk/trades", "No open trades."), `Not known: ${demo}.`);   // both at once: missing wins
});

test("closes from over a week ago carry their month", () => {
  const now = at("2026-12-22T14:00:00Z"), page = (date: string) => freshness({ ...live, market: { term: { date } } }, "ideas/market", "network", undefined, now).read!.text;
  assert.equal(page("2026-12-21"), "Closes of Mon 21");
  assert.equal(page("2026-12-15"), "Closes of 15 Dec");
  assert.equal(page("2026-11-24"), "Closes of 24 Nov");
});

test("a copy that is behind a session no longer vouches for days left or closes; what fired stays, with its day", () => {
  const checks = [{ id: "time", basis: "days", state: "ok", text: "59 days left" }, { id: "strike", basis: "close", state: "ok", text: "Above the short strike" }, { id: "x", basis: "close", state: "fired", text: "Closed at 88" }];
  const states = (built: string, now: string) => rulesNow({ checks, old: "x" }, null, { built }, at(now)).checks.map((c) => c.state);
  const fri = "2026-12-18T21:30:00Z";                                                             // Friday 16:30 ET
  assert.deepEqual(states(fri, "2026-12-19T15:00:00Z"), ["ok", "ok", "fired"]);                    // Saturday
  assert.deepEqual(states(fri, "2026-12-21T15:00:00Z"), ["missing", "ok", "fired"]);               // Monday 10:00: no newer close yet
  assert.deepEqual(states(fri, "2026-12-21T21:05:00Z"), ["missing", "missing", "fired"]);          // Monday, after the close
  assert.deepEqual(states("2026-12-18T15:00:00Z", "2026-12-19T15:00:00Z"), ["ok", "missing", "fired"]);   // built before Friday's close
  const r = rulesNow({ checks, old: "x" }, null, { built: fri }, at("2026-12-22T21:05:00Z")).checks;
  assert.match(r[0].text, /^Not checked since Fri 18\. Before: 59 days left/);
  assert.match(r[2].text, /^On Fri 18: Closed at 88/);
});

test("on an old copy the P&L rules of a held trade are not checked; days and dated closes still stand", () => {
  const checks = [{ id: "profit", basis: "marks", state: "fired", text: "52% of the credit made: take it" }, { id: "strike", basis: "close", state: "fired", text: "Closed at 88 on 21 Dec" }, { id: "time", basis: "days", state: "ok", text: "59 days left" }];
  const now = at("2026-12-22T20:10:00Z");
  assert.deepEqual(rulesNow({ checks }, "2026-12-22T20:02:00Z", {}, now), { checks, old: null });
  const r = rulesNow({ checks }, "2026-12-22T15:00:00Z", {}, now);
  assert.deepEqual(r.checks.map((c) => c.state), ["missing", "fired", "ok"]);
  assert.match(r.checks[0].text, /^Not checked on today's prices\. Before: 52%/);
  assert.equal(r.old, "option prices from 10:00 ET");
  assert.match(rulesNow({ checks }, null, {}, now).old!, /no time/);
  assert.equal(rulesNow({ checks, old: "the option price reading is 40 minutes old" }, "2026-12-22T20:02:00Z", {}, now).old, "the option price reading is 40 minutes old");
});
