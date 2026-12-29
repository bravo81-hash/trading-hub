// Send to Stage: limits, when Send is allowed, and how legs split into combos (src/tabs/index/stage.ts).
import assert from "node:assert/strict";
import { test } from "node:test";
import { closingCombos, combosFor, fitLine, limitLine, net, parseLimit, rootOf, sendBlock, sendLabel, sizeLine, sourceOf, standLine, standingUsd, startLimits, tickKey, type CheckLine, type Combo, type StageCheck } from "../src/tabs/index/stage.ts";

const leg = (qty: number, strike: number, right = "P", expiry = "2027-01-15", mid: number | null = 5) => ({ qty, strike, right, expiry, mid });
const check = (over: Partial<StageCheck["prices"]> = {}, block: string | null = null): StageCheck =>
  ({ block, warning: null, lines: [], nav: null, prices: { source: "tws", ts: "2026-12-22T14:40:00-05:00", text: "TWS chain", legs: [], weak: [], ...over } });
const good = { account: "MGN", limits: ["-1.25"], seen: false };

test("Send waits for the hub's price check and never goes on a block", () => {
  assert.equal(sendBlock({ ...good, check: check() }), null);
  assert.match(sendBlock({ ...good, check: null })!, /Checking/);
  assert.match(sendBlock({ ...good, check: null, error: "hub is down" })!, /not checked: hub is down/);
  for (const why of ["these prices are old", "model prices", "Demo prices"]) assert.equal(sendBlock({ ...good, check: check({}, why) }), why);
});

test("Send needs one account and a real number on every combo", () => {
  for (const account of ["", "All"]) assert.match(sendBlock({ ...good, account, check: check() })!, /one account/);
  for (const bad of ["", " ", "1e2", "0x10", "abc"]) assert.match(sendBlock({ ...good, limits: ["1", bad], check: check() })!, /limit/);
});

test("a guessed leg price needs the tick, and says so", () => {
  const c = check({ source: "marks", weak: ["6575P 2027-01-15: IB model"] });
  assert.match(sendBlock({ ...good, check: c })!, /tick the box/);
  assert.equal(sendBlock({ ...good, seen: true, check: c }), null);
});

test("one tick stands for every amber or unchecked line, and an information line needs none", () => {
  const line = (state: CheckLine["state"], id = "verdict"): CheckLine => ({ id, label: id, state, text: "x" });
  for (const state of ["warn", "missing"] as const) {
    assert.match(sendBlock({ ...good, check: check(), lines: [line("ok"), line(state)] })!, /amber lines/);
    assert.equal(sendBlock({ ...good, seen: true, check: check(), lines: [line("ok"), line(state)] }), null);   // it never refuses
  }
  assert.equal(sendBlock({ ...good, check: check(), lines: [line("ok"), line("info", "size")] }), null);
});

test("limits: plain decimals only, with the typographic minus", () => {
  assert.equal(parseLimit("−1.25"), -1.25);
  assert.equal(parseLimit("0"), 0);
  assert.equal(parseLimit(undefined), null);
});

test("a missing mid is never zero", () => {
  assert.equal(net([leg(1, 100, "P", "x", 3), leg(-1, 90, "P", "x", 0)]), 3);
  assert.equal(net([leg(1, 100, "P", "x", null), leg(-1, 90)]), null);
  assert.equal(net([]), null);
});

test("starting limits follow the hub's quotes, in the ticket's leg order", () => {
  const combos: Combo[] = [{ name: "a", legs: [leg(1, 100, "P", "x", 9), leg(-1, 90, "P", "x", 1)] }, { name: "b", legs: [leg(-1, 110, "C", "x", 2)] }];
  assert.deepEqual(startLimits(combos, null), ["8", "-2"]);
  assert.deepEqual(startLimits(combos, check({ legs: [{ mid: 9.5 }, { mid: 1 }, { mid: null }] })), ["8.5", ""]);
  assert.deepEqual(startLimits(combos, check({ legs: [{ mid: 9.5 }] })), ["8", "-2"]);   // not the same legs: keep the screen's
});

test("closing turns every leg round and keeps the weekly's class", () => {
  const [c] = closingCombos("a14", [{ ...leg(1, 6700), root: "SPXW" }, { ...leg(-2, 6600), root: "SPXW" }, { ...leg(1, 6400), root: null }]);
  assert.deepEqual(c.legs.map((l) => [l.qty, l.tradingClass]), [[-1, "SPXW"], [2, "SPXW"], [-1, undefined]]);
  assert.equal(c.name, "Close");
  assert.deepEqual(["SPXW", "RUTW", "spx", "AVGO", "XSP"].map((u) => [rootOf(u), sourceOf(u)]), [["SPX", "index"], ["RUT", "index"], ["SPX", "index"], ["AVGO", "stocks"], ["XSP", "stocks"]]);
});

