import assert from "node:assert/strict";
import { test } from "node:test";
import { FIND, findAt, cardName, dipIdeas, gateRows, indexIdeas, isFindPage, pagesOf, shelves, sketch, stockIdeas } from "../src/desk/findLogic.ts";
import { findAddress, phoneIdeas, scanOld } from "../src/phone/desk/finds.ts";
import { placeOf } from "../src/desk/logic.ts";
import { VIEWS } from "../src/shell/nav.ts";

test("every page Find had is still one click away", () => {
  const have = new Set(FIND.flatMap((p) => [p.at, ...p.more.map((m) => m.at.split("?")[0])]));
  assert.deepEqual(VIEWS.filter((v) => placeOf(v.at) === "find" && !have.has(v.at)).map((v) => v.at), []);
  for (const p of FIND) { assert.equal(placeOf(p.at), "find"); assert.equal(findAt(p.at)!.page.id, p.id); for (const m of p.more) { const [at, q] = m.at.split("?v="), b = findAt(at, q)!; assert.equal(b.more, m.at); assert.equal(isFindPage(at, q), false); } }
  assert.deepEqual([isFindPage("stocks/ideas"), isFindPage("stocks/ideas", "full"), isFindPage("index/board"), isFindPage("model/find"), isFindPage("stocks/ticker")], [true, false, true, false, false]);
});

const card = (id: string, state: string, score: number | null, extra = {}) => ({ id, label: id === "a14-RUT" ? "A14 put BWB · RUT" : "Fly + call diagonal", state, why: "w", row: score == null ? null : { sym: id === "a14-RUT" ? "RUT" : "SPX", score, stale: false }, ...extra });
test("index trades: the best score first, a watched one never passes", () => {
  const r = indexIdeas([card("fly", "pass", 60), card("a14-RUT", "pass", 80), card("f49", "watch", 99), card("x", "none", null)]);
  assert.deepEqual(r.filter((x) => x.stand === "ok").map((x) => [x.name, x.rest, x.side]), [["RUT", "A14 put BWB", "score 80"], ["SPX", "Fly + call diagonal", "score 60"]]);
  assert.deepEqual(r.filter((x) => x.stand === "no").map((x) => x.tag.text), ["Watch only", "None"]);
  assert.equal(cardName({ label: "A14 put BWB · SPX" }), "A14 put BWB");
});

const stocks = [{ ticker: "XLF", verdict: "Take", best: { name: "Put", rr: 2 }, state: "Up" }, { ticker: "KO", verdict: "Watch", verdict_why: ["earnings"], best: { name: "Call" } }, { ticker: "ZZ", verdict: "Skip", skip_why: "wide" }];
test("stocks keep the scan's order, and nothing in an old scan passes today", () => {
  assert.deepEqual(stockIdeas(stocks).map((x) => [x.stand, x.why]), [["ok", "Up"], ["wait", "earnings"], ["no", "wide"]]);
  assert.deepEqual(stockIdeas(stocks, "2 sessions behind").map((x) => [x.stand, x.tag.text]), [["wait", "Old scan"], ["wait", "Look first"], ["no", "No trade"]]);
});

test("a dip is a buy only before its open, and one that can't be judged says so", () => {
  const due = { et: "", mel: "", iso: "2026-12-30T14:30:00Z" }, row = (ticker: string, action: string | null, status = "ok") => ({ ticker, status, action, due, tests: [], why: status === "ok" ? undefined : "old bars" });
  const b = { rows: [{ ticker: "IWM", action: "enter" }], dips: { rows: [row("SPY", "buy"), row("QQQ", null, "old"), row("IWM", "none")] } }, at = Date.parse("2026-12-30T10:00:00Z");
  assert.deepEqual(dipIdeas(b, at).map((x) => [x.name, x.stand]), [["SPY", "ok"], ["QQQ", "wait"], ["IWM", "ok"]]);
  assert.equal(dipIdeas(b, at + 6 * 3600e3)[0].stand, "no");
  assert.deepEqual(dipIdeas(null, at), []);
});

test("one list: what passes, what to look at, the rest with its reason; paged with its headings", () => {
  const all = [...indexIdeas([card("fly", "fail", 20)]), ...stockIdeas(stocks)], s = shelves(all, "All");
  assert.deepEqual(s.map((x) => [x.id, x.rows.map((r) => r.name)]), [["ok", ["XLF"]], ["wait", ["KO"]], ["no", ["SPX", "ZZ"]]]);
  assert.deepEqual(shelves(all, "Index").map((x) => x.id), ["no"]);
  const p = pagesOf(s, 150);
  assert.deepEqual(p.map((x) => x.flatMap((y) => y.rows.map((r) => r.name))), [["XLF", "KO"], ["SPX", "ZZ"]]);
  assert.equal(pagesOf(s, 10).length, 4);
});

test("a card's rules: what stops it first, unknown is no data, FLY's filters are one line", () => {
  const g = gateRows([{ name: "VIX", ok: true, value: 0.876 }, { name: "Trend", ok: null, value: null }, { name: "Clash", ok: false, value: "held" }, { name: "filter 1", ok: true }, { name: "filter 2", ok: false }]);
  assert.deepEqual(g.map((x) => [x.mark, x.name, x.value]), [["✕", "Clash", "held"], ["✕", "FLY filters", "1 of 2"], ["?", "Trend", "no data"], ["✓", "VIX", "0.88"]]);
});

test("the small picture keeps to the part he sees and puts zero where it is", () => {
  const p = sketch([80, 90, 100, 110, 120], [-9, -1, 1, 1, 9], [0, 0, 0, 0, 0], 100, [90, 110], 100, 108)!;
  assert.deepEqual([p.at, p.zero, p.exp.startsWith("M0.0,104.0")], [50, 54, true]);
  assert.equal(sketch([1], [1], null, 1, null, 10, 10), null);
});

test("the phone's Find: an old scan or an old copy never passes, and every page of the first layout has a place", () => {
  const d = { decision: { cards: [{ id: "a14-SPX", label: "A14 put BWB · SPX", state: "pass", why: "x" }] }, stocks: { ideas: [{ ticker: "PEP", verdict: "Take" }], ideas_run: { stale: false } } }, now = Date.now();
  assert.deepEqual(phoneIdeas(d, false, now).map((x) => [x.name, x.stand]), [["SPX", "ok"], ["PEP", "ok"]]);
  assert.deepEqual(phoneIdeas(d, true, now).map((x) => x.tag.text), ["Old copy", "Old copy"]);
  assert.equal(phoneIdeas({ ...d, stocks: { ...d.stocks, ideas_run: { stale: true, sessions_behind: 2, last_bar: "2026-12-24" } } }, false, now)[1].tag.text, "Old scan");
  assert.match(scanOld({ stocks: { ideas: [{}] } })!, /doesn't say/);
  assert.deepEqual(["index", "stocks", "dips", "leaders", "strategies"].map((x) => findAddress(x)), ["index", "stocks", "dips", "leaders", "strategies"]);
  assert.deepEqual([findAddress("market"), findAddress(null)], ["ranked", "ranked"]);
});
