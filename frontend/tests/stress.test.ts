import assert from "node:assert/strict";
import { test } from "node:test";
import { CRASH, makers, ptsAt, rowName, total, USUAL, volWords, type StressTrade, type VolRow } from "../src/tabs/risk/trades/stressSum.ts";

const rows: VolRow[] = [{ key: "usual", pts: [6.5, 0] }, { key: "crash", pts: [15, 0] }, { key: "iv", iv: 0 }, { key: "iv", iv: 5 }];
const t = (id: string, cells: number[][]) => ({ id, name: id, account: "MGN", underlying: "SPX", strategy: null, beta: 1, cells }) as StressTrade;

test("the first two rows carry their own volatility at each move, the others one for all", () => {
  assert.deepEqual([USUAL, CRASH, 3].map((r) => ptsAt(rows[r], 0)), [6.5, 15, 5]);
  assert.deepEqual(rows.map(rowName), ["As measured", "Crash", "unchanged", "+5 pts"]);
  assert.equal(volWords(rows[USUAL], 0), "volatility +6.5"); assert.equal(volWords(rows[CRASH], 1), "volatility unchanged");
});

test("the measured and the crash row add up over the trades like any other", () => {
  const book = [t("a", [[-10, 0], [-30, 0], [-5, 0], [-8, 0]]), t("b", [[4, 0], [6, 0], [2, 0], [3, 0]])];
  const all = total(book, rows.length, 2);
  assert.equal(all[USUAL][0], -6); assert.equal(all[CRASH][0], -24);
  assert.deepEqual(makers(book, CRASH, 0).map((x) => x.v), [-30, 6]);
});
