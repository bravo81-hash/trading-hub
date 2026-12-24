import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { AREAS, find, KEYS, resolve, TABS, VIEWS, viewOf } from "../src/shell/nav.ts";

const ats = new Set(VIEWS.map((x) => x.at));

test("every page has one place, a name and one plain line", () => {
  assert.equal(ats.size, VIEWS.length, "an address is listed twice");
  for (const x of VIEWS) assert.ok(x.label && x.say.endsWith(".") || /\?$/.test(x.say), x.at);
  for (const a of AREAS) assert.equal(new Set(a.groups.map((g) => g.id)).size, a.groups.length);
});

// Every address the hub had before 23 Dec 2026: bookmarks and links in old notes must still land on the same thing.
const OLD: Record<string, string[]> = {
  session: ["brief", "check", "manage", "enter", "wrap"],
  positions: ["recon", "held", "changes", "import", "naming", "cost", "legs"],
  risk: ["book", "greeks", "expiry", "margin", "today", "history", "graph", "bookmove", "gap", "plans", "spreads", "capital", "concentration", "limits"],
  market: ["spy", "breadth", "vol", "em", "sectors", "cross", "watch"],
  index: ["board", "cal", "detail", "map"],
  stocks: ["ideas", "held", "bounce", "macro", "map", "evidence", "screen", "scanner", "structurer", "detail", "rolls", "strategy-map", "ticker"],
  review: ["journal", "evidence", "backtest", "track", "signals", "scoreboard", "learn", "quiz"],
  system: ["health", "sources", "settings", "sharing", "phone", "guide"],
  stage: [], desk: ["heads"], model: ["trade", "desk"],
};
test("every old address still lands on a page", () => {
  for (const [tab, subs] of Object.entries(OLD)) for (const p of [tab, ...subs.map((s) => `${tab}/${s}`)]) {
    const at = resolve(p);
    assert.ok(at, `${p} leads nowhere`);
    assert.ok(at === "today" || viewOf(at), `${p} → ${at} is not in the menu`);
  }
  assert.equal(resolve("session/enter"), "today/new");
  assert.equal(resolve("stage"), "today/stage");
  assert.equal(resolve("desk/heads"), "today/brief");
  for (const p of ["stocks/map", "index/map"]) assert.equal(resolve(p), "strategy/fit", p);          // 24 Dec: one Strategies page
  for (const p of ["stocks/playbooks", "model/desk"]) assert.ok(resolve(p)!.startsWith("strategy/"), `${p} → ${resolve(p)}`);
  assert.equal(resolve("stocks/ticker?t=SPY"), "stocks/ticker");
  assert.equal(viewOf("stocks/ticker?t=SPY")!.at, "stocks/ideas");
});

test("the links the backend sends land too", () => {
  const src = readFileSync(new URL("../../backend/trading_hub/session/check.py", import.meta.url), "utf8");
  const links = [...src.matchAll(/link="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(links.length > 5);
  for (const l of links) assert.ok(resolve(l), l);
});

test("an area opens where he left it, or on its first page; an unknown name leads nowhere", () => {
  assert.equal(resolve("book"), "risk/manage");
  assert.equal(resolve("book", { book: "risk/limits" }), "risk/limits");
  assert.equal(resolve("book", { book: "market/spy" }), "risk/manage");   // a page of another area is not his place in Book
  assert.equal(resolve("nonsense"), null);
  assert.equal(resolve("risk/gone"), "risk/graph");
  assert.equal(resolve("today/gone"), "today");
});

test("keys don't clash and search finds a page by what it is for", () => {
  assert.equal(new Set(KEYS.map((k) => k.key)).size, KEYS.length);
  for (const k of KEYS) assert.ok(resolve(k.at), k.key);
  assert.equal(find("limits")[0].at, "risk/limits");
  assert.ok(find("gap").some((x) => x.at === "risk/gap"));
  assert.ok(find("stage").some((x) => x.at === "today/stage"));
  assert.equal(find("session").length, 5);   // the old names still find their page
  assert.equal(find("readiness")[0].at, "market/spy");
  assert.ok(TABS.includes("today") && !TABS.includes("session"));
});
