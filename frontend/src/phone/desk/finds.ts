// The phone's Find in the new layout (C34): one list of new trades out of the hub's copy, by the PC's own rules (desk/findLogic.ts), and the pages
// behind it. The sub-tab he last opened in the first layout still opens the same page here.
import { dipIdeas, indexIdeas, shelves, stockIdeas, type Idea, type Shelf } from "../../desk/findLogic.ts";
import { builtWords } from "../../tabs/stocks/built.ts";
import type { J } from "../data";
import { arr } from "../h.ts";
import type { Group, Line } from "./logic.ts";

export const FINDS: { label: string; at: string; more: { at: string; label: string }[] }[] = [
  { label: "Ranked", at: "ranked", more: [{ at: "stocks", label: "Stocks" }, { at: "dips", label: "Dips" }, { at: "leaders", label: "Leaders" }] },
  { label: "Index board", at: "index", more: [] },
  { label: "Playbook", at: "strategies", more: [] },
];
export const findOf = (at: string) => FINDS.find((p) => p.at === at || p.more.some((m) => m.at === at)) ?? FINDS[0];
/** The remembered sub-tab, or Ranked when there is none (or it was Market, which is a place of its own now). */
export const findAddress = (sub: string | null): string => (sub && FINDS.some((p) => p.at === sub || p.more.some((m) => m.at === sub)) ? sub : "ranked");

/** Why the stock scan is too old for a "Passes", in words; null when it is good. A copy that doesn't say counts as too old. */
export function scanOld(d: J): string | null {
  const run = d.stocks?.ideas_run;
  if (!arr(d.stocks?.ideas).length) return null;
  return run ? builtWords(run).why : "the hub's copy doesn't say when it ran";
}
/** `old`: the copy itself is old, so nothing in it can pass as of now. */
export function phoneIdeas(d: J, old: boolean, now: number): Idea[] {
  const all = [...indexIdeas(arr(d.decision?.cards)), ...dipIdeas({ dips: d.dips }, now), ...stockIdeas(arr(d.stocks?.ideas), scanOld(d))];
  return old ? all.map((x) => (x.stand === "ok" ? { ...x, stand: "wait" as const, tag: { tone: "a" as const, text: "Old copy" } } : x)) : all;
}
const KIND: Record<Idea["src"], Line["kind"]> = { Index: "card", Stocks: "stock", Dips: "dip" };
export const findGroups = (ideas: Idea[]): Group[] => shelves(ideas, "All").map((s: Shelf) => ({ id: s.id, title: s.title, rows: s.rows.map((r): Line => ({ id: r.id, kind: KIND[r.src], name: r.name, rest: r.rest, why: r.why, tag: r.tag })) }));
