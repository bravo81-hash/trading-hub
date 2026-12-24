// The small drawings and the short plan on Ideas > Strategies (src/tabs/strategy/logic.ts).
import assert from "node:assert/strict";
import { test } from "node:test";
import { at, edgeScale, shortPlan, spark, strikeMarks, type Strategy } from "../src/tabs/strategy/logic.ts";

test("the small payoff fills its box and keeps zero in it", () => {
  const s = spark([90, 100, 110], [-100, 0, 300], 60, 30);
  assert.ok(s.line.startsWith("0,29")); assert.ok(s.line.endsWith("60,1")); assert.ok(s.zero > 20 && s.zero < 25);
  assert.equal(spark([90, 110], [50, 50], 60, 30).zero, 29);        // all profit: the zero line is the floor
});

test("the two colours meet where the line crosses zero", () => {
  const s = spark([0, 10], [-100, 100], 10, 22);
  assert.equal(s.line, "0,21 5,11 10,1"); assert.ok(s.up.startsWith("0,11 5,11 10,1")); assert.ok(s.down.startsWith("0,21 5,11 10,11"));
});

test("test bars share one scale that holds zero and every number", () => {
  const e = (value: number | null, lo?: number, hi?: number) => ({ edge: { value, lo, hi, of: "", label: "", how: "" } }) as unknown as Strategy;
  assert.deepEqual(edgeScale([e(null)]), [-5, 5]);
  assert.deepEqual(edgeScale([e(-11.8, -14, 2), e(7)]), [-15, 10]);
  assert.equal(at([-10, 10], 0), 50); assert.equal(at([-10, 10], 99), 100);
});

test("the plan in three words, and a dash for what the plan doesn't have", () => {
  const p = (exits: object[]) => shortPlan({ exits, manage: [], enter: [] } as never);
  assert.deepEqual(p([{ kind: "target", title: "Take profit at 50%" }, { kind: "stop", title: "Out at −100%" }, { kind: "time", title: "21 days to expiry" }]), { target: "50%", stop: "−100%", time: "21d left" });
  assert.equal(p([{ kind: "none", title: "No stop" }]).stop, "size is the stop");
  assert.deepEqual(p([]), { target: "like shares", stop: "—", time: "—" });
});

test("two legs on one strike are one mark", () => {
  const legs = [{ qty: -1, strike: 100, right: "C" }, { qty: 1, strike: 100, right: "C" }, { qty: 2, strike: 90, right: "C" }];
  assert.deepEqual(strikeMarks({ example: { legs } } as never).map((m) => m.label), ["+2 90", "± 100"]);
});
