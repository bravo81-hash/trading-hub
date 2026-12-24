import assert from "node:assert/strict";
import { test } from "node:test";
import { fill, ordersText, PUT_STATE, putOrder, type Plan, type Slice } from "../src/tabs/stocks/fallwords.ts";

const a = (x: Partial<Slice>): Slice => ({ name: "MGN", held_usd: 3000, target_usd: 10000, act: "buy", orders: [], ...x });

test("a slice that isn't known has no bar, and nothing held is an empty one", () => {
  assert.equal(fill(a({ held_usd: null })), null);
  assert.equal(fill(a({ held_usd: 0 })), 0);
  assert.equal(fill(a({})), 30);
  assert.equal(fill(a({ held_usd: 20000 })), 100);
});
test("the shares to trade, in words", () => {
  assert.equal(ordersText(a({ orders: [{ ticker: "DBMF", n: 11, usd: 330 }, { ticker: "CTA", n: 4, usd: 100 }] })), "Buy 11 DBMF, 4 CTA");
  assert.equal(ordersText(a({ act: "trim", orders: [{ ticker: "DBMF", n: -40, usd: -1200 }] })), "Sell 40 DBMF");
  assert.equal(ordersText(a({ act: "hold" })), "On target.");
});
test("the put spread is never shown as a go", () => {
  assert.ok(Object.values(PUT_STATE).every((s) => (s.tone as string) !== "g"));
});
test("the order says what to buy and sell", () => {
  assert.equal(putOrder({ on: "XSP", expiry: "2027-02-05", buy: 726, sell: 694, debit: 9.1 } as Plan), "BUY 1 XSP 5 FEB 27\n+1 726 PUT  −1 694 PUT\nLMT about 9.10");
});
