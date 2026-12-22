// Today › bounce: the SPY/QQQ/IWM oversold bounce when it says enter or exit on today's bar. The page itself is Ideas › Bounce.
import { BounceView } from "../stocks/Bounce";
import { Foot } from "./ctx";

export function Bounce() {
  return <div className="td-body" style={{ gridTemplateRows: "minmax(0, 1fr) auto" }}><div className="td-in"><BounceView /></div><Foot /></div>;
}
