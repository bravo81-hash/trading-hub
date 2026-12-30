// Which of the two layouts he is in (C32). Both draw the same addresses from the same hub, so a switch keeps him on the page he was on.
import { useCallback, useEffect, useState } from "react";

export type Layout = "old" | "new";
const KEY = "hub.layout";
const read = (): Layout => { try { return localStorage.getItem(KEY) === "new" ? "new" : "old"; } catch { return "old"; } };

/** The layout, and how to change it. The one he has now opens until he picks the other; the choice is kept in this browser. */
export function useLayout(): [Layout, (x: Layout) => void] {
  const [x, set] = useState(read);
  useEffect(() => { document.documentElement.dataset.layout = x; }, [x]);
  return [x, useCallback((n: Layout) => { set(n); try { localStorage.setItem(KEY, n); } catch { /* private window */ } }, [])];
}

/** Pages only the new layout has, and where the first one shows the same thing. */
export const OLD_PLACE: Record<string, string> = { "today/all": "risk/graph", "today/record": "today/finish", "today/lesson": "review/journal" };
