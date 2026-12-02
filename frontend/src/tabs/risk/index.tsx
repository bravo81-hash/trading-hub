// Risk tab. Sub-tabs are pills deep-linked as #risk/<id>. One registry (SUBS) serves both chunks:
//   C2 (risk book, ./RiskBook.tsx): book, greeks, expiry, margin: the landing view, so they come first.
//   C3 (trades & what-ifs, ./trades): graph, bookmove, gap, plans, capital, limits.
// A new sub-tab is one more entry here (and its view beside ./trades).
import { ComponentType, Suspense, lazy } from "react";
import { Panel, SubTabs } from "../../ui/components";
import { go, useRoute } from "../../ui/route";
import type { Sub as C2Sub } from "./RiskBook";

type Entry = { id: string; label: string; c2?: C2Sub; view?: ComponentType };

const RiskBook = lazy(() => import("./RiskBook"));

const SUBS: Entry[] = [
  // C2: RiskBook keeps its own data loading and state; it draws the pill row for these four.
  { id: "book", label: "Book", c2: "book" },
  { id: "greeks", label: "Greeks by ticker", c2: "greeks" },
  { id: "expiry", label: "Expiry ladder", c2: "expiry" },
  { id: "margin", label: "Margin & accounts", c2: "margin" },
  // C3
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
    <Suspense fallback={<Panel title={cur.label}><span className="muted">Loading…</span></Panel>}>
      {cur.c2 ? <RiskBook sub={cur.c2} tabs={tabs} /> : (
        <>
          <Panel title="Risk" info="Model-priced risk of the open book. Nothing on this tab can place, change or cancel an order.">
            <SubTabs<string> value={cur.id} onChange={(s) => go("risk", s)} items={tabs} />
          </Panel>
          {View && <View />}
        </>
      )}
    </Suspense>
  );
}
