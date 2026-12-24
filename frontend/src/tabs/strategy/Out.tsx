// What the hub looked at and doesn't trade, with the reason, so an idea from a video isn't looked at twice.
import { useState } from "react";
import type { NotUsed } from "./logic";

export function NotUsedView({ rows }: { rows: NotUsed[] }) {
  const [only, setOnly] = useState<NotUsed["result"] | null>(null), n = (k: NotUsed["result"]) => rows.filter((r) => r.result === k).length;
  return (
    <div className="st-out fit">
      <div className="st-out-top"><button className={`chip ${only ? "" : "on"}`} onClick={() => setOnly(null)}>All {rows.length}</button>
        <button className={`chip ${only === "lost" ? "on" : ""}`} onClick={() => setOnly("lost")}>Tested, not worth it {n("lost")}</button>
        <button className={`chip ${only === "untested" ? "on" : ""}`} onClick={() => setOnly("untested")}>Not tested {n("untested")}</button>
        <span className="muted">None of these is offered anywhere in the hub. You can still build any of them in the Modeler.</span></div>
      <div className="st-cards">{rows.filter((r) => !only || r.result === only).map((r) => (
        <div key={r.name} className={`panel ${r.result}`} title={`${r.say}\n${r.why}`}>
          <svg viewBox="0 0 60 30" aria-hidden="true"><path d="M2,18 H58" /><polyline points={r.shape} /></svg>
          <div><b>{r.name}</b><i className="num">{r.number}</i></div><p>{r.why}</p></div>))}</div>
    </div>
  );
}
