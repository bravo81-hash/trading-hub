// The Limits page's sums (src/tabs/risk/trades/limitRules.ts): typing a value answers at once, with the hub's own figures.
import assert from "node:assert/strict";
import { test } from "node:test";
import { MAIN, OLD, ROWS, badOf, changes, moreLike, oldOff, oldOn, preset, readCell, sayKey, stands, trying, typed, using, valueOf, type Each } from "../src/tabs/risk/trades/limitRules.ts";

const t = (o: Partial<Each>): Each => ({ id: "1", name: "A", account: "MGN", underlying: "SPX", strategy: "A14", margin: 10_000, bad: 2_800, bad_how: "28% of its margin", open_ended: false, worst: 7_000, moves: { day: [-2_000, 300], crash: [-4_000, 500] }, guessed: 0, ...o });
const book = [t({}), t({ id: "2", name: "B", strategy: null, margin: null, bad: 900, bad_how: "all it can lose", worst: 900, moves: { day: [500, -900], crash: [900, -900] } }), t({ id: "3", name: "C", account: "SMSF" })];
const [trade, day, crash] = MAIN, bad = ROWS.find((r) => r.key === "bad:A14")!, ids = ROWS.find((r) => r.key === "ids:A14")!;

test("each limit counts this account's trades only, and trades that offset each other do", () => {
  const u = using("stress", book, "MGN", 100_000, 28);
  assert.equal(u.pct, 1.5); assert.equal(u.side, "fall");
  assert.deepEqual(u.parts.map((p) => [p.name, p.pct]), [["A", 2], ["B", -0.5]]);
  assert.equal(using("crash", book, "MGN", 100_000, 28).pct, 3.1);
  assert.equal(using("cap:total", book, "MGN", 100_000, 28).pct, 7.9);
  assert.equal(using("id:A14", book, "MGN", 100_000, 28).pct, 7);
  assert.equal(using("ids:A14", book, "MGN", null, 28).pct, 1);
});

test("the A14 share he types moves the first limit, never past all it can lose", () => {
  assert.ok(Math.abs(using("trade", book, "MGN", 100_000, 28).pct! - 2.8) < 1e-9);
  assert.equal(using("trade", book, "MGN", 100_000, 40).parts[0].how, "40% of its margin");
  assert.equal(badOf(book[0], 90), 7_000); assert.equal(badOf(book[1], 90), 900);
  const down = t({ margin: 10_000, worst: 7_000, bad: 3_500, bad_how: "lost already", lost: 3_500 });       // whatever share he types, never less than it has lost
  assert.equal(badOf(down, 28), 3_500); assert.equal(badOf(down, 40), 4_000);
  assert.equal(using("trade", [down], "MGN", 100_000, 28).parts[0].how, "lost already");
  assert.equal(badOf(t({ margin: 10_000, bad: 1_400, by_share: false }), 40), 1_400);                      // a stop of its own
});

test("a missing price or value is never room", () => {
  const blind = [...book, t({ id: "4", moves: null, bad: null, margin: null, worst: null })];
  assert.equal(stands(using("stress", blind, "MGN", 100_000, 28), 10), "unknown");
  assert.equal(stands(using("stress", blind, "MGN", 100_000, 28), 1), "over");            // over is over even so
  assert.equal(using("stress", book, "MGN", null, 28).pct, null);
  assert.equal(stands(using("stress", [t({ guessed: 2 })], "MGN", 100_000, 28), 10), "unknown");
  assert.equal(stands(using("stress", [t({ guessed: 2 })], "MGN", 100_000, 28), 1), "unknown");
  assert.equal(stands(using("cap:total", [t({ open_ended: true, worst: null })], "MGN", 100_000, 28), 90), "over");
  assert.equal(stands(using("stress", [], "MGN", 100_000, 28), 10), "ok");
  assert.equal(stands(using("stress", book, "MGN", 100_000, 28), null), "off");
  assert.equal(stands(using("stress", book, "MGN", 100_000, 28), 1.6), "near");
});

