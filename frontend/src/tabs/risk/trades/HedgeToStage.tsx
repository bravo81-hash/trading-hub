// "Send to Stage" for a hedge (C27, 29 Dec 2026), from the Hedge finder and Exposure & hedge. The hub first looks up the contracts and their live
// prices, says what it had to move to a listed strike or expiry, then Send to Stage takes over. A ticket only: transmit stays off.
import { useEffect, useState } from "react";
import { postJSON } from "../../../ui/api";
import { Banner } from "../../../ui/components";
import { num } from "../../../ui/fmt";
import { useHub } from "../../../shell/context";
import { SendToStage } from "../../index/send";
import type { Leg } from "../../index/stage";
import { startSize, type HedgeAsk } from "./hedgeStage";

type Found = { legs: Leg[]; moved: string[]; most: number };

export function HedgeButton({ ask, account, off, label = "Send to Stage" }: { ask: HedgeAsk | null; account: string; off?: string | null; label?: string }) {
  const { openDrawer } = useHub();
  return <button className="go grn" disabled={!ask || !!off} title={off ?? "Look up the live prices, check it, then make a ticket. Stage asks you to confirm it; nothing transmits."}
    onClick={() => ask && openDrawer({ title: ask.name, sub: `${account} · ${ask.symbol}`, body: <HedgeToStage ask={ask} account={account} /> })}>{label}</button>;
}

function HedgeToStage({ ask, account }: { ask: HedgeAsk; account: string }) {
  const [got, setGot] = useState<Found | null>(null), [err, setErr] = useState<string | null>(null), [turn, setTurn] = useState(0);
  useEffect(() => {
    let live = true;
    setErr(null);
    setGot(null);
    postJSON<Found>("/api/stage/hedge", { source: ask.source, symbol: ask.symbol, side: ask.side, legs: ask.legs }).then((x) => { if (live) setGot(x); }).catch((e) => { if (live) setErr(e.message); });
    return () => { live = false; };
  }, [ask, turn]);
  const again = <button className="link" onClick={() => setTurn(turn + 1)}>Try again</button>;
  if (err) return <Banner tone="r" title="Can't make this hedge ready">{err} {again}</Banner>;
  if (!got) return <p className="muted">Looking up the contracts and their prices…</p>;
  const size = startSize(ask, got.legs[0]?.mid, got.most);
  if (!size) return <Banner tone="a" title={`No price for ${ask.symbol}, so the shares can't be counted`}>{again}</Banner>;
  return <>
    {got.moved.length > 0 && <Banner tone="a" title="Not exactly the hedge on the page">{got.moved.join("; ")}.</Banner>}
    {size.want > size.n && <Banner tone="a" title={`One ticket takes at most ${num(size.n)}`}>The page asks for {num(size.want)}: send the other {num(size.want - size.n)} as a second ticket.</Banner>}
    <SendToStage bare source={ask.source} combos={[{ name: ask.name.replace("Hedge: ", ""), legs: got.legs }]} symbol={ask.symbol} account={account} strategy="hedge" name={ask.name} lots0={size.n} most={got.most}
      note={ask.usd != null ? `About $${num(ask.usd)} at this price.` : ask.symbol === "SPY" && ask.legs ? "SPY in place of XSP, which Stage can't send: it sits within about 1% of a tenth of the SPX." : undefined} />
  </>;
}
