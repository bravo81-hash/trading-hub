import { Missing } from "../../ui/components";
import type { J } from "../market/data";
import { ideaPrice } from "./built";

/** A stock idea's one price and when it is from, in both layouts (BUG-213). */
export function IdeaPx({ r }: { r: J }) {
  const p = ideaPrice(r, Date.now());
  return <>{p.px ?? <Missing why="no price in the scan" />} <span className={p.wa ? "wa" : undefined}>{p.when}</span>{p.chart && <span className="wa" title="The averages and the chart's state were judged on these bars: scan again for newer ones">, {p.chart}</span>}</>;
}
