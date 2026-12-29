// The P&L calendar's sums (src/ui/pnlcal.ts). Run: npm test
import assert from "node:assert/strict";
import { test } from "node:test";
import { fullColour, lastDay, mixed, monthKeys, monthOf, moved, says, shift, strength, type Cal } from "../src/ui/pnlcal.ts";

const cal: Cal = {
  today: "2026-12-29", currency: { MGN: "AUD", SMSF: "AUD" }, closed: ["2026-12-25"],
  days: [
    { d: "2026-11-30", spx: 0.1, a: { MGN: { p: null, n: 1000 } } },
    { d: "2026-12-01", spx: 1, a: { MGN: { p: 10, n: 1010, b: 1000 }, SMSF: { p: null, n: 500 } } },
    { d: "2026-12-02", spx: -1, a: { MGN: { p: -30, n: 1080, b: 1110, f: 100 }, SMSF: { p: 5, n: 505, b: 500 } }, t: { MGN: [["SPX", -40], ["RUT", 5]], SMSF: [["SPX", 4]] } },
    { d: "2026-12-04", spx: null, a: { MGN: { p: 40, n: 1120, b: 1080, s: "2026-12-02" } } },
  ],
};
const at = (m: ReturnType<typeof monthOf>, d: string) => m.weeks.flatMap((w) => w.cells).find((x) => x.d === d)!;

test("every weekday says what it is, and nothing missing reads as zero", () => {
  const m = monthOf(cal, ["MGN"], "2026-12");
  assert.equal(at(m, "2026-12-01").p, 10);
  assert.deepEqual([at(m, "2026-12-03").state, at(m, "2026-12-03").p], ["missing", null]);
  assert.equal(at(m, "2026-12-25").state, "closed");
  assert.equal(at(m, "2026-12-29").state, "waiting");
  assert.equal(at(m, "2026-12-30").state, "future");
  assert.equal(at(m, "2026-11-30").state, "out");
  assert.equal(at(m, "2026-12-04").since, "2026-12-02");
  const nov = monthOf(cal, ["MGN"], "2026-11");
  assert.equal(at(nov, "2026-11-30").state, "first");
  assert.equal(at(nov, "2026-11-27").state, "before");
  assert.equal(nov.p, null);
});

test("sums: the month, its share of the starting value, deposits left out", () => {
  const m = monthOf(cal, ["MGN"], "2026-12");
  assert.equal(m.p, 20);
  assert.equal(m.pct, 2);                                         // 20 on the 1,000 it began with
  assert.deepEqual([m.up, m.down], [2, 1]);
  assert.equal(m.best!.d, "2026-12-01");                          // the 4th covers two days, so it is no best day
  assert.equal(m.weeks.reduce((x, w) => x + (w.p ?? 0), 0), 20);
  assert.ok(Math.abs(at(m, "2026-12-02").pct! + (100 * 30) / 1110) < 1e-9);
});

test("two accounts: a day one of them lacks is marked, not hidden", () => {
  const m = monthOf(cal, ["MGN", "SMSF"], "2026-12");
  assert.deepEqual(at(m, "2026-12-01").partial, ["SMSF"]);
  assert.deepEqual(at(m, "2026-12-02").partial, []);
  assert.equal(at(m, "2026-12-02").p, -25);
  assert.equal(m.partial, true);
  assert.equal(mixed({ ...cal, currency: { MGN: "AUD", SMSF: "USD" } }, ["MGN", "SMSF"]), true);
  assert.equal(mixed(cal, ["MGN", "SMSF"]), false);
});

test("the S&P stops at its last known close and never jumps a hole", () => {
  assert.deepEqual(monthOf(cal, ["MGN"], "2026-12").spx!.to, "2026-12-02");
  const whole = cal.days.map((x) => (x.d === "2026-12-04" ? { ...x, spx: 2 } : x));      // the 4th carries the 3rd's move too
  assert.ok(Math.abs(monthOf({ ...cal, days: whole }, ["MGN"], "2026-12").spx!.v - 100 * (1.01 * 0.99 * 1.02 - 1)) < 1e-9);
  const hole = { ...cal, days: whole.map((x) => (x.d === "2026-12-02" ? { ...x, spx: null } : x)) };
  assert.equal(monthOf(hole, ["MGN"], "2026-12").spx, null);
});

test("a holiday IBKR has a net value for is closed, counts in the sum and is no trading day", () => {
  const c: Cal = { today: "2026-12-29", currency: { MGN: "AUD" }, closed: ["2026-12-25"], days: [
    { d: "2026-12-23", spx: 1, a: { MGN: { p: null, n: 1000 } } },
    { d: "2026-12-24", spx: 1, a: { MGN: { p: 10, n: 1010, b: 1000 } } },
    { d: "2026-12-25", spx: null, a: { MGN: { p: -20, n: 990, b: 1010 } } },
  ] };
  const m = monthOf(c, ["MGN"], "2026-12"), x = at(m, "2026-12-25");
  assert.deepEqual([x.state, x.p, m.p], ["closed", -20, -10]);
  assert.deepEqual([m.up, m.down, m.worst, lastDay(m)], [1, 0, null, "2026-12-24"]);
  assert.ok(Math.abs(m.spx!.v - 1) < 1e-9);                         // from the 24th, his first day with a result: the 23rd only sets the start
  assert.match(says(x), /still moved/);
});

