// One index dip in Find (C32 step 3): the chart with its past buys, and what to do. Shares are bought in TWS by hand at the next open, so there is
// no order box here; the strict signal's call spread has its legs on the full page.
import { useEffect, useState } from "react";
import { Pill, Tag } from "../ui/components";
import type { J } from "../tabs/market/data";
import { DipCard } from "../tabs/stocks/Dips";
import { dipAt, dipLine, dipPill, opensAt, type DipRow } from "../tabs/stocks/dipwords";
import { go } from "./bookBits";

export function DipIdea({ t, b }: { t: string; b: J | null }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const id = setInterval(() => setNow(Date.now()), 30_000); return () => clearInterval(id); }, []);
  const raw = (b?.dips?.rows ?? []).find((x: DipRow) => x.ticker === t);
  if (!raw) return <section className="panel dk-pic wide"><p className="muted">No answer for {t}.</p></section>;
  const r = dipAt(raw, now), s: J = (b?.rows ?? []).find((x: J) => x.ticker === t), fires = s?.action === "enter", pill = dipPill(r);
  return (
    <>
      <div className="dk-task"><DipCard r={r} /></div>
      <section className="panel dk-act" aria-label="What to do">
        <div className="dk-why"><Pill tone={pill.tone}>{pill.text}</Pill><b>{t} dip</b></div>
        <p className="dk-say">{r.status === "ok" ? dipLine(r) : r.why}</p>
        {r.over && <p className="wa dk-flag">A newer day has closed since this answer. Press Refresh.</p>}
        <div className="dk-rules">
          <div><b className="muted">1</b><span>Decided from the last finished US day, traded at the next open{r.due ? `, ${opensAt(r.due)} your time` : ""}.</span></div>
          <div><b className="muted">2</b><span>Buy with a market order in TWS while the market is shut. Shares, about {b?.dips?.size ? `${b.dips.size.size_pct * (b.dips.size.half ? 0.5 : 1)}% of the account` : "the size on the full page"}.</span></div>
          <div><b className="muted">3</b><span>Sell after RSI(2) closes above 70, or after ten trading days.</span></div>
        </div>
        <p className="note">Since 2018: 73% won, +0.45% a trade <Tag kind="heuristic" /></p>
        <div className="dk-box"><div className="h"><b>Strict signal</b><Pill tone={fires ? "g" : "n"}>{fires ? "Fires today" : s?.status === "ok" ? "Quiet" : "Not known"}</Pill></div>
          <p className="muted">{fires ? "Take its call spread, or double the shares. Never both: it is one signal." : s?.status === "ok" ? `${(s.tests ?? []).filter((x: J) => x.pass).length} of ${(s.tests ?? []).length} tests are met. It needs them all.` : s?.why ?? "No bars to judge."}</p></div>
        <div className="dk-foot"><button className="btn wide" onClick={() => go("stocks/bounce")}>{fires ? "Open the spread and its legs" : "All three, and the strict signal"}</button></div>
      </section>
    </>
  );
}
