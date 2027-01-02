// Trade plans and flashcards (G34): the deck, what "Again" does, and where a line or a tag is drawn.
import assert from "node:assert/strict";
import { test } from "node:test";
import { strategiesDemo } from "../src/phone/demoStrategies.ts";
import { again, deck, EXIT, gauge, knownOf, left, mixed, near, PARTS, partsOf, points, skip, STEPS, strikeTags, type Pic, type TradePlan } from "../src/tabs/strategy/plans.ts";

const rows = strategiesDemo().trade_plans.rows as TradePlan[];

test("eight questions or one whole plan for each strategy, and a group is only its own", () => {
  assert.equal(deck(rows, "ask", "all").length, rows.length * 8); assert.equal(deck(rows, "plan", "all").length, rows.length);
  assert.ok(deck(rows, "ask", "index").every((c) => c.sid === "s0")); assert.equal(deck(rows, "ask", "s1").length, 8);
  assert.equal(new Set(deck(rows, "ask", "all").map((c) => c.id)).size, rows.length * 8);
});

test("Again brings a card back soon, a known card stays out, a skipped one goes to the end", () => {
  assert.deepEqual(again(["a", "b", "c", "d", "e"]), ["b", "c", "d", "a", "e"]); assert.deepEqual(again(["a"]), ["a"]); assert.deepEqual(again([]), []);
  const cards = deck(rows, "plan", "all"); assert.deepEqual(left(cards, { "s0:plan": true }).map((c) => c.sid), ["s1", "s2"]);
  assert.deepEqual(skip(["a", "b", "c"], 1), ["b", "c", "a"]); assert.deepEqual(skip(skip(["a", "b", "c"], 1), -1), ["a", "b", "c"]);
});

test("a shuffle keeps every card and is the same for the same seed; broken storage means nothing is known", () => {
  const xs = Array.from({ length: 30 }, (_, i) => i), m = mixed(xs, 7);
  assert.deepEqual(m, mixed(xs, 7)); assert.notDeepEqual(m, xs); assert.deepEqual([...m].sort((a, b) => a - b), xs);
  for (const bad of [null, "x", [1], 3]) assert.deepEqual(knownOf(bad), {});
  assert.deepEqual(knownOf({ a: true, b: "yes", c: false }), { a: true });
});

test("stop, review line and target sit in order on the bar", () => {
  const g = gauge({ stop: -20, decide: -6, target: 7, of: "margin" });
  assert.ok(g.decide! > 0 && g.decide! < g.zero && g.zero < 100); assert.equal(gauge({ stop: -10, decide: null, target: 10, of: "" }).zero, 50);
});

test("the picture keeps the strikes and the price, and tags that would cover each other go down a row", () => {
  const xs = Array.from({ length: 101 }, (_, i) => 50 + i), p: Pic = { xs, ys: xs.map(() => 0), legs: [{ qty: 1, strike: 90, right: "P" }, { qty: -2, strike: 95, right: "P" }, { qty: 1, strike: 98, right: "P" }], spot: 100 };
  const q = near(p); assert.ok(q.xs[0] > 50 && q.xs[0] <= 90 && q.xs.at(-1)! >= 100 && q.xs.at(-1)! < 150); assert.equal(q.xs.length, q.ys.length);
  const t = strikeTags(q); assert.deepEqual(t.map((x) => x.text), ["Buy 1 put 90", "Sell 2 puts 95", "Buy 1 put 98"]);
  for (const a of t) for (const b of t) if (a !== b && a.row === b.row) assert.ok(Math.abs(a.x - b.x) >= 12, `${a.text} covers ${b.text}`);
  assert.equal(near({ ...p, legs: p.legs.slice(0, 1) }).xs.length, 101);      // one leg: the whole example
});

test("the steps on a phone hold every part, and the demo uses real exit kinds", () => {
  assert.deepEqual(STEPS.flatMap((s) => s.parts), PARTS.map((p) => p.id)); assert.ok(rows.every((r) => r.exit.every((x) => EXIT[x.kind])));
});

test("a changed plan shows both versions, marks only what differs, and its changed cards are new ones", () => {
  const p = { ...rows[0], was: { until: "2027-01-02", when: ["Old words", rows[0].when[0]] }, why: "x" } as TradePlan, now = points(p, "when"), old = points(p, "when", true);
  assert.deepEqual(old.map((x) => x.fresh), [true, false]); assert.ok(now.every((x) => !x.fresh)); assert.ok(points(p, "entry").every((x) => !x.fresh)); assert.equal(points(p, "turn", true).length, 0);
  const ids = deck([p], "ask", "all").map((c) => c.id); assert.ok(ids.includes("s0:when@2027-01-02") && ids.includes("s0:entry") && ids.includes("s0:name")); assert.equal(deck([p], "plan", "all")[0].id, "s0:plan@2027-01-02");
  const six = { ...rows[0], turn: undefined } as TradePlan; assert.equal(partsOf(six).length, 6); assert.equal(deck([six], "ask", "all").length, 7);      // an older copy on the phone
});
