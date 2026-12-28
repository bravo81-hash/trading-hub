import assert from "node:assert/strict";
import { test } from "node:test";
import { ageWords, isBusy, refreshSteps, rowsFor, rowWord, summary, type Line, type Row, type RowId } from "../src/shell/line.ts";

const NOW = "2026-12-22T15:10:00-05:00", T = Date.parse(NOW);
const row = (id: RowId, over: Partial<Row> = {}): Row => ({ id, label: ({ spx: "SPX quotes", marks: "Your option prices", closes: "Daily signals", tws: "TWS", ideas: "Stock ideas", held: "Held stocks' options" } as Record<string, string>)[id] ?? id,
  state: "ok", at: "2026-12-22T15:06:00-05:00", why: null, steps: [{ spx: "index_chain", rut: "index_chain", marks: "risk", greeks: "risk", closes: "market", ideas: "find", held: "held_chains" }[id as string] ?? id], ...over });
const line = (rows: Row[], over: Partial<Line> = {}): Line => ({ now: NOW, phase: "last_hour", live: true, session: "2026-12-22", rows, quote_max_min: 30, reading: null, auto: null, ...over });
const tws = row("tws", { at: null, steps: [] });

test("ages read as a person says them, and no time is never 'just now'", () => {
  assert.deepEqual([0.2, 4.9, 60, 75, 1500].map(ageWords), ["just now", "4 min", "1 h", "1 h 15 min", "1 d"]);
  assert.equal(ageWords(null), null);
  assert.equal(rowWord(row("spx", { at: null }), line([]), T), "time unknown");
});

test("all current: one green sentence with the oldest reading", () => {
  const s = summary(line([tws, row("spx"), row("marks", { at: "2026-12-22T15:01:00-05:00" })]), ["spx", "marks"], T);
  assert.deepEqual([s.tone, s.text, s.detail], ["g", "Everything here is current", "oldest reading 9 min"]);
});

test("one old reading is named with its age, only on the screens that use it", () => {
  const l = line([tws, row("spx", { state: "old", at: "2026-12-22T14:20:00-05:00", why: "over 30 min old" }), row("marks")]);
  const s = summary(l, ["spx", "marks"], T);
  assert.equal(s.tone, "a");
  assert.equal(s.text, "1 thing here is not current: SPX quotes (50 min)");
  assert.equal(summary(l, ["marks"], T).tone, "g");
});

test("never read, failed and unknown are never green", () => {
  for (const state of ["missing", "failed", "old"] as const) assert.notEqual(summary(line([tws, row("spx", { state })]), ["spx"], T).tone, "g", state);
  assert.equal(summary(null, ["spx"], T).tone, "r");
});

test("TWS offline is a problem where readings come from TWS, in market hours only", () => {
  const off = row("tws", { state: "failed", at: null, steps: [] });
  assert.match(summary(line([off, row("spx")]), ["spx"], T).text, /TWS is offline/);
  assert.equal(summary(line([off, row("closes")]), ["closes"], T).tone, "g");
  assert.equal(summary(line([off, row("spx")], { live: false, phase: "post" }), ["spx"], T).tone, "n");
  assert.deepEqual(rowsFor(line([off, row("closes")]), ["closes"]).map((r) => r.id), ["closes"]);
});

test("after the close the sentence says whose session it is, and rows show the clock time, not an age", () => {
  const sat = Date.parse("2026-12-26T10:00:00-05:00");
  const l = line([tws, row("spx", { at: "2026-12-24T12:58:00-05:00" }), row("closes", { at: null, close: "2026-12-24" })], { live: false, phase: "closed", session: "2026-12-24" });
  assert.equal(summary(l, ["spx", "closes"], sat).text, "Market closed: everything here is from the last session (Thu)");
  assert.equal(rowWord(l.rows[1], l, sat), "Thu 12:58");
  assert.equal(rowWord(l.rows[2], l, sat), "Thu close");
  assert.equal(rowWord(row("closes", { at: null, close: "2026-12-04" }), l, sat), "4 Dec close");   // a weekday would name the wrong week
  assert.equal(rowWord(row("spx", { at: "2026-12-04T12:58:00-05:00", state: "old" }), l, sat), "4 Dec 12:58");
});

test("yesterday's reading in the session shows its day, not a short age", () => {
  assert.equal(rowWord(row("spx", { state: "old", at: "2026-12-21T15:58:00-05:00" }), line([]), T), "Mon 15:58");
});

test("Refresh runs what is not current; when all is, the screen's quick steps; slow ones only when they are the point", () => {
  const l = line([tws, row("spx", { state: "old" }), row("marks"), row("ideas"), row("held")]);
  assert.deepEqual(refreshSteps(l, ["spx", "marks"]), { steps: ["index_chain"], fixes: true });
  assert.deepEqual(refreshSteps(l, ["marks", "held"]), { steps: ["risk"], fixes: false });
  assert.deepEqual(refreshSteps(l, ["ideas"], ["find"]), { steps: ["find"], fixes: false });
  assert.deepEqual(refreshSteps(line([tws, row("ideas", { state: "old" }), row("marks", { state: "old" })]), ["ideas", "marks"]).steps, ["risk"]);
  assert.deepEqual(refreshSteps(l, [], ["flex"]), { steps: ["flex"], fixes: false });
});

test("an export behind IBKR is named, never hides behind a Refresh that can't mend it, and its age is not a reading's age", () => {
  const needs: RowId[] = ["spx", "one"], one = row("one", { label: "ONE report", state: "old", at: "2026-12-22T09:10:00-05:00", why: "MGN: IBKR shows none of 3 option legs in it", steps: ["positions", "risk"] });
  const s = summary(line([tws, one, row("spx")]), needs, T);
  assert.deepEqual([s.tone, s.text], ["a", "1 thing here is not current: ONE report (doesn't match IBKR)"]);
  assert.deepEqual(refreshSteps(line([tws, one, row("spx")]), needs), { steps: ["positions", "risk", "index_chain"], fixes: false });
  assert.deepEqual(refreshSteps(line([tws, one, row("spx", { state: "old" })]), needs), { steps: ["index_chain"], fixes: true });
  assert.equal(summary(line([tws, { ...one, state: "ok", why: null }, row("spx")]), needs, T).detail, "oldest reading 4 min");
  // C28: what he traded today waits for the close. It is said, and nothing turns amber; after the close it does
  const todo = { ...one, record: 2 };
  const day = summary(line([tws, { ...todo, state: "ok" }, row("spx")]), needs, T);
  assert.deepEqual([day.tone, day.detail], ["g", "oldest reading 4 min · 2 to record in ONE after the close"]);
  assert.equal(summary(line([tws, todo, row("spx")], { live: false, phase: "post" }), needs, T).text, "1 thing here is not current: ONE report (2 to record in ONE)");
});

test("only the quotes being read say so", () => {
  const l = line([row("spx"), row("fly")], { reading: ["spx", "vix"] });
  assert.deepEqual(l.rows.map((r) => isBusy(r, l, new Set())), [true, false]);
  assert.equal(isBusy(row("fly"), l, new Set(["fly"])), true);
});
