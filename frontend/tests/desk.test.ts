import assert from "node:assert/strict";
import test from "node:test";
import { cashWords, chips, closeRows, fit, groups, homeOf, interp, near, needsOf, onDay, partOf, placeOf, PLACES, share, split, stepName, window, wouldHit } from "../src/desk/logic.ts";
import { AREAS, resolve, VIEWS } from "../src/shell/nav.ts";

const item = (label: string, x: object = {}) => ({ at: `today/trade?k=${label}`, label, state: "todo", why: "Stop passed. More words.", ...x });
const sections = (trades: object[], fresh: object[] = [], end: object[] = []) => [
  { id: "ready", n: 1, title: "", items: [item("Fresh data", { at: "today/data", state: "done", right: { tone: "g", text: "current" } }), item("Go / no-go", { at: "today/check", right: { tone: "g", text: "Go" } }), item("Book and events", { at: "today/brief" })] },
  { id: "trades", n: 2, title: "", items: trades }, { id: "new", n: 3, title: "", items: fresh }, { id: "finish", n: 4, title: "", items: end }] as never;

test("every address of the first layout has a place in the new one", () => {
  const at = Object.fromEntries(VIEWS.map((v) => [v.at, placeOf(v.at)]));
  assert.equal(at["today/check"], "desk"); assert.equal(at["risk/limits"], "book"); assert.equal(at["stocks/held"], "book");
  assert.equal(at["stocks/macro"], "market"); assert.equal(at["market/vol"], "market"); assert.equal(at["index/board"], "find"); assert.equal(at["strategy/how"], "find");
  assert.equal(at["risk/history"], "log"); assert.equal(at["positions/recon"], "log"); assert.equal(at["review/quiz"], "log"); assert.equal(at["system/health"], "setup");
  assert.equal(placeOf("today/trade?k=a/b"), "desk");
});

test("the clock picks the part of the day", () => {
  assert.deepEqual(["pre", "open", "closed", "last_hour", "post", undefined].map(partOf), ["before", "before", "before", "last", "after", "before"]);
});

test("the list is grouped by what he does, and an order on its way is not due any more", () => {
  const g = groups(sections([
    item("RUT A14 butterfly", { pill: { tone: "r", text: "Close" }, right: { tone: "r", text: "−$865" } }),
    item("MSFT put", { pill: { tone: "a", text: "Decide" }, right: { tone: "a", text: "transmit" } }),
    item("KO call", { pill: { tone: "b", text: "Flag" } }), item("XLF put", { state: "done" })],
  [item("SPX A14", { at: "today/new?c=1", pill: { tone: "g", text: "Pass" } })]), "last");
  assert.deepEqual(g.map((x) => [x.id, x.rows.map((r) => r.name)]), [["first", ["OK to trade?"]], ["due", ["RUT"]], ["new", ["SPX"]], ["look", ["KO"]], ["way", ["MSFT"]], ["done", ["XLF"]]]);
  assert.equal(g[1].rows[0].rest, "A14 butterfly"); assert.equal(g[1].rows[0].why, "Stop passed"); assert.equal(g[2].rows[0].tag?.text, "Open");
  assert.equal(groups(sections([]), "before")[0].rows[0].name, "Today's plan");
});

test("a list too long for the window counts what it leaves out and keeps the row he is on", () => {
  const many = Array.from({ length: 12 }, (_, i) => item(`T${i} x`)), at = "today/trade?k=T11 x";
  const r = fit(groups(sections(many), "last"), 400, at);
  assert.ok(r.hidden > 0 && r.groups.flatMap((g) => g.rows).some((x) => x.at === at));
  assert.equal(r.hidden + r.groups.flatMap((g) => g.rows).length, 13);
  assert.equal(fit(groups(sections(many), "last"), 4000, at).hidden, 0);
});

test("a name without a ticker stays whole", () => { assert.deepEqual(split("Nothing due today"), { name: "Nothing due today", rest: "" }); assert.deepEqual(split("BRK.B Put spread"), { name: "BRK.B", rest: "Put spread" }); });

test("a curve is read between its points and never past its ends", () => {
  assert.equal(interp([90, 100, 110], [0, 10, 30], 105), 20); assert.equal(interp([90, 100], [0, 10], 90), 0); assert.equal(interp([90, 100], [0, 10], 120), null);
});

