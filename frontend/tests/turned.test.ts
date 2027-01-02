// The "Market turned" list (C37): when it asks for him, what it says about the hedge, and where a reading sits.
import assert from "node:assert/strict";
import { test } from "node:test";
import { groups } from "../src/desk/logic.ts";
import { demo } from "../src/phone/demo.ts";
import { buildList, type Inputs } from "../src/tabs/today/list.ts";
import { cut, hedgeAsk, hedgeSay, meter, mine, turnItem, type HedgeRow, type Signal, type TurnData } from "../src/tabs/today/turned.ts";

const d = demo().turn as TurnData, none = new Set<string>(), step = (s: object, book: object = {}): TurnData => ({ ...d, switch: { ...d.switch, ...s }, book: { ...d.book, ...book } });
const h: HedgeRow = { account: "MGN", smsf: false, tool: "MES", long: 200000, have: 0, want: 100000, n: 3, usd: 105000, need: 7500, excess: 90000, off: false, why: null };
const quiet = { groups: [], hedge: { status: "ok", rows: [] } };

test("a calm market says nothing; a turned one is his to do once a day", () => {
  assert.equal(turnItem(step({ step: "calm" }), "All", none), null); assert.equal(turnItem(null, "All", none), null);
  const t = turnItem(d, "All", none)!; assert.equal(t.state, "todo"); assert.match(t.why, /2 trades to close, then the hedge/); assert.equal(t.pill!.tone, "r");
  assert.equal(turnItem(d, "All", new Set(["today/turn"]))!.state, "done");
  assert.equal(turnItem(step({ new: false }, quiet), "All", none)!.state, "info");      // nothing to close or hedge, and he has seen it
});

test("a missing reading is said, never calm, and trades that can't be read are not 'nothing to close'", () => {
  const u = turnItem(step({ step: "unknown", why: "no VIX3M" }), "All", none)!; assert.equal(u.state, "info"); assert.match(u.why, /Not known: no VIX3M/);
  assert.match(turnItem(step({}, { status: "missing", groups: undefined, hedge: undefined }), "All", none)!.why, /can't be read/);
});

test("one account sees its own trades; a stock held in two is in both", () => {
  assert.equal(mine(d, "Main").n, 1); assert.equal(mine(d, "Main").hedge.length, 1); assert.equal(mine(d, "All").n, 2);
  const two = step({}, { groups: [{ id: "longs", title: "", say: "", rows: [{ ...d.book.groups![0].rows[0], account: "MGN, SMSF" }] }] }); assert.equal(mine(two, "SMSF").n, 1); assert.equal(mine(two, "MGN").n, 1);
});

test("the hedge: sized, not sizable, enough, too dear, and off again", () => {
  assert.match(hedgeSay("turned", h).text, /Half: short 3 MES/); assert.ok(hedgeSay("turned", h).go); assert.ok(!hedgeSay("caution", h).go);
  const no = hedgeSay("turned", { ...h, n: null, why: "no price for X" }); assert.ok(!no.go && /no price for X/.test(no.text)); assert.equal(hedgeAsk({ ...h, n: null }), null);
  assert.match(hedgeSay("turned", { ...h, n: 0, have: 100000 }).text, /Enough/); assert.match(hedgeSay("turned", { ...h, excess: 5200, fits: 2, fits_usd: 70000 }).text, /Free: \$5,200, so the ticket is for 2 MES/);
  assert.match(hedgeSay("back", { ...h, have: 70000, off: true }).text, /Take the hedge off/);
  assert.deepEqual(hedgeAsk(h), { source: "hedge", symbol: "MES", side: -1, n: 3, name: "Hedge: MES short" }); assert.equal(hedgeAsk({ ...h, tool: "SH", usd: 24000, n: 24 })!.usd, 24000);
});

test("what doesn't fit is counted, and the first group goes first", () => {
  const c = cut([{ rows: [1, 2] }, { rows: [3] }, { rows: [4, 5] }], 3); assert.deepEqual(c.groups.map((g) => g.rows), [[1, 2], [3], []]); assert.equal(c.hidden, 2);
});

test("a reading sits on the right side of its line", () => {
  const s = (id: string, value: number, line: number) => ({ id, value, line, calm: id === "curve" ? 0.9 : undefined, name: "", state: "g", text: "", basis: "" }) as Signal;
  const a = meter(s("curve", 0.97, 0.95)); assert.ok(a.at > a.lines[1].at && a.lines[1].at > a.lines[0].at); assert.ok(meter(s("curve", 0.85, 0.95)).at < a.lines[0].at);
  assert.ok(meter(s("trend", 99, 100)).at < 50); assert.ok(meter(s("fast", 150, 100)).at <= 98);
});

test("on the Desk it stands above the trades, and the trades keep their own group", () => {
  const x: Inputs = { account: "All", seen: none, staging: true, notes: [], fresh: null, check: { verdict: { label: "GO", tone: "g", why: "" } }, manage: { status: "ok", due: [], hold: [], unpriced: [] }, enter: { status: "ok", cards: [] }, wrap: null, tickets: null, held: null, bounce: null, turn: d };
  const g = groups(buildList(x), "last"); assert.deepEqual(g.slice(0, 3).map((y) => y.id), ["first", "turn", "due"]); assert.equal(g[1].rows[0].at, "today/turn"); assert.equal(g[2].rows[0].name, "Nothing due today");
});

test("the ticket is cut to the free money, and there is none when nothing fits (BUG-238)", () => {
  const sh: HedgeRow = { ...h, account: "SMSF", smsf: true, tool: "SH", n: 30, usd: 30000, need: 30000, excess: 12500, fits: 12, fits_usd: 12000 };
  assert.equal(hedgeAsk(sh)!.usd, 12000); assert.match(hedgeSay("turned", sh).text, /Half: about \$30,000 of SH.*so the ticket is for \$12,000/); assert.ok(hedgeSay("turned", sh).go);
  const none = { ...sh, excess: 400, fits: 0, fits_usd: 0 }; assert.equal(hedgeAsk(none), null); assert.ok(!hedgeSay("turned", none).go); assert.match(hedgeSay("turned", none).text, /too little/);
  assert.equal(hedgeAsk({ ...h, fits: 2 })!.n, 2); assert.equal(hedgeAsk({ ...sh, fits: null, fits_usd: null })!.usd, 30000);
  const blind = hedgeSay("turned", { ...sh, excess: null, fits: null, fits_usd: null }); assert.match(blind.text, /Free money not known, so the size isn't checked/); assert.ok(blind.go && blind.tone === "a");      // BUG-240
});

test("trades that couldn't be checked are counted with their group and never read as nothing to close (BUG-237)", () => {
  const r = { ...d.book.groups![0].rows[0], id: "x", group: "index" }, x = step({}, { groups: d.book.groups!.map((g) => ({ ...g, rows: [] })), unread: [r, { ...r, id: "y", account: "Super", group: "puts" }] });
  assert.deepEqual(mine(x, "All").groups.map((g) => g.unread), [1, 1, 0]); assert.deepEqual(mine(x, "Main").groups.map((g) => g.unread), [1, 0, 0]);
  const t = turnItem(x, "All", none)!; assert.match(t.why, /2 not checked/); assert.doesNotMatch(t.why, /Nothing to close/);
});
