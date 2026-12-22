// One shared copy of the data line for the whole page: the line under the top bar, Today's list and the stamps on the
// cards all count from the same answer, so two of them can never show two different ages.
import { useSyncExternalStore } from "react";
import { getJSON } from "../ui/api";
import type { Line } from "./line";

const POLL_MS = 20_000, TICK_MS = 10_000;
type Snap = { line: Line | null; now: number; asked: boolean };
let snap: Snap = { line: null, now: Date.now(), asked: false };
let skew = 0;   // hub clock minus this browser's clock
const subs = new Set<() => void>();
const set = (x: Partial<Snap>) => { snap = { ...snap, ...x }; subs.forEach((f) => f()); };

let asking = false;
export async function reloadLine() {
  if (asking) return;
  asking = true;
  try {
    const line = await getJSON<Line>("/api/system/line");
    skew = Date.parse(line.now) - Date.now();
    set({ line, now: Date.now() + skew, asked: true });
  } catch { set({ line: null, now: Date.now() + skew, asked: true }); } finally { asking = false; }
}

let timers: number[] = [];
function subscribe(f: () => void) {
  if (!subs.size) {
    void reloadLine();
    timers = [window.setInterval(() => { if (!document.hidden) void reloadLine(); }, POLL_MS), window.setInterval(() => set({ now: Date.now() + skew }), TICK_MS)];
    window.addEventListener("hub:refreshed", reloadLine);
    document.addEventListener("visibilitychange", back);
  }
  subs.add(f);
  return () => {
    subs.delete(f);
    if (subs.size) return;
    timers.forEach((t) => window.clearInterval(t));
    window.removeEventListener("hub:refreshed", reloadLine);
    document.removeEventListener("visibilitychange", back);
  };
}
const back = () => { if (!document.hidden) void reloadLine(); };

export const useLine = () => useSyncExternalStore(subscribe, () => snap, () => snap);
