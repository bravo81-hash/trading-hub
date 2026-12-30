import assert from "node:assert/strict";
import { test } from "node:test";
import { placeOf } from "../src/desk/logic.ts";
import { LOG, differences, isLogPage, lessons, logAt, monthMoved, saying, tested } from "../src/desk/logLogic.ts";
import { diffGroups, lessonGroups, logAddress, logOf, LOGS, phoneDiffs, phoneLessons } from "../src/phone/desk/logs.ts";
import { VIEWS } from "../src/shell/nav.ts";
import type { Closed } from "../src/tabs/story/closeSum.ts";
import type { Cal } from "../src/ui/pnlcal.ts";

test("every page Log had is still one click away", () => {
  const have = new Set(LOG.flatMap((p) => [p.at, ...p.more.map((m) => m.at.split("?")[0])]));
  assert.deepEqual(VIEWS.filter((v) => placeOf(v.at) === "log" && !have.has(v.at)).map((v) => v.at), []);
  for (const p of LOG) {
    assert.ok(isLogPage(p.at)); assert.equal(logAt(p.at)!.page.id, p.id);
    for (const m of p.more) { const [at, q] = m.at.split("?v="); assert.equal(placeOf(at), "log", m.at); assert.equal(logAt(at, q)!.more, m.at); assert.equal(logAt(at, q)!.page.id, p.id); assert.equal(isLogPage(at, q), false); }
  }
  assert.equal(isLogPage("market/spy"), false);
});

const T = (i: number, pnl: number | null, close: string | null = "2026-11-10") => ({ key: `G#${i}`, name: `SPX A14 ${i}`, ticker: "SPX", close: close && `${close}T10:00`, exit_us: close, dit: 20, pnl });
const C = (i: number, kept: number | null, account = "MGN"): Closed => ({ key: `G#${i}`, name: `SPX A14 ${i}`, ticker: "SPX", account, strategy: "A14", from: null, to: "2026-11-20", expiries: [], pnl: 1, max: 100, approx: false, kept, life: null, days: null, used: null, stay: null, stay_approx: false, expired: false, why: kept == null ? "two expiries" : null, stay_why: null });
const P = { journal: { trades: [T(1, 100, "2026-11-01"), T(2, -50, "2026-11-20"), T(3, null, null), T(4, 10, "2026-11-05")], book: [{ key: "G#1", keys: ["G#1"], acct: "MGN", decision: "a", followed: true }, { key: "G#2", keys: ["G#2"], acct: "MGN", decision: "b", followed: false }, { key: "G#4", keys: ["G#4"], acct: "SMSF", decision: "c", followed: null }],
  manual: { journal_reviews: [{ decision: "a", lesson: "Held to the target" }] } }, due: { due: [{ decision: "b", why: ["stop"] }] } };

test("lessons: newest first, open trades left out, joined by the trade's own key", () => {
  const r = lessons(P, [C(1, 0.4), C(2, null)], "All");
  assert.deepEqual(r.map((x) => x.key), ["G#2", "G#4", "G#1"]);
  assert.deepEqual(r[0].owed, ["it lost more than its stop allowed"]); assert.equal(r[0].kept, null); assert.equal(r[0].keptWhy, "two expiries"); assert.equal(r[0].followed, false);
  assert.equal(r[2].lesson, "Held to the target"); assert.equal(r[2].kept, 0.4); assert.equal(r[2].rest, "A14 1");
  assert.deepEqual(lessons(P, [], "SMSF").map((x) => x.key), ["G#4"]);
  assert.deepEqual(lessons(null, [], "All"), []);
});

test("what the trades say: missing is missing, and a few trades make no comparison", () => {
  const none = saying([], []); assert.ok(none.every((x) => x.v == null && x.why));
  const cl = [1, 2, 4].map((i) => ({ ...C(i, 0.4), stay: 5 })), s = saying(lessons(P, cl, "All"), cl), v = (k: string) => s.find((x) => x.k === k)!;
  assert.equal(v("Followed the plan").v, "1 of 2"); assert.equal(v("Made by the other 1").tone, "dn");
  assert.equal(v("Closing against holding on").v, null); assert.match(v("Closing against holding on").why!, /it has 3/);
});

