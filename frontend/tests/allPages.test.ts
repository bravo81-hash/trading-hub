// The whole move (C31 to C36): every page of the first layout is reachable in the new one, and every address the hub ever had still lands on a page.
import assert from "node:assert/strict";
import { test } from "node:test";
import { BOOK } from "../src/desk/bookLogic.ts";
import { FIND } from "../src/desk/findLogic.ts";
import { LOG } from "../src/desk/logLogic.ts";
import { placeOf } from "../src/desk/logic.ts";
import { MARKET } from "../src/desk/marketLogic.ts";
import { AREAS, resolve, VIEWS } from "../src/shell/nav.ts";

const LISTS = { book: BOOK, find: FIND, market: MARKET, log: LOG } as Record<string, { at: string; more: { at: string }[] }[]>;
const plain = (at: string) => at.split("?")[0];

test("each page belongs to one place, and that place leads to it", () => {
  const lead = new Map(Object.entries(LISTS).flatMap(([place, ps]) => ps.flatMap((p) => [p.at, ...p.more.map((m) => m.at)]).map((at) => [plain(at), place] as const)));
  for (const v of VIEWS) {
    const place = placeOf(v.at);
    if (place === "desk") assert.equal(v.at.split("/")[0], "today", v.at);          // Desk draws every today page itself
    else if (place === "setup") assert.equal(v.at.split("/")[0], "system", v.at);   // Set-up kept its own pages
    else assert.equal(lead.get(v.at), place, v.at);
  }
  for (const [place, ps] of Object.entries(LISTS)) for (const at of ps.flatMap((p) => [p.at, ...p.more.map((m) => m.at)])) { assert.equal(placeOf(plain(at)), place, at); assert.ok(resolve(plain(at)), at); }
});

test("a page the new layout replaced can still be opened whole", () => {
  for (const ps of Object.values(LISTS)) for (const p of ps) if (VIEWS.some((v) => v.at === p.at)) assert.ok(p.more.some((m) => m.at.startsWith(`${p.at}?v=`)) || p.more.every((m) => !m.at.includes("?v=")), p.at);
});

test("old addresses still land", () => {
  for (const a of AREAS) assert.ok(resolve(a.id), a.id);
  for (const old of ["session/check", "session/manage", "session/enter", "session/wrap", "session/brief", "desk/heads", "stage", "stocks/detail", "stocks/plans", "stocks/playbooks", "index/map", "positions", "risk", "market", "index", "stocks", "model", "strategy", "risk/limits"]) {
    const at = resolve(old); assert.ok(at && (VIEWS.some((v) => v.at === at) || at === "today"), old);
  }
});
