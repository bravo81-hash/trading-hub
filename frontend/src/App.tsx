import { ReactNode, Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { setToken, getJSON } from "./ui/api";
import { Drawer, Panel } from "./ui/components";
import { ErrorBoundary } from "./ui/ErrorBoundary";
import { go, useRoute } from "./ui/route";
import { CommandPalette, KEY_HELP } from "./shell/CommandPalette";
import { Hub } from "./shell/context";
import { ContextStrip } from "./shell/ContextStrip";
import { StatusBar } from "./shell/StatusBar";
import { TopBar } from "./shell/TopBar";
import { KNOWN } from "./shell/tabs";
import type { Shell } from "./shell/types";
import type { SourcesPayload } from "./tabs/system/sources";
import { useKeys } from "./shell/useKeys";

const PAGES: Record<string, React.LazyExoticComponent<() => JSX.Element>> = {
  session: lazy(() => import("./tabs/session")),
  positions: lazy(() => import("./tabs/positions")),
  risk: lazy(() => import("./tabs/risk")),
  market: lazy(() => import("./tabs/market")),
  index: lazy(() => import("./tabs/index")),
  stocks: lazy(() => import("./tabs/stocks")),
  review: lazy(() => import("./tabs/review")),
  stage: lazy(() => import("./tabs/stage")),
  system: lazy(() => import("./tabs/system")),
  kit: lazy(() => import("./tabs/kit")),
};

function useTheme(): [string, () => void] {
  const [theme, setTheme] = useState(() => { try { return localStorage.getItem("hub.theme") ?? "dark"; } catch { return "dark"; } });
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("hub.theme", theme); } catch { /* private window */ }
  }, [theme]);
  return [theme, () => setTheme((t) => (t === "dark" ? "light" : "dark"))];
}