test("what moved the day adds up to the day", () => {
  const m = moved(cal.days[2], ["MGN", "SMSF"], -25)!;
  assert.deepEqual(m.rows, [{ s: "SPX", p: -36 }, { s: "RUT", p: 5 }]);
  assert.equal(m.rest, 6);
  assert.equal(moved(cal.days[2], ["MGN", "SMSF"], -25, 1)!.rest, 11);
  assert.equal(moved(cal.days[1], ["MGN"], 10), null);             // not kept that day
  const gap = moved({ ...cal.days[2], t: { MGN: [["SPX", null]], SMSF: [["SPX", 4]] } }, ["MGN", "SMSF"], -25)!;
  assert.deepEqual([gap.rows[0].p, gap.rest], [null, null]);
});

test("months, the day it opens on, colours", () => {
  assert.deepEqual(monthKeys(cal), ["2026-11", "2026-12"]);
  assert.equal(shift("2026-01", -1), "2025-12");
  assert.equal(shift("2026-12", 1), "2027-01");
  assert.equal(lastDay(monthOf(cal, ["MGN"], "2026-12")), "2026-12-04");
  assert.equal(strength(0, 1), 0);
  assert.ok(strength(0.001, 1) > 0 && strength(9, fullColour(cal, ["MGN"])) === 1);
});

test("a month that starts on a weekend keeps its Mondays in line", () => {
  const m = monthOf({ ...cal, days: [{ d: "2026-08-03", spx: null, a: { MGN: { p: 1, n: 2, b: 1 } } }] }, ["MGN"], "2026-08");   // 1 Aug 2026 is a Saturday
  assert.equal(m.weeks[0].cells[0].d, "2026-08-03");
  assert.equal(m.weeks.length, 5);
});

test("today is no up day while its session runs, and a weekend reading is counted but named", () => {
  const c: Cal = { today: "2026-12-16", live: "2026-12-16", currency: { MGN: "AUD" }, closed: [], days: [
    { d: "2026-12-14", spx: 0, a: { MGN: { p: null, n: 1000 } } }, { d: "2026-12-15", spx: 1, a: { MGN: { p: 10, n: 1010, b: 1000 } } }, { d: "2026-12-16", spx: null, a: { MGN: { p: 500, n: 1510, b: 1010 } } }] };
  const m = monthOf(c, ["MGN"], "2026-12");
  assert.deepEqual([m.up, m.down, m.best!.d, m.p, m.weekend], [1, 0, "2026-12-15", 510, null]);
  const w = monthOf({ ...c, today: "2026-12-21", live: null, days: [...c.days, { d: "2026-12-19", spx: null, a: { MGN: { p: -7, n: 1503, b: 1510 } } }] }, ["MGN"], "2026-12");
  assert.deepEqual([w.p, w.weekend, w.down], [503, -7, 0]);
});

test("a missing S&P close in the middle takes nothing from the month (BUG-152)", () => {
  const a = { MGN: { p: 1, n: 101, b: 100 } }, days = [{ d: "2026-12-01", spx: 1, c: 5050, a }, { d: "2026-12-02", spx: null, a }, { d: "2026-12-03", spx: null, c: 5100, a }];
  const c: Cal = { today: "2026-12-03", currency: {}, closed: [], days };
  const got = monthOf(c, ["MGN"], "2026-12").spx!;
  assert.ok(Math.abs(got.v - 2) < 1e-9 && got.to === "2026-12-03");
  assert.equal(monthOf({ ...c, days: days.map((x) => ({ ...x, c: undefined })) }, ["MGN"], "2026-12").spx!.to, "2026-12-01");     // an older copy has no closes: up to the last one known
});

test("a day set against IBKR's statement is no record and marks its month", () => {
  const day = (d: string, p: number, x?: number) => ({ d, spx: 0, a: { MGN: { p, n: 1000 + p, b: 1000, ...(x ? { x } : {}) } } });
  const c: Cal = { today: "2026-12-04", currency: {}, closed: [], days: [day("2026-12-01", 900, 1), day("2026-12-02", 10), day("2026-12-03", -5)] };
  const m = monthOf(c, ["MGN"], "2026-12");
  assert.deepEqual([m.two, m.best!.p, m.p, fullColour(c, ["MGN"])], [true, 10, 905, 1]);
  assert.equal(monthOf({ ...c, days: c.days.slice(1) }, ["MGN"], "2026-12").two, false);
});
