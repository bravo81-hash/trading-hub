// Risk tab. Sub-tabs are pills deep-linked as #risk/<id>. C3 (trades & what-ifs) lives in ./trades;
// C2 (book, Greeks, P&L) adds its entries to SUBS below and its views beside ./trades, no other edits needed.
import { ComponentType, Suspense, lazy } from "react";
import { Panel, SubTabs } from "../../ui/components";
import { go, useRoute } from "../../ui/route";

type Sub = { id: string; label: string; view: ComponentType };

const C3: Sub[] = [
  { id: "graph", label: "Trade graphs", view: lazy(() => import("./trades/TradeGraph")) },
  { id: "book", label: "Book move & what-if", view: lazy(() => import("./trades/BookMove")) },
  { id: "gap", label: "Overnight gap", view: lazy(() => import("./trades/GapWhatIf")) },
  { id: "plans", label: "Plans", view: lazy(() => import("./trades/Plans")) },
  { id: "capital", label: "Capital use", view: lazy(() => import("./trades/Capital")) },
  { id: "limits", label: "Limits", view: lazy(() => import("./trades/Limits")) },
];

/** C2 inserts its sub-tabs here (first, if they should be the landing view). */
const SUBS: Sub[] = [...C3];

export default function RiskTab() {
  const route = useRoute();
  const cur = SUBS.find((s) => s.id === route.sub) ?? SUBS[0];
  const View = cur.view;
  return (
    <>
      <Panel title="Risk" info="Model-priced risk of the open book. Nothing on this tab can place, change or cancel an order.">
        <SubTabs<string> value={cur.id} onChange={(s) => go("risk", s)} items={SUBS.map(({ id, label }) => ({ id, label }))} />
      </Panel>
      <Suspense fallback={<Panel title={cur.label}><span className="muted">Loading…</span></Panel>}><View /></Suspense>
    </>
  );
}
