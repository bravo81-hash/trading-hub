// What a page adds to the menu row above it: counts on its menu entries, and its own small controls at the right end.
import { ReactNode, useEffect, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";

export const SLOT = "nav-slot";
let counts: Record<string, number> = {};
const subs = new Set<() => void>();

/** Counts beside menu entries, by address: useNavCounts({ "positions/naming": 3 }). Null or 0 shows nothing. */
export function useNavCounts(next: Record<string, number | null | undefined>) {
  const key = JSON.stringify(next);
  useEffect(() => {
    const add = Object.fromEntries(Object.entries(JSON.parse(key) as Record<string, number | null>).map(([k, v]) => [k, v ?? 0]));
    if (Object.entries(add).every(([k, v]) => (counts[k] ?? 0) === v)) return;
    counts = { ...counts, ...add };
    subs.forEach((f) => f());
  }, [key]);
}
export const useCounts = () => useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => counts, () => counts);

/** A page's own controls, shown at the right end of the menu row. */
export function NavSlot({ children }: { children: ReactNode }) {
  const [el, setEl] = useState<HTMLElement | null>(null);
  useEffect(() => setEl(document.getElementById(SLOT)), []);
  return el ? createPortal(children, el) : null;
}