test("the order in cash", () => {
  assert.equal(cashWords([-3.98], 1), "Receive $398"); assert.equal(cashWords([5.27], 2), "Pay $1,054"); assert.equal(cashWords([null], 1), "Set the limit"); assert.equal(cashWords([1, -1], 1), "No cash either way");
});

test("the strip says what to do first", () => {
  const t = [{ id: 1, name: "a", status: "staged" }, { id: 2, name: "b", status: "new" }, { id: 3, name: "c", status: "cancelled" }, { id: 4, name: "d", status: "staged" }];
  const tws = (x: { id: number }) => (x.id === 1 ? { id: "filled", tone: "g" as const, text: "" } : { id: "waiting", tone: "a" as const, text: "" });
  assert.deepEqual(chips(t, tws).map((c) => [c.id, c.text]), [[4, "In TWS, press Transmit"], [2, "Not sent yet, confirm it"], [1, "Filled, record in ONE"]]);
  assert.equal(chips([{ id: 9, name: "x", status: "staged" }], () => null)[0].text, "Sent, look in TWS");
});

test("how near a trade is, and what a move would set off", () => {
  const r = (name: string, total_pct: number | null, pnl_now: number, plan: object) => ({ id: name, key: name, name, total_pct, pnl_now, plan });
  const rows = [r("a", 2, 200, { tp: 10, stop: -10, lv: { tp: 1000, stop: -1000 } }), r("b", -12, -1200, { tp: 10, stop: -10, lv: { tp: 1000, stop: -1000 } }), r("c", 8, 800, { tp: 10, stop: -10, lv: { tp: 1000, stop: -1000 } }), r("d", null, 0, { tp: 1 })];
  assert.deepEqual(near(rows).map((x) => [x.name, x.text]), [["b", "past its stop"], ["c", "$200 to target"], ["a", "$800 to target"]]);
  const parts = [{ id: "a", today: [-2000, 200, 1500] }, { id: "c", today: [100, 800, 900] }];
  assert.deepEqual(wouldHit(rows, parts, [-0.1, 0, 0.1], -0.1), { stops: ["a"], targets: [] });
  assert.deepEqual(wouldHit(rows, parts, [-0.1, 0, 0.1], 0.1), { stops: [], targets: ["a"] });
});

test("after the close: unknown is not done", () => {
  const r = closeRows({ record: null, files: 0, review: 1, finished: null, open: 0 });
  assert.deepEqual(r.map((x) => x.state), ["todo", "todo", "todo"]); assert.equal(r[0].tag?.text, "unknown");
  assert.equal(closeRows({ record: 0, files: 0, review: 0, finished: "16:20", open: 0 }).every((x) => x.state === "done"), true);
});

test("small helpers", () => {
  assert.equal(stepName({ label: "Expiry", days: 30 }), "At expiry"); assert.equal(stepName({ label: "T+0", days: 0 }), "Today"); assert.equal(stepName({ label: "T+1", days: 1 }), "+1 day");
  assert.deepEqual(window([1, 2, 3, 4, 5, 6, 7], 6, 5), [3, 4, 5, 6, 7]); assert.deepEqual(window([1, 2], 2, 5), [1, 2]);
});

test("every place button opens its own place, whatever page was open last (BUG-216)", () => {
  for (const v of VIEWS) {
    const last = { [v.area.id]: v.at };      // what the first layout remembers for that area: Ideas > Market kept Find on Market
    for (const p of PLACES) assert.equal(placeOf(resolve(homeOf(p.at), last)!), p.id, `${p.label} after ${v.at}`);
    for (const a of AREAS) assert.equal(placeOf(resolve(homeOf(a.id), last)!), { today: "desk", book: "book", ideas: "find", review: "log", system: "setup" }[a.id], `g ${a.key} after ${v.at}`);
  }
  assert.equal(homeOf("stocks/ideas?one=s:LLY"), "stocks/ideas?one=s:LLY");
});

