import test from "node:test";
import assert from "node:assert/strict";
import { demo } from "../src/phone/demo.ts";
import { withPlans } from "../src/phone/demoPlan.ts";
import { tradeTitle } from "../src/phone/h.ts";
import { total } from "../src/tabs/risk/trades/stressSum.ts";

const d = withPlans(demo());

test("a trade without a strategy is called by its shape", () => {
  assert.equal(tradeTitle({ strategy: null, underlying: "NVDA", account: "Main", whole: { name: "short put" } }), "Short put · NVDA · Main");
  assert.equal(tradeTitle({ strategy: null, underlying: "NVDA", account: "Main" }), "Trade · NVDA · Main");
  assert.equal(tradeTitle({ strategy: "A14", underlying: "SPX", account: "Main", whole: { name: "short put" } }), "A14 · SPX · Main");
});

test("the demo's figures agree with each other on every new screen", () => {
  for (const t of d.trades) {
    const s = t.story.split;
    assert.ok(Math.abs(s.time + s.price + s.vol + s.costs + s.other - s.pnl) < 0.01, t.name);
    assert.equal(t.story.days.at(-1)[2], t.pnl_now, t.name);
    const o = t.odds.odds;
    if (o) assert.ok(Math.abs(o.target + o.stop + o.time_win + o.time_loss - 1) < 1e-9 && Math.min(o.target, o.stop) >= 0, t.name);
  }
  const s = d.stress, day = s.past.named[0];
  assert.equal(total(s.trades, s.rows.length, s.moves.length)[0][s.moves.indexOf(0)], 0);       // nothing moves, nothing changes
  assert.ok(day.pnl < 0 && day.by.length === 5);
});
