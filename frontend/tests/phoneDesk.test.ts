import assert from "node:assert/strict";
import { test } from "node:test";
import { cardName, choices, clock, layoutOf, needs, pages, verdict } from "../src/phone/desk/logic.ts";
import { demo } from "../src/phone/demo.ts";
import { withPlans } from "../src/phone/demoPlan.ts";
import { todo } from "../src/phone/todo.ts";

const d = withPlans(demo());

test("the layout he has now opens until he picks the other", () => {
  assert.deepEqual([null, "", "old", "new"].map(layoutOf), ["old", "old", "old", "new"]);
});

test("what needs him, in the PC's groups, and nothing twice or lost", () => {
  const list = todo(d, new Set(["Main:240"])), gs = needs(d, list, 1);
  assert.deepEqual(gs.slice(0, 2).map((g) => g.id), ["market", "due"]);      // the turned market stands above the trades (C37)
  const ids = gs.flatMap((g) => g.rows.map((r) => `${r.kind}:${r.id}`));
  assert.equal(new Set(ids).size, ids.length);
  for (const x of list) assert.ok(gs.some((g) => g.rows.some((r) => r.id === x.id)), `${x.id} is listed`);
  assert.ok(gs.find((g) => g.id === "look")!.rows.some((r) => r.id === "Main:240" && r.tag.text === "Flagged"));
  assert.equal(gs.find((g) => g.id === "due")!.rows[0].kind, "alerts");       // his own condition came true: first, as on the PC (BUG-222)
  assert.deepEqual(gs.flatMap((g) => g.rows).filter((r) => r.kind === "expiring").map((r) => r.why), ["PANW 487.5C"]);
  const cards = gs.find((g) => g.id === "new")!.rows.filter((r) => r.kind === "card");
  assert.deepEqual(cards.map((c) => c.id), ["put_bwb"]);       // a card that waits or fails is no new trade
  assert.deepEqual(needs({}, [], 0), []);
});

test("a card reads ticker first", () => {
  assert.deepEqual(cardName({ label: "A14 put BWB · RUT" }), { name: "RUT", rest: "A14 put BWB" });
  assert.deepEqual(cardName({ label: "Put BWB", what: "SPX 7150 / 7050" }), { name: "SPX", rest: "Put BWB" });
  assert.deepEqual(cardName({ label: "Put BWB" }), { name: "Put BWB", rest: "" });
});

test("pages hold every row once, fit the height, and never end on a heading", () => {
  const g = (id: string, n: number) => ({ id, title: id, rows: Array.from({ length: n }, (_, i) => ({ id: `${id}${i}` })) }) as never;
  const ps = pages([g("a", 5), g("b", 1), g("c", 9)], 300);
  assert.equal(ps.flat().flatMap((x) => x.rows).length, 15);
  for (const p of ps) { assert.ok(p.reduce((s, x) => s + 24 + 54 * x.rows.length, 0) <= 300); assert.ok(p.every((x) => x.rows.length)); }
  assert.equal(pages([g("a", 2)], 10).flat().flatMap((x) => x.rows).length, 2);   // a box too low still shows one row a page
});

test("hold, roll and close: cash, the result if it stays, the result 7% lower", () => {
  const t = { spot: 100, pnl_now: -240, levels: [80, 100, 120], steps: [{ ys: [0, 0, 0] }, { ys: [-1400, 310, 310] }], unquoted: 0, first_exp: "2027-01-15", legs: [{ qty: -1, mid: 5.5, expiry: "2027-01-15" }],
    ideas: { levels: [80, 100, 120], ideas: [{ key: "cap", net: -120, legs: [{ qty: 1, expiry: "2027-01-15" }], after: { ys: [0, 0, 0] } }, { key: "down", name: "Down and out", net: 35, legs: [{ qty: 1, expiry: "2027-01-15" }, { qty: -1, expiry: "2027-02-19" }], after: { ys: [-1000, 200, 435] } }] } };
  const [hold, roll, close] = choices(t);
  assert.deepEqual([hold.cash, hold.flat, Math.round(hold.down!), hold.ends], [0, 310, -288, "2027-01-15"]);
  assert.deepEqual([roll.cash, roll.flat, roll.name, roll.ends], [35, 200, "Down and out", "2027-02-19"]);   // buying a put on the same date is no roll
  assert.deepEqual([close.cash, close.flat, close.down, close.ends], [-550, -240, -240, null]);
  const bare = choices({ ...t, unquoted: 1, ideas: null });
  assert.deepEqual(bare.map((c) => c.id), ["hold", "close"]);
  assert.deepEqual([bare[1].cash, bare[1].flat], [null, null]);   // an option without a price: missing, not zero
  assert.equal(choices({}).at(0)!.flat, null);
});

test("the clock counts to the close, and takes the hub's word on early closes and holidays", () => {
  const at = (iso: string, session: string, more = {}) => clock({ built: iso, hub: { session }, ...more }, Date.parse(iso));
  assert.deepEqual(at("2026-12-30T20:18:00Z", "last_hour"), { text: "42 min to the close", hot: true });
  assert.deepEqual(at("2026-12-30T16:00:00Z", "open"), { text: "5 h 00 to the close", hot: false });
  assert.equal(at("2026-12-24T17:00:00Z", "last_hour").text, "The last hour, early close");
  assert.equal(at("2026-12-24T19:00:00Z", "post").text, "Market closed");
  assert.equal(at("2026-12-30T13:00:00Z", "pre").text, "Before the open");
  assert.equal(at("2027-01-01T16:00:00Z", "x", { pnl: { calendar: { closed: ["2027-01-01"] } } }).text, "Market closed");
  assert.equal(at("2027-01-02T16:00:00Z", "closed").text, "Market closed");
});

test("an old copy never shows a green light", () => {
  const go = { decision: { verdict: { tone: "g", label: "Entries allowed" } } };
  assert.deepEqual(verdict(go, false), { tone: "g", text: "OK to trade" });
  assert.deepEqual(verdict(go, true), { tone: "n", text: "Then: OK to trade" });
  assert.equal(verdict({ decision: { verdict: { tone: "a", label: "Manage only · no new entries" } } }, false).text, "Manage only");
  assert.equal(verdict({}, false).text, "No verdict in this copy");
});
