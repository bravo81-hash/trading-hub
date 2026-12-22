// Helpers shared by Today's tasks.
import { useEffect } from "react";

export const acctQ = (a: string) => (a && a !== "All" ? `?account=${encodeURIComponent(a)}` : "");

/** Keys for a task, ignored while typing or with a modifier (the shell keeps Ctrl+K, g+letter, a, r, ?). */
export function useStepKeys(map: Record<string, () => void>, deps: unknown[]) {
  useEffect(() => {
    const f = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (e.ctrlKey || e.metaKey || e.altKey || t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)) return;
      // a focused button keeps 1-4 and j/k; only Enter belongs to the button itself
      if (t.tagName === "BUTTON" && e.key === "Enter") return;
      const h = map[e.key];
      if (h) { e.preventDefault(); h(); }
    };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
}
