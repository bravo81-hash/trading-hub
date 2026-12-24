import test from "node:test";
import assert from "node:assert/strict";
import { dayOf, fall, plain, strikes, sum, type Day, type Row } from "../src/tabs/story/logic.ts";
import { makers, navOf, total, type StressTrade } from "../src/tabs/risk/trades/stressSum.ts";

const row = (x: Partial<Row>): Row => ({ key: "k", id: null, name: "n", ticker: "SPX", account: "MGN", strategy: "A14", open: false, from: null, to: null, expiries: [], steps: 1, ok: true, why: null, pnl: 0, since: null, time: 0, price: 0, vol: 0, costs: 0, other: 0, ...x });

test("the waterfall walks from nothing to the result, and leaves out an unexplained rest too small to matter", () => {
  const b = fall({ time: 300, price: -120, vol: 20, costs: -10, other: 0.4 }, 190.4);
  assert.deepEqual(b.map((x) => x.id), ["time", "price", "vol", "costs", "total"]);
  b.slice(1, -1).forEach((x, i) => assert.equal(x.from, b[i].to));
  assert.deepEqual([b.at(-1)!.from, b.at(-1)!.to], [0, 190.4]);
  assert.ok(fall({ time: 300, other: -80 }, 220).some((x) => x.id === "other"));
});

test("a trade that couldn't be split is counted as left out, not as zero", () => {
  const s = sum([row({ pnl: 100, time: 100 }), row({ pnl: -40, price: -40 }), row({ ok: false, pnl: 999, time: null })]);
  assert.deepEqual([s.n, s.left, s.pnl, s.wins, s.time, s.price], [2, 1, 60, 1, 100, -40]);
});

test("plain words name what helped and what hurt", () => {
  assert.equal(plain({ time: 200, price: -300, vol: 5 }), "Time passing helped most, the price move hurt most.");
  assert.equal(plain({ vol: -30 }), "Volatility cost it.");
  assert.equal(plain({ time: 0.2 }), "Nothing has moved it yet.");
  assert.equal(plain({ time: 50, price: -40, other: -1200 }), "The biggest part (−$1,200) is one the model can't explain.");
});

test("a moved strike is two lines, each for the days it was held", () => {
  const leg = (strike: number) => ({ qty: -2, strike, right: "P", expiry: "2026-08-28" }), d = (x: string, k: number): Day => ({ d: x, s: 1, pnl: 0, src: "model", held: [leg(k)], now: null, end: null });
  const days = [d("2026-06-01", 7100), d("2026-06-02", 7100), d("2026-06-03", 7075), d("2026-06-04", 7075)];
  assert.deepEqual(strikes(days).map((x) => [x.strike, x.from, x.to]), [[7100, 0, 2], [7075, 2, 3]]);
  assert.equal(dayOf(days, "2026-06-03"), 2);
  assert.equal(dayOf(days, "2026-07-01"), 3);
});

const st = (id: string, account: string, cells: number[][]): StressTrade => ({ id, name: id, account, underlying: "SPX", strategy: null, beta: 1, cells });
test("the stress grid adds the trades in view, and a share needs every account's size", () => {
  const ts = [st("a", "MGN", [[1, 2], [3, 4]]), st("b", "SMSF", [[-10, 0], [0, -4]])];
  assert.deepEqual(total(ts, 2, 2), [[-9, 2], [3, 0]]);
  assert.deepEqual(makers(ts, 0, 0).map((x) => x.t.id), ["b", "a"]);
  assert.equal(navOf({ MGN: 100, SMSF: 50 }, ["MGN", "SMSF", "MGN"]), 150);
  assert.equal(navOf({ MGN: 100 }, ["MGN", "SMSF"]), null);
});
