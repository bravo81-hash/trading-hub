// The task he was on in Today, kept for this browser tab, so every other screen can offer the way back to it.
import { useSyncExternalStore } from "react";

export type BackTo = { at: string; label: string };
const KEY = "hub.today.task";
const subs = new Set<() => void>();
const read = (): BackTo | null => { try { return JSON.parse(sessionStorage.getItem(KEY) ?? "null"); } catch { return null; } };
let cur = read();

export function setBackTo(x: BackTo | null) {
  if (cur?.at === x?.at && cur?.label === x?.label) return;
  cur = x;
  try { if (x) sessionStorage.setItem(KEY, JSON.stringify(x)); else sessionStorage.removeItem(KEY); } catch { /* private window */ }
  subs.forEach((f) => f());
}
export const backTo = () => cur;
export const useBackTo = () => useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => cur, () => cur);
