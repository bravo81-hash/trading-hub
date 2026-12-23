// Sorting and filtering his open trades (src/ui/pick.ts).
import assert from "node:assert/strict";
import { test } from "node:test";
import { choices, matches, nextSort, NO_PICK, picked, sortRows, type Held } from "../src/ui/pick.ts";

const T = "2026-12-24";
const h = (ticker: string, name: string, expiries: string[], strategy: string | null = null): Held => ({ ticker, name, expiries, strategy });
const PANW = h("PANW", "PANW diagonal", ["2026-12-31", "2027-06-18"]), SPX = h("SPX", "SPX A14 2 LOTS", ["20270115"], "A14");
const on = (x: Held, p: object) => matches(x, { ...NO_PICK, ...p }, T);

test("a click sorts up, then down, then back to the page's own order; a missing value is always last", () => {
  assert.deepEqual([nextSort(null, "p"), nextSort({ key: "p", desc: false }, "p"), nextSort({ key: "p", desc: true }, "p"), nextSort({ key: "p", desc: true }, "e")],
    [{ key: "p", desc: false }, { key: "p", desc: true }, null, { key: "e", desc: false }]);
  const rows = [{ v: 3 }, { v: null }, { v: -1 }, { v: 3, second: true }];
  assert.deepEqual(sortRows(rows, (r) => r.v, false).map((r) => r.v), [-1, 3, 3, null]);
  assert.deepEqual(sortRows(rows, (r) => r.v, true).map((r) => r.v), [3, 3, -1, null]);
  assert.equal(sortRows(rows, (r) => r.v, true)[1], rows[3]);   // equal ones keep their order
  assert.deepEqual(sortRows(["A10", "A2"], (x) => x, false), ["A2", "A10"]);
});

test("text finds a ticker or a word of the name; a comma means either", () => {
  assert.deepEqual([on(PANW, { text: "panw" }), on(PANW, { text: "diag" }), on(PANW, { text: "panw a14" }), on(PANW, { text: "spx, panw" }), on(PANW, { text: "spx or dis" })], [true, true, false, true, false]);
  assert.equal(picked(NO_PICK), false);
  assert.equal(picked({ ...NO_PICK, text: "  " }), false);
});

test("expiry counts every leg, in either way of writing a date", () => {
  assert.deepEqual([on(PANW, { exp: "d7" }), on(PANW, { exp: "2027-06-18" }), on(SPX, { exp: "2027-01-15" }), on(SPX, { exp: "d7" })], [true, true, true, false]);
  assert.equal(matches(h("X", "gone", ["2026-12-18"]), { ...NO_PICK, exp: "d7" }, T), false);   // already expired
  const c = choices([PANW, SPX, h("SPX", "b", ["2027-01-15", "20270115"], "A14")]);
  assert.deepEqual(c.expiries, [{ id: "2026-12-31", n: 1 }, { id: "2027-01-15", n: 2 }, { id: "2027-06-18", n: 1 }]);
  assert.deepEqual(c.strategies, [{ id: "A14", n: 2 }, { id: "no strategy", n: 1 }]);
});
