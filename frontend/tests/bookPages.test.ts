// The new layout's Book (C32 step 2): which page an address opens, and the sums behind Now, What if and Limits, on the PC and on the phone.
import assert from "node:assert/strict";
import { test } from "node:test";
import { BOOK, bookAt, earns, endings, gridOf, isNewPage, madeToday, names, roomWords, tightest } from "../src/desk/bookLogic.ts";
import { addressOf, carries, endsWhen, madeNow, PAGES, pageOf } from "../src/phone/desk/pages.ts";
import { changes, isOff, keepWords, without } from "../src/tabs/risk/trades/limitRules.ts";
import { VIEWS } from "../src/shell/nav.ts";
import { placeOf } from "../src/desk/logic.ts";

test("every page Book had is still one click away", () => {
  const have = new Set(BOOK.flatMap((p) => [p.at, ...p.more.map((m) => m.at.split("?")[0])]));
  const lost = VIEWS.filter((v) => placeOf(v.at) === "book" && !have.has(v.at)).map((v) => v.at);
  assert.deepEqual(lost, []);
  for (const p of BOOK) { assert.equal(placeOf(p.at), "book"); assert.equal(bookAt(p.at)!.page.id, p.id); for (const m of p.more) { const [at, q] = m.at.split("?v="); const b = bookAt(at, q)!; assert.equal(b.page.id, p.id); assert.equal(b.more, m.at); assert.equal(isNewPage(at, q), false); } }
  assert.equal(isNewPage("risk/book"), true);
  assert.equal(isNewPage("risk/book", "full"), false);
  assert.equal(isNewPage("risk/manage"), false);
  assert.equal(bookAt("today/list"), null);
});

test("missing is named, never counted as nothing", () => {
  const n = names({ id: "All", now: { delta: 40, theta: 0, vega: 0 }, left: [], names: [{ name: "SPX", delta: -50 }, { name: "GLD", delta: 0 }, { name: "RUT", delta: 90 }] });
  assert.deepEqual(n.map((b) => [b.name, b.v]), [["RUT", 90], ["SPX", -50]]);
  const m = madeToday({ A: { currency: "USD", by_ticker: { SPX: { daily: 10 }, KO: { daily: null } } }, B: { currency: "AUD", by_ticker: { SPX: { daily: -20 } } } }, ["A", "B"]);
  assert.deepEqual([m.bars.map((b) => [b.name, b.sub, b.v, b.ccy]), m.missing], [[["SPX", "B", -20, "AUD"], ["SPX", "A", 10, "USD"]], ["KO in A"]]);
  assert.deepEqual([roomWords(null, 3), roomWords(2, null), roomWords(4, 3), roomWords(2, 3)], ["not known", "no limit", "1.0 over", "1.0 left"]);
  assert.deepEqual(earns([{ key: "A", margin: 1000, theta_day: 5 }, { key: "B", margin: 1000, theta_day: null }, { key: "C", margin: 0, theta_day: 5 }]), [{ key: "A", pct: 15 }]);
});

test("what ends when: nearest first, the rest in one last column", () => {
  const rows = ["2027-03-01", "2027-01-15", "2027-02-01", "2027-01-15"].map((expiry, i) => ({ id: String(i), name: `SPX T${i}`, account: "A", expiry, dte: 1, do: i === 3 ? { rank: 0, tone: "r", label: "Stop" } : { rank: 5, tone: "g" } }));
  const e = endings(rows, 2);
  assert.deepEqual(e.map((x) => [x.date, x.later ?? 0, x.trades.map((t) => t.id)]), [["2027-01-15", 0, ["3", "1"]], ["2027-02-01", 2, ["2", "0"]]]);
  assert.equal(e[0].trades[0].tone, "r");
});

test("the grid keeps the moves he meets, and Limits opens on the fullest account", () => {
  const g = gridOf([-20, -10, -5, 0, 5, 10], [{ key: "usual" }, { key: "crash" }, ...[-5, 0, 5, 10, 20].map((iv) => ({ key: "iv", iv }))]);
  assert.deepEqual(g, { cols: [1, 2, 3, 4], rows: [0, 1, 5, 4, 3, 2] });
  const use: Record<string, { pct: number | null; limit: number | null }[]> = { A: [{ pct: 5, limit: 10 }], B: [{ pct: 9, limit: 10 }], C: [{ pct: null, limit: 10 }] };
  assert.equal(tightest([{ label: "A" }, { label: "B" }, { label: "C" }], (l) => use[l]), "B");
});

test("phone: an address of the first layout opens the same page", () => {
  assert.deepEqual([addressOf(null, null), addressOf("trades", null), addressOf("whatif", "past"), addressOf("whatif", null), addressOf("gone", "x")], ["now", "trades", "whatif/past", "whatif/stress", "now"]);
  for (const at of ["trades", "greeks", "stocks", "limits", ...["move", "likely", "hedge", "find", "stress", "past"].map((x) => `whatif/${x}`)]) assert.ok(PAGES.some((p) => p.at === at || p.more.some((m) => m.at === at)), at);
  assert.equal(pageOf("whatif/hedge").id, "hedge");
});

test("phone: Now names what it doesn't know", () => {
  const d = { built: "2026-12-30T20:00:00Z", greeks: { views: [{ id: "All", names: [{ name: "SPX", delta: -2 }], left: ["KO CSP"] }] }, pnl: { accounts: [{ alias: "A", by_ticker: [{ t: "SPX", pnl: 5 }, { t: "KO", pnl: null }] }] },
    trades: [{ id: "1", underlying: "SPX", first_exp: "2027-02-19" }, { id: "2", underlying: "RUT", legs: [{ expiry: "2027-01-15" }, { expiry: "2027-01-08" }] }, { id: "3", underlying: "X" }] };
  assert.deepEqual([carries(d).rows, carries(d).missing], [[{ id: "SPX", name: "SPX", v: -2 }], ["KO CSP"]]);
  assert.deepEqual(carries({}), { rows: [], missing: [] });
  assert.deepEqual([madeNow(d).rows.map((r) => r.v), madeNow(d).missing], [[5], ["KO"]]);
  assert.deepEqual(endsWhen(d).map((e) => [e.id, e.date, e.dte]), [["2", "2027-01-08", 9], ["1", "2027-02-19", 51]]);
});

test("Keep names every change it makes, in every account, and what it switches off", () => {
  const draft = { "stress@SMSF": null, "trade@MGN": 2, "crash@Borg": null, "ids:A14": null };
  const ch = changes({ stress: 10, trade: 3, crash: 20, "ids:A14": 5 }, draft, ["MGN", "SMSF"]);
  assert.deepEqual(ch.map((c) => [c.acct, c.from, c.to, isOff(c)]).sort(), [["Borg", 20, null, true], ["MGN", 3, 2, false], ["SMSF", 10, null, true], [null, 5, null, false]].sort());
  assert.deepEqual([keepWords([]), keepWords(ch), keepWords(ch.filter(isOff)), keepWords(ch.filter((c) => c.to === 2))], ["Nothing to keep yet", "Keep these 4 limits, 2 switch off", "Switch these 2 limits off", "Keep this limit"]);
  assert.deepEqual(Object.keys(without(draft, "stress@SMSF")), ["trade@MGN", "crash@Borg", "ids:A14"]);
});
