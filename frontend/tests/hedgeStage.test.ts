import assert from "node:assert/strict";
import { test } from "node:test";
import { plain, signedLimit, limitLine, type Combo, type StageCheck } from "../src/tabs/index/stage.ts";
import type { HTool } from "../src/tabs/risk/trades/hedgeFind.ts";
import { orderText } from "../src/tabs/risk/trades/hedgeFind.ts";
import { askOf, askTool, startSize } from "../src/tabs/risk/trades/hedgeStage.ts";

const leg = (qty: number, strike: number) => ({ qty, strike, right: "P", expiry: "2027-02-19", iv: 0.2, price: 90 });
const spread: HTool = { id: "spread", name: "Spread", say: "", legs: [leg(1, 6650), leg(-1, 5950)], price: 600 }, tool = (id: string): HTool => ({ id, name: id, say: "" });

test("the ticket is the order the page writes: SPX in tens, else SPY at a tenth of the strike", () => {
  const spx = askOf({ t: spread, n: 20 }, false), spy = askOf({ t: spread, n: 3 }, false), smsf = askOf({ t: spread, n: 20 }, true);
  assert.deepEqual([spx.source, spx.symbol, spx.n, spx.legs!.map((l) => [l.qty, l.strike])], ["index", "SPX", 2, [[1, 6650], [-1, 5950]]]);
  assert.deepEqual([spy.source, spy.symbol, spy.n, spy.legs!.map((l) => l.strike)], ["stocks", "SPY", 3, [665, 595]]);
  assert.deepEqual([smsf.source, smsf.symbol, smsf.n], ["stocks", "SPY", 20]);
  assert.match(orderText({ t: spread, n: 3 }, false, "2026-12-29"), /^BUY 3 SPY 19 FEB 2027 665 PUT/);
});

test("futures and shares: the side comes from the hedge, SH is counted at its price", () => {
  assert.deepEqual([askOf({ t: tool("mes"), n: 4 }, false).side, askOf({ t: tool("meslong"), n: 4 }, false).side], [-1, 1]);
  const sh = askOf({ t: tool("sh"), n: 7 }, true);
  assert.deepEqual([sh.source, sh.symbol, sh.side, sh.usd], ["hedge", "SH", 1, 7000]);
  assert.deepEqual(startSize(sh, 36.4, 10_000), { n: 192, want: 192 });
  assert.equal(startSize(sh, null, 10_000), null);                     // no price: no count, never zero shares
  assert.deepEqual(startSize(askOf({ t: spread, n: 80 }, true), null, 50), { n: 50, want: 80 });
});

test("Exposure & hedge: short when the book is long, and a put needs one to be priced", () => {
  const put = { strike: 640, expiry: "2027-02-19", iv: 0.2, cost: 900, pnl: [], slope: [] };
  assert.deepEqual([askTool({ put }, "ES", 2, true)!.side, askTool({ put }, "SPY", 2, false)!.side, askTool({ put }, "SH", 5, true)!.usd], [-1, 1, 5000]);
  assert.deepEqual(askTool({ put }, "PUT", 3, true)!.legs, [{ qty: 1, strike: 640, right: "P", expiry: "2027-02-19" }]);
  assert.equal(askTool({ put: null }, "PUT", 3, true), null);
});

test("a future has a price to sell at, not a credit", () => {
  const legs = [{ qty: -1, right: "", strike: 0, expiry: "202703", tradingClass: "MES", sec: "FUT" as const }], combos: Combo[] = [{ name: "MES", legs }];
  assert.ok(plain(legs) && !plain([{ }]));
  assert.deepEqual([signedLimit("6700.25", legs), signedLimit("-6700.25", legs), signedLimit("6700", [{ qty: 1, sec: "FUT" }]), signedLimit("x", legs), signedLimit("1.5", [{ qty: -1 }])], ["-6700.25", "-6700.25", "6700", "x", "1.5"]);
  const check = { prices: { legs: [{ bid: 6700, ask: 6700.5, mid: 6700.25 }] } } as unknown as StageCheck;
  assert.deepEqual([limitLine(combos, ["-6700.25"], check).state, limitLine(combos, ["-6690"], check).state, limitLine(combos, ["-6710"], check).state], ["ok", "warn", "warn"]);
  assert.doesNotMatch(limitLine(combos, ["-6700.25"], check).text, /credit|debit|-/);
});
