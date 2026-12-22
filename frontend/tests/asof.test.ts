import assert from "node:assert/strict";
import { test } from "node:test";
import { asOf, SCREEN_VIEWS } from "../src/phone/asof.ts";

const BUILT = "2026-12-22T14:00:00+00:00", OLD = "2026-12-21T20:42:41+00:00", NEW = "2026-12-22T13:58:00+00:00";
const live = { built: BUILT, kept: null, missing: {}, read_at: Object.fromEntries(Object.values(SCREEN_VIEWS).flat().map((v) => [v, NEW])) };

test("nothing to say when the figures were read with the copy", () => {
  for (const s of ["today", "book", "plan", "desk", "market"]) assert.equal(asOf(live, s), null);
});

test("every screen with positions on it says a kept reading is old, with its own time and the reason", () => {
  const views = Object.values(SCREEN_VIEWS).flat();
  const d = { ...live, read_at: Object.fromEntries(views.map((v) => [v, OLD])), kept: { at: OLD, views, why: { "risk": "not read from TWS yet", "desk/live-positions": "No positions loaded yet" } } };
  for (const s of ["today", "book", "plan", "desk"]) {
    const a = asOf(d, s)!;
    assert.equal(a.at, OLD, s);
    assert.ok(a.kept && a.why, s);
  }
  assert.equal(asOf(d, "review"), null);
});

test("one old view is enough, and the oldest time is shown", () => {
  const d = { ...live, read_at: { ...live.read_at, "risk/trades": OLD }, kept: { at: OLD, views: ["risk/trades"], why: {} } };
  assert.equal(asOf(d, "book")!.at, OLD);
  assert.equal(asOf(d, "plan"), null);
});

test("a hub left running with TWS closed is caught too: the copy is new, the reading isn't", () => {
  const a = asOf({ ...live, read_at: { ...live.read_at, pnl: OLD } }, "today")!;
  assert.deepEqual([a.at, a.kept], [OLD, false]);
});

test("a reading too old to stand in is named as missing with its reason", () => {
  const a = asOf({ ...live, read_at: {}, missing: { risk: "not read from TWS yet; the last reading (2026-12-10) is over 4 days old" } }, "plan")!;
  assert.deepEqual([a.at, a.lost], [null, ["risk"]]);
  assert.match(a.why!, /over 4 days old/);
});

test("a copy from before this change still says when its positions are from", () => {
  assert.equal(asOf({ built: BUILT, missing: {}, kept: { at: OLD, views: ["risk"] } }, "book")!.at, OLD);
});
