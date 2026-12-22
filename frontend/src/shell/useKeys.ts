import { useEffect } from "react";
import { KEYS } from "./nav";

type Handlers = { palette: () => void; tab: (id: string) => void; nextAccount: () => void; refresh: () => void; help: () => void };

/** Keyboard: Ctrl+K, g + letter, a, r, ?. Ignored while typing in a field. */
export function useKeys(h: Handlers) {
  useEffect(() => {
    let gAt = 0;
    const f = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); h.palette(); return; }
      const t = e.target as HTMLElement;
      if (e.ctrlKey || e.metaKey || e.altKey || t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)) return;
      if (Date.now() - gAt < 1200) {
        gAt = 0;
        const hit = KEYS.find((x) => x.key === e.key.toLowerCase());
        if (hit) { e.stopImmediatePropagation(); h.tab(hit.at); }
        return;
      }
      if (e.key === "g") gAt = Date.now();
      else if (e.key === "a") h.nextAccount();
      else if (e.key === "r") h.refresh();
      else if (e.key === "?") h.help();
    };
    window.addEventListener("keydown", f, true);   // before the page's own keys, so "g then s" never also skips a trade
    return () => window.removeEventListener("keydown", f, true);
  }, [h]);
}
