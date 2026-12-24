// His own alerts (N17): where a condition stands on its line, the words beside it, and what the form offers first.
import assert from "node:assert/strict";
import { test } from "node:test";
import { away, chance, firstClause, fresh, holds, railOf, standing, touch, type Clause, type Mark } from "../src/ui/ownalerts.ts";
import { buildList } from "../src/tabs/today/list.ts";

const below: Clause = { kind: "price", op: "below", value: 6500 };
const marks: Mark[] = [{ price: 6400, label: "Short put", kind: "short" }, { price: 4000, label: "Long put", kind: "long" }];

test("a line always holds the value it waits for and the one now, and nearby strikes but not far ones", () => {
  for (const c of [below, { kind: "pnl", op: "above", value: 400 }, { kind: "delta", op: "below", value: -20 }, { kind: "leg", op: "above", value: 30 }, { kind: "dte", value: 21 }] as Clause[])
    for (const now of c.kind === "dte" ? [30, 0, null] : [6700, -300, 0, 12, null]) { const r = railOf(c, now); assert.ok(r.lo <= r.line && r.line <= r.hi && r.hi > r.lo, `${c.kind} ${now}`); if (now != null && c.kind !== "leg") assert.ok(r.lo <= now && now <= r.hi); }
  const r = railOf(below, 6700, marks.map((m) => m.price));
  assert.ok(r.lo < 6400 && r.lo > 4000 && r.at(r.lo) === 0 && r.at(r.hi) === 1);
  assert.equal(railOf({ kind: "time", value: "15:00" }, "10:30").now, 630);
  assert.equal(railOf({ kind: "date", value: "2026-12-18" }, 17).line, 17);
});

test("how far it still has to go, and nothing once it is there", () => {
  assert.equal(away(below, 6700), "3.0% away");
  assert.equal(away(below, 6499), null);
  assert.equal(away({ kind: "pnl", op: "above", value: 500 }, 104), "$396 away");
  assert.equal(away({ kind: "dte", value: 21 }, 30), "in 9 days");
  assert.equal(away({ kind: "dte", value: 21 }, 21), null);
});

test("true now follows the hub's own rule", () => {
  assert.deepEqual([holds(below, 6500), holds(below, 6499.9), holds({ kind: "dte", value: 21 }, 21), holds({ kind: "time", value: "15:00" }, "15:00"), holds({ kind: "date", value: "x" }, 0), holds(below, null)], [false, true, true, true, true, null]);
});

test("the chance of touching a price: certain at the price, less further away, more with time, unknown without volatility", () => {
  assert.ok(touch(100, 100, 0.2, 30)! > 0.99);
  const near = touch(100, 97, 0.2, 30)!, far = touch(100, 90, 0.2, 30)!;
  assert.ok(near > far && far > 0 && touch(100, 90, 0.2, 90)! > far && Math.abs(touch(100, 105, 0.2, 365)! - 0.807) < 0.01);
  assert.equal(touch(100, 90, null, 30), null);
  assert.deepEqual([chance(0.33), chance(0.52), chance(0.004)], ["about 1 in 3", "about 50%", "less than 1 in 100"]);
});

test("the form starts at the short strike nearest the price, else a little below it", () => {
  assert.deepEqual(firstClause(6700, [...marks, { price: 6900, label: "Short call", kind: "short" }]), { kind: "price", op: "above", value: 6900 });
  assert.deepEqual(firstClause(50, []), { kind: "price", op: "below", value: 49 });
  const v = { spot: 100, pnl: 104, delta: 20, dte: 17, today: "2026-12-01", leg: { expiry: "2026-12-18", strike: 75, right: "P" as const, delta: 21.7 } };
  for (const k of ["pnl", "delta", "leg", "dte", "date"] as const) assert.equal(holds(fresh(k, v), { pnl: 104, delta: 20, leg: 21.7, dte: 17, date: 7 }[k]), false, k);
});

const base = { status: "on" as const, gone: false, since: null, rows: [], hold: 2 };
test("its pill says watching, counting, blind, closed or came true", () => {
  assert.equal(standing(base).text, "Watching");
  assert.equal(standing({ ...base, since: "x" }).text, "Counting");
  assert.equal(standing({ ...base, rows: [{ kind: "pnl", value: 1, say: "P&L", state: "missing", text: "no price" }] }).text, "Can't see");
  assert.equal(standing({ ...base, gone: true }).text, "Trade closed");
  assert.equal(standing({ ...base, status: "met", gone: true }).text, "Came true");
});

test("one that came true is a job on Today, in its own account only", () => {
  const a = { ...base, id: 7, symbol: "SPX", account: "MGN", trade: "MGN#1", trade_name: "SPX put", clauses: [], say: "SPX is below 6,500", any_time: false, note: null, status: "met" as const, met_at: null, met: null, plan: null, spot: null, iv: null, marks: [] };
  const list = (account: string) => buildList({ account, fresh: null, check: null, manage: null, enter: null, wrap: null, tickets: null, notes: null, held: null, bounce: null, alerts: [a, { ...a, id: 8, status: "on" }], seen: new Set(), staging: false })[1].items.filter((i) => i.at.startsWith("today/alert"));
  assert.deepEqual(list("MGN").map((i) => [i.at, i.state]), [["today/alert?id=7", "todo"]]);
  assert.equal(list("SMSF").length, 0);
  assert.equal(list("All").length, 1);
});
