// The Modeler's own rules (src/tabs/model/logic.ts).
import assert from "node:assert/strict";
import { test } from "node:test";
import { addLeg, alive, axisDays, best, closes, cone, deltaFlip, flipText, freeSlot, inSight, legWords, lotsThatFit, netLegs, recent, restore, rowsOf, shiftExpiry, shiftStrikes, undrag, slide, ticketsOf, type Head, type Leg, type Result } from "../src/tabs/model/logic.ts";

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
  assert.deepEqual(roll[0].legs.map((l) => l.opens), [undefined, true]);   // the hub refuses it if the new leg would close another trade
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

test("the chart runs to the last expiry on weekdays, and the cone widens with the root of time", () => {
  const d = axisDays("2026-12-01", "2027-01-15");
  assert.equal(d[0], "2026-12-02"); assert.ok(d.includes("2027-01-15")); assert.ok(d.every((x) => ![0, 6].includes(new Date(x).getUTCDay())));
  assert.ok(axisDays("2026-12-01", null).length >= 30); assert.ok(axisDays("2026-12-01", "2028-01-21").length < 90);
  const c = cone(100, .365, "2026-12-01", ["2026-12-02", "2027-12-01"]);
  assert.deepEqual(c[0], [100, 100]); assert.ok(Math.abs(c[2][1] - 136.5) < .01); assert.ok(c[1][1] < 102);
  assert.deepEqual(cone(100, null, "2026-12-01", ["2026-12-02"]), []);          // no volatility: no cone, not a flat one
  assert.ok(inSight(105, 90, 110)); assert.ok(!inSight(50, 90, 110));
});

test("a change on top of what he holds: a leg closed is gone, the rest adds up", () => {
  assert.deepEqual(netLegs([L(2, 95), L(-1, 100)], [L(1, 100), L(-1, 105)]), [L(2, 95), L(-1, 105)]);
  const held = [L(1, 95)]; netLegs(held, [L(1, 95)]); assert.deepEqual(held, [L(1, 95)]);   // his own legs are not touched
});

test("a diagonal warns when the short call moves nearly as much as the long one, and only a diagonal", () => {
  const g = (qty: number, expiry: string, delta: number | null, right = "C") => ({ qty, right, expiry, delta });
  assert.equal(deltaFlip([g(1, E[2], .8), g(-1, E[0], .5)]), null);
  const near = deltaFlip([g(1, E[2], .8), g(-1, E[0], .77)])!, over = deltaFlip([g(1, E[2], .8), g(-1, E[0], .9)])!;
  assert.equal(near.state, "near"); assert.equal(over.state, "over"); assert.match(flipText(over), /a rise costs you/);
  assert.equal(deltaFlip([g(1, E[0], .8), g(-1, E[0], .9)]), null);             // a spread: same expiry
  assert.equal(deltaFlip([g(2, E[2], .8), g(-1, E[0], .9)]), null);             // a call to spare
  assert.equal(deltaFlip([g(1, E[2], .8), g(-1, E[0], null)]), null);           // delta missing: no claim either way
});

test("a leg dragged onto a strike without a bid and ask goes back", () => {
  const was = [L(1, 100)], now = [L(1, 105)], bad = { status: "missing" as const, unquoted: [{ expiry: now[0].expiry, strike: 105, right: "C" }] };
  assert.equal(undrag(bad, true, was, now), was);
  assert.equal(undrag(bad, false, was, now), null, "typed in the leg list: it stays, with the reason");
  assert.equal(undrag(bad, true, null, now), null, "nothing to go back to");
  assert.equal(undrag(bad, true, now, now), null, "the quote went away later: no endless going back");
  assert.equal(undrag({ status: "ok" }, true, was, now), null);
  assert.equal(undrag({ status: "missing", unquoted: [] }, true, was, now), null, "missing for another reason");
  assert.deepEqual([undefined, 0, 1].map((at) => recent(at, 5 * 60_000)), [false, false, true], "passed over for five minutes, then tried again");
});

test("a dragged strike jumps between listed strikes and never onto another leg", () => {
  const ks = () => [90, 95, 100, 105, 110], legs = [L(1, 100), L(-1, 110)];
  assert.deepEqual(slide(legs, 0, 96, ks), [L(1, 95), L(-1, 110)]);
  assert.deepEqual(slide(legs, 0, 109, ks), [L(1, 105), L(-1, 110)], "110 is taken by the call sold there");
  assert.deepEqual(slide([L(1, 100), L(-1, 110, E[1], "P")], 0, 109, ks)![0].strike, 110, "a put there is another contract");
  assert.deepEqual(slide(legs, 0, 91, ks, true), [L(1, 90), L(-1, 100)], "with Shift both move by the same distance");
  assert.equal(slide([L(1, 95), L(-1, 100), L(1, 110)], 0, 110, ks, true), null, "it would fold");
});

test("flags that would cover each other stand on their own rows", () => {
  assert.deepEqual(rowsOf([0.5, 0.52, 0.9]), [0, 1, 0]);
  assert.deepEqual(rowsOf([0.52, 0.5, 0.51]), [2, 0, 1]);
});

test("a leg that closes what he holds stays where it is", () => {
  const held = [L(3, 100), L(-3, 110)], stays = (l: Leg) => closes(held, l);
  assert.equal(stays(L(-3, 100)), true);
  assert.equal(stays(L(1, 100)), false, "more of the same is not a close");
  assert.deepEqual(slide([L(-3, 100), L(3, 95, E[2])], 1, 100, () => [90, 95, 100, 105], true, stays), [L(-3, 100), L(3, 100, E[2])]);
});
