// URL hash routing: #tab or #tab/sub. Sub-tabs are deep-linkable and remembered per tab.
import { useEffect, useState } from "react";

export type Route = { tab: string; sub: string; params: Record<string, string> };

/** #tab, #tab/sub, or #tab/sub?k=v&k2=v2 (8 Dec: the strategy map hands a ticker and structure to Stocks this way). */
export function parseHash(h: string): Route {
  const [path, q = ""] = h.replace(/^#/, "").split("?");
  const [tab = "", sub = ""] = path.split("/");
  return { tab, sub, params: Object.fromEntries(new URLSearchParams(q)) };
}

/** Go to a tab/sub with query params, e.g. goWith("stocks", "ticker", { t: "AAPL", s: "bear_iron_rev" }). */
export function goWith(tab: string, sub: string, params: Record<string, string | null | undefined>) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v != null && v !== "") as [string, string][]).toString();
  location.hash = `${tab}/${sub}${q ? `?${q}` : ""}`;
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
