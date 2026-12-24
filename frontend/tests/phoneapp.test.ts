import assert from "node:assert/strict";
import { test } from "node:test";
import { lookOf } from "../src/phone/look.ts";
import { moves } from "../src/phone/version.ts";

test("day or night: his own choice first, else the phone's setting", () => {
  assert.equal(lookOf(null, true), "light");
  assert.equal(lookOf(null, false), "dark");
  assert.equal(lookOf("dark", true), "dark");
  assert.equal(lookOf("light", false), "light");
  assert.equal(lookOf("", true), "light");
});

test("the app moves only to a build made later, and only once per build", () => {
  const mine = { at: "2026-12-25T01:00:00.000Z", sha: "aaaaaaa" }, later = { at: "2026-12-25T02:00:00.000Z", sha: "bbbbbbb" };
  assert.equal(moves(mine, later, null), true);
  assert.equal(moves(mine, later, later.at), false);
  assert.equal(moves(mine, mine, null), false);
  assert.equal(moves(later, mine, null), false);   // a stale file on the way
  assert.equal(moves(mine, null, null), false);
  assert.equal(moves(mine, { at: "rubbish" }, null), false);
  assert.equal(moves(null, later, null), false);
});
