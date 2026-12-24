// Best and worst so far (src/tabs/story/range.ts). Run: npm test
import assert from "node:assert/strict";
import { test } from "node:test";
import { edgeText, finding, gaveBack, rail, sorted, type Edge, type RangeRow } from "../src/tabs/story/range.ts";

const e = (usd: number, src: Edge["src"] = "seen"): Edge => ({ usd, date: "2026-12-03", at: null, src });
const row = (worst: Edge, best: Edge, pnl: number | null, target: number | null = 300, stop: number | null = -400): RangeRow => ({ id: "x", pnl, target, stop, range: { best, worst, up: 3, days: 5 } });

test("what happened is said, the most telling thing first", () => {
  assert.equal(finding(row(e(-20), e(320), 90))?.label, "Was at target");
  assert.match(finding(row(e(-20), e(320, "model"), 90))!.label, /^≈ /);          // a day the hub only worked out never sounds like a reading
  assert.equal(finding(row(e(-450), e(50), -100))?.label, "Was past stop");
  assert.equal(finding(row(e(-20), e(200, "now"), 200))?.label, "Best right now");
  assert.equal(finding(row(e(-200, "now"), e(10), -200))?.label, "Worst right now");
  assert.equal(finding(row(e(-150), e(120), -60))?.label, "Was in profit");
  assert.equal(finding(row(e(-10), e(200), 80))?.label, "Gave back half");
  assert.equal(finding(row(e(-150), e(120), 100))?.label, "Came back");
  assert.equal(finding(row(e(-10), e(200), 180)), null);
  assert.equal(finding(row(e(-10), e(200), null)), null);                            // not priced: no claim
});

test("given back counts only from a profit", () => {
  assert.equal(gaveBack(row(e(-10), e(200), 80)), 120);
  assert.equal(gaveBack(row(e(-100), e(-5), -50)), null);
  assert.equal(gaveBack({ id: "x", pnl: 5, target: null, stop: null, range: null }), null);
});

test("the line holds everything drawn on it, and a small loss stays small", () => {
  const at = rail(row(e(-20), e(320), 90))!;
  for (const v of [-400, -20, 0, 90, 300, 320]) assert.ok(at(v) >= 0 && at(v) <= 1);
  assert.ok(at(-20) < at(0) && at(0) < at(90));
  const up = rail(row(e(5), e(1000), 500, null, null))!;
  assert.ok(up(0) > 0.1 && up(0) < 0.2);
  assert.equal(rail(row(e(0), e(0), 0, null, null)), null);
});

test("trades without a range go last", () => {
  const none = { id: "n", pnl: 1, target: null, stop: null, range: null }, a = { ...row(e(-5), e(100), 90), id: "a" }, b = { ...row(e(-300), e(100), 10), id: "b" };
  assert.deepEqual(sorted([none, a, b], "back").map((r) => r.id), ["b", "a", "n"]);
  assert.deepEqual(sorted([none, a, b], "worst").map((r) => r.id), ["b", "a", "n"]);
  assert.equal(edgeText(e(-20, "model"), () => "3 Dec"), "≈−$20 · 3 Dec"); assert.equal(edgeText(e(20, "now"), () => ""), "+$20 now");
});

test("the line also holds a result outside the best and worst, read overnight", () => {
  const e = (usd: number) => ({ usd, date: "2026-12-01", at: null, src: "close" as const });
  const at = rail({ id: "1", pnl: 900, target: 300, stop: -300, range: { best: e(200), worst: e(-100), up: 1, days: 2 } })!;
  assert.equal(at(900), 1);
});
