import assert from "node:assert/strict";
import { test } from "node:test";
import { book, byName, checks, cover, follows, needs, order, placeOf, quarter, sizeFor, toolsFor, unit, withHedge, type Exposure, type Item } from "../src/tabs/risk/trades/hedge.ts";

const item = (id: string, account: string, underlying: string, slope: number[], corr: number | null = 1): Item => ({ id, name: id, account, underlying, beta: 1, corr, slope, pnl: [-20 * slope[0], 0, 5 * slope[2]] });
const d = {
  status: "ok", moves: [-10, 0, 5], spx: 7000, spy: null, put: { strike: 665, expiry: "2027-02-05", iv: 0.2, cost: 600, pnl: [3500, 0, -300], slope: [-60, -15, -5] }, put_why: null,
  margin: { MES: 3000, asof: "" }, share_margin: 0.3, skipped: [], beta_guessed: [], triggers: { trend: {}, curve: {} }, level: { value: 1.5, own: false },
  accounts: [{ id: "MGN", smsf: false, nav: 100_000, excess: 50_000 }, { id: "SMSF", smsf: true, nav: 300_000, excess: 90_000 }],
  items: [item("a", "MGN", "SPX", [2100, 700, 300]), item("b", "SMSF", "NVDA", [500, 350, 300], 0.6)],
} as Exposure;

test("one MES is $5 a point, an ES ten of them, and both work against a long book", () => {
  assert.equal(unit(d, "MES", true)!.slope[1], -350);
  assert.equal(unit(d, "ES", true)!.slope[1], -3500);
  assert.equal(unit(d, "MES", false)!.slope[1], 350);
  assert.equal(unit(d, "SPY", true)!.value, 700);                    // no SPY price: a tenth of the index
  assert.deepEqual(unit(d, "MES", true)!.pnl.map((x) => x + 0), [3500, 0, -1750]);
  assert.equal(unit({ ...d, spx: null }, "MES", true), null);
  assert.equal(unit(d, "PUT", false), null);
});

test("a hedge that balances today covers less after a fall", () => {
  const b = book(d.items.filter((i) => i.account === "MGN"), 3), u = unit(d, "MES", true), n = sizeFor(b.slope[1], u, 1, 1);
  assert.equal(n, 2);
  assert.equal(withHedge(b, u, n).slope[1], 0);
  assert.equal(cover(b.slope[1], u, n, 1), 1);
  assert.ok(Math.abs(cover(b.slope[0], u, n, 0)! - 1 / 3) < 1e-9);
  assert.equal(sizeFor(b.slope[0], u, 0, 1), 6);
  assert.equal(sizeFor(b.slope[1], u, 1, 0.5), 1);
});

test("a short book is balanced by buying", () => {
  const u = unit(d, "MES", false);
  assert.equal(sizeFor(-700, u, 1, 1), 2);
  assert.equal(order(d, "MES", 2, false, "2026-12-24"), "BUY 2 MES MAR 2027");
});

test("the SMSF is never offered futures or anything sold short", () => {
  const smsf = d.accounts[1];
  assert.deepEqual(toolsFor(smsf, true), ["PUT", "SH"]);
  assert.deepEqual(toolsFor(smsf, false), ["SPY"]);
  assert.equal(placeOf(d.accounts, "All")!.id, "MGN");               // though the SMSF is bigger
  assert.equal(placeOf(d.accounts, "SMSF")!.id, "SMSF");
  for (const t of toolsFor(smsf, true)) assert.match(order(d, t, 1, true, "2026-12-24"), /^BUY/);
});

test("money it ties up", () => {
  const of = (t: "MES" | "ES" | "SPY" | "PUT" | "SH", n: number, long = true) => needs(d, t, unit(d, t, long)!, n, long);
  assert.equal(of("MES", 2), 6000);
  assert.equal(of("ES", 1), 30_000);
  assert.equal(of("SPY", 100), 21_000);
  assert.equal(of("SPY", 100, false), 70_000);                       // bought, not sold short: paid in full
  assert.equal(of("PUT", 2), 1200);
  assert.equal(of("SH", 3), 3000);
});

test("the future rolls to the next quarter in its last week", () => {
  assert.equal(quarter("2026-12-24"), "MAR 2027");
  assert.equal(quarter("2027-03-10"), "MAR 2027");
  assert.equal(quarter("2027-03-12"), "JUN 2027");
  assert.equal(quarter("2026-12-01"), "DEC 2026");
});

test("names are added up, and the ones that don't fit stay in the sum", () => {
  const rows = byName([...d.items, item("c", "MGN", "SPX", [1, 50, 1]), item("e", "MGN", "GLD", [1, 9, 1], 0.1), item("f", "MGN", "XLE", [1, -4, 1], null)], 1, 3);
  assert.deepEqual(rows.map((r) => [r.u, r.v]), [["SPX", 750], ["NVDA", 350], ["2 others", 5]]);
  assert.deepEqual([1, 0.5, 0.1, null].map(follows), ["well", "partly", "hardly", "unknown"]);
});

test("a size from part of the book says so first, and what else to know follows", () => {
  const texts = (x: Exposure, acct: string, t: Parameters<typeof checks>[2], n: number) => checks(x, acct, t, n, true).map((c) => c.text);
  assert.deepEqual(texts(d, "MGN", "MES", 1), []);
  const gap = { ...d, skipped: [{ name: "SPX puts", account: "MGN", why: "no price", size: true }, { name: "BHP", account: "SMSF", why: "priced in AUD", size: false }] };
  assert.ok(checks(gap, "MGN", "MES", 1, true)[0].stop && !checks(gap, "SMSF", "SH", 1, true).some((c) => c.stop));
  assert.match(texts(d, "All", "MES", 1)[0], /Sits in MGN: a gain there can't cover a loss in SMSF/);
  assert.match(texts(d, "MGN", "MES", 3)[0], /turns you short/);
  assert.match(texts(d, "MGN", "MES", 20)[0], /more than MGN has spare/);
  assert.match(texts(d, "MGN", "PUT", 1)[0], /not a quote/);
  assert.match(order(d, "PUT", 1, true, "2026-12-24"), /model about 6\.00 each, check the quote/);
  assert.match(texts({ ...d, beta_guessed: ["SPX"] }, "MGN", "MES", 1)[0], /one for one/);
});

test("the risk graph a month on: futures keep their line, a copy without it draws nothing", () => {
  const items = d.items.map((i) => ({ ...i, later: i.pnl.map((v) => v + 50) })), x = { ...d, items, put: { ...d.put!, later: [3400, -90, -400] } } as Exposure, b = book(items, 3);
  assert.deepEqual(b.later, b.pnl.map((v) => v + 100));
  assert.deepEqual(withHedge(b, unit(x, "MES", true), 2).later!.map((v, j) => Math.round(v - b.later![j])), [7000, 0, -3500]);
  assert.equal(withHedge(b, unit(x, "PUT", true), 1).later![1], b.later![1] - 90);
  assert.equal(book(d.items, 3).later, null);
  assert.equal(withHedge(book(d.items, 3), unit(d, "MES", true), 2).later, null);
  assert.equal(withHedge(b, unit(d, "PUT", true), 1).later, null);
});
