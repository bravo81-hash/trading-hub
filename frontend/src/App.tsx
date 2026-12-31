import { ReactNode, Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { setToken, getJSON } from "./ui/api";
import { Drawer, Panel } from "./ui/components";
import { ErrorBoundary } from "./ui/ErrorBoundary";
import { useRoute } from "./ui/route";
import { CommandPalette, KEY_HELP } from "./shell/CommandPalette";
import { Hub } from "./shell/context";
import { DataLine } from "./shell/DataLine";
import Book from "./desk/Book";
import { BOOK, isNewPage } from "./desk/bookLogic";
import { FIND, isFindPage } from "./desk/findLogic";
import { LOG, isLogPage } from "./desk/logLogic";
import { MARKET, isWall } from "./desk/marketLogic";
import { PlaceTabs } from "./desk/PlaceTabs";
import { Bar, Rail, Strip } from "./desk/Frame";
import "./desk/look.css";
import { OLD_PLACE, useLayout } from "./desk/layout";
import { homeOf, needsOf, placeOf } from "./desk/logic";
import { resolve, viewOf, type AreaId } from "./shell/nav";
import { NavRow } from "./shell/NavRow";
import { TopBar } from "./shell/TopBar";
import type { Shell } from "./shell/types";
import { useKeys } from "./shell/useKeys";

const Desk = lazy(() => import("./desk/Desk")), Find = lazy(() => import("./desk/Find")), Wall = lazy(() => import("./desk/Market")), Log = lazy(() => import("./desk/Log"));
const PAGES: Record<string, React.LazyExoticComponent<() => JSX.Element>> = {
  today: lazy(() => import("./tabs/today")),
  positions: lazy(() => import("./tabs/positions")),
  risk: lazy(() => import("./tabs/risk")),
  market: lazy(() => import("./tabs/market")),
  index: lazy(() => import("./tabs/index")),
  stocks: lazy(() => import("./tabs/stocks")),
  strategy: lazy(() => import("./tabs/strategy")),
  model: lazy(() => import("./tabs/model")),
  review: lazy(() => import("./tabs/review")),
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

/** Where he left each area, so Book opens on the page he used last. */
const lastPlaces = (): Partial<Record<AreaId, string>> => { try { return JSON.parse(localStorage.getItem("hub.area") ?? "{}"); } catch { return {}; } };
const pathOf = (hash: string) => hash.replace(/^#/, "").split("?")[0];
/** Open a page (or an area by its name). `quiet` replaces the address, so Back doesn't stop at an old one. */
function open(at: string, quiet = false) {
  const to = resolve(at, lastPlaces()) ?? "today", q = at.includes("?") ? at.slice(at.indexOf("?")) : "";
  if (quiet) window.location.replace(`#${to}${q}`); else window.location.hash = `${to}${q}`;
}

export default function App() {
  const route = useRoute();
  const [shell, setShell] = useState<Shell | null>(null);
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
    window.addEventListener("hub:badges", load);   // a ticket was made, confirmed or cancelled
    return () => { live = false; clearInterval(id); document.removeEventListener("visibilitychange", onVis); window.removeEventListener("hub:badges", load); };
  }, [tick]);
  const [, toggleTheme] = useTheme();
  const [layout, setLayout] = useLayout(), fresh = layout === "new";   // C32: the new layout beside the first one, over the same pages
  // When the last-hour window opens while the page is open, go to Today once (Bhavik 5 Dec 2026).
  const phase = useRef<string | null>(null);
  // 11 Dec 2026 (one verdict): the server builds one decision snapshot per set of inputs. When a new one appears
  // (a chain fetch, a refresh, positions), every panel reloads together, so no two panels show two different moments.
  const snapId = useRef<string | null>(null);

  useEffect(() => {
    // Every 30 s: clocks, session phase, last-hour countdown and TWS (the data line polls its own readings).
    const load = () => {
      getJSON<Shell>("/api/shell").then((s) => {
        setShell(s);
        setToken(s.token);
        const sid = s.snapshot?.id ?? null;
        if (sid && snapId.current && sid !== snapId.current) { snapId.current = sid; setTick((t) => t + 1); return; }
        if (sid) snapId.current = sid;
        setAccount((a) => a || s.account);
        if (s.session === "last_hour" && phase.current !== null && phase.current !== "last_hour") open("today");
        phase.current = s.session;
      }).catch(() => setShell(null));
    };
    load();
    const poll = () => { if (!document.hidden) load(); };
    const id = window.setInterval(poll, 30_000);
    const onVis = () => { if (!document.hidden) load(); };
    document.addEventListener("visibilitychange", onVis);
    return () => { window.clearInterval(id); document.removeEventListener("visibilitychange", onVis); };
  }, [tick]);

  // Old addresses (#session/enter, #stage, #desk) and an area's bare name land on the page that has the same thing now.
  const path = fresh ? homeOf(pathOf(location.hash)) : pathOf(location.hash), at = path === "kit" ? "kit" : resolve(path, lastPlaces()) ?? "today";
  useEffect(() => { if (at !== pathOf(location.hash)) open(at === path ? path : location.hash.replace(/^#/, "") || "today", true); else if (!fresh && OLD_PLACE[at]) open(OLD_PLACE[at], true); }, [route, at, path, fresh]);
  const tab = at.split("/")[0], view = viewOf(at), area = view?.area.id ?? null;
  useEffect(() => {
    if (area && area !== "today" && view) try { localStorage.setItem("hub.area", JSON.stringify({ ...lastPlaces(), [area]: view.at })); } catch { /* private window */ }
  }, [area, view]);
  // SPX/RUT calendars are left out of the menu while they are paused in Settings
  const hide = useMemo(() => new Set((shell?.paused ?? ["cal"]).includes("cal") ? ["index/cal"] : []), [shell]);
  const accounts = useMemo(() => (shell?.accounts?.length ? ["All", ...shell.accounts] : []), [shell]);
  const nextAccount = useCallback(() => {
    if (accounts.length) setAccount((a) => accounts[(accounts.indexOf(a) + 1) % accounts.length]);
  }, [accounts]);

  // A Refresh finished: reload every page.
  useEffect(() => {
    const f = () => setTick((t) => t + 1);
    window.addEventListener("hub:refreshed", f);
    return () => window.removeEventListener("hub:refreshed", f);
  }, []);

  // Another page or another task: a panel beside the old one (Send to Stage above all) must not stay beside the new one.
  useEffect(() => {
    const f = () => setDrawer(null);
    window.addEventListener("hashchange", f);
    return () => window.removeEventListener("hashchange", f);
  }, []);

  const goTo = useCallback((to: string) => { setDrawer(null); open(fresh ? homeOf(to) : to); }, [fresh]);
  const keys = useMemo(() => ({
    palette: () => setPalette(true),
    tab: goTo,
    nextAccount,
    refresh: () => window.dispatchEvent(new Event("hub:refresh-here")),
    help: () => setHelp((h) => !h),
  }), [nextAccount, goTo]);
  useKeys(keys);

  const ctx = useMemo(() => ({
    shell, account: account || shell?.account || "MGN", refreshTick: tick, setAccount,
    openDrawer: setDrawer, closeDrawer: () => setDrawer(null),
  }), [shell, account, tick]);

  const Page = fresh && tab === "today" ? Desk : fresh && isNewPage(at, route.params.v) ? Book : fresh && isFindPage(path, route.params.v) ? Find : fresh && isWall(path, route.params.v) ? Wall : fresh && isLogPage(path, route.params.v) ? Log : PAGES[tab] ?? PAGES.today, place = placeOf(at);
  const closeDrawer = useCallback(() => setDrawer(null), []);
  return (
    <Hub.Provider value={ctx}>
      <div className={fresh ? "shell nx" : "shell"}>
        {fresh ? <>
          <Rail place={place} badges={badges} onGo={goTo} onTheme={toggleTheme} onOld={() => setLayout("old")} />
          <ErrorBoundary where="top bar"><Bar shell={shell} account={ctx.account} setAccount={setAccount} needs={view ? needsOf(view.at, Page !== PAGES[tab], at) : []} page={view?.needs ?? []} also={view?.also} onSearch={() => setPalette(true)} /></ErrorBoundary>
          {place === "book" ? <PlaceTabs name="Book" pages={BOOK} at={at} v={route.params.v} onGo={goTo} /> : place === "find" ? <PlaceTabs name="Find" pages={FIND} at={at} v={route.params.v} hide={hide} onGo={goTo} /> : place === "market" ? <PlaceTabs name="Market" pages={MARKET} at={isWall(path, route.params.v) ? "market/spy" : at} v={isWall(path, route.params.v) ? undefined : route.params.v} hide={hide} onGo={goTo} /> : place === "log" ? <PlaceTabs name="Log" pages={LOG} at={at} v={route.params.v} hide={hide} onGo={goTo} /> : place !== "desk" && tab !== "kit" && <NavRow at={at} hide={hide} onGo={goTo} only={(x) => placeOf(x) === place} />}
        </> : <>
          <TopBar area={area} shell={shell} account={ctx.account} setAccount={setAccount} badges={badges} onGo={goTo} onSearch={() => setPalette(true)} onTheme={toggleTheme} onNew={() => setLayout("new")} />
          {tab !== "kit" && <ErrorBoundary where="data line"><DataLine shell={shell} account={ctx.account} needs={view?.needs ?? []} also={view?.also} /></ErrorBoundary>}
          {area !== "today" && tab !== "kit" && <NavRow at={at} hide={hide} onGo={goTo} />}
        </>}
        <div className={drawer ? `wrap with-drawer${drawer.wide ? " wide" : ""}` : "wrap"}>
          <main className="page">
            <ErrorBoundary resetKey={`${at}${route.params.v ?? ""}`} where={view ? `${view.area.label} › ${view.label}` : at}>
              <Suspense fallback={<span className="muted">Loading…</span>}><Page /></Suspense>
            </ErrorBoundary>
          </main>
          {drawer && <Drawer title={drawer.title} sub={drawer.sub} onClose={closeDrawer}><ErrorBoundary where="drawer">{drawer.body}</ErrorBoundary></Drawer>}
        </div>
        {fresh && <ErrorBoundary where="orders"><Strip at={`${at}${location.hash.includes("?") ? location.hash.slice(location.hash.indexOf("?")) : ""}`} account={ctx.account} /></ErrorBoundary>}
        {palette && <CommandPalette onClose={() => setPalette(false)} onGo={goTo} hide={hide} />}
        {help && (
          <div className="overlay" onClick={() => setHelp(false)}>
            <Panel title="Keys" className="palette">
              <table><tbody>{KEY_HELP.map(([k, v]) => <tr key={k}><td className="mono" style={{ whiteSpace: "nowrap" }}>{k}</td><td>{v}</td></tr>)}</tbody></table>
            </Panel>
          </div>
        )}
      </div>
    </Hub.Provider>
  );
}
