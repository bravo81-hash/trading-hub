// Ideas › Strategies (24 Dec 2026, Bhavik: take what is good from the two video pages "and then we don't need to have that html in the
// app"). Six pages from one reading (api/strategies.py): how each strategy works, its trade plan in dot points, flashcards, all of them side by side, which one fits today, and
// what was looked at and left out. Reference only: Today and Ideas decide what to trade.
import { Banner } from "../../ui/components";
import { useRoute } from "../../ui/route";
import { useGet } from "../stocks/data";
import { Flashcards } from "./Flashcards";
import { HowItWorks } from "./How";
import { SideBySide } from "./Side";
import { NotUsedView } from "./Out";
import { TradePlans } from "./TradePlans";
import { StrategyMapView } from "./StrategyMap";
import type { Library } from "./logic";

export default function StrategyTab() {
  const { sub, params } = useRoute();
  const g = useGet<Library>(sub === "fit" ? null : "/api/strategies");
  if (sub === "fit") return <StrategyMapView />;
  if (!g.data) return <div className="panel">{g.err ? <Banner tone="r" title="Couldn't load the strategies">{g.err}</Banner> : <span className="muted">Working out the examples…</span>}</div>;
  if (sub === "plans") return <TradePlans lib={g.data} id={params.id ?? null} />;
  if (sub === "cards") return <Flashcards lib={g.data} id={params.id ?? null} />;
  if (sub === "compare") return <SideBySide rows={g.data.rows} />;
  if (sub === "out") return <NotUsedView rows={g.data.not_used} />;
  return <HowItWorks rows={g.data.rows} id={params.id ?? null} />;
}
