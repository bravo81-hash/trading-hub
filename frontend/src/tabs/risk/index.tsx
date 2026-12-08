// Risk tab. Six sub-tabs (groups), each with one or more views deep-linked as #risk/<view id>. One registry (SUBS) serves all three chunks:
//   C2 part 1 (risk book, ./RiskBook.tsx): book, greeks, expiry, margin: the landing view, so they come first.
//   C2 part 2 (P&L, ./pnl.tsx): today, history.
//   C3 (trades & what-ifs, ./trades): graph, bookmove, gap, plans, capital, limits.
// RiskBook draws the header, the pill row and the assignment alert for every sub-tab, so the alert shows everywhere.
// A new sub-tab is one more entry here (and its view beside ./trades).
import { ComponentType, Suspense, lazy } from "react";
import { Panel } from "../../ui/components";
import { useRoute } from "../../ui/route";
import RiskBook, { Sub as C2Sub } from "./RiskBook";

type Entry = { id: string; label: string; c2?: C2Sub; view?: ComponentType };
export type Group = { id: string; label: string; views: { id: string; label: string }[] };

const SUBS: Entry[] = [
  { id: "book", label: "Book", c2: "book" },
  { id: "greeks", label: "By ticker", c2: "greeks" },
  { id: "expiry", label: "Expiry ladder", c2: "expiry" },
  { id: "margin", label: "Margin & accounts", c2: "margin" },
  { id: "today", label: "Today", c2: "today" },
  { id: "history", label: "Weekly & monthly", c2: "history" },
  { id: "graph", label: "Trade graphs", view: lazy(() => import("./trades/TradeGraph")) },
  { id: "bookmove", label: "Book move", view: lazy(() => import("./trades/BookMove")) },
  { id: "gap", label: "Overnight gap", view: lazy(() => import("./trades/GapWhatIf")) },
  { id: "plans", label: "Plans", view: lazy(() => import("./trades/Plans")) },
  { id: "spreads", label: "Time spreads", view: lazy(() => import("./trades/TimeSpreads")) },
  { id: "capital", label: "Capital use", view: lazy(() => import("./trades/Capital")) },
  { id: "concentration", label: "Concentration", view: lazy(() => import("./trades/Concentration")) },
  { id: "limits", label: "Limits", view: lazy(() => import("./trades/Limits")) },
];

// Six sub-tabs (Grok's 6 Dec audit; Bhavik chose the mock): the 13 views are kept, grouped, and picked inside a group
// with a second, smaller row. Deep links stay #risk/<view id>, so old links (#risk/plans, #risk/limits) still work.
const GROUPS: Group[] = [
  { id: "book", label: "Book", views: ["book", "margin", "concentration"] },
  { id: "greeks", label: "Greeks & expiry", views: ["greeks", "expiry"] },
  { id: "trades", label: "Trades & plans", views: ["graph", "plans", "spreads"] },
  { id: "whatif", label: "What-if", views: ["bookmove", "gap"] },
  { id: "pnl", label: "P&L", views: ["today", "history"] },
  { id: "limits", label: "Limits & capital", views: ["limits", "capital"] },
].map((g) => ({ ...g, views: g.views.map((id) => ({ id, label: SUBS.find((s) => s.id === id)!.label })) }));

export default function RiskTab() {
  const route = useRoute();
  const cur = SUBS.find((s) => s.id === route.sub) ?? SUBS[0];
  const View = cur.view;
  return (
    <RiskBook sub={cur.id} groups={GROUPS}>
      {View && <Suspense fallback={<Panel title={cur.label}><span className="muted">Loading…</span></Panel>}><View /></Suspense>}
    </RiskBook>
  );
}