test("the bar is only fresh when everything on screen is (BUG-222)", () => {
  for (const at of ["today", "today/trade", "today/all", "today/stock", "today/ticket", "today/new", "today/check"])
    for (const id of ["verdict", "marks", "positions", "spx", "vix", "fly", "closes", "greeks", "pnl"] as const) assert.ok(needsOf(at, true).includes(id), `${at} needs ${id}`);
  for (const id of ["marks", "greeks", "pnl", "positions"] as const) assert.ok(needsOf("risk/book", true).includes(id), `Book needs ${id}`);
  for (const id of ["ideas", "verdict", "closes", "spx"] as const) assert.ok(needsOf("stocks/ideas", true).includes(id), `Find needs ${id}`);
  // the exact sets, so nothing falls out unseen (BUG-228)
  const set = (...x: Parameters<typeof needsOf>) => [...needsOf(...x)].sort().join(" "), desk = "closes fly greeks marks one pnl positions rut spx verdict vix";
  assert.equal(set("today", true), desk); assert.equal(set("today/trade", true, "today/trade"), desk); assert.equal(set("today/trade", true, "today/stock"), desk.replace("greeks", "greeks held"));
  assert.equal(set("risk/book", true), "greeks marks one pnl positions rut spx"); assert.equal(set("risk/stress", true), "marks positions rut spx"); assert.equal(set("risk/limits", true), "greeks marks one positions"); assert.equal(set("risk/hedges", true), "marks positions rut spx");
  assert.equal(set("stocks/ideas", true), "closes fly ideas positions rut spx verdict vix"); assert.equal(set("index/board", true), "closes fly rut spx verdict vix");
  for (const at of ["market/spy", "market/breadth", "market/watch"]) assert.equal(set(at, true), "closes vix");
  assert.equal(set("market/breadth", false), "closes"); assert.equal(set("risk/history", true), "marks pnl"); assert.equal(set("positions/recon", true), "one positions"); assert.equal(set("review/journal", true), "");
  assert.deepEqual(needsOf("risk/book", false), ["positions", "greeks"]); assert.deepEqual(needsOf("review/quiz", true), []);
});

test("an alert that came true and an order to place by hand are his to do (BUG-222)", () => {
  const g = groups(sections([item("SPX below 6800", { at: "today/alert?id=1", pill: { tone: "r", text: "Alert" } }), item("RUT A14", { pill: { tone: "a", text: "Decide" } }), item("KO call", { pill: { tone: "b", text: "Flag" } })],
    [], [item("2 orders to place", { at: "today/finish", pill: { tone: "a", text: "Place" } }), item("Finish the day", { at: "today/finish" })]), "last");
  assert.deepEqual(g.map((x) => [x.id, x.rows.map((r) => r.name)]), [["first", ["OK to trade?"]], ["due", ["SPX below 6800", "RUT"]], ["look", ["KO"]], ["way", ["2 orders to place"]]]);
  assert.equal(g[1].rows[0].tag?.text, "Alert");
});

test("one trade's graph: plain dates, the sliders' day in place of today, its P&L now (BUG-242)", () => {
  const g = { id: "a", spot: 100, levels: [90, 100, 110], today: [-5, 0, 5], dated: [-6, 2, 6], steps: [{ label: "T+0", days: 0, ys: [-5, 0, 5] }, { label: "T+5", days: 5, ys: [-7, 1, 7] }, { label: "Expiry", days: 10, ys: [-9, 3, 9] }], trade: { pnl_now: 40 as number | null } };
  const now = onDay(g, { days: 0, moved: false, now: 42 }), later = onDay(g, { id: "b", days: 5, moved: true, now: 42 });
  assert.deepEqual(now.steps!.map((s) => s.label), ["Today", "+5 days", "At expiry"]);
  assert.equal(now.trade.pnl_now, 42);
  assert.equal(onDay(g, { days: 0, moved: false }).trade.pnl_now, 40);
  assert.equal(onDay(g, { days: 0, moved: false, now: null }).trade.pnl_now, null);      // no price: no dot, never a zero
  assert.deepEqual(later.steps!.map((s) => s.label), ["+5 days", "At expiry"]);      // the same date once: every line has a name of its own
  assert.deepEqual([later.id, later.trade.pnl_now, later.steps![0].ys], ["b", 2, [-6, 2, 6]]);
  assert.deepEqual([share(-1.5), share(3), share(0)], ["−1.5%", "+3%", "0%"]);
});
