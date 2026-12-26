import assert from "node:assert/strict";
import { test } from "node:test";
import { BIN, bins, byStrategy, chance, compare, headline, median, share, staying, type Closed } from "../src/tabs/story/closeSum.ts";

const t = (over: Partial<Closed>): Closed => ({ key: "k", name: "n", ticker: "SPX", account: "MGN", strategy: "A14", from: null, to: "2026-10-01", expiries: [], pnl: 100, max: 200, approx: false, kept: 0.5, life: 40, days: 20, used: 0.5, stay: null, stay_approx: false, expired: false, why: null, stay_why: null, ...over });

test("a trade that can't be measured is left out, never counted as nothing", () => {
  const rows = [t({}), t({ kept: null, max: null }), t({ kept: -2 }), t({ kept: 0.8 })];
  const b = bins(rows);
  assert.equal(b.reduce((s, x) => s + x, 0), 3);
  assert.deepEqual([b[0], b[BIN.indexOf("50 to 75%")], b[8]], [1, 1, 1]);
  assert.equal(median([]), null);
  assert.equal(share(null), null);
  assert.equal(byStrategy([t({ kept: null })])[0].kept, null);
});

test("early against held splits at the cut and says when there are too few", () => {
  const few = compare([t({ used: 0.2 }), t({ used: 0.5 }), t({ used: 0.9 })], 0.5);
  assert.deepEqual([few.early.n, few.late.n, few.verdict], [1, 2, "few"]);
  const many = [...Array(20)].flatMap((_, i) => [t({ used: 0.2, kept: 0.6 + i / 100 }), t({ used: 0.8, kept: 0.1 + i / 100 })]);
  assert.equal(compare(many, 0.5).verdict, "strong");
  const same = [...Array(20)].flatMap((_, i) => [t({ used: 0.2, kept: i / 20 }), t({ used: 0.8, kept: i / 20 })]);
  assert.equal(compare(same, 0.5).verdict, "weak");
  assert.equal(chance([1, 2, 3], [4, 5, 6]), chance([1, 2, 3], [4, 5, 6]));
});

test("holding on is added up in the order he closed them", () => {
  const s = staying([t({ to: "2026-10-09", pnl: 50, stay: 200 }), t({ to: "2026-10-02", pnl: 100, stay: -300, stay_approx: true }), t({ stay: null })]);
  assert.deepEqual([s.n, s.made, s.stay, s.better, s.approx], [2, 150, -100, 1, 1]);
  assert.deepEqual(s.line.map((x) => x.made), [100, 150]);
});

test("the headline", () => {
  const usd = (v: number) => `$${v}`;
  assert.equal(headline([], usd), "No closed trades here.");
  assert.equal(headline([t({ kept: -0.02 })], usd), "The middle trade kept none of the most it could have made.");
  assert.equal(headline([1, 2, 3].map(() => t({ stay: 40 })), usd), "Half the trades kept at least 50% of the most they could have made.");      // three trades say nothing about holding on
  assert.equal(headline([1, 2, 3, 4, 5, 6, 7, 8].map(() => t({ stay: 40 })), usd), "Half the trades kept at least 50% of the most they could have made. Closing 8 trades before expiry made $480 more than holding them to the end would have.");
  assert.equal(headline([t({ kept: null })], usd), "Too little is known about these trades to measure.");
});
