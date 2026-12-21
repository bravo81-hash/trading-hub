// Review (chunk C7): your Journal, Evidence, Backtest, Track records, Scoreboard and Learn. Look-only: nothing here can reach an order path.
import { useState } from "react";
import { SubTabs } from "../../ui/components";
import { go, useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import Backtest from "./backtest";
import { Disclaimer, readDemo, writeDemo } from "./common";
import Evidence from "./evidence";
import Journal from "./journal";
import Learn from "./learn";
import Scoreboard from "./scoreboard";
import Signals from "./signals";
import Track from "./track";

type Sub = "journal" | "evidence" | "backtest" | "track" | "signals" | "scoreboard" | "learn" | "quiz";
const SUBS: { id: Sub; label: string }[] = [
  { id: "journal", label: "Journal" }, { id: "evidence", label: "Evidence" }, { id: "backtest", label: "Backtest" },
  { id: "track", label: "Track records" }, { id: "signals", label: "Signal log" }, { id: "scoreboard", label: "Scoreboard" }, { id: "learn", label: "Learn" }, { id: "quiz", label: "Quiz me" },
];

export default function ReviewTab() {
  const { refreshTick } = useHub();
  const route = useRoute();
  const sub = (SUBS.some((s) => s.id === route.sub) ? route.sub : "journal") as Sub;
  const [demo, setDemoState] = useState(readDemo);
  const setDemo = (d: boolean) => { writeDemo(d); setDemoState(d); };
  const p = { demo, setDemo, tick: refreshTick };
  return (
    <>
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <SubTabs<Sub> items={SUBS} value={sub} onChange={(id) => go("review", id)} />
        <span className="spacer" />
        <label className="chip" style={{ cursor: "pointer" }} title="Synthetic, seeded data with the same shapes as the live inputs. Never written to your database.">
          <input type="checkbox" checked={demo} onChange={(e) => setDemo(e.target.checked)} /> Demo data
        </label>
      </div>
      {sub === "journal" && <Journal {...p} />}
      {sub === "evidence" && <Evidence {...p} />}
      {sub === "backtest" && <Backtest {...p} />}
      {sub === "track" && <Track {...p} />}
      {sub === "signals" && <Signals {...p} />}
      {sub === "scoreboard" && <Scoreboard {...p} />}
      {sub === "learn" && <Learn {...p} mode="learn" />}
      {sub === "quiz" && <Learn {...p} mode="quiz" />}
      <Disclaimer />
    </>
  );
}
