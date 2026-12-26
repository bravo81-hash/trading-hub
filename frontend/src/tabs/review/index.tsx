// Review (chunk C7): your Journal, Evidence, Backtest, Track records, Scoreboard and Learn. Look-only: nothing here can reach an order path.
import { useState } from "react";
import { useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import { NavSlot } from "../../shell/navSlot";
import Backtest from "./backtest";
import { Disclaimer, readDemo, writeDemo } from "./common";
import Evidence from "./evidence";
import Journal from "./journal";
import Learn from "./learn";
import Scoreboard from "./scoreboard";
import Signals from "./signals";
import Track from "./track";
import Replay from "../story/Replay";
import Closing from "../story/Closing";
import Why from "../story/Why";

const SUBS = ["journal", "evidence", "backtest", "track", "signals", "scoreboard", "learn", "quiz", "replay", "why", "closing"];

export default function ReviewTab() {
  const { refreshTick } = useHub();
  const route = useRoute();
  const sub = SUBS.includes(route.sub) ? route.sub : "journal";
  const [demo, setDemoState] = useState(readDemo);
  const setDemo = (d: boolean) => { writeDemo(d); setDemoState(d); };
  const p = { demo, setDemo, tick: refreshTick };
  return (
    <>
      <NavSlot>
        <label className="chip" style={{ cursor: "pointer" }} title="Synthetic, seeded data with the same shapes as the live inputs. Never written to your database.">
          <input type="checkbox" checked={demo} onChange={(e) => setDemo(e.target.checked)} /> Demo data
        </label>
      </NavSlot>
      {sub === "journal" && <Journal {...p} />}
      {sub === "evidence" && <Evidence {...p} />}
      {sub === "backtest" && <Backtest {...p} />}
      {sub === "track" && <Track {...p} />}
      {sub === "signals" && <Signals {...p} />}
      {sub === "scoreboard" && <Scoreboard {...p} />}
      {sub === "learn" && <Learn {...p} mode="learn" />}
      {sub === "quiz" && <Learn {...p} mode="quiz" />}
      {sub === "replay" && <Replay demo={demo} />}
      {sub === "why" && <Why demo={demo} />}
      {sub === "closing" && <Closing demo={demo} />}
      {sub !== "replay" && sub !== "why" && sub !== "closing" && <Disclaimer />}
    </>
  );
}
