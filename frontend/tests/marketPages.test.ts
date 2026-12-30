import assert from "node:assert/strict";
import { test } from "node:test";
import { placeOf } from "../src/desk/logic.ts";
import { MARKET, addressOf, average, coming, fullOf, isWall, marketAt, tileAt, tiles, type Pt, type TileId } from "../src/desk/marketLogic.ts";
import { VIEWS } from "../src/shell/nav.ts";

const NOW = Date.parse("2026-12-30T15:00:00Z"), IDS: TileId[] = ["spy", "vol", "breadth", "em", "sectors", "cross", "events", "watch"];
const one = (id: TileId, src: object) => tiles(src, NOW).find((t) => t.id === id)!;

test("every page Market had is still one click away", () => {
  const have = new Set(MARKET.flatMap((p) => [p.at, ...p.more.map((m) => m.at.split("?")[0])]));
  assert.deepEqual(VIEWS.filter((v) => placeOf(v.at) === "market" && !have.has(v.at)).map((v) => v.at), []);
  for (const m of MARKET[0].more) { const [at, q] = m.at.split("?v="); assert.equal(placeOf(at), "market"); assert.equal(marketAt(at, q)!.more, m.at); assert.equal(isWall(at, q), false); }
});

test("each tile has its address, and the address opens the tile", () => {
  for (const id of IDS) { const [at, q] = addressOf(id).split("?one="); assert.ok(isWall(at)); assert.equal(tileAt(at, q), id); assert.ok(MARKET[0].more.some((m) => m.at === fullOf(id)), id); }
  assert.equal(tileAt("market/spy"), null);
  assert.equal(tileAt("stocks/macro"), null);
});

test("nothing came: no tile makes up a number, a colour or a quiet week", () => {
  const ts = tiles({}, NOW);
  assert.deepEqual(ts.map((t) => t.id), IDS);
  for (const t of ts) { assert.equal(t.value, null, t.id); assert.ok(t.miss, t.id); assert.equal(t.tone, "n", t.id); assert.equal(t.pic, null, t.id); assert.ok(t.facts.every((f) => f.v == null || f.v === "none"), t.id); }
  assert.equal(one("vol", { why: { vol: "HTTP 500" } }).miss, "HTTP 500");
});

test("the volatility tile follows the same limits as the gate", () => {
  const at = (term: number | null) => one("vol", { gates: { term, vix: 17, limits: { term: 0.9, term_hard: 1 } } });
  assert.deepEqual([0.85, 0.9, 1, null].map((r) => at(r).tone), ["g", "a", "r", "n"]);
  assert.match(at(null).say, /can't pass/);
});

test("the calendar: soonest first, the past left out, a missing part is said", () => {
  const h = { macro: [{ date: "2027-01-02T13:30:00Z", title: "Jobs", importance: 2 }, { date: "2026-12-30T13:30:00Z", title: "Gone", importance: 2 }, { date: "2027-01-01T13:30:00Z", title: "Small", importance: 0 }], earnings: [{ sym: "MU", when: "2026-12-31T21:00:00Z", top: true }] };
  assert.deepEqual(coming(h, NOW).map((x) => x.what), ["MU earnings", "Jobs"]);
  assert.equal(one("events", { heads: { macro: [], earnings: [], score: { level: "green" } } }).value, "Nothing big");
  const down = one("events", { heads: { macro: [], earnings: [], score: { level: "unknown", feeds_down: ["macro"] } } });
  assert.equal(down.value, null); assert.match(down.say, /didn't come/); assert.equal(down.tone, "a");
});

test("old numbers are marked, today's are not", () => {
  const src = (date: string, behind = 0) => ({ asof: { banner: "2026-12-29", behind: { banner: behind } }, sectors: { rows: [{ sym: "XLP", name: "Staples", rs: 1 }], ratio: { dates: [date] } } });
  assert.equal(one("sectors", src("2026-12-28")).late, true);
  assert.equal(one("sectors", src("2026-12-29")).late, false);
  assert.equal(one("sectors", src("2026-12-29", 1)).late, true);
});

test("an average needs all its days", () => {
  const p: Pt[] = [["a", 1], ["b", 2], ["c", 3], ["d", null]];
  assert.deepEqual(average(p, 2).map((x) => x[1]), [null, 1.5, 2.5, null]);
});
