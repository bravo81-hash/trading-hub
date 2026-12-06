// Session tab helpers shared by the five steps (0 Brief, 1 Check, 2 Manage, 3 Enter, 4 Stage & wrap).
import { useEffect } from "react";
import { go } from "../../ui/route";

export const STEPS = ["brief", "check", "manage", "enter", "wrap"] as const;
export type Step = (typeof STEPS)[number];

export const acctQ = (a: string) => (a && a !== "All" ? `?account=${encodeURIComponent(a)}` : "");
export const next = (s: Step) => go("session", STEPS[Math.min(STEPS.indexOf(s) + 1, STEPS.length - 1)]);

/** Keys for a step, ignored while typing or with a modifier (the shell keeps Ctrl+K, g+letter, a, r, ?). */
export function useStepKeys(map: Record<string, () => void>, deps: unknown[]) {
  useEffect(() => {
    const f = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (e.ctrlKey || e.metaKey || e.altKey || t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)) return;
      // a focused button (e.g. a step just clicked) keeps 0-4 and j/k; only Enter belongs to the button itself
      if (t.tagName === "BUTTON" && e.key === "Enter") return;
      const h = map[e.key];
      if (h) { e.preventDefault(); h(); }
    };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
}

