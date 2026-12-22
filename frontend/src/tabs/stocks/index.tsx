// Stocks tab (chunk C6): price-volume scanner, ticker detail, options structurer, roll monitor, evidence.
// Everything here is look-only research: no order code, nothing is placed from this tab.
import { useEffect, useState } from "react";
import { SubTabs, Tag } from "../../ui/components";
import { StrategyMapView } from "../strategy/StrategyMap";
import { PlaybookView } from "../strategy/Playbook";
import { go, useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import { EvidenceView } from "./Evidence";
import { HeldPlans } from "./Exits";
import { IdeasView } from "./Ideas";
import { BounceView } from "./Bounce";
import { MacroView } from "./Macro";
import { Rolls } from "./Rolls";
import { QuickScreen } from "./Screen";
import { Scanner } from "./Scanner";
import { StructurerView } from "./Structurer";
import { TickerDrawer } from "./TickerDrawer";
import { Fresh, FreshCtx, ListId, useFreshMap, useGet } from "./data";
import type { RollRow, Scan, Structurer, Universes } from "./types";

// 8 Dec (Bhavik via Grok's PR 75 spec): Ideas · Held & rolls · Macro · Map · Evidence. 19 Dec: + Bounce (SPY/QQQ/IWM
// triple oversold bounce, docs/research/BOUNCE.md). Scan detail is gone as a tab:
// scanner → structurer → Ideas is one pipeline, so Find ideas on Ideas is the only run button. The raw Scanner and
// Structurer tables sit behind "All scanned names" inside Ideas, and a ticker opens in a wide side drawer.
// Old deep links still work: #stocks/scanner|structurer|detail → Ideas with that table, #stocks/rolls → Held & rolls,
// #stocks/ticker?t=X&s=key → Ideas with X's drawer open on that structure (&v=desk: on its Desk strategies).
// #stocks/screen → Quick screen (22 Dec 2026, from the old separate Stocks page).
const SUBS = [
  { id: "ideas", label: "Ideas" },
  { id: "held", label: "Held & rolls" },
  { id: "bounce", label: "Bounce" },
  { id: "macro", label: "Macro" },
  { id: "map", label: "Map" },
  { id: "evidence", label: "Evidence" },
] as const;
type SubId = (typeof SUBS)[number]["id"];
type IdeasView_ = "ideas" | "screen" | "scanner" | "structurer";
const VIEWS: { id: IdeasView_; label: string }[] = [{ id: "ideas", label: "Ideas" }, { id: "screen", label: "Quick screen" }, { id: "scanner", label: "All scanned names" }, { id: "structurer", label: "All structures" }];

/** Where an old or new #stocks/<sub> lands: the tab, the Ideas table, the Held view. */
export function stocksRoute(raw: string): { sub: SubId; view: IdeasView_; held: "plans" | "rolls"; drawer: boolean } {
  const base = { view: "ideas" as IdeasView_, held: "plans" as const, drawer: false };
  if (raw === "scanner" || raw === "detail") return { ...base, sub: "ideas", view: "scanner" };
  if (raw === "structurer") return { ...base, sub: "ideas", view: "structurer" };
  if (raw === "screen") return { ...base, sub: "ideas", view: "screen" };
  if (raw === "ticker") return { ...base, sub: "ideas", drawer: true };
  if (raw === "rolls") return { ...base, sub: "held", held: "rolls" };
  if (raw === "strategy-map") return { ...base, sub: "map" };
  return { ...base, sub: (SUBS.some((x) => x.id === raw) ? raw : "ideas") as SubId };
}

export default function StocksTab() {
  const route = useRoute();
  const r0 = stocksRoute(route.sub ?? "ideas");
  const sub = r0.sub;
  const { account: hubAccount, refreshTick, closeDrawer, openDrawer } = useHub();
  const fresh = useFreshMap(refreshTick);

  const [account, setAccount] = useState(hubAccount === "SMSF" ? "SMSF" : "MGN");
  const [view, setView] = useState<IdeasView_>(r0.view);
  const [heldView, setHeldView] = useState<"plans" | "rolls" | "playbook">(route.params.v === "rolls" ? "rolls" : r0.held);
  const [ticker, setTicker] = useState<string | null>(null);
  const [list, setList] = useState<ListId>("all");
  useEffect(() => { setView(r0.view); setHeldView(route.params.v === "rolls" ? "rolls" : r0.held); }, [route.sub]); // eslint-disable-line react-hooks/exhaustive-deps

  const scanGet = useGet<Scan>("/api/stocks/scan", refreshTick);
  const stGet = useGet<Structurer>("/api/stocks/structurer", refreshTick);
  const scan = scanGet.data?.status === "ok" ? scanGet.data : null;
  const st = stGet.data?.status === "ok" ? stGet.data : null;
  const uni = useGet<Universes>("/api/stocks/universes");
  const demo = !!scan?.sources_used?.includes("DEMO");
  const roll = useGet<{ status: string; rows: RollRow[] }>("/api/stocks/roll", st?.at);
  const rollNow = roll.data?.rows?.filter((r) => r.monitor?.state === "ROLL NOW").length ?? 0;

  const openTicker = (t: string, prefer?: string | null, desk = false) => openDrawer({
    title: t, sub: prefer ? `opened on ${prefer.replace(/_/g, " ")}` : "chart, replay and structures", wide: true,
    body: <TickerDrawer key={`${t}/${prefer ?? ""}/${desk}`} ticker={t} prefer={prefer} account={account} desk={desk} />,
  });
  // #stocks/ticker?t=X&s=key (the strategy map, any tab): open X's drawer once per link.
  useEffect(() => {
    if (r0.drawer && route.params.t) openTicker(route.params.t.toUpperCase(), route.params.s ?? null, route.params.v === "desk");
  }, [route.sub, route.params.t, route.params.s, route.params.v]); // eslint-disable-line react-hooks/exhaustive-deps
  // A held-only structure from the map lands on Held & rolls with its ticker.
  useEffect(() => { if (sub === "held" && route.params.t) setTicker(route.params.t.toUpperCase()); }, [sub, route.params.t]);

  return (
    <FreshCtx.Provider value={fresh}>
      <div className="stocks-head" style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <SubTabs items={SUBS.map((s) => ({ id: s.id, label: s.label, badge: s.id === "held" ? rollNow : undefined }))} value={sub} onChange={(id) => { closeDrawer(); go("stocks", id); }} />
        {sub === "ideas" && <span className="itabs" style={{ borderBottom: "none" }}>{VIEWS.map((x) => <button key={x.id} className={view === x.id ? "on" : ""} onClick={() => setView(x.id)}>{x.label}</button>)}</span>}
        {sub === "held" && <span className="itabs" style={{ borderBottom: "none" }}>{(["plans", "rolls", "playbook"] as const).map((x) => <button key={x} className={heldView === x ? "on" : ""} onClick={() => setHeldView(x)}>{x === "plans" ? "Exit plans" : x === "rolls" ? "Rolls & hedges" : "Playbooks"}</button>)}</span>}
        {demo && sub !== "ideas" && <><Tag kind="model" /><span className="note">demo data</span></>}
        <span style={{ marginLeft: "auto", display: "flex", gap: 6, flexWrap: "wrap" }}><Fresh src="tws" label="TWS" /><Fresh src="stocks_bars" label="Bars" /><Fresh src="yahoo_chains" label="Chains" /><Fresh src="iv_sweep" label="IV sweep" /><Fresh src="ibkr_positions" label="Positions" /></span>
      </div>

      {sub === "ideas" && view === "ideas" && <IdeasView account={account} onOpenTicker={openTicker} />}
      {sub === "ideas" && view === "screen" && <QuickScreen account={account} onOpen={openTicker} />}
      {sub === "ideas" && view === "scanner" && <Scanner scan={scan} err={scanGet.err && !scan ? scanGet.err : null} universes={uni.data} busy={false} msg={null} list={list} setList={setList}
        selected={ticker} onPick={setTicker} onFull={(t) => openTicker(t)} />}
      {sub === "ideas" && view === "structurer" && <StructurerView scan={scan} st={st} err={null} busy={false} msg={null} account={account} setAccount={setAccount} demo={demo} sel={ticker} setSel={setTicker} />}
      {sub === "held" && heldView === "plans" && <HeldPlans />}
      {sub === "held" && heldView === "rolls" && <Rolls bump={st?.at} />}
      {sub === "held" && heldView === "playbook" && <PlaybookView where="held" />}
      {sub === "bounce" && <BounceView />}
      {sub === "macro" && <MacroView />}
      {sub === "evidence" && <EvidenceView bump={scan?.at} />}
      {sub === "map" && <StrategyMapView />}

      {sub === "ideas" && (view === "scanner" || view === "structurer") && <footer className="note" style={{ padding: "2px 4px" }}>
        <b>Research and education only.</b> Not investment advice. These are the raw tables behind Ideas, from the last Find ideas build; nothing here runs a scan or places an order.
        <details style={{ display: "inline", marginLeft: 6 }}>
          <summary style={{ display: "inline", cursor: "pointer" }}>Read more</summary>
          <div style={{ marginTop: 4, maxWidth: 900 }}>
            Evidence figures are walk-forward averages over stocks that exist today, so they are flattered by survivor bias and ignore costs. Edge numbers are labelled
            <Tag kind="validated" /> only when measured out of sample; rule-based reads are <Tag kind="heuristic" />. Option prices come from read-only chains and can be stale or one-sided;
            diagonal payoffs use a model for the later-dated legs (<Tag kind="model" />). Verify every price, Greek and position in TWS before acting. SMSF flags are a guide, not compliance advice.
          </div>
        </details>
      </footer>}
    </FreshCtx.Provider>
  );
}
