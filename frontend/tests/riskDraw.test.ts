// What stands on and around a risk graph (src/ui/riskDraw.ts), and the Greeks in figures.
import assert from "node:assert/strict";
import { test } from "node:test";
import { atPrice, idsOf, lineKey, showOf } from "../src/tabs/risk/trades/greeks.ts";
import { around, below, crossings, fade, feet, fitted, gap, halves, marginAxis, QUIET, sides, strikes, tipHtml, topAxis, worstNear } from "../src/ui/riskDraw.ts";
import { pnl0 } from "../src/ui/fmt.ts";
import { axes, framed } from "../src/ui/zoom.ts";

const xs = [90, 100, 110], ys = [-100, 100, -300];
const base = { levels: xs, ys, spot: 100, tok: (n: string) => n, rich: true };
const names = (s: { name: string }[]) => s.map((x) => x.name.replace(QUIET, ""));

test("the expiry line is cut where it crosses zero, and the two parts meet there", () => {
  assert.deepEqual(crossings(xs, ys), [95, 102.5]);
  const h = halves(xs, ys);
  assert.deepEqual(h.up, [[90, null], [95, 0], [100, 100], [102.5, 0], [110, null]]);
  assert.deepEqual(h.down, [[90, -100], [95, 0], [100, null], [102.5, 0], [110, -300]]);
});

test("a strike in two expiries is one mark with both sides on it", () => {
  assert.deepEqual(strikes([{ qty: -1, strike: 105 }, { qty: 1, strike: 105 }, { qty: 2, strike: 95 }]), [{ x: 95, bought: 2, sold: 0 }, { x: 105, bought: 1, sold: 1 }]);
});

test("the chance of ending below a price is about half at the price and about 16% a deviation down", () => {
  assert.ok(Math.abs(below(100, 100, 5)! - 0.51) < 0.002);
  assert.ok(Math.abs(below(95, 100, 5)! - 0.159) < 0.006);
  assert.equal(below(95, 100, null), null);
});

test("what is not known, or hidden, is not drawn", () => {
  const bare = around({ ...base, ys: null });
  assert.deepEqual(names(bare), ["marks", "dots"]);
  assert.equal(bare[0].markArea, undefined);
  assert.equal(bare[1].markPoint.data.length, 0);
  const more = around({ ...base, sd: 5, now: 20, best: { pnl: 100, x: 100, on: false }, worst: { pnl: -300, x: 110, on: true } });
  assert.deepEqual(names(more), ["up", "down", "marks", "dots"]);
  assert.equal(more[3].markPoint.data.length, 4);                                                    // two breakevens, the best, now
  assert.ok(!JSON.stringify(more[2]).includes("worst"));                                              // it goes on past the graph: no worst to name
});

test("the pop-up reads out his lines only, with the share of margin", () => {
  const html = tipHtml([{ value: [95, 0], marker: "", seriesName: QUIET + "up" }, { value: [95, 50], marker: "*", seriesName: "T+0" }], { spot: 100, sd: 5, margin: 1000, money: pnl0 });
  assert.ok(html.includes("+$50") && html.includes("+5%") && html.includes("about 16%") && !html.includes(QUIET), html);
});

test("a second scale follows the first through a zoom", () => {
  const o = { grid: {}, series: [{ type: "line", data: [[50, 0], [150, 1000]] }], xAxis: [{}, topAxis(100)], yAxis: [{}, marginAxis(5000)] }, a = axes(o, [80, 120], 300);
  assert.deepEqual([a.xAxis[0].min, a.xAxis[1].min, a.xAxis[1].max].map((v) => Math.round(v)), [80, -20, 20]);
  assert.ok(Math.abs(a.yAxis[1].max - a.yAxis[0].max / 50) < 1e-9);
  const f = framed(o, [80, 120], 300);
  assert.equal(f.xAxis[1].position, "top");
  assert.equal(f.xAxis[1].axisLabel.formatter(-3), "−3%");
});

test("a colour is made paler, and one that is no hex stays as it is", () => {
  assert.equal(fade("#ff8000", 0.5), "rgba(255,128,0,0.5)");
  assert.equal(fade("tomato", 0.5), "tomato");
});