test("no combo has more than four legs, and no leg is lost", () => {
  const fly = [leg(1, 6700), leg(-2, 6600), leg(1, 6500)];
  const cal = [leg(-1, 6550), leg(1, 6550, "P", "2027-02-19")];
  const calls = [leg(-1, 7000, "C"), leg(1, 7050, "C", "2027-02-19")];
  const combos = combosFor("fly", "x", [...fly, ...cal, ...calls]);
  assert.ok(combos.every((c) => c.legs.length <= 4));
  assert.equal(combos.flatMap((c) => c.legs).length, 7);
  assert.deepEqual(combos.map((c) => c.name), ["Put fly", "Put calendar", "Call diagonal"]);
  assert.equal(combosFor("a14", "SPX put BWB", fly)[0].name, "SPX put BWB");
});

const sc = (legs: { bid?: number | null; ask?: number | null }[]) => ({ block: null, warning: null, nav: 100_000, lines: [], prices: { source: "tws", ts: null, text: "", legs, weak: [] } }) as unknown as StageCheck;
const fly = [{ name: "BWB", legs: [{ qty: 1, right: "P", strike: 100, expiry: "20270115" }, { qty: -2, right: "P", strike: 95, expiry: "20270115" }] }];

test("the limit line says where the limit sits, and never guesses without a bid and an ask", () => {
  const c = sc([{ bid: 2.9, ask: 3.1 }, { bid: 1.9, ask: 2.0 }]);   // now: 3.1 − 3.8 = −0.70 · best: 2.9 − 4.0 = −1.10 · mid −0.90
  assert.deepEqual([limitLine(fly, ["-0.90"], c).state, limitLine(fly, ["-0.90"], c).text], ["ok", "0.90 credit; the mid is 0.90 credit, filling right now costs 0.70 credit"]);
  assert.match(limitLine(fly, ["-0.40"], c).text, /worse than the market/);
  assert.match(limitLine(fly, ["-1.50"], c).text, /will not fill/);
  assert.equal(limitLine(fly, [""], c).state, "missing");
  assert.equal(limitLine(fly, ["-0.9"], sc([{ bid: 2.9, ask: null }, { bid: 1.9, ask: 2 }])).state, "missing");
  assert.equal(limitLine(fly, ["-0.9"], sc([])).state, "missing");
});

test("the size line counts lots and never shows a share of an unknown account", () => {
  assert.match(sizeLine(2467, 2, 100_000).text, /\$4,934 can be lost on 2 lots, 4\.9%/);
  assert.match(sizeLine(2467, 2, 100_000).text, /no cap set/);
  const room = [{ name: "all A14 trades", used: 2, cap: 7.5 }, { name: "all open trades", used: 14, cap: 20 }];
  const fits = sizeLine(2467, 2, 100_000, room), over = sizeLine(2467, 3, 100_000, room);
  assert.equal(fits.state, "ok");
  assert.match(fits.text, /all A14 trades at their worst add to 6\.9% of your 7\.5% cap/);
  assert.equal(over.state, "warn");
  assert.match(over.text, /9\.4%, over your 7\.5% cap/);
  assert.equal(sizeLine(2467, 1, 100_000, [{ ...room[1], used: null }]).state, "missing");     // unknown is never "fits"
  assert.equal(sizeLine(2467, 1, null).state, "missing");
  assert.equal(sizeLine(null, 1, 100_000).state, "missing");
});

test("the size line shows the larger of the page's figure and the hub's own, order by order (BUG-149)", () => {
  assert.match(sizeLine(800, 2, 100_000, [], { usd: 1800, open: false, orders: 2 }).text, /\$3,600 can be lost on 2 lots, its 2 orders added up, 3\.6%/);
  assert.match(sizeLine(2467, 1, 100_000, [], { usd: 1800, open: false, orders: 1 }).text, /\$2,467 can be lost on 1 lot, 2\.5%/);
  const open = sizeLine(0, 1, 100_000, [], { usd: null, open: true, orders: 2 });
  assert.equal(open.state, "warn");
  assert.match(open.text, /nothing caps the loss if one of these orders/);
  assert.equal(sizeLine(800, 1, 100_000, [], { usd: null, open: false, orders: 1 }).state, "missing");
});

