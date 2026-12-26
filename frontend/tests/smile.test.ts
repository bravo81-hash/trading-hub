import assert from "node:assert/strict";
import { test } from "node:test";
import { demo } from "../src/phone/demo.ts";
import { histOption, reading, type Smile, strike, strikeOption } from "../src/ui/smile.ts";

const css = (n: string) => n, d = demo().market.smile.SPX as Smile;
type S = { name: string; data: unknown[]; markLine?: unknown };
const series = (o: object) => (o as { series: S[] }).series;

test("a reading is called high or low only outside the middle of the recorded days", () => {
  assert.deepEqual([reading({ now: 5, usual: 4, above: 92 }, "skew").far, reading({ now: 4, usual: 4, above: 55 }, "skew").far], [true, false]);
  assert.match(reading({ now: 3, usual: 4, above: 5 }, "tail").text, /^Lower than on 95%/);
  assert.match(reading({ now: 3, usual: null, above: null }, "atm").text, /Too few/);
  assert.match(reading({ now: null, usual: 4, above: null }, "atm").text, /Not in this recording/);
});

test("a day that was not recorded gets no line, and without enough days there is no usual range", () => {
  const gap = { ...d, past: d.past.map((p, i) => (i === 1 ? { ...p, iv: null } : p)), band: d.band.map(() => null) } as Smile;
  assert.deepEqual(series(strikeOption(d, css)).map((s) => s.name).slice(2, 5), ["Session before", "A week before", "A month before"]);
  assert.ok(!series(strikeOption(gap, css)).some((s) => s.name === "A week before"));
  assert.ok(!(strikeOption(gap, css).legend as { data: string[] }).data.includes("Usual range"));
  assert.equal(series(histOption({ ...d, read: { ...d.read, skew: { now: 1, usual: null, above: null } } }, "skew", css))[0].markLine, undefined);
});

test("off-hours days are drawn as rings and strikes read plainly", () => {
  const pts = series(histOption(d, "skew", css))[0].data as { symbol: string }[];
  assert.equal(pts.filter((p) => p.symbol === "emptyCircle").length, d.hist.filter((h) => h.off).length);
  assert.deepEqual([-5, 0, 3].map(strike), ["−5%", "now", "+3%"]);
});
