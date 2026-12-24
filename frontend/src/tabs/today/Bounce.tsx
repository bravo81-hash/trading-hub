// Today › bounce and dips: SPY, QQQ or IWM when a signal says buy or sell. The page itself is Ideas › Bounce.
import { BounceView, type BounceTab } from "../stocks/Bounce";
import { Foot } from "./ctx";

export function Bounce({ start }: { start: BounceTab }) {
  return <div className="td-body" style={{ gridTemplateRows: "minmax(0, 1fr) auto" }}><div className="td-in"><BounceView start={start} /></div><Foot /></div>;
}