test("the size line counts the tickets already on their way, and names them", () => {
  const room = [{ name: "all open trades", used: 17, cap: 20, waiting: [12, 14] }];
  assert.match(sizeLine(2467, 1, 100_000, room).text, /With it and tickets #12, #14, all open trades at their worst add to 19\.5% of your 20% cap/);
  assert.match(sizeLine(4000, 1, 100_000, [{ ...room[0], waiting: [12] }]).text, /With it and ticket #12, .* 21\.0%, over your 20% cap/);
});

test("his tick is for these lots, this limit and these amber lines (BUG-59)", () => {
  const w = (id: string, text: string, state: CheckLine["state"] = "warn"): CheckLine => ({ id, label: id, state, text });
  const over = (lots: number) => [w("clash", "same side as your 6500P"), sizeLine(9000, lots, 100_000, [{ name: "all open trades", used: 14, cap: 20 }])];
  const was = tickKey(over(1), 1, ["-1.25"], ["6500P"]);
  assert.equal(over(1)[1].state, over(2)[1].state);                                    // still one amber line: only what it says got worse
  assert.notEqual(tickKey(over(2), 2, ["-1.25"], ["6500P"]), was);
  assert.notEqual(tickKey(over(1), 1, ["-0.75"], ["6500P"]), was);                    // another limit
  assert.notEqual(tickKey([w("clash", "opposite side of your 6400P"), over(1)[1]], 1, ["-1.25"], ["6500P"]), was);
  assert.notEqual(tickKey(over(1), 1, ["-1.25"], ["6500P", "6400P"]), was);
  assert.equal(tickKey([w("clash", "the last read is 11 min old")], 1, []), tickKey([w("clash", "the last read is 12 min old")], 1, []));      // time passing asks nothing
  assert.equal(tickKey([w("cash", "$9,000 needed; $8,100 free (14:05 ET)")], 1, []), tickKey([w("cash", "$9,000 needed; $8,094 free (14:06 ET)")], 1, []));
  // BUG-65: the same trade, but much worse than what he read
  const size = (used: number) => sizeLine(2000, 1, 100_000, [{ name: "all open trades", used, cap: 20 }]);
  assert.equal(tickKey([size(19)], 1, []), tickKey([size(19.1)], 1, []));
  assert.notEqual(tickKey([size(19)], 1, []), tickKey([size(24)], 1, []));
  const cash = (free: string) => [w("cash", `$9,000 buys the shares if this put is assigned; MGN has $${free} free (14:05 ET), not enough.`)];
  assert.equal(tickKey(cash("8,100"), 1, []), tickKey(cash("8,094"), 1, []));
  assert.notEqual(tickKey(cash("8,100"), 1, []), tickKey(cash("1,200"), 1, []));
  assert.equal(tickKey([w("exit", "a", "ok")], 1, []), tickKey([w("exit", "b", "ok")], 1, []));                                               // green lines carry no tick
});

test("the button names the account its ticket is for (BUG-54)", () => {
  assert.equal(sendLabel("SMSF"), "Send to Stage · SMSF");
  assert.equal(sendLabel("MGN"), "Send to Stage · MGN");
  for (const none of ["", "All"]) assert.equal(sendLabel(none), "Send to Stage");
});

test("a target order says what the trade ends at, and warns when it would fill at once", () => {
  const s = { limit: 150, usd: 300 }, combo: Combo = { name: "Target", legs: [leg(2, 95, "P", "x", 120)] };
  const c = (mid: number | null) => check({ legs: [{ mid }] });
  assert.equal(standingUsd({ limit: 1.5, usd: 300 }, 1), 350);
  assert.equal(standingUsd({ limit: 1.5, usd: null }, 1), null);
  assert.equal(standLine(s, combo, "150", c(120)).state, "ok");          // 2 × 1.20 is 240 to buy: 150 waits below it
  assert.match(standLine(s, combo, "150", c(120)).text, /ends at about \+\$300/);
  assert.equal(standLine(s, combo, "240", c(120)).state, "warn");        // at the market
  assert.equal(standLine(s, combo, "", c(120)).state, "missing");
  assert.equal(standLine(s, combo, "150", c(null)).state, "missing");    // never "far away" on a price it doesn't have
  assert.match(standLine({ limit: 1, usd: 50 }, { name: "T", legs: [leg(1, 95, "P", "x", 9)] }, "2", c(9)).text, /a loss, not a target/);
});

test("a ticket of several orders says that only the ones that lose are counted", () => {
  const f = { key: "stress", name: "a 5% day", limit: 10, trial: null, base: [-2, 1], lot: [-1, -0.5], how: null as string | null, why: null };
  assert.doesNotMatch(fitLine([f], 1)!.text, /For a big move/);
  for (const limit of [10, 2.5]) assert.match(fitLine([{ ...f, limit, how: "its orders can fill one by one, so only the ones that lose count" }], 1)!.text, /For a big move its orders can fill one by one, so only the ones that lose count\.$/);
});
