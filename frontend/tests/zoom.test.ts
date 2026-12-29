import assert from "node:assert/strict";
import { test } from "node:test";
import { axes, beside, clamp, draw, fitY, framed, pan, step, zoomAt, type Win, type Zoom } from "../src/ui/zoom.ts";

const FULL: Win = [50, 150];
const near = (a: number, b: number) => assert.ok(Math.abs(a - b) < 1e-9, `${a} is not ${b}`);
const z = (win: Win, home?: number): Zoom => ({ full: FULL, view: [80, 120], win, now: () => win, set: () => {}, home });

test("the price under the pointer stays where it is while he zooms", () => {
  const w = zoomAt([80, 120], 0.5, 0.25, FULL);
  near(w[0] + (w[1] - w[0]) * 0.25, 90); near(w[1] - w[0], 20);
});

test("he can go out to the whole width and no further, and in to one percent of it", () => {
  assert.deepEqual(zoomAt([80, 120], 100, 0.5, FULL), FULL);
  const w = zoomAt([80, 120], 1e-9, 0.5, FULL);
  near(w[1] - w[0], 1); near((w[0] + w[1]) / 2, 100);
});

test("a drag stops at the edge and keeps its width", () => {
  assert.deepEqual(pan([80, 120], 0.25, FULL), [90, 130]);
  assert.deepEqual(pan([80, 120], 9, FULL), [110, 150]);
  assert.deepEqual(pan([80, 120], -9, FULL), [50, 90]);
  assert.deepEqual(clamp([40, 60], FULL), [50, 70]);
});

test("the buttons keep the price now in place, or the middle once it is off screen", () => {
  const w = step(z([80, 120], 90), 0.5);
  near((90 - w[0]) / (w[1] - w[0]), 0.25);
  near(step(z([110, 130], 90), 0.5).reduce((a, b) => a + b) / 2, 120);
});

test("the money axis fits what is on screen, the lines' own crossing of the edges included", () => {
  const tent: [number, number][] = [[50, -1000], [90, -1000], [100, 4000], [110, -1000], [150, -1000]];
  const all = fitY([tent], FULL)!, top = fitY([tent], [99, 101])!;
  assert.ok(all.min <= -1000 && all.max >= 4000 && all.max < 6100);
  assert.ok(top.min >= 3000 && top.min <= 3500 && top.max >= 4000 && top.max < 4500, JSON.stringify(top));
  const between = fitY([tent], [92, 94])!;      // no point of its own in there: the line still crosses it
  assert.ok(between.min <= 0 && between.max >= 1000);
  assert.equal(fitY([[]], FULL), null);
  assert.ok(fitY([[[50, 7], [150, 7]]], FULL)!.max > 7);
});

test("zero stays on screen when it is close, and little height is wasted", () => {
  const y = fitY([[[50, 100], [150, 900]]], FULL)!;
  assert.ok(y.min <= 0 && y.max >= 900 && y.max < 1000, JSON.stringify(y));
  assert.ok(fitY([[[50, 800], [150, 900]]], FULL)!.min > 700);
});

test("prices get decimals only when he is close", () => {
  const o = { series: [{ type: "line", data: [[50, 0], [150, 10]] }], xAxis: {} };
  assert.equal(axes(o, [80, 120], 300).xAxis.axisLabel.formatter(100), "100");
  assert.equal(axes(o, [100, 102], 300).xAxis.axisLabel.formatter(100.5), "100.5");
});

test("the figures pop up beside the pointer and never over the buttons", () => {
  const size = { contentSize: [170, 120] as [number, number], viewSize: [600, 300] as [number, number] };
  assert.deepEqual(beside([100, 150], size), [118, 90]);
  assert.deepEqual(beside([550, 10], size), [362, 36]);
  assert.deepEqual(beside([100, 290], size), [118, 180]);
  assert.equal(beside([100, 40], { ...size, viewSize: [600, 100] })[1], 36);
});

test("a zoom redraws the axes only, a new graph draws everything at the same window", () => {
  const calls: [Record<string, unknown>, boolean | undefined][] = [], inst = { setOption: (o: never, all?: boolean) => { calls.push([o, all]); }, getHeight: () => 300, getWidth: () => 600, dispatchAction: () => {} };
  const option = { series: [{ type: "line", data: [[50, 0], [150, 10]] }], grid: { bottom: 20 } }, drawn = { inst: null, option: null };
  draw(inst, option, z([80, 120]), drawn);
  draw(inst, option, z([90, 110]), drawn);
  draw(inst, { ...option }, z([90, 110]), drawn);
  assert.deepEqual(calls.map(([o, all]) => ["series" in o, all, (o.xAxis as { min: number }).min]), [[true, true, 80], [false, undefined, 90], [true, true, 90]]);
  assert.equal(framed(option, FULL, 300).grid.bottom, 27);
});
