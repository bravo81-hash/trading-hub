// The book before and after an order (tabs/index/bookImpact.ts), the risk budget (tabs/risk/trades/budgetSum.ts) and the fund trend's words.
import assert from "node:assert/strict";
import { test } from "node:test";
import { curves, marginLine, notes, rows, type Impact, type View } from "../src/tabs/index/bookImpact.ts";
import { sayStand, slices, stand, withWaiting, type BAcct, type Budget } from "../src/tabs/risk/trades/budgetSum.ts";
import { fitLine } from "../src/tabs/index/stage.ts";
import { using, type Each } from "../src/tabs/risk/trades/limitRules.ts";
import { headline, heldIn, months, step, type TrendFunds } from "../src/tabs/stocks/trendwords.ts";

const v: View = { id: "MGN", nav: 100_000, excess: 60_000, slope: [900, 500], pnl: [-4000, 0], left: [] };
const d: Impact = { moves: [-5, 0], views: [v], lot: { slope: [200, 50], pnl: [-800, 0], beta: 1, beta_guessed: false }, why: null, margin: { usd: 5000, how: "", why: null }, margin_note: "", waiting: [] };

test("before and after, per lot typed", () => {
  const [now, down, margin] = rows(d, v, 3);
  assert.deepEqual([now.before, now.after, now.x1], [50_000, 65_000, 0.65]);
  assert.deepEqual([down.x0, down.x1], [0.9, 1.5]);
  assert.deepEqual([margin.before, margin.after, margin.x1], [40_000, 55_000, 0.55]);
  assert.deepEqual(curves(d, v, 2), { before: [-4000, 0], after: [-5600, 0] });
});

test("what isn't known is said and never drawn as no change", () => {
  const blind = rows({ ...d, lot: null, why: "no price", margin: { usd: null, how: null, why: "a close" } }, v, 1);
  assert.deepEqual(blind.map((r) => [r.after, r.why]), [[null, "no price"], [null, "no price"], [null, "a close"]]);
  assert.equal(rows(d, { ...v, nav: null }, 1)[2].before, null);
  assert.equal(curves({ ...d, lot: null }, v, 1).after, null);
  assert.equal(notes({ ...d, waiting: [4] }, { ...v, left: ["x: no price"] }).length, 2);
});

test("more margin than the account has spare asks for a look; anything else doesn't", () => {
  assert.equal(marginLine(d, 12), null);
  assert.equal(marginLine(d, 13)!.state, "warn");
  assert.equal(marginLine({ ...d, margin: { usd: null, how: null, why: "x" } }, 99), null);
  assert.equal(marginLine(null, 1), null);
});

const a = (o: Partial<BAcct> = {}): BAcct => ({ id: "MGN", nav: 100_000, limit: 25, trial: null, usd: 20_000, unknown: 0, ...o });
test("inside the budget is said only when everything has a figure", () => {
  assert.equal(stand(a()), "ok"); assert.equal(stand(a({ usd: 22_000 })), "near"); assert.equal(stand(a({ usd: 26_000, unknown: 1 })), "over");
  assert.equal(stand(a({ unknown: 1 })), "unknown"); assert.equal(stand(a({ nav: null })), "unknown"); assert.equal(stand(a({ limit: null })), "off");
  assert.equal(sayStand(a()), "5.0% left"); assert.equal(sayStand(a({ unknown: 2 })), "2 holdings have no figure");
});

