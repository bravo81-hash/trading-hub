// URL hash routing: #tab or #tab/sub. Sub-tabs are deep-linkable and remembered per tab.
import { useEffect, useState } from "react";

export type Route = { tab: string; sub: string };

export function parseHash(h: string): Route {
  const [tab = "", sub = ""] = h.replace(/^#/, "").split("/");
  return { tab, sub };
}

const remembered = (tab: string) => {
  try { return localStorage.getItem(`hub.sub.${tab}`) ?? ""; } catch { return ""; }
};

export function go(tab: string, sub?: string) {
  const s = sub ?? remembered(tab);
  location.hash = s ? `${tab}/${s}` : tab;
}

export function useRoute(): Route {
  const [r, setR] = useState(() => parseHash(location.hash));
  useEffect(() => {
    const f = () => {
      const p = parseHash(location.hash);
      if (p.tab && p.sub) { try { localStorage.setItem(`hub.sub.${p.tab}`, p.sub); } catch { /* private window */ } }
      setR(p);
    };
    window.addEventListener("hashchange", f);
    return () => window.removeEventListener("hashchange", f);
  }, []);
  return r;
}