export default function App() {
  const route = useRoute();
  const [shell, setShell] = useState<Shell | null>(null);
  const [fresh, setFresh] = useState<SourcesPayload | null>(null);
  const [account, setAccount] = useState<string>("");
  const [drawer, setDrawer] = useState<{ title: ReactNode; sub?: ReactNode; body: ReactNode; wide?: boolean } | null>(null);
  const [palette, setPalette] = useState(false);
  const [help, setHelp] = useState(false);
  const [tick, setTick] = useState(0);
  // I5 tab badges: counts from /api/desk/badges; a count that can't be worked out shows no badge
  const [badges, setBadges] = useState<Record<string, number>>({});
  useEffect(() => {
    let live = true;
    const load = () => getJSON<Record<string, number | null>>("/api/desk/badges")
      .then((b) => { if (live) setBadges(Object.fromEntries(Object.entries(b).filter(([, v]) => typeof v === "number" && v > 0)) as Record<string, number>); })
      .catch(() => { /* no badges while the hub is unreachable */ });
    load();
    const poll = () => { if (!document.hidden) load(); };
    const id = setInterval(poll, 60_000);
    const onVis = () => { if (!document.hidden) load(); };
    document.addEventListener("visibilitychange", onVis);
    return () => { live = false; clearInterval(id); document.removeEventListener("visibilitychange", onVis); };
  }, [tick]);
  const [, toggleTheme] = useTheme();
  // When the last-hour window opens while the page is open, go to Session once (Bhavik 5 Dec 2026).
  const phase = useRef<string | null>(null);
  // 11 Dec 2026 (one verdict): the server builds one decision snapshot per set of inputs. When a new one appears
  // (a chain fetch, a refresh, positions), every panel reloads together, so no two panels show two different moments.
  const snapId = useRef<string | null>(null);

  useEffect(() => {
    // Every 30 s: clocks, session phase, last-hour countdown, TWS and freshness.
    const load = () => {
      getJSON<Shell>("/api/shell").then((s) => {
        setShell(s);
        setToken(s.token);
        const sid = s.snapshot?.id ?? null;
        if (sid && snapId.current && sid !== snapId.current) { snapId.current = sid; setTick((t) => t + 1); return; }
        if (sid) snapId.current = sid;
        setAccount((a) => a || s.account);
        if (!KNOWN.has(location.hash.replace(/^#/, "").split("/")[0]) && location.hash !== "#kit") go(s.landing);
        else if (s.session === "last_hour" && phase.current !== null && phase.current !== "last_hour") go("session");
        phase.current = s.session;
      }).catch(() => { setShell(null); if (!location.hash) go("session"); });
      getJSON<SourcesPayload>("/api/system/sources").then(setFresh).catch(() => setFresh(null));
    };
    load();
    const poll = () => { if (!document.hidden) load(); };
    const id = window.setInterval(poll, 30_000);
    const onVis = () => { if (!document.hidden) load(); };
    document.addEventListener("visibilitychange", onVis);
    return () => { window.clearInterval(id); document.removeEventListener("visibilitychange", onVis); };
  }, [tick]);

  const tab = route.tab && (KNOWN.has(route.tab) || route.tab === "kit") ? route.tab : shell?.landing ?? "session";
  // The Desk tab became Session step 0 (Brief): old #desk links and bookmarks land there. Other unknown hashes go to the landing tab.
  useEffect(() => {
    if (route.tab === "desk") go("session", "brief");
    else if (route.tab && !KNOWN.has(route.tab) && route.tab !== "kit") go(shell?.landing ?? "session");
  }, [route.tab, shell?.landing]);
  const accounts = useMemo(() => (shell?.accounts?.length ? ["All", ...shell.accounts] : []), [shell]);
  const nextAccount = useCallback(() => {
    if (accounts.length) setAccount((a) => accounts[(accounts.indexOf(a) + 1) % accounts.length]);
  }, [accounts]);

  // A Refresh (all, per-tab or one source) finished: reload every page and the status bar.
  useEffect(() => {
    const f = () => setTick((t) => t + 1);
    window.addEventListener("hub:refreshed", f);
    return () => window.removeEventListener("hub:refreshed", f);
  }, []);

  const keys = useMemo(() => ({
    palette: () => setPalette(true),
    tab: (id: string) => go(id),
    nextAccount,
    refresh: () => setTick((t) => t + 1),
    help: () => setHelp((h) => !h),
  }), [nextAccount]);
  useKeys(keys);

  const ctx = useMemo(() => ({
    shell, account: account || shell?.account || "MGN", refreshTick: tick,
    openDrawer: setDrawer, closeDrawer: () => setDrawer(null),
  }), [shell, account, tick]);

  const Page = PAGES[tab] ?? PAGES.session;
  const closeDrawer = useCallback(() => setDrawer(null), []);
  return (
    <Hub.Provider value={ctx}>
      <div className="shell">
        <TopBar tab={tab} badges={badges} onTab={(id) => go(id)} onSearch={() => setPalette(true)} onTheme={toggleTheme} />
        <StatusBar shell={shell} fresh={fresh} account={ctx.account} setAccount={setAccount} />
        {tab !== "kit" && <ErrorBoundary where="context strip"><ContextStrip /></ErrorBoundary>}
        <div className={drawer ? `wrap with-drawer${drawer.wide ? " wide" : ""}` : "wrap"}>
          <main className="page">
            <ErrorBoundary resetKey={`${tab}/${route.sub}`} where={`${tab}${route.sub ? ` → ${route.sub}` : ""}`}>
              <Suspense fallback={<span className="muted">Loading…</span>}><Page /></Suspense>
            </ErrorBoundary>
          </main>
          {drawer && <Drawer title={drawer.title} sub={drawer.sub} onClose={closeDrawer}><ErrorBoundary where="drawer">{drawer.body}</ErrorBoundary></Drawer>}
        </div>
        {palette && <CommandPalette onClose={() => setPalette(false)} onTab={(id) => go(id)} />}
        {help && (
          <div className="overlay" onClick={() => setHelp(false)}>
            <Panel title="Keys" className="palette">
              <table><tbody>{KEY_HELP.map(([k, v]) => <tr key={k}><td className="mono">{k}</td><td>{v}</td></tr>)}</tbody></table>
            </Panel>
          </div>
        )}
      </div>
    </Hub.Provider>
  );
}
