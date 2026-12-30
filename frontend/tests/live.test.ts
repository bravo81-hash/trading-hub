// C30: how a number says it is live or how old it is, and when the page asks again.
import assert from "node:assert/strict";
import test from "node:test";
import { indexPrices, sameTime, livePlan, allIds, liveTone, liveWord, moving, nextAsk, withLive, type Live, type LiveRow } from "../src/shell/live.ts";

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

test("the top line: a price that isn't live says when it is from, once when they share it (BUG-212)", () => {
  const last = (px: number, at: string, close: string | null = null) => ({ px, chg_pct: -0.8, at, close, source: "daily close" }), S = ["SPX", "RUT", "VIX"];
  const off = (l: Live["last"], more: Partial<Live> = {}): Live => ({ ...feed({}, false), now: "2026-12-30T22:17:00+00:00", why: "prices stream while the US market is open", last: l, ...more });
  const shut = "2026-12-30T21:00:00+00:00", wed = indexPrices(off({ SPX: last(7331.5, shut, "2026-12-30"), RUT: last(2500, shut, "2026-12-30"), VIX: last(16, shut, "2026-12-30") }), S);
  assert.deepEqual(wed.map((x) => [x.px, x.when, x.live]), [[7331.5, "Wed close", false], [2500, "Wed close", false], [16, "Wed close", false]]);
  assert.equal(sameTime(wed), "Wed close");
  const mix = indexPrices(off({ SPX: last(7331.5, "2026-12-30T20:52:00+00:00"), RUT: last(2500, "2026-12-29T21:00:00+00:00", "2026-12-29"), VIX: null }), S);
  assert.deepEqual(mix.map((x) => x.when), ["15:52", "Tue close", null]); assert.equal(mix[2].px, null); assert.equal(sameTime(mix), null);
  const q = (live: boolean) => ({ px: 7330, chg_pct: 0.1, at: "2026-12-30T17:58:00+00:00", live }), on = { ...feed({}), quotes: { SPX: q(true), RUT: q(false) } };
  assert.deepEqual(indexPrices(on, S).map((x) => [x.px, x.live, x.when]), [[7330, true, null], [7330, false, "12:58"], [null, false, null]]);
  assert.equal(sameTime(indexPrices(on, S)), null);
  assert.equal(indexPrices(off({ SPX: last(7331.5, shut, "2026-12-30") }, { quotes: { SPX: q(false) } }), ["SPX"])[0].px, 7331.5);   // the last streamed one lost to a newer reading
  assert.ok(indexPrices(null, S).every((x) => x.px == null && x.when == null));
});