test("he sees the first degree until he chooses, and weighting changes only the Greeks of volatility", () => {
  assert.deepEqual([showOf(null), showOf("all"), showOf("off"), showOf("charm"), showOf("junk")], ["first", "first", "off", "charm", "first"]);
  assert.deepEqual(idsOf("second"), ["vega", "vanna", "charm", "vomma"]);
  assert.deepEqual([lineKey("vega", true), lineKey("vega", false), lineKey("delta", true)], ["wvega", "vega", "delta"]);
  assert.equal(atPrice(xs, ys, 95), 0);
  assert.equal(atPrice(xs, ys, 120), null);
});

test("a small best over a deep loss: the breakevens go under the zero line and the range loses its words", () => {
  const draw = (best: number) => around({ ...base, ys: [-1000, best, -300], sd: 5, best: { pnl: best, x: 100, on: false } });
  const words = (o: ReturnType<typeof around>) => [o.find((s) => s.markPoint).markPoint.data[0].label.position, o.find((s) => s.markArea).markArea.data[1][0].label.show];
  assert.deepEqual(words(draw(100)), ["bottom", false]);
  assert.deepEqual(words(draw(900)), ["top", true]);
});

test("strikes too close for their words share a mark with the contracts added up, and part again when zoomed in", () => {
  const ks = strikes([{ qty: 1, strike: 100 }, { qty: -2, strike: 105 }, { qty: 3, strike: 110 }, { qty: 1, strike: 200 }]);
  assert.deepEqual(feet(ks, 1, true), [{ x: 105, bought: 4, sold: 2, of: [100, 105, 110] }, { x: 200, bought: 1, sold: 0, of: [200] }]);
  assert.equal(feet(ks, 10, true).length, 4);
  // no two marks closer than their words, however crowded
  const many = strikes(Array.from({ length: 40 }, (_, i) => ({ qty: i % 3 ? 1 : -2, strike: 6000 + 13 * i }))), f = feet(many, 0.5, true);
  assert.equal(f.reduce((n, x) => n + x.bought, 0), 26);
  assert.equal(f.reduce((n, x) => n + x.sold, 0), 28);
  for (let i = 1; i < f.length; i++) assert.ok((f[i].x - f[i - 1].x) * 0.5 >= 17);
});

test("prices on the zero line go above, below, or stay unnamed when neither side has room", () => {
  assert.deepEqual(sides([0, 20, 40, 100], [36, 36, 36, 36], "top"), ["top", "bottom", "top", "top"].map((x, i) => (i === 2 ? null : x)));
  assert.deepEqual(sides([0, 100], [36, 36], "bottom"), ["bottom", "bottom"]);
});

test("the words are set again for the prices on screen, and the price now hides a round price behind its mark", () => {
  const ring = { ...base, legs: [{ qty: 1, strike: 99 }, { qty: -1, strike: 101 }] }, shown = (win: [number, number]) => fitted(ring)(win, 100)[0].markLine.data.filter((l: { lineStyle: { color: string }; label: { show?: boolean } }) => l.lineStyle.color === "transparent").length;
  assert.deepEqual([shown([50, 150]), shown([98, 102])], [1, 0]);
  const o = { grid: {}, series: [{ type: "line", data: [[50, 0], [150, 1000]] }], xAxis: [{}, topAxis(100)], yAxis: [{}] }, a = axes(o, [50, 150], 300, { px: 400, home: 100 });
  assert.deepEqual([90, 100, 130].map(a.xAxis[0].axisLabel.formatter), ["90", "", "130"].map((x, i) => (i === 0 ? "90" : x)));
  assert.deepEqual([40, 48].map(a.xAxis[1].axisLabel.formatter), ["+40%", ""]);
});

test("the words for the worst go in the first space between the strikes' marks, or stay away", () => {
  assert.equal(gap([], 80, 400), 40);
  assert.equal(gap([50, 100, 250], 80, 400), 152);
  assert.equal(gap([50, 100, 200, 250], 80, 340), null);
});

test("the worst on the way is read within 10% of now, not at the edge of the graph", () => {
  const ys = [-900, -500, -100, 0, 50, 20, -30];
  assert.deepEqual(worstNear([-0.3, -0.1, -0.05, 0, 0.05, 0.1, 0.3], ys), { pnl: -500, i: 1, on: true });
  assert.deepEqual(worstNear([-0.1, -0.08, -0.05, 0, 0.05, 0.08, 0.1], [0, -5, -9, 0, 1, 2, 3]), { pnl: -9, i: 2, on: false });
  assert.equal(worstNear([0.2, 0.3], [1, 2]), null);
});