const row = (id: string, sleeve: string, usd: number | null, how = "") => ({ id, name: id, account: "MGN", sleeve, usd, how });
test("the budget adds up every strategy, and a hedge takes away", () => {
  const b = { status: "ok", sleeves: [{ key: "index", label: "Index" }, { key: "hedges", label: "Hedges" }, { key: "funds", label: "Funds" }], rows: [row("1", "index", 3000), row("2", "index", null), row("3", "hedges", -1000)], accounts: [], left_out: [] } as Budget;
  assert.deepEqual(slices(b, a()).map((s) => [s.key, s.pct, s.unknown]), [["index", 3, 1], ["hedges", -1, 0]]);
  const each = [{ id: "1", account: "MGN", strategy: "A14", margin: 10_000, bad: 2800, worst: 9000 }] as Each[], held = [row("1", "index", 2800, "28% of its margin"), row("3", "hedges", -1000)];
  const pct = (typed: number) => Math.round(100 * using("budget", each, "MGN", 100_000, typed, held).pct!) / 100;
  assert.deepEqual([pct(28), pct(40)], [1.8, 3]);                      // the A14 share he is typing
  assert.equal(using("budget", [], "MGN", 100_000, 28, [row("2", "index", null)]).pct, null);
});

test("the fund trend says the month it is held in", () => {
  assert.equal(heldIn("2026-11-30"), "Dec 26"); assert.equal(heldIn("2026-12-31"), "Jan 27");
  const t = { rows: [{ ticker: "SPY", on: true }, { ticker: "TLT", on: false }], months: [{ decided: "2026-11-30", weights: [30, 0, 0, 0, 0, 10] }] } as unknown as TrendFunds;
  assert.equal(headline(t), "Hold SPY"); assert.equal(headline({ ...t, rows: [] }), "Hold T-bills only");
  const s = months(t, (x) => x).series as { name: string; data: number[] }[];
  assert.deepEqual([s.length, s[6].name, s[6].data[0]], [7, "T-bills", 60]);
  assert.deepEqual([step({ want: 10, have: 0 }), step({ want: 10, have: 30 }), step({ want: 100, have: 98 })], ["buy", "over", "ok"]);
});

test("shares cover only so many calls", () => {
  const c = { ...d, margin: { usd: 0, how: "your shares cover it", why: null, lots: 1 } };
  assert.equal(rows(c, v, 1)[2].after, 40_000);
  assert.equal(rows(c, v, 5)[2].after, null);
  assert.equal(marginLine(c, 1), null);
  assert.match(marginLine(c, 5)!.text, /cover 1 lot,/);
  const fit = [{ key: "budget", name: "every bad result at once", limit: 25, trial: null, base: [-1], lot: [0], how: null, why: null, lots: 2 }];
  assert.match(fitLine(fit, 1)!.text, /2 lots fit\./);
  assert.equal(fitLine(fit, 3)!.state, "missing");
  assert.match(fitLine([{ ...fit[0], left: 1 }], 1)!.text, /1 holding isn't counted/);
});

test("tickets on the way are counted before the margin is called enough", () => {
  assert.equal(marginLine({ ...d, waiting: [4], waiting_usd: 56_000 }, 1)!.text.startsWith("with #4 on the way it takes more"), true);
  assert.equal(marginLine({ ...d, waiting: [4], waiting_usd: 55_000 }, 1), null);
  assert.match(notes({ ...d, orders: 2 }, v)[0], /all 2 orders filled/);
  assert.equal(rows(d, { ...v, smsf: true }, 1)[2].label, "Cash tied up");
  const w = [{ id: 7, account: "MGN", usd: 10_000 }];
  assert.deepEqual(withWaiting(w, "MGN", 20, 100_000, 25), { over: true, text: "with #7 on the way: 30.0%, over your 25%" });
  assert.equal(withWaiting(w, "SMSF", 20, 100_000, 25), null);
  assert.equal(withWaiting([{ ...w[0], usd: null }], "MGN", 20, 100_000, 25)!.over, true);
});

test("an A14 whose calls his shares cover keeps the hub's own figure", () => {
  const each = [{ id: "1", account: "MGN", strategy: "A14", margin: 10_000, bad: 2800, worst: 9000 }] as Each[];
  assert.equal(using("budget", each, "MGN", 100_000, 28, [row("1", "index", 0, "your shares cover the short calls")]).pct, 0);
});
