// The Manage board's own rules (src/tabs/manage/logic.ts).
import assert from "node:assert/strict";
import { test } from "node:test";
import { flags, inWords, measuresFor, nearest, rollCombo, show, tint, type Cell } from "../src/tabs/manage/logic.ts";

const cell = (o: Partial<Cell> = {}) => ({ strike: 105, expiry: "2026-12-25", ok: true, net: 1.5, notes: [],
  order: { lots: 2, legs: [{ qty: 1, strike: 102, right: "C", expiry: "2026-12-04" }, { qty: -1, strike: 105, right: "C", expiry: "2026-12-25" }] }, ...o }) as unknown as Cell;

test("the order in words is for the whole position, and Stage gets one combo and its lots", () => {
  assert.equal(inWords(cell(), (e) => e.slice(5)), "Buy back 2× 102C 12-04, sell 2× 105C 12-25");
  assert.deepEqual(rollCombo(cell()), { lots: 2, combo: { name: "Roll", legs: cell().order.legs } });
});

test("cash is red below zero and one green above it: the most cash is not the best roll", () => {
  const net = measuresFor("diagonal")[0], all = [-2, -1, .5, 9];
  assert.deepEqual([tint(net, -2, all), tint(net, -1, all), tint(net, .5, all) === tint(net, 9, all)], [-1, -.5, true]);
  const delta = measuresFor("diagonal").find((m) => m.id === "delta")!;
  assert.equal(tint(delta, .3, [.1, .3]), 0);   // no delta is better than another
  assert.equal(tint(net, null, all), 0);
});

test("figures keep their sign and a missing one is a dash", () => {
  const [net] = measuresFor("zebra"), at = measuresFor("zebra").find((m) => m.id === "at")!;
  assert.deepEqual([show(net, 1.5), show(net, -1.5), show(net, null), show(at, 1234), show(at, -12_345)], ["+1.50", "−1.50", "—", "+1.2k", "−12k"]);
});

test("only what is wrong gets a letter", () => {
  assert.equal(flags(cell({ notes: [{ id: "earnings", bad: true, text: "" }, { id: "wide", bad: false, text: "" }] })), "E");
});

test("with little room the strikes furthest from the picks and the price go first", () => {
  assert.deepEqual(nearest([130, 120, 110, 105, 100, 95, 80], 4, [105, 101]), [110, 105, 100, 95]);
  assert.deepEqual(nearest([110, 100], 5, [100]), [110, 100]);
  assert.deepEqual(nearest([110, 100, 90], 2, []), [110, 100]);
});
