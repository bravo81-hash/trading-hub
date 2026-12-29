// One question a second for the whole page (C30): every part that shows a trade says which, and they all read the same answer,
// so two of them never show two different figures. A hidden window asks nothing, and the hub then stops streaming for it.
import { useEffect, useSyncExternalStore } from "react";
import { getJSON } from "../ui/api";
import { allIds, nextAsk, type Live } from "./live";

let snap: Live | null = null, timer = 0, asking = false, again = false;
const subs = new Set<() => void>(), shown = new Map<object, readonly string[]>();
const set = (x: Live | null) => { if (snap === x || !subs.size) return; snap = x; subs.forEach((f) => f()); };

async function ask() {
  window.clearTimeout(timer);
  if (!subs.size || document.hidden) return;
  if (asking) { again = true; return; }
  asking = true; again = false;
  const stop = new AbortController(), late = window.setTimeout(() => stop.abort(), 8000);
  try { set(await getJSON<Live>(`/api/live?ids=${encodeURIComponent(allIds(shown.values()).join(","))}`, stop.signal)); } catch { set(null); }      // no answer: nothing on the page may go on saying "live"
  window.clearTimeout(late);
  asking = false;
  timer = window.setTimeout(ask, again ? 0 : nextAsk(snap));
}
const back = () => { if (document.hidden) set(null); else void ask(); };
function subscribe(f: () => void) {
  if (!subs.size) document.addEventListener("visibilitychange", back);
  subs.add(f);
  if (subs.size === 1) void ask();
  return () => {
    subs.delete(f);
    if (subs.size) return;
    window.clearTimeout(timer);
    document.removeEventListener("visibilitychange", back);
    snap = null;
  };
}

/** The hub's last answer. `ids`: the trades this part of the page shows, whose options should stream. */
export function useLive(ids: readonly string[] = []): Live | null {
  const d = useSyncExternalStore(subscribe, () => snap, () => snap), key = ids.join(",");
  useEffect(() => {
    if (!key) return;
    const me = {};
    shown.set(me, key.split(","));
    void ask();
    return () => { shown.delete(me); };
  }, [key]);
  return d;
}
