// The Greeks under a risk graph (src/tabs/risk/trades/greeks.ts).
import assert from "node:assert/strict";
import { test } from "node:test";
import { askFor, greekText } from "../src/tabs/risk/trades/greeks.ts";
import type { TradeGraph } from "../src/tabs/risk/trades/data.ts";

const leg = { qty: -1, strike: 100, right: "P", expiry: "2027-01-15", exp_at: "2027-01-15T16:00:00-05:00", vol: 0.3 };
const g = (legs: unknown[], more = {}) => ({ status: "ok", spot: 101, levels: [90, 100, 110], steps: [{ days: 0 }, { days: 9 }, { days: 45 }], trade: { legs }, ...more }) as unknown as TradeGraph;

test("the hub is asked with the volatility the graph used, for every date but expiry", () => {
  const a = askFor(g([leg], { vol_shift: [{ expiry: "2027-01-15", pts: 5 }] }))!;
  assert.deepEqual(a.days, [0, 9]);
  assert.ok(Math.abs(a.legs[0].vol - 0.35) < 1e-9);
  assert.deepEqual(a.levels, [90, 100, 110]);
});

test("without an option's volatility nothing is drawn, rather than guessed", () => {
  assert.equal(askFor(g([leg, { ...leg, vol: null }])), null);
  assert.equal(askFor(g([{ ...leg, exp_at: undefined }])), null);
});

test("a Greek is said in few digits", () => assert.deepEqual([0.01234, -4.52, 1234, 0.000001, -152.4].map(greekText), ["0.012", "−4.5", "1.2k", "0", "−152"]));
