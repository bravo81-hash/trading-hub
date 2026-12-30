import assert from "node:assert/strict";
import { test } from "node:test";
import { chartsOld, ideaPrice } from "../src/tabs/stocks/built.ts";

const NOW = Date.parse("2026-12-30T22:17:00Z");
test("a stock idea has one price, with its time (BUG-213)", () => {
  const xle = { close: 60.66, date: "2026-12-21", close_kind: "undated", spot: 62.65, spot_at: "2026-12-30T15:31:00-05:00", chart_to: "2026-12-21" };
  assert.deepEqual(ideaPrice(xle, NOW), { px: "62.65", when: "on Wed 15:31", wa: false, chart: "chart only to 21 Dec" });
  assert.equal(ideaPrice({ ...xle, chart_to: null }, NOW).chart, null);
  assert.deepEqual(ideaPrice({ ...xle, spot_at: null }, NOW), { px: "60.66", when: "21 Dec, time unknown", wa: true, chart: null });
  assert.equal(ideaPrice({ close: 80, date: "2026-12-30", close_kind: "close" }, NOW).when, "Wed close");
  assert.equal(ideaPrice({ close: 80, date: "2026-12-30", close_kind: "early" }, NOW).when, "Wed, before the close");
  assert.equal(ideaPrice({ close: 80, date: "2026-12-30", close_kind: "forming" }, NOW).when, "today, still open");
  assert.deepEqual(ideaPrice({}, NOW), { px: null, when: "day not known", wa: false, chart: null });
});

test("a scan says how many of its charts are old (BUG-214)", () => {
  assert.equal(chartsOld({ charts_old: { n: 121, of: 502, why: "" } }), "121 of 502 charts are old");
  assert.equal(chartsOld({ charts_old: null }), null);
  assert.equal(chartsOld(undefined), null);
});
