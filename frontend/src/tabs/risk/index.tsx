// The Book area's risk and trade pages, each an address (#risk/<view id>) in the menu row (shell/nav.ts). One registry (SUBS) serves all three chunks:
//   C2 part 1 (risk book, ./RiskBook.tsx): book, greeks, expiry, margin.
//   C2 part 2 (P&L, ./pnl.tsx): today, history.
//   C3 (trades & what-ifs, ./trades; manage in ../manage): manage, graph, bookmove, gap, stress, outcomes, hedges, exposure, plans, capital, budget, limits.
// RiskBook draws the assignment alert above every one of them. A new page is one more entry here and in shell/nav.ts.
import { ComponentType, Suspense, lazy } from "react";
import { Panel } from "../../ui/components";
import { useRoute } from "../../ui/route";
import RiskBook, { Sub as C2Sub } from "./RiskBook";

type Entry = { id: string; label: string; c2?: C2Sub; view?: ComponentType };

const SUBS: Entry[] = [
  { id: "book", label: "Book", c2: "book" },
  { id: "greeks", label: "By ticker", c2: "greeks" },
  { id: "expiry", label: "Expiry ladder", c2: "expiry" },
  { id: "margin", label: "Margin & accounts", c2: "margin" },
  { id: "today", label: "Today", c2: "today" },
  { id: "history", label: "Calendar & history", c2: "history" },
  { id: "manage", label: "Manage", view: lazy(() => import("../manage")) },
  { id: "calendar", label: "Trade plans", view: lazy(() => import("../plan")) },
  { id: "graph", label: "Trade graphs", view: lazy(() => import("./trades/TradeGraph")) },
  { id: "bookmove", label: "Book move", view: lazy(() => import("./trades/BookMove")) },
  { id: "gap", label: "Overnight gap", view: lazy(() => import("./trades/GapWhatIf")) },
  { id: "stress", label: "Stress test", view: lazy(() => import("./trades/Stress")) },
  { id: "outcomes", label: "Likely results", view: lazy(() => import("./trades/Outcomes")) },
  { id: "hedges", label: "Hedge finder", view: lazy(() => import("./trades/Hedges")) },
  { id: "exposure", label: "Exposure & hedge", view: lazy(() => import("./trades/Exposure")) },
  { id: "plans", label: "Plans", view: lazy(() => import("./trades/Plans")) },
  { id: "exits", label: "Exit orders", view: lazy(() => import("./trades/ExitOrders")) },
  { id: "alerts", label: "My alerts", view: lazy(() => import("../alerts")) },
  { id: "range", label: "Best and worst", view: lazy(() => import("../story/BestWorst")) },
  { id: "spreads", label: "Time spreads", view: lazy(() => import("./trades/TimeSpreads")) },
  { id: "capital", label: "Capital use", view: lazy(() => import("./trades/Capital")) },
  { id: "concentration", label: "Concentration", view: lazy(() => import("./trades/Concentration")) },
  { id: "budget", label: "Risk budget", view: lazy(() => import("./trades/Budget")) },
  { id: "limits", label: "Limits", view: lazy(() => import("./trades/Limits")) },
];

export default function RiskTab() {
  const route = useRoute();
  const cur = SUBS.find((s) => s.id === route.sub) ?? SUBS[0];
  const View = cur.view;
  return (
    <RiskBook sub={cur.id}>
      {View && <Suspense fallback={<Panel title={cur.label}><span className="muted">Loading…</span></Panel>}><View /></Suspense>}
    </RiskBook>
  );
}
