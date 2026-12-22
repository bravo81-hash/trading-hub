// Send to Stage: limits, when Send is allowed, and how legs split into combos (src/tabs/index/stage.ts).
import assert from "node:assert/strict";
import { test } from "node:test";
import { closingCombos, combosFor, net, parseLimit, rootOf, sendBlock, sourceOf, startLimits, type Combo, type StageCheck } from "../src/tabs/index/stage.ts";

const leg = (qty: number, strike: number, right = "P", expiry = "2027-01-15", mid: number | null = 5) => ({ qty, strike, right, expiry, mid });
const check = (over: Partial<StageCheck["prices"]> = {}, block: string | null = null): StageCheck =>
  ({ block, warning: null, prices: { source: "tws", ts: "2026-12-22T14:40:00-05:00", text: "TWS chain", legs: [], weak: [], ...over } });
const good = { account: "MGN", limits: ["-1.25"], seen: false };

test("Send waits for the hub's price check and never goes on a block", () => {
  assert.equal(sendBlock({ ...good, check: check() }), null);
  assert.match(sendBlock({ ...good, check: null })!, /Checking/);
  assert.match(sendBlock({ ...good, check: null, error: "hub is down" })!, /not checked: hub is down/);
  for (const why of ["these prices are old", "model prices", "Demo prices"]) assert.equal(sendBlock({ ...good, check: check({}, why) }), why);
});

test("Send needs one account and a real number on every combo", () => {
  for (const account of ["", "All"]) assert.match(sendBlock({ ...good, account, check: check() })!, /one account/);
  for (const bad of ["", " ", "1e2", "0x10", "abc"]) assert.match(sendBlock({ ...good, limits: ["1", bad], check: check() })!, /limit/);
});

test("a guessed leg price needs the tick, and says so", () => {
  const c = check({ source: "marks", weak: ["6575P 2027-01-15: IB model"] });
  assert.match(sendBlock({ ...good, check: c })!, /tick the box/);
  assert.equal(sendBlock({ ...good, seen: true, check: c }), null);
});

test("limits: plain decimals only, with the typographic minus", () => {
  assert.equal(parseLimit("−1.25"), -1.25);
  assert.equal(parseLimit("0"), 0);
  assert.equal(parseLimit(undefined), null);
});

test("a missing mid is never zero", () => {
  assert.equal(net([leg(1, 100, "P", "x", 3), leg(-1, 90, "P", "x", 0)]), 3);
  assert.equal(net([leg(1, 100, "P", "x", null), leg(-1, 90)]), null);
  assert.equal(net([]), null);
});

test("starting limits follow the hub's quotes, in the ticket's leg order", () => {
  const combos: Combo[] = [{ name: "a", legs: [leg(1, 100, "P", "x", 9), leg(-1, 90, "P", "x", 1)] }, { name: "b", legs: [leg(-1, 110, "C", "x", 2)] }];
  assert.deepEqual(startLimits(combos, null), ["8", "-2"]);
  assert.deepEqual(startLimits(combos, check({ legs: [{ mid: 9.5 }, { mid: 1 }, { mid: null }] })), ["8.5", ""]);
  assert.deepEqual(startLimits(combos, check({ legs: [{ mid: 9.5 }] })), ["8", "-2"]);   // not the same legs: keep the screen's
});

test("closing turns every leg round and keeps the weekly's class", () => {
  const [c] = closingCombos("a14", [{ ...leg(1, 6700), root: "SPXW" }, { ...leg(-2, 6600), root: "SPXW" }, { ...leg(1, 6400), root: null }]);
  assert.deepEqual(c.legs.map((l) => [l.qty, l.tradingClass]), [[-1, "SPXW"], [2, "SPXW"], [-1, undefined]]);
  assert.equal(c.name, "Close");
  assert.deepEqual(["SPXW", "RUTW", "spx", "AVGO", "XSP"].map((u) => [rootOf(u), sourceOf(u)]), [["SPX", "index"], ["RUT", "index"], ["SPX", "index"], ["AVGO", "stocks"], ["XSP", "stocks"]]);
});

test("no combo has more than four legs, and no leg is lost", () => {
  const fly = [leg(1, 6700), leg(-2, 6600), leg(1, 6500)];
  const cal = [leg(-1, 6550), leg(1, 6550, "P", "2027-02-19")];
  const calls = [leg(-1, 7000, "C"), leg(1, 7050, "C", "2027-02-19")];
  const combos = combosFor("fly", "x", [...fly, ...cal, ...calls]);
  assert.ok(combos.every((c) => c.legs.length <= 4));
  assert.equal(combos.flatMap((c) => c.legs).length, 7);
  assert.deepEqual(combos.map((c) => c.name), ["Put fly", "Put calendar", "Call diagonal"]);
  assert.equal(combosFor("a14", "SPX put BWB", fly)[0].name, "SPX put BWB");
});
