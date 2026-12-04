// Market tab (C4): regime & readiness strip, then sub-tabs D4a-f (with E1-E4, D6, D7 inside).
import { useState } from "react";
import { Panel, SubTabs } from "../../ui/components";
import { go, useRoute } from "../../ui/route";
import { Strip } from "./Strip";
import { FreshCtx, useFreshMap } from "./data";
import { AccountsWatch, Breadth, CrossCalendar, ExpectedMoves, Sectors, SpyWarnings, Volatility } from "./views";

const SUBS = [
  { id: "spy", label: "SPY & warnings" },
  { id: "breadth", label: "Breadth" },
  { id: "vol", label: "Volatility" },
  { id: "em", label: "Expected moves" },
  { id: "sectors", label: "Sectors" },
  { id: "cross", label: "Cross-asset & calendar" },
  { id: "watch", label: "Accounts & watchlist" },
] as const;
type Sub = (typeof SUBS)[number]["id"];
const VIEWS: Record<Sub, () => JSX.Element> = { spy: SpyWarnings, breadth: Breadth, vol: Volatility, em: ExpectedMoves, sectors: Sectors, cross: CrossCalendar, watch: AccountsWatch };

export default function MarketTab() {
  const route = useRoute();
  const sub: Sub = (SUBS.find((s) => s.id === route.sub)?.id ?? "spy") as Sub;
  const [gen, setGen] = useState(0);
  const View = VIEWS[sub];
  const fresh = useFreshMap(gen);
  return (
    <FreshCtx.Provider value={fresh}>
      <Strip onRefreshed={() => setGen((g) => g + 1)} />
      <Panel><SubTabs items={SUBS.map((s) => ({ id: s.id, label: s.label }))} value={sub} onChange={(id) => go("market", id)} /></Panel>
      <View key={`${sub}-${gen}`} />
    </FreshCtx.Provider>
  );
}
