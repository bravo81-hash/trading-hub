// The phone's Log in the new layout (C36): the PC's four pages out of the hub's copy, by the PC's own rules (desk/logLogic.ts), and the pages the phone
// already had behind them. The sub-tab he last opened in the first layout still opens the same page here.
import { differences, lessons, tested, type Diff, type Lesson, type Test } from "../../desk/logLogic.ts";
import { share, type Closed } from "../../tabs/story/closeSum.ts";
import { day } from "../../ui/fmt.ts";
import type { J } from "../data";
import { arr } from "../h.ts";
import type { Group, Line } from "./logic.ts";

export type LogTab = "pnl" | "lessons" | "tests" | "one";
export const LOGS: { at: LogTab; label: string; more: { at: string; label: string }[] }[] = [
  { at: "pnl", label: "P&L", more: [] },
  { at: "lessons", label: "Lessons", more: [{ at: "edge", label: "By strategy" }, { at: "closing", label: "Closing" }, { at: "journal", label: "Journal" }] },
  { at: "tests", label: "Tests", more: [{ at: "evidence", label: "Market at entry" }] },
  { at: "one", label: "ONE", more: [] },
];
export const logOf = (at: string) => LOGS.find((p) => p.at === at || p.more.some((m) => m.at === at)) ?? LOGS[0];
export const logAddress = (sub: string | null): string => (sub && LOGS.some((p) => p.at === sub || p.more.some((m) => m.at === sub)) ? sub : "pnl");

export const closings = (d: J): Closed[] => arr(d.closing?.trades) as unknown as Closed[];
export const phoneLessons = (d: J): Lesson[] => lessons(d.log, closings(d), "All");
export const phoneTests = (d: J): Test[] => tested({ rows: arr(d.strategies), not_used: arr(d.log?.not_used) });
/** Null when the hub had nothing to compare: not the same as "all matched". */
export const phoneDiffs = (d: J): Diff[] | null => differences(d.log, "All");

const short = (x: string | null) => day(x)?.replace(/^\w+\s/, "") ?? "on a day not known";
export function lessonGroups(rows: Lesson[]): Group[] {
  const line = (r: Lesson): Line => ({ id: r.key, kind: "trade", name: r.ticker, rest: r.rest, why: `${[r.account, `closed ${short(r.closed)}`].filter(Boolean).join(", ")}${r.lesson ? `: ${r.lesson}` : ""}`,
    tag: r.owed.length ? { tone: "a", text: "Lesson to write" } : { tone: "n", text: r.kept == null ? "" : r.kept <= 0 ? "Kept none" : `Kept ${r.approx ? "≈" : ""}${share(r.kept)}` }, pnl: r.pnl });
  return [{ id: "owed", title: "Lessons to write, at the hub", rows: rows.filter((r) => r.owed.length).map(line) }, { id: "rest", title: "Closed trades", rows: rows.filter((r) => !r.owed.length).map(line) }].filter((g) => g.rows.length);
}
export function testGroups(ts: Test[]): Group[] {
  const line = (t: Test): Line => ({ id: t.id, kind: "trade", name: t.name, rest: "", why: t.edge || t.say, tag: { tone: t.tone, text: t.verdict } });
  return [{ id: "use", title: "In use", rows: ts.filter((t) => t.on !== "Not used").map(line) }, { id: "out", title: "Tested and left out", rows: ts.filter((t) => t.on === "Not used").map(line) }].filter((g) => g.rows.length);
}
export const diffGroups = (ds: Diff[]): Group[] => (ds.length ? [{ id: "d", title: "To put right in ONE", rows: ds.map((x): Line => ({ id: x.id, kind: "trade", name: x.name, rest: "", why: `${x.todo}. IBKR ${x.ibkr}, ONE ${x.one}`, tag: { tone: "n", text: x.account } })) }] : []);
