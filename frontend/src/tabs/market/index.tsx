// Market pages (C4): the market's readings in one row, then the page the menu row picked (E1-E4, D4a-f, D6, D7).
import { useHub } from "../../shell/context";
import { useRoute } from "../../ui/route";
import { FreshCtx, useFreshMap } from "./data";
import { Readings } from "./Readings";
import { Watchlist, Breadth, CrossCalendar, ExpectedMoves, Sectors, SpyWarnings, Volatility } from "./views";

const VIEWS: Record<string, () => JSX.Element> = { spy: SpyWarnings, breadth: Breadth, vol: Volatility, em: ExpectedMoves, sectors: Sectors, cross: CrossCalendar, watch: Watchlist };

export default function MarketTab() {
  const { sub } = useRoute();
  const { refreshTick } = useHub();
  const at = VIEWS[sub] ? sub : "spy";
  const View = VIEWS[at];
  const fresh = useFreshMap(refreshTick);
  return (
    <FreshCtx.Provider value={fresh}>
      <Readings />
      <View key={at} />
    </FreshCtx.Provider>
  );
}
