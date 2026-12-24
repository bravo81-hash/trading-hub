import assert from "node:assert/strict";
import { test } from "node:test";
import { due, flags, todo } from "../src/phone/todo.ts";
import { dipAt, dipLoad } from "../src/tabs/stocks/dipwords.ts";

const t = (id: string, act: string, pri: number | null, label = act) => ({ id, pnl_now: 10, plan: { act, label, pri, why: `${id} why` } });
const note = (id: string, ref: string, kind = "flag") => ({ id, ref, kind, text: "", created: "2026-12-22T01:00:00Z" }) as never;

test("due is the PC's rule: plan priority 1 or 2", () => {
  assert.deepEqual([t("a", "stop", 1), t("b", "tp", 2), t("c", "marks", 3), t("d", "hold", null), { id: "e" }].map(due), [true, true, false, false, false]);
});

test("due trades first and most urgent on top, then the flagged holds, then the stocks", () => {
  const d = { trades: [t("MGN#1", "hold", 9), t("MGN#2", "tp", 2), t("MGN#3", "stop", 1), t("MGN#4", "hold", 9)],
    stocks: { held: [{ ticker: "NKE", status: "review", label: "Review" }, { ticker: "GLD", status: "act", label: "Exit" }, { ticker: "KO", status: "hold" }, { ticker: "NVDA", status: "hold", label: "Hold", trades: [{ state: "fired", checks: [{ id: "time", basis: "days", state: "fired" }] }] }] } };
  const l = todo(d, new Set(["MGN#4"]));
  assert.deepEqual(l.map((x) => x.id), ["MGN#3", "MGN#2", "MGN#4", "GLD", "NVDA", "NKE"]);
  assert.deepEqual(l.filter((x) => x.flagged).map((x) => x.id), ["MGN#4"]);
  assert.equal(l[4].label, "Rule fired");
  assert.deepEqual(todo({}, new Set()), []);
  // a profit rule that fired on this morning's prices is still listed in the afternoon, but not as a rule that fires now
  const at = Date.parse("2026-12-22T20:10:00Z");       // 15:10 ET
  const held = (marks_at: string) => ({ built: "2026-12-22T20:05:00Z", stocks: { marks_at, held: [{ ticker: "NVDA", status: "hold", label: "Hold", trades: [{ state: "fired", checks: [{ id: "profit", basis: "marks", state: "fired", text: "52% of the credit made" }] }] }] } });
  assert.deepEqual(todo(held("2026-12-22T20:02:00Z"), new Set(), at).map((x) => [x.label, x.tone]), [["Rule fired", "act"]]);
  assert.deepEqual(todo(held("2026-12-22T15:00:00Z"), new Set(), at).map((x) => [x.label, x.tone]), [["Fired on old prices", "review"]]);
});

test("a flag counts until the PC clears it: queued, sent, or open there", () => {
  const d = { inbox: [{ id: "n1", kind: "flag", ref: "MGN#1", done_at: "2026-12-22T20:00:00Z" }, { id: "n2", kind: "flag", ref: "MGN#2" }, { id: "n5", kind: "note", ref: "MGN#5" }] };
  assert.deepEqual([...flags(d, [note("n4", "MGN#4")], [note("n1", "MGN#1"), note("n3", "MGN#3")])].sort(), ["MGN#2", "MGN#3", "MGN#4"]);
});

test("an index dip is due until its open, on a copy of any age", () => {
  const open = Date.parse("2026-12-28T14:30:00Z"), row = (ticker: string, action: string) => ({ ticker, status: "ok", action, passed: false, due: { iso: "2026-12-28T09:30:00-05:00", et: "", mel: "Tue 29 Dec 01:30 MEL" } });
  const d = { trades: [], stocks: { held: [] }, dips: { rows: [row("SPY", "buy"), row("QQQ", "hold"), row("IWM", "sell")] } };
  assert.deepEqual(todo(d, new Set(), open - 1).map((x) => [x.id, x.kind, x.label]), [["SPY", "dip", "Buy"], ["IWM", "dip", "Sell"]]);
  assert.equal(todo(d, new Set(), open).length, 0);
  assert.deepEqual([open - 1, open, open + 7 * 3600e3].map((t) => { const r = dipAt(row("SPY", "buy") as never, t); return [r.passed, r.over]; }), [[false, false], [true, false], [true, true]]);
  assert.equal(todo({ trades: [] }, new Set()).length, 0);   // a copy from an older hub
});

test("dips over the whole account are named as borrowing", () => {
  assert.deepEqual([undefined, 0, 60, 120].map((x) => dipLoad({ after_pct: x })?.over ?? null), [null, null, false, true]);
  assert.match(dipLoad({ after_pct: 120 })!.text, /120%.*borrowed/);
});
