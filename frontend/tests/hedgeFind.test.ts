import assert from "node:assert/strict";
import { test } from "node:test";
import { howMany, makersOf, marketSay, orderText, propose, riskOn, rowsOf, takes, tooDear, unsure, type HAcct, type Hedges, type HTool, type Holding, type View } from "../src/tabs/risk/trades/hedgeFind.ts";

const leg = (qty: number, strike: number, price: number) => ({ qty, strike, right: "P", expiry: "2027-02-19", iv: 0.2, price });
const tools: HTool[] = [
  { id: "put", name: "Put", say: "", legs: [leg(1, 6650, 90)], price: 900, idle: 12 }, { id: "spread", name: "Spread", say: "", legs: [leg(1, 6650, 90), leg(-1, 5950, 30)], price: 600, idle: 6 },
  { id: "far", name: "Far", say: "", why: "no price" }, { id: "mes", name: "MES", say: "", price: 0, idle: 0, margin: 3400 }];
const a = { bad: -20_000, sizes: { put: [[1, -18_000, 900], [2, -16_000, 800], [3, -14_000, 700]], spread: [[1, -18_800, 950], [2, -17_600, 900], [3, -16_400, 850], [4, -15_200, 800]], mes: [[1, -18_000, 1000], [2, -16_000, 1000], [3, -14_000, 1000]] } } as unknown as HAcct;

test("each hedge takes the largest size inside the budget, the most helpful first", () => {
  const got = propose({ tools }, a, 24);
  assert.deepEqual(got.map((o) => [o.t.id, o.n, o.cut]), [["spread", 4, 4800], ["put", 2, 4000], ["mes", 3, 6000]]);   // MES: the first size that helps as much as the best paid one
  assert.deepEqual(got.map((o) => o.day), [24, 24, 0]);
});

test("ranked by the lesser of the two readings", () => {
  const b = { ...a, full: -50_000, sizes: { put: [[2, -16_000, 800, -44_000]], spread: [[4, -15_200, 800, -48_500]] } } as unknown as HAcct;
  assert.deepEqual(propose({ tools }, b, 24).map((o) => [o.t.id, o.cut]), [["put", 4000], ["spread", 1500]]);
});

test("a size nobody could check against the spare money says so", () => {
  const at = (excess: number | null) => unsure({ ...a, place: "MGN", excess } as HAcct, 5000);
  assert.match(at(null)!, /isn't known/);
  assert.match(at(4000)!, /more than MGN has spare/);
  assert.equal(at(6000), null);
});

test("nothing inside the budget: the free one takes a quarter off and the dear ones are named", () => {
  assert.deepEqual(propose({ tools }, a, 1).map((o) => [o.t.id, o.n]), [["mes", 3]]);
  assert.deepEqual(tooDear({ tools }, a, 6).map((x) => x.t.id), ["put"]);
  assert.deepEqual(rowsOf(tools[2], a), []);
});

test("sizes read as SPX or SPY and the order carries that strike and price", () => {
  const put = tools[0];
  assert.deepEqual([howMany({ t: put, n: 3 }, false).unit, howMany({ t: put, n: 20 }, false).unit, howMany({ t: put, n: 20 }, true).unit], ["SPY", "SPX", "SPY"]);   // Stage has no route for XSP
  assert.equal(orderText({ t: put, n: 3 }, false, "2026-12-26"), "BUY 3 SPY 19 FEB 2027 665 PUT (model about 9.00)");
  assert.equal(orderText({ t: tools[1], n: 20 }, false, "2026-12-26"), "BUY 2 SPX 19 FEB 2027 6650 PUT (model about 90.00)\nSELL 2 SPX 19 FEB 2027 5950 PUT (model about 30.00)\nAs ONE combo order, limit near 60.00 debit");
  assert.match(orderText({ t: tools[3], n: 2 }, false, "2026-12-26"), /^SELL 2 MES /);
  assert.deepEqual([takes({ t: put, n: 2 }), takes({ t: tools[3], n: 2 }), takes({ t: { ...put, price: -70 }, n: 2 })], [1800, 6800, 0]);
});

test("who makes the bad end: by trade, by ticker, and small ones together", () => {
  const item = (id: string, underlying: string, strategy: string | null): Holding => ({ id, name: id, account: "MGN", underlying, strategy });
  const v = { by: { a: [-500, 1], b: [-300, 1], c: [200, 1], d: [-20, 0], e: [0.2, 0] } } as unknown as View, items = [item("a", "SPX", "A14"), item("b", "SPX", "HV7"), item("c", "RUT", "A14"), item("d", "SPY", null), item("e", "X", null)];
  assert.deepEqual(makersOf({ items }, v, "trade").map((m) => m.id), ["a", "b", "d", "c"]);
  assert.deepEqual(makersOf({ items }, v, "ticker").map((m) => [m.id, m.v]), [["SPX", -800], ["SPY", -20], ["RUT", 200]]);
  const few = makersOf({ items }, v, "trade", 3);
  assert.equal(few.length, 3);
  assert.equal(few.reduce((s, m) => s + m.v, 0), -620);
});

test("the market behind the bad end in words", () => {
  const say = (down: number, move: number) => marketSay({ market: { move, vix: 24.4, down } } as View, "week");
  assert.equal(say(1, -4.3), "It comes from a falling market: on average S&P down 4.3% in a week, VIX near 24.");
  assert.match(say(0, 3), /rising market/);
  assert.match(say(0.5, 0), /both sides: 50%/);
});

test("what a hedge takes counts the sold leg, and a combo that pays you is a credit", () => {
  const back: HTool = { id: "crash", name: "Crash", say: "", legs: [leg(-1, 6700, 100), leg(2, 6000, 45)], price: -100, need: 6900, idle: 0 };
  assert.equal(takes({ t: back, n: 2 }), 13_800);
  assert.match(orderText({ t: back, n: 1 }, false, "2026-12-26"), /limit near 1\.00 credit$/);
});

test("the risk graph adds the hedge at its size, on the day picked, and is missing in an older copy", () => {
  const d = { risk_moves: [-10, 0, 10], risk_days: [0, 30] } as unknown as Hedges, b = { ...a, risk: [[-900, 0, 200], [-950, 100, 180]] } as unknown as HAcct;
  const put = { ...tools[0], risk: [[300, 0, -50], [280, -60, -90]] };
  assert.deepEqual(riskOn(d, b, 1, [{ t: put, n: 2 }]), { moves: [-10, 0, 10], now: [-950, 100, 180], hedged: [[-390, -20, 0]] });
  assert.deepEqual(riskOn(d, b, 0, [])?.hedged, []);
  assert.equal(riskOn(d, b, 0, [{ t: tools[0], n: 1 }]), null);
  assert.equal(riskOn(d, a, 0, []), null);
  assert.equal(riskOn(d, b, -1, []), null);
});
