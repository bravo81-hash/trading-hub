import assert from "node:assert/strict";
import { test } from "node:test";
import { lost, standing } from "../src/phone/alerts.ts";
import { hhmm, meaning, mins, session, spans, TIMES } from "../src/ui/hours.ts";

const DEC = new Date("2026-12-24T05:00:00Z"), JUL = new Date("2026-07-01T05:00:00Z");
const cfg = { on: true, from: "06:00", to: "22:00", target: true, stop: true, date: true };

test("the US session in Melbourne time follows both clocks", () => {
  assert.deepEqual(session(DEC).map(hhmm), ["01:30", "08:00"]);
  assert.deepEqual(session(JUL).map(hhmm), ["23:30", "06:00"]);
  assert.equal(TIMES.length, 48);
});

test("hours over midnight are two parts of the day, the same time twice is all of it", () => {
  assert.deepEqual(spans(mins("06:00"), mins("22:00")), [[360, 1320]]);
  assert.deepEqual(spans(mins("22:00"), mins("08:00")), [[1320, 1440], [0, 480]]);
  assert.deepEqual(spans(mins("22:00"), 0), [[1320, 1440]]);
  assert.deepEqual(spans(0, 0), [[0, 1440]]);
});

test("it says what the hours mean for the night", () => {
  assert.match(meaning(cfg, DEC), /^2 h of the US session is inside .* waits until 06:00/);
  assert.match(meaning({ from: "08:00", to: "22:00" }, DEC), /^The US session is outside these hours\. What happens in it waits until 08:00/);
  assert.match(meaning({ from: "00:00", to: "00:00" }, DEC), /^All of the US session/);
});

test("his last choice shows until the PC has read it", () => {
  const a = { cfg: { ...cfg, from: "07:00" }, at: "2026-12-24T05:00:00.400Z", id: "x" };
  assert.deepEqual(standing({ cfg: { ...cfg, changed: "2026-12-24T04:00:00+00:00" } }, a), { cfg: a.cfg, pending: true });
  assert.equal(standing({ cfg: { ...cfg, changed: "2026-12-24T05:00:00+00:00" } }, a).pending, false);     // the PC's clock has no fractions
  assert.equal(standing({ cfg: { ...cfg, from: "09:00", changed: "2026-12-24T06:00:00+00:00" } }, a).cfg!.from, "09:00");      // changed on the PC since
  assert.equal(standing(null, null).cfg, null);
});

test("a phone the PC lost asks again, but not in a loop", () => {
  const a = { cfg, at: "2026-12-24T05:00:00Z", id: "x" }, t = Date.parse(a.at);
  assert.equal(lost({ cfg, known: ["y"] }, a, "x", t + 40 * 60_000), true);
  assert.equal(lost({ cfg, known: ["y"] }, a, "x", t + 5 * 60_000), false);
  assert.equal(lost({ cfg, known: ["x"] }, a, "x", t + 40 * 60_000), false);
  assert.equal(lost({ cfg: { ...cfg, on: false }, known: [] }, a, "x", t + 40 * 60_000), false);
});
