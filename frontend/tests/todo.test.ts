import assert from "node:assert/strict";
import { test } from "node:test";
import { due, flags, todo } from "../src/phone/todo.ts";

const t = (id: string, act: string, pri: number | null, label = act) => ({ id, pnl_now: 10, plan: { act, label, pri, why: `${id} why` } });
const note = (id: string, ref: string, kind = "flag") => ({ id, ref, kind, text: "", created: "2026-12-22T01:00:00Z" }) as never;

test("due is the PC's rule: plan priority 1 or 2", () => {
  assert.deepEqual([t("a", "stop", 1), t("b", "tp", 2), t("c", "marks", 3), t("d", "hold", null), { id: "e" }].map(due), [true, true, false, false, false]);
});

test("due trades first and most urgent on top, then the flagged holds, then the stocks", () => {
  const d = { trades: [t("MGN#1", "hold", 9), t("MGN#2", "tp", 2), t("MGN#3", "stop", 1), t("MGN#4", "hold", 9)],
    stocks: { held: [{ ticker: "NKE", status: "review", label: "Review" }, { ticker: "GLD", status: "act", label: "Exit" }, { ticker: "KO", status: "hold" }, { ticker: "NVDA", status: "hold", label: "Hold", trades: [{ state: "fired" }] }] } };
  const l = todo(d, new Set(["MGN#4"]));
  assert.deepEqual(l.map((x) => x.id), ["MGN#3", "MGN#2", "MGN#4", "GLD", "NVDA", "NKE"]);
  assert.deepEqual(l.filter((x) => x.flagged).map((x) => x.id), ["MGN#4"]);
  assert.equal(l[4].label, "Rule fired");
  assert.deepEqual(todo({}, new Set()), []);
});

test("a flag counts until the PC clears it: queued, sent, or open there", () => {
  const d = { inbox: [{ id: "n1", kind: "flag", ref: "MGN#1", done_at: "2026-12-22T20:00:00Z" }, { id: "n2", kind: "flag", ref: "MGN#2" }, { id: "n5", kind: "note", ref: "MGN#5" }] };
  assert.deepEqual([...flags(d, [note("n4", "MGN#4")], [note("n1", "MGN#1"), note("n3", "MGN#3")])].sort(), ["MGN#2", "MGN#3", "MGN#4"]);
});