test("how many more like this one fit", () => {
  const u = using("stress", book, "MGN", 100_000, 28);
  assert.equal(moreLike("stress", u, u.parts[0], 10), 4);                                  // 1.5 + 4 × 2 = 9.5
  assert.equal(moreLike("stress", u, u.parts[1], 10), null);                               // it offsets the others
  assert.equal(moreLike("stress", u, u.parts[0], 1), null);
  assert.equal(moreLike("trade", using("trade", book, "MGN", 100_000, 28), u.parts[0], 10), null);
});

test("a value per account falls back to the one for every account; typing the value in force is no trial", () => {
  const v = { stress: { "*": 10, MGN: 6 }, "cap:A14": 20, "bad:A14": 28 };
  assert.equal(valueOf(v, "stress", "MGN"), 6); assert.equal(valueOf(v, "stress", "SMSF"), 10); assert.equal(valueOf(v, "crash", "MGN"), null);
  let d = typed(v, {}, day, "SMSF", 8);
  assert.deepEqual(d, { "stress@SMSF": 8 }); assert.equal(trying(v, d, day, "SMSF"), 8); assert.equal(trying(v, d, day, "MGN"), 6);
  d = typed(v, d, day, "SMSF", 10);
  assert.deepEqual(d, {});
  assert.deepEqual(typed(v, {}, bad, "", 30), { "bad:A14": 30 });
});

test("what a cell may hold", () => {
  assert.equal(readCell(" 7.5% ", trade), 7.5); assert.equal(readCell("", trade), null);
  for (const s of ["0", "101", "x", "1e2", "-3", "."]) assert.equal(readCell(s, trade), undefined, s);
  assert.equal(readCell("2.5", ids), undefined); assert.equal(readCell("", bad), undefined);
});

test("the changes say which apply now, and a preset fills every account", () => {
  const v = { stress: 10, "id:A14": 7.5, "bad:A14": 28 }, accts = ["MGN", "SMSF"];
  const d = { ...preset(v, {}, accts, [3, 10, 20]), "bad:A14": 35 };
  assert.deepEqual(Object.keys(d).sort(), ["bad:A14", "crash@MGN", "crash@SMSF", "trade@MGN", "trade@SMSF"]);   // 10% is what is in force
  const c = changes(v, { ...d, "stress@MGN": 13, "id:A14@MGN": null }, accts);
  assert.deepEqual(c.filter((x) => !x.now).map((x) => x.key), ["stress@MGN", "id:A14@MGN"]);
  assert.equal(c.find((x) => x.key === "bad:A14")!.now, true);
  assert.equal(oldOn(v, {}, accts), true);
  const off = oldOff(v, {}, accts);
  assert.deepEqual(off, { "id:A14@MGN": null, "id:A14@SMSF": null }); assert.equal(oldOn(v, off, accts), false);
  assert.equal(sayKey("stress@MGN"), "A bad day · MGN"); assert.equal(sayKey("cap:A14"), `${OLD[1].label} · every account`); assert.equal(crash.key, "crash");
});

test("Send to Stage counts the lots typed against the limits, in force and on trial", async () => {
  const { fitLine } = await import("../src/tabs/index/stage.ts");
  const f = (o: object) => ({ key: "stress", name: "a 5% day", limit: 10, trial: null, base: [-4, 1], lot: [-2, 0.5], how: null, why: null, ...o });
  assert.equal(fitLine([], 1), null); assert.equal(fitLine([f({ limit: null })], 1), null);
  const ok = fitLine([f({})], 2)!;
  assert.equal(ok.state, "ok"); assert.match(ok.text, /would cost the account 8\.0% of your 10%\. 3 lots fit\./);
  const over = fitLine([f({}), f({ key: "trade", name: "a bad result", limit: 3, base: [0], lot: [-1.5] })], 4)!;
  assert.equal(over.state, "warn"); assert.match(over.text, /12\.0%, over your 10%; a bad result costs 6\.0%, over your 3%\. 2 lots fit\./);
  const blind = fitLine([f({ base: null, lot: null, why: "1 open trade not priced" })], 1)!;
  assert.equal(blind.state, "missing"); assert.match(blind.text, /can't check a 5% day: 1 open trade not priced/);
  const trial = fitLine([f({ trial: 5 })], 1)!;
  assert.equal(trial.state, "ok"); assert.match(trial.text, /The values you are trying: over 5% for a 5% day, no lot fits\./);
  assert.equal(fitLine([f({ limit: null, trial: 5 })], 1)!.state, "info");
});
