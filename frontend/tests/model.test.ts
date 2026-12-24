// The Modeler's own rules (src/tabs/model/logic.ts).
import assert from "node:assert/strict";
import { test } from "node:test";
import { addLeg, alive, best, freeSlot, legWords, lotsThatFit, restore, shiftExpiry, shiftStrikes, ticketsOf, type Head, type Leg, type Result } from "../src/tabs/model/logic.ts";

const E = ["2026-12-18", "2027-01-15", "2027-02-19"];
const head = { expiries: E.map((expiry) => ({ expiry, dte: 17, monthly: true, iv: .3, read: true })), strikes: { [E[0]]: "XYZ", [E[1]]: "XYZ", [E[2]]: [90, 100, 110] }, classes: { XYZ: [90, 95, 100, 105, 110] } } as unknown as Head;
const L = (qty: number, strike: number, expiry = E[1], right: "C" | "P" = "C"): Leg => ({ qty, strike, expiry, right });

test("the same contract is one leg, and one that nets to nothing is gone", () => {
  assert.deepEqual(addLeg([L(1, 100)], L(1, 100)), [L(2, 100)]);
  assert.deepEqual(addLeg([L(1, 100)], L(-1, 100)), []);
  assert.equal(addLeg([L(1, 100)], L(1, 100, E[0])).length, 2);
});

test("a structure moves whole or not at all", () => {
  assert.deepEqual(shiftStrikes(head, [L(1, 95), L(-1, 105)], 1), [L(1, 100), L(-1, 110)]);
  assert.equal(shiftStrikes(head, [L(1, 100), L(-1, 110)], 1), null);
  assert.deepEqual(shiftExpiry(head, [L(1, 95, E[0]), L(-1, 100, E[1])], 1), [L(1, 95, E[1]), L(-1, 100, E[2])]);
  assert.equal(shiftExpiry(head, [L(1, 95, E[2])], 1), null);
});

test("the best figure is marked only when there is one", () => {
  assert.equal(best([1, 3, 2], "up"), 1); assert.equal(best([null, 3, 2], "down"), 2);
  assert.equal(best([3, 3], "up"), null); assert.equal(best([3], "up"), null); assert.equal(best([1, 2], null), null);
});

test("lots that fit are the fewest any limit allows, and a limit that can't be checked is not a yes", () => {
  const f = (limit: number, base: number[] | null, lot: number[] | null) => ({ label: "x", limit, base, lot }) as never;
  assert.equal(lotsThatFit([f(3, [-1], [-.5]), f(5, [0], [-1])]), 4);
  assert.equal(lotsThatFit([f(3, null, null), f(5, [0], [-1])]), null);
  assert.equal(lotsThatFit([]), null);
});

const result = (mode: string, off: Leg[], on: Leg[], combined = true) => ({ lots: 1, legs: [...off, ...on].map((l) => ({ ...l, cls: "XYZ", mid: 2 })), figures: { max_loss: -300 }, order: { mode, off, on, why: null }, combined: combined ? {} : undefined }) as unknown as Result;
test("what reaches Stage: one new trade, one close, one roll, or two tickets with the close first", () => {
  const roll = ticketsOf(result("roll", [L(2, 100)], [L(-2, 105, E[2])]));
  assert.equal(roll.length, 1); assert.equal(roll[0].kind, "roll"); assert.equal(roll[0].lots, 2); assert.deepEqual(roll[0].legs.map((l) => l.qty), [1, -1]);
  assert.deepEqual(ticketsOf(result("two", [L(1, 100)], [L(-1, 105)])).map((t) => t.kind), ["close", "new"]);
  const fresh = ticketsOf({ ...result("new", [], [L(1, 100), L(-1, 105)], false), lots: 3 } as Result)[0];
  assert.equal(fresh.lots, 3); assert.equal(fresh.maxLoss, 100); assert.equal(fresh.legs[0].tradingClass, "XYZ");
});

test("saved work comes back clean, and only while its expiries are listed", () => {
  const kept = restore([{ id: "A", name: "x", lots: 0, legs: [L(1, 100)] }, { id: "B", legs: [{ ...L(1, 100), qty: 1.5 }] }, null, "junk"]);
  assert.deepEqual(kept.map((s) => [s.id, s.lots]), [["A", 1]]);
  assert.equal(restore("nonsense").length, 0);
  assert.equal(alive(head, [{ ...kept[0], legs: [L(1, 100, "2026-11-20")] }]).length, 0);
  assert.equal(freeSlot(kept), "B");
  assert.equal(legWords([L(2, 97.5), L(-1, 105)]), "+2 97.5C / −1 105C");
});
