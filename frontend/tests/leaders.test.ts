import assert from "node:assert/strict";
import { test } from "node:test";
import { freshness, lostLine } from "../src/phone/asof.ts";
import { lights, movePct, rankedWords, spark } from "../src/tabs/stocks/leaderwords.ts";

test("the SK lights: missing history is never a pass or a fail", () => {
  assert.deepEqual(lights({ avg: true, rs: false, cmo: 30 }), ["yes", "no", "yes"]);
  assert.deepEqual(lights({ avg: null, rs: null, cmo: null }), ["missing", "missing", "missing"]);
  assert.deepEqual([25, 0, -25, -26].map((cmo) => lights({ avg: null, rs: null, cmo })[2]), ["mid", "mid", "mid", "no"]);
});

test("a move in words: missing is a dash, not zero", () => {
  assert.deepEqual([0.123, -0.18, 0.001, null, undefined, NaN].map(movePct), ["+12%", "−18%", "0%", "—", "—", "—"]);
});

test("how complete the ranking is, and when it was made", () => {
  assert.equal(rankedWords({ got: 1185, asked: 1186, at: Date.UTC(2026, 11, 24, 19, 12) / 1000 }, "Australia/Melbourne"), "1,185 of 1,186 stocks · ranked 25 Dec, 06:12");
  assert.equal(rankedWords({}), null);
});

test("the small line skips gaps and stays in its box", () => {
  assert.equal(spark([1, null, 3]), "0.0,28.0 100.0,2.0");
  assert.equal(spark([5]), "");
  assert.equal(spark([5, 5]), "0.0,28.0 100.0,28.0");
});

test("the phone says which closes the Leaders list is from, and why it is missing", () => {
  const now = Date.parse("2026-12-24T15:00:00Z"), built = "2026-12-24T14:55:00Z";
  assert.deepEqual(freshness({ built, leaders: { bars_to: "2026-12-23", due: false } }, "ideas/leaders", "repo", undefined, now).read, { text: "Closes of Wed 23", tone: "n" });
  assert.equal(freshness({ built, leaders: { bars_to: "2026-12-01", due: true } }, "ideas/leaders", "repo", undefined, now).read?.tone, "warn");
  assert.match(lostLine({ missing: { "stocks/leaders": "HTTP 500" } }, "ideas/leaders") ?? "", /the Leaders list \(HTTP 500\)/);
});