test("tests: in use by how they stand, then those left out; red only when it lost", () => {
  const t = tested({ rows: [{ id: "x", name: "X", group: "stocks", tone: "a" }, { id: "y", name: "Y", group: "index", tone: "g", status_label: "Keep" }], not_used: [{ name: "Z", result: "lost" }, { name: "W", result: "none" }] });
  assert.deepEqual(t.map((x) => [x.name, x.tone]), [["Y", "g"], ["X", "a"], ["Z", "r"], ["W", "n"]]);
  assert.deepEqual(tested(null), []);
});

const f = (label: string, status: string, x: object = {}) => ({ label, status, ibkr_qty: -2, one_qty: -1, ibkr_px: 4.35, one_px: 4.1, actionable: true, ...x });
const R = { recon: { accounts: { MGN: [f("A", "QTY_MISMATCH"), f("B", "PRICE_DRIFT"), f("C", "ONE_ONLY", { ibkr_qty: 0 }), f("D", "IBKR_ONLY"), f("E", "MATCH", { actionable: false }), f("F", "ONE_ONLY", { acknowledged: true }), f("G", "ONE_ONLY", { expected: true })], SMSF: [] }, unsettled_trades: [{ account: "g", ibkr_account: "MGN", trade_id: 1, trade_name: "U", pnl_settled: null }], ghost_trades: [] } };
test("differences: never compared is not the same as all matched, and each says what to do in ONE", () => {
  assert.equal(differences({ recon: null }, "All"), null); assert.equal(differences(null, "All"), null);
  assert.deepEqual(differences(R, "All")!.map((x) => [x.name, x.todo]), [["U", "Settle it, price not known yet"], ["A", "Make it −2 in ONE"], ["B", "Set the price to 4.35"], ["C", "Close it in ONE"], ["D", "Add it to ONE"]]);
  assert.equal(differences(R, "All")!.find((x) => x.name === "C")!.ibkr, "none");
  assert.deepEqual(differences(R, "SMSF"), []);
});

test("where a month came from: only the days whose tickers were all kept", () => {
  const c = { days: [{ d: "2026-12-01", a: { M: { p: 10 } }, t: { M: [["SPX", 12], ["HD", -2]] } }, { d: "2026-12-02", a: { M: { p: 5 } } }, { d: "2026-12-03", a: { M: { p: 5 } }, t: { M: [["SPX", null]] } }, { d: "2026-11-30", a: { M: { p: 9 } }, t: { M: [["SPX", 9]] } }] } as unknown as Cal;
  assert.deepEqual(monthMoved(c, ["M"], "2026-12"), { rows: [{ s: "SPX", p: 12 }, { s: "HD", p: -2 }], days: 1, of: 3 });
});

test("the phone's Log: its old pages stay, and the copy makes the PC's rows", () => {
  for (const old of ["pnl", "edge", "closing", "evidence", "journal"]) { assert.equal(logAddress(old), old); assert.ok(LOGS.includes(logOf(old))); }
  assert.equal(logAddress("gone"), "pnl"); assert.equal(logAddress(null), "pnl");
  const d = { log: { ...P, ...R }, closing: { trades: [C(1, 0.4)] } };
  assert.deepEqual(lessonGroups(phoneLessons(d)).map((g) => [g.id, g.rows.map((r) => r.tag.text)]), [["owed", ["Lesson to write"]], ["rest", ["", "Kept 40%"]]]);
  assert.equal(diffGroups(phoneDiffs(d)!)[0].rows.length, 5);
  assert.equal(phoneDiffs({}), null); assert.deepEqual(phoneLessons({}), []);
});
