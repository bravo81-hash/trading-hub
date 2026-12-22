// Stocks tab (chunk C6): price-volume scanner, ticker detail, options structurer, roll monitor, evidence.
// Everything here is look-only research: no order code, nothing is placed from this tab.
import { useEffect, useState } from "react";
import { Tag } from "../../ui/components";
import { StrategyMapView } from "../strategy/StrategyMap";
import { PlaybookView } from "../strategy/Playbook";
import { useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import { NavSlot, useNavCounts } from "../../shell/navSlot";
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
import { FreshCtx, ListId, useFreshMap, useGet } from "./data";
import type { RollRow, Scan, Structurer, Universes } from "./types";

// 8 Dec (Bhavik via Grok's PR 75 spec): scanner → structurer → Ideas is one pipeline, so Find ideas is the only run button;
// a ticker opens in a wide side drawer. 23 Dec: every page is its own address in the menu row (shell/nav.ts).
// #stocks/ticker?t=X&s=key → Ideas with X's drawer open on that structure.
type Page = "ideas" | "screen" | "scanner" | "structurer" | "held" | "rolls" | "playbooks" | "bounce" | "macro" | "map" | "evidence";
const PAGES: Page[] = ["ideas", "screen", "scanner", "structurer", "held", "rolls", "playbooks", "bounce", "macro", "map", "evidence"];

export default function StocksTab() {
  const route = useRoute();
  const page: Page = route.sub === "held" && route.params.v === "rolls" ? "rolls" : (PAGES as string[]).includes(route.sub) ? (route.sub as Page) : "ideas";
  const { account: hubAccount, refreshTick, openDrawer } = useHub();
  const fresh = useFreshMap(refreshTick);

  const [account, setAccount] = useState(hubAccount === "SMSF" ? "SMSF" : "MGN");
  useEffect(() => { if (hubAccount === "SMSF" || hubAccount === "MGN") setAccount(hubAccount); }, [hubAccount]);   // the top bar's account wins when it changes
  const [ticker, setTicker] = useState<string | null>(null);
  const [list, setList] = useState<ListId>("all");

  const scanGet = useGet<Scan>("/api/stocks/scan", refreshTick);
  const stGet = useGet<Structurer>("/api/stocks/structurer", refreshTick);
  const scan = scanGet.data?.status === "ok" ? scanGet.data : null;
  const st = stGet.data?.status === "ok" ? stGet.data : null;
  const uni = useGet<Universes>("/api/stocks/universes");
  const demo = !!scan?.sources_used?.includes("DEMO");
  const roll = useGet<{ status: string; rows: RollRow[] }>("/api/stocks/roll", st?.at);
  useNavCounts({ "stocks/rolls": roll.data?.rows?.filter((r) => r.monitor?.state === "ROLL NOW").length });

  const openTicker = (t: string, prefer?: string | null) => openDrawer({
    title: t, wide: true,
    body: <TickerDrawer key={`${t}/${prefer ?? ""}`} ticker={t} prefer={prefer} account={account} />,
  });
  // #stocks/ticker?t=X&s=key (the strategy map, any tab): open X's drawer once per link.
  useEffect(() => {
    if (route.sub === "ticker" && route.params.t) openTicker(route.params.t.toUpperCase(), route.params.s ?? null);
  }, [route.sub, route.params.t, route.params.s, route.params.v]); // eslint-disable-line react-hooks/exhaustive-deps
  // A held-only structure from the map lands on the held pages with its ticker.
  useEffect(() => { if ((page === "held" || page === "rolls") && route.params.t) setTicker(route.params.t.toUpperCase()); }, [page, route.params.t]);

  return (
    <FreshCtx.Provider value={fresh}>
      {demo && page !== "ideas" && <NavSlot><Tag kind="model" /><span className="note">demo data</span></NavSlot>}
      {page === "ideas" && <IdeasView account={account} onOpenTicker={openTicker} />}
      {page === "screen" && <QuickScreen account={account} onOpen={openTicker} />}
      {page === "scanner" && <Scanner scan={scan} err={scanGet.err && !scan ? scanGet.err : null} universes={uni.data} busy={false} msg={null} list={list} setList={setList}
        selected={ticker} onPick={setTicker} onFull={(t) => openTicker(t)} />}
      {page === "structurer" && <StructurerView scan={scan} st={st} err={null} busy={false} msg={null} account={account} setAccount={setAccount} demo={demo} sel={ticker} setSel={setTicker} />}
      {page === "held" && <HeldPlans />}
      {page === "rolls" && <Rolls bump={st?.at} />}
      {page === "playbooks" && <PlaybookView where="held" />}
      {page === "bounce" && <BounceView />}
      {page === "macro" && <MacroView />}
      {page === "evidence" && <EvidenceView bump={scan?.at} />}
      {page === "map" && <StrategyMapView />}

      {(page === "scanner" || page === "structurer") && <footer className="note" style={{ padding: "2px 4px" }}>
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
