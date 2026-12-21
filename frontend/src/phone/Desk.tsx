// The hub's Desk page on the phone. It runs in a frame; its questions to the hub are answered from the phone copy
// (desk-shim.js), and quotes from Twelve Data stay live when a key is set in the page's Data settings.
import { useEffect } from "react";
import type { J } from "./data";
import { obj, when } from "./h";
import { Chip } from "./ui";

declare global { interface Window { __hubDesk?: () => J } }

export function Desk({ d }: { d: J }) {
  const desk = obj(d.desk);
  const n = Object.keys(desk).length;
  window.__hubDesk = () => desk; // set before the frame loads and asks
  useEffect(() => {
    window.__hubDesk = () => desk;
    return () => { delete window.__hubDesk; };
  }, [desk]);
  const lp = obj(desk["/api/desk/live-positions"]);
  return (
    <div className="screen desk">
      <div className="deskbar tiny">
        <Chip t={n ? "ok" : "warn"}>{n ? `hub copy · ${when(d.built).split(" · ").slice(0, 2).join(" · ")}` : "no hub copy"}</Chip>
        <span className="dim">{n ? `${(lp.trades ?? []).length} open trades, VIX gates, bars + IV for ${Object.keys(desk).filter((k) => k.includes("ohlcv")).length} tickers. Live quotes: add your Twelve Data key in the Desk's Data settings.` : "The PC hasn't sent the Desk data yet: it's added on the next hourly refresh."}</span>
      </div>
      <iframe className="deskframe" src="./desk.html" title="Desk" />
    </div>
  );
}
