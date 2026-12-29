// C30: how a number says it is live or how old it is, and when the page asks again.
import assert from "node:assert/strict";
import test from "node:test";
import { livePlan, allIds, liveTone, liveWord, moving, nextAsk, withLive, type Live, type LiveRow } from "../src/shell/live.ts";

const NOW = "2026-12-30T18:00:00+00:00";
const row = (age: number, live = false, more: Partial<LiveRow> = {}): LiveRow => ({ pnl: 120, pct: 2.4, spot: 6000, dollar_delta_1pct: 50, theta: 12, at: new Date(Date.parse(NOW) - age * 1000).toISOString(), live, ...more });
const feed = (trades: Record<string, LiveRow>, on = true): Live => ({ on, why: null, now: NOW, quotes: {}, trades, lines: 9, limited: null });

test("live, or its age, and never live without a time", () => {
  assert.deepEqual([row(1, true), row(0), row(41), row(200), row(9000)].map((r) => liveWord(r, NOW)), ["live", "1 s", "41 s", "3 min", "2 h"]);
  assert.equal(liveWord({ at: null, live: false }, NOW), null);
  assert.equal(liveWord(undefined, NOW), null);
  assert.deepEqual([row(1, true), row(41), row(400), { at: null, live: false }].map((r) => liveTone(r, NOW)), ["g", "n", "a", "a"]);
});

test("a table row takes the live figures all together, or keeps the book's", () => {
  const t = { trade: { pnl_now: 1, total_pct: 1, name: "x" }, greeks: { dollar_delta_1pct: 1, theta: 1, vega: 7 } };
  assert.deepEqual(withLive(t, row(1, true)), { trade: { pnl_now: 120, total_pct: 2.4, name: "x" }, greeks: { dollar_delta_1pct: 50, theta: 12, vega: 7 } });
  assert.equal(withLive(t, undefined), t);
  assert.equal(withLive(t, row(1, true, { pnl: null })), t);
  assert.equal(withLive(t, row(1, true, { pct: null })).trade.total_pct, null);      // no margin: not known, not the old one
});

test("a plan's P&L moves and its verdict doesn't", () => {
  const p = { id: "a", pnl_now: 1, total_pct: 1, plan: { act: "hold" } };
  assert.deepEqual(livePlan(p, feed({ a: row(1, true) })), { ...p, pnl_now: 120, total_pct: 2.4 });
  assert.ok(livePlan(p, feed({ a: row(1, true) }, false)) === p && livePlan(p, null) === p && livePlan({ ...p, id: null }, feed({ a: row(1) })).pnl_now === 1);
});

test("the graph is drawn again only while its trades stream", () => {
  assert.ok(moving(feed({ a: row(1, true), b: row(30) }), ["a", "b"]));
  assert.ok(!moving(feed({ a: row(1, true), b: row(90) }), ["a", "b"]));
  assert.ok(!moving(feed({ a: row(1, true) }), ["a", "b"]) && !moving(feed({ a: row(1, true) }, false), ["a"]) && !moving(null, ["a"]) && !moving(feed({}), []));
});

test("each trade is asked for once, a second apart while prices stream", () => {
  assert.deepEqual(allIds([["b", "a"], ["a"], []]), ["a", "b"]);
  assert.deepEqual([nextAsk(feed({})), nextAsk(feed({}, false)), nextAsk(null)], [1000, 10_000, 10_000]);
});
