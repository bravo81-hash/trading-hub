// The Trade finder's plain rules (src/tabs/model/findlogic.ts). Run: npm test
import assert from "node:assert/strict";
import { test } from "node:test";
import { at, firstView, keptView, leftOut, moveWords, runs, shortLegs, tidy, weekday, withPick, type Finds, type Found } from "../src/tabs/model/findlogic.ts";
import type { Scenario } from "../src/tabs/model/logic.ts";

test("a dragged price is rounded the way it is said", () => {
  assert.deepEqual([4.23, 63.3, 217.35, 612.4, 6283].map(tidy), [4.2, 63.5, 217, 610, 6280]);
});

test("the page starts without a view of its own, and forgets one that has passed", () => {
  const v = firstView(217.3, "2026-12-01");
  assert.equal(v.target, 217); assert.equal(v.by, "2027-01-15");
  assert.equal(weekday("2026-12-27"), "2026-12-25");
  assert.deepEqual(keptView({ target: 230, by: "2026-12-18" }, 217, "2026-12-01"), { target: 230, by: "2026-12-18" });
  assert.equal(keptView({ target: 230, by: "2026-11-30" }, 217, "2026-12-01"), null);
  assert.equal(keptView({ target: 900, by: "2026-12-18" }, 217, "2026-12-01"), null);
  assert.equal(keptView("x", 217, "2026-12-01"), null);
});

test("the move is said in words", () => {
  assert.equal(moveWords(106, 100), "up 6.0%"); assert.equal(moveWords(97, 100), "down 3.0%"); assert.equal(moveWords(100.1, 100), "about where it is now");
});

test("a trade fits on one row", () => {
  assert.equal(shortLegs([{ qty: 1, right: "P", strike: 190, expiry: "" }, { qty: -2, right: "P", strike: 212.5, expiry: "" }]), "+190P −2×212.5P");
});

test("the strip shows where a trade pays, cut where the P&L is zero", () => {
  assert.deepEqual(runs([90, 100, 110, 120], [-10, -10, 10, 10]), [[90, 105, false], [105, 120, true]]);
  assert.deepEqual(runs([1, 2], [5, 6]), [[1, 2, true]]);
  assert.equal(at([90, 100, 110], [0, 10, 0], 105), 5); assert.equal(at([90, 100], [0, 10], 90), 0);
  assert.equal(at([90, 100], [0, 10], 80), null); assert.equal(at([90, 100], [0, 10], 101), null);
});

const r = { key: "bull_call", name: "Bull call spread", lots: 3, legs: [{ qty: 1, right: "C", strike: 100, expiry: "2027-01-15" }, { qty: -1, right: "C", strike: 110, expiry: "2027-01-15" }] } as Found;
const s = (id: string, k: number): Scenario => ({ id, name: id, shape: null, lots: 1, legs: [{ qty: 1, right: "C", strike: k, expiry: "2027-01-15" }] });
test("a pick takes a free column, the last one when all are taken, and isn't added twice", () => {
  const a = withPick([s("A", 90)], r);
  assert.equal(a.id, "B"); assert.equal(a.sc.length, 2); assert.equal(a.sc[1].lots, 3);
  assert.deepEqual(withPick(a.sc, r), { sc: a.sc, id: "B" });
  const full = withPick([s("A", 1), s("B", 2), s("C", 3), s("D", 4)], r);
  assert.equal(full.id, "D"); assert.deepEqual(full.sc.map((x) => x.id), ["A", "B", "C", "D"]); assert.equal(full.sc[0].legs[0].strike, 1);
});

test("what was left out is counted, never hidden", () => {
  const x = { tried: 588, risk: 1000, out: { risk: 23, wide: 0, wrong: 281 } } as Finds;
  assert.equal(leftOut(x), "588 trades tried: 281 lose money if you're right, 23 risk more than $1,000 for one lot.");
});
