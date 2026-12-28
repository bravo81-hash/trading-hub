// The table under a risk graph, as in OptionNet Explorer (src/tabs/risk/trades/oneTable.ts, and the columns in src/ui/zoom.ts).
import assert from "node:assert/strict";
import { test } from "node:test";
import { cells, cellText, rowsOf, tone } from "../src/tabs/risk/trades/oneTable.ts";
import { columns, wire, type Bus, type Zoom } from "../src/ui/zoom.ts";

test("columns stand on round prices, wide enough for their figures, and cover the whole width", () => {
  const { step, at } = columns([6540, 6990], 1430, 46);
  assert.deepEqual([step, at[0], at[1]], [20, 6540, 6560]);
  for (const [w, px] of [[[6012, 7533], 450], [[98.4, 103.1], 300], [[4100, 9000], 900]] as [[number, number], number][]) {
    const c = columns(w, px, 46);
    assert.ok((c.step * px) / (w[1] - w[0]) >= 46, `${c.step}`);
    assert.ok(c.at[0] - c.step / 2 <= w[0] && c.at[c.at.length - 1] + c.step / 2 >= w[1]);
    assert.ok(c.at.every((x) => Math.abs(x / c.step - Math.round(x / c.step)) < 1e-6));
  }
});

const line = { delta: [10, 0, -10], gamma: [1, 2, 3], theta: [1, 1, 1], vega: [5, 5, 5], wvega: [3, 3, 3] };
test("a graph with one price has no columns instead of broken ones", () => assert.deepEqual(columns([6800, 6800], 400, 46), { step: 1, at: [] }));

test("the P&L first, then the Greeks he picked; a line the hub didn't send stands empty, never as zero", () => {
  const pnl = { levels: [90, 100, 110], ys: [-50, 0, 50] }, g = { levels: [90, 100, 110], line };
  assert.deepEqual(rowsOf("first", true, pnl, g).map((r) => r.label), ["P&L", "Delta", "Gamma", "Theta", "W vega"]);
  assert.deepEqual(rowsOf("first", false, pnl, g).map((r) => r.ys[0]), [-50, 10, 1, 1, 5]);
  const second = rowsOf("second", true, pnl, g);
  assert.deepEqual(second.map((r) => [r.id, r.ys.length]), [["pnl", 3], ["vega", 3], ["vanna", 0], ["charm", 0], ["vomma", 0]]);
  assert.deepEqual(cells(second[2], [90, 100]), { vs: [null, null], top: 0 });
  assert.deepEqual(rowsOf("first", true, pnl, null).map((r) => r.id), ["pnl"]);
});

test("a price the line doesn't reach has no figure, and the biggest on screen sets the height of the bars", () => {
  const c = cells({ id: "delta", label: "", levels: [90, 100, 110], ys: [10, 0, -30] }, [80, 95, 105, 110]);
  assert.deepEqual(c, { vs: [null, 5, -15, -30], top: 30 });
});

test("figures as ONE writes them", () => {
  assert.deepEqual([-17248.4, 0.3, -0.4].map((v) => cellText("pnl", v)), ["−17,248", "0", "0"]);
  assert.deepEqual([81.06, -346.23, -1748.41, 0.27, -0.0357, -0.00092, 0.00001].map((v) => cellText("vega", v)), ["81.06", "−346.2", "−1,748", "0.27", "−0.036", "−0.0009", "0"]);
  assert.deepEqual([-172481, 99999.4, 1_250_300].map((v) => cellText("pnl", v)), ["−172k", "99,999", "1,250k"]);
  assert.deepEqual([tone("gamma", -0.00001), tone("gamma", -0.0002), tone("pnl", 0.3), tone("pnl", 7)], ["", "dn", "", "up"]);
});

test("the pointer's price reaches the table; a mouse that leaves takes it away, a lifted finger does not", () => {
  const on: Record<string, (e: unknown) => void> = {}, said: (number | null)[] = [], bus: Bus = { x: null, hear: new Set([(x) => said.push(x)]) };
  const el = { clientWidth: 270, style: {}, getBoundingClientRect: () => ({ left: 0 }), addEventListener: (k: string, f: never) => { on[k] = f; }, removeEventListener: () => undefined } as unknown as HTMLElement;
  const z: Zoom = { full: [0, 1000], view: [100, 300], win: null, now: () => [100, 300], set: () => undefined, bus };
  wire(el, () => z, () => [56, 14], () => undefined);
  on.pointermove({ clientX: 156, pointerId: 1 });
  on.pointerleave({ pointerType: "touch" });
  on.pointermove({ clientX: 10, pointerId: 1 });
  on.pointerdown({ clientX: 56, pointerId: 1, button: 0 });
  on.pointerleave({ pointerType: "mouse" });
  assert.deepEqual(said, [200, null, 100, null]);
});
