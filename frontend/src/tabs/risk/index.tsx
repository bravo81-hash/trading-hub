// Risk tab. Sub-tabs are pills deep-linked as #risk/<id>. One registry (SUBS) serves all three chunks:
//   C2 part 1 (risk book, ./RiskBook.tsx): book, greeks, expiry, margin: the landing view, so they come first.
//   C2 part 2 (P&L, ./pnl.tsx): today, history.
//   C3 (trades & what-ifs, ./trades): graph, bookmove, gap, plans, capital, limits.
// RiskBook draws the header, the pill row and the assignment alert for every sub-tab, so the alert shows everywhere.
// A new sub-tab is one more entry here (and its view beside ./trades).
import { ComponentType, Suspense, lazy } from "react";
import { Banner, Panel } from "../../ui/components";
import { useRoute } from "../../ui/route";
import RiskBook, { Sub as C2Sub } from "./RiskBook";

type Entry = { id: string; label: string; c2?: C2Sub; view?: ComponentType };

const SUBS: Entry[] = [
  { id: "book", label: "Book", c2: "book" },
  { id: "greeks", label: "Greeks by ticker", c2: "greeks" },
  { id: "expiry", label: "Expiry ladder", c2: "expiry" },
  { id: "margin", label: "Margin & accounts", c2: "margin" },
  { id: "today", label: "Today's P&L", c2: "today" },
  { id: "history", label: "Weekly & monthly", c2: "history" },
  { id: "graph", label: "Trade graphs", view: lazy(() => import("./trades/TradeGraph")) },
  { id: "bookmove", label: "Book move & what-if", view: lazy(() => import("./trades/BookMove")) },
  { id: "gap", label: "Overnight gap", view: lazy(() => import("./trades/GapWhatIf")) },
  { id: "plans", label: "Plans", view: lazy(() => import("./trades/Plans")) },
  { id: "capital", label: "Capital use", view: lazy(() => import("./trades/Capital")) },
  { id: "limits", label: "Limits", view: lazy(() => import("./trades/Limits")) },
];

export default function RiskTab() {
  const route = useRoute();
  const cur = SUBS.find((s) => s.id === route.sub) ?? SUBS[0];
  const tabs = SUBS.map(({ id, label }) => ({ id, label }));
  const View = cur.view;
  return (
    <RiskBook sub={cur.id} tabs={tabs}>
      {View && <Banner tone="a" title="Model view: live inputs not wired yet">
        The C3 sub-tabs price a book from the Risk inputs, and nothing fills those from the live IBKR and ONE data yet. Until it does they show the synthetic demo book when one is configured, or "no option marks yet". Figures here are never your real positions.
      </Banner>}
      {View && <Suspense fallback={<Panel title={cur.label}><span className="muted">Loading…</span></Panel>}><View /></Suspense>}
    </RiskBook>
  );
}
