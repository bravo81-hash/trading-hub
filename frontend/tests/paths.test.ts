// His PC runs Windows, where Alerts.tsx and alerts.ts are the same import: the build stops there and nowhere else (BUG-84).
import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { test } from "node:test";

test("no two files in a folder differ only by capitals", () => {
  const seen = new Map<string, string>(), clash: string[] = [];
  for (const f of readdirSync(new URL("../src", import.meta.url), { recursive: true }) as string[]) {
    const k = f.replace(/\.(tsx?|css)$/, "").toLowerCase(), was = seen.get(k);
    if (was && was.replace(/\.\w+$/, "") !== f.replace(/\.\w+$/, "")) clash.push(`${was} and ${f}`);
    seen.set(k, f);
  }
  assert.deepEqual(clash, []);
});
