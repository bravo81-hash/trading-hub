// The trade plan's own rules (src/tabs/plan/logic.ts): where dates, money and prices are drawn, and what he may type.
import assert from "node:assert/strict";
import { test } from "node:test";
import { about, ladder, leftOut, moneyLine, place, readOwn, span, type Mark, type Odds, type Plan } from "../src/tabs/plan/logic.ts";

const plan = (o: Partial<Plan> = {}) => ({ entered: "2026-12-01", first: "2027-01-15", last: "2027-01-15", max_gain: 700, max_loss: -300, spot: 100, manage: [], prices: [], exits: [{ kind: "target", usd: 350 }, { kind: "stop", usd: -200 }], ...o }) as unknown as Plan;

test("zero sits in the middle, so half way to the target looks like half way", () => {
  const m = moneyLine(plan(), 0)!;
  assert.deepEqual([m.lo, m.hi, m.at(-200), m.at(0), m.at(175), m.at(9_999)], [-200, 350, 0, .5, .75, 1]);
  const none = moneyLine(plan({ exits: [] }), null)!;   // no rule in dollars: the most it can lose and make
  assert.deepEqual([none.lo, none.hi, none.stop, none.target], [-300, 700, null, null]);
  assert.equal(moneyLine(plan({ exits: [], max_gain: null }), 50), null);
});

test("a long leg months behind the short one doesn't squeeze the dates that matter", () => {
  assert.deepEqual(span(plan()), { from: "2026-12-01", to: "2027-01-15", cut: false });
  assert.deepEqual(span(plan({ first: "2026-12-18", last: "2027-06-18" })), { from: "2026-12-01", to: "2026-12-18", cut: true });
});

test("labels never overlap: a hard date keeps its label, one with no room keeps its dot", () => {
  const m = (date: string, kind: Mark["kind"], hard = false): Mark => ({ date, kind, label: "Something long", hard });
  const got = place([m("2027-01-08", "macro"), m("2027-01-09", "time", true), m("2027-01-10", "macro"), m("2027-01-11", "event")], "2026-12-01", "2027-01-15", 300, 2);
  assert.equal(got.length, 4);
  assert.equal(got.find((x) => x.kind === "time")!.lane, 0);
  assert.equal(got.filter((x) => x.lane === -1).length, 2);
  assert.ok(got.every((x) => x.x > .8 && x.x < 1));
});

test("the price ladder keeps the price and the short strikes and drops twins", () => {
  const p = plan({ prices: [{ price: 100, kind: "spot", label: "Now" }, { price: 100.1, kind: "breakeven", label: "b" }, { price: 90, kind: "short", label: "s" }, { price: 80, kind: "long", label: "l" }, { price: 110, kind: "stop", label: "x" }] });
  assert.deepEqual(ladder(p, 3).map((x) => x.kind), ["stop", "spot", "short"]);
  assert.deepEqual(ladder(plan({ spot: null }), 3), []);
});

test("an empty box is the hub's number, a wrong one says why", () => {
  assert.deepEqual(readOwn({ target: "1,200", stop: "-$300", time: "" }), { target_usd: 1200, stop_usd: 300 });
  assert.deepEqual(readOwn({ target: "", stop: "", time: "0" }), { time_dte: 0 });
  for (const v of [{ target: "0", stop: "", time: "" }, { target: "", stop: "x", time: "" }, { target: "", stop: "", time: "3.5" }]) assert.equal(typeof readOwn(v), "string");
});

test("a simulated share is rounded to 5%, a missing exit is none, and what the model left out is said", () => {
  assert.deepEqual([about(.6349), about(.01), about(0), about(.99), about(null)], ["65%", "under 5%", "0%", "over 95%", "none"]);
  const o = { left_out: ["adjusting", "the VIX exit"], iv_far: false } as unknown as Odds;
  assert.equal(leftOut(o), "Not in it: adjusting, the VIX exit.");
  assert.match(leftOut({ ...o, left_out: [], iv_far: true })!, /far from the price/);
  assert.equal(leftOut({ ...o, left_out: [] }), null);
});
