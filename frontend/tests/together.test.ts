// Several trades on one risk graph (src/tabs/risk/trades/together.ts).
import assert from "node:assert/strict";
import { test } from "node:test";
import { colourOf, lost, onTicker, shares, still, tick } from "../src/tabs/risk/trades/together.ts";

const R = (id: string, underlying: string, status = "ok") => ({ id, status, trade: { underlying } });
const rows = [R("a", "SPX"), R("b", "RUT"), R("c", "SPX"), R("d", "SPX", "missing"), R("e", "SPX")];

test("a tick adds a trade on the same ticker, and one on another ticker starts afresh", () => {
  assert.deepEqual(tick(["a"], "c", rows), ["a", "c"]);
  assert.deepEqual(tick(["a", "c"], "a", rows), ["c"]);
  assert.deepEqual(tick(["a", "c"], "b", rows), ["b"]);
  assert.deepEqual(tick(["a"], "a", rows), ["a"]);      // the graph is never empty
});

test("a trade that is gone, or has no price, is not on the graph", () => {
  assert.deepEqual(still(["a", "d", "gone", "e"], rows), ["a", "e"]);
  assert.deepEqual(onTicker(rows, "SPX"), ["a", "c", "e"]);
});

test("a trade keeps its colour whatever else is ticked, and none is used twice", () => {
  assert.deepEqual(["a", "b", "c", "e"].map((x) => colourOf(x, rows)), ["--s1", "--s1", "--s2", "--s4"]);
  const many = Array.from({ length: 10 }, (_, i) => R(`t${i}`, "SPX"));
  assert.equal(new Set(many.slice(0, 8).map((r) => colourOf(r.id, many))).size, 8);
  assert.equal(colourOf("t9", many), "--dim");
});

test("what each adds: losses left of zero, gains right, the whole bar filled", () => {
  const s = shares([{ id: "a", v: 30 }, { id: "b", v: -20 }, { id: "c", v: 50 }, { id: "z", v: 0 }]);
  assert.equal(s.zero, 20); assert.equal(s.total, 60);
  assert.deepEqual(s.parts, [{ id: "b", v: -20, x: 0, w: 20 }, { id: "c", v: 50, x: 20, w: 50 }, { id: "a", v: 30, x: 70, w: 30 }]);
  assert.deepEqual(shares([{ id: "a", v: 0 }]), { zero: 50, total: 0, parts: [] });
});

test("a ticked trade that closes or loses its price is named; another account's is not", () => {
  const seen = { a: { name: "A14", account: "MGN" }, d: { name: "F49", account: "MGN" }, z: { name: "TE", account: "MGN" }, s: { name: "BWB", account: "SMSF" } };
  assert.deepEqual(lost(["a", "d", "z", "s"], rows, seen, "MGN"), [{ name: "F49", why: "has no price now" }, { name: "TE", why: "is no longer open" }]);
  assert.equal(lost(["s"], rows, seen, "All").length, 1);
});
