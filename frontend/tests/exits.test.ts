import assert from "node:assert/strict";
import { test } from "node:test";
import { detail, line, standCombos, toType, words, type Order } from "../src/tabs/risk/trades/exits.ts";

const o: Order = { side: "BUY", type: "LMT", price: 0.5, trigger: null, units: 2, tif: "GTC", until: null, working: true, when: [], role: "target", opens: false, full: true, closes: 1, usd: 197, also: [] };

test("an order in a few words", () => {
  assert.equal(words(o), "Take profit · +$197");
  assert.equal(words({ ...o, tif: "DAY", working: false }), "Take profit · +$197 · today only · not working yet");
  assert.equal(words({ ...o, opens: true, full: false, usd: null, price: null }), "Roll or too many");
  assert.equal(words({ ...o, other: true, full: false, closes: 0, usd: null, price: null })?.startsWith("Covers another trade"), true);
  assert.equal(words({ ...o, full: false, closes: 0.5, usd: null }), "Take profit · 50% of it · buy at 0.50");
  assert.match(detail({ ...o, role: "condition", when: ["price at or below 75"] }), /When: price at or below 75/);
});

test("the money line runs from the stop to the target and stretches for an order beyond it", () => {
  const l = line({ stop: -400, max_loss: -900, target: 200, pnl: 50, orders: [] })!;
  assert.deepEqual([l.lo, l.hi, l.at(-400), l.at(0), l.at(100), l.at(200)], [-400, 200, 0, 0.5, 0.75, 1]);
  assert.equal(line({ stop: -400, max_loss: null, target: 200, pnl: 50, orders: [{ ...o, usd: 500 }] })!.hi, 500);
  assert.equal(line({ stop: null, max_loss: null, target: null, pnl: null, orders: [] }), null);
});

test("the order to type", () => assert.equal(toType({ underlying: "CSCO", order: { side: "buy", px: 0.75, units: 1, ratio: "-1 75P", lots: 1, total: -75 } }), "CSCO -1 75P\nBUY 1 LMT 0.75 GTC"));

test("the target order goes to Stage as the hub turned it, not turned round again", () => {
  const legs = [{ qty: 2, strike: 75, right: "P", expiry: "2026-12-18", root: "CSCO", mid: 1.1 }, { qty: -2, strike: 70, right: "P", expiry: "2026-12-18", root: null, mid: 0.4 }];
  const [c, ...more] = standCombos({ stand: { limit: 1.5, usd: 300, why: null, legs } });
  assert.equal(more.length, 0);
  assert.deepEqual(c.legs.map((l) => [l.qty, l.tradingClass, l.mid]), [[2, "CSCO", 1.1], [-2, undefined, 0.4]]);
});
