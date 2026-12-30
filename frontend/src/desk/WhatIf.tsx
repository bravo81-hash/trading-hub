// Book, What if (C32 step 2): the whole book at each market move, volatility going with it or held, today or some days on; a click says which trades
// cause a figure. The same numbers as Stress test, Likely results and Past market days, which stay with Overnight gap one click away. Heuristic: a model.
import { useMemo, useState } from "react";
import { useHub } from "../shell/context";
import { Banner, Missing, Tag } from "../ui/components";
import { day, pct, pnl0, signClass } from "../ui/fmt";
import { Head as Marks, State } from "../tabs/risk/trades/common";
import { acctParam, useRisk, type Meta } from "../tabs/risk/trades/data";
import { SPAN, type Outcomes } from "../tabs/risk/trades/hedgeFind";
import { makers, navOf, ptsAt, signed, total, USUAL, volWords, type PastResp, type StressResp, type VolRow } from "../tabs/risk/trades/stressSum";
import { Seg } from "./bits";
import { Bars, go, openTrade } from "./bookBits";
import { gridOf } from "./bookLogic";

const DAYS = [{ id: "0", label: "Today" }, { id: "7", label: "In a week" }, { id: "21", label: "In 3 weeks" }];
const rowName = (r: VolRow) => (r.key === "usual" ? "As it usually goes" : r.key === "crash" ? "In a crash" : r.iv ? `Volatility ${signed(r.iv)}` : "Volatility the same");
const rowTip = (r: VolRow) => (r.key === "usual" ? "Volatility does what it was measured to do on 51 recorded days: about 0.65 points for each 1% the index moves. The largest fall among them was 4.5%." : r.key === "crash" ? "Every strike takes the whole jump in volatility, 1.5 points for each 1% of a fall. The harsher case, not a forecast." : "Volatility held at this change, whatever the market does. In points of 30-day volatility.");
const OWN = "Two ways of guessing volatility. Here an option at its own strike gains what was measured on 51 recorded days, and one with a long time left gains less. Your limits, and the bad day in the bottom strip, lift every option by the same 1.5 points for each 1% of a fall, let the volatility curve slide with the index, and take the worse of a fall and a rise. "
  + "They differ most on trades that are long far-dated options: there the limits read milder than this page. Neither is a forecast.";

export default function WhatIf() {
  const { account, refreshTick } = useHub(), [days, setDays] = useState("0"), [at, setAt] = useState<[number, number]>([USUAL, -5]);
  const { data, err } = useRisk<StressResp & Meta & { days?: number }>("/api/risk/stress", { days: +days || undefined }, refreshTick);
  const out = useRisk<Outcomes & Meta>("/api/risk/outcomes", { span: "month" }, refreshTick), past = useRisk<PastResp & Meta>("/api/risk/stress/past", { span: "day", account: acctParam(account) }, refreshTick), week = useRisk<PastResp & Meta>("/api/risk/stress/past", { span: "week", account: acctParam(account) }, refreshTick);
  const d = data?.status === "ok" ? data : null, trades = useMemo(() => (d ? d.trades.filter((t) => account === "All" || t.account === account) : []), [d, account]);
  const cells = useMemo(() => (d ? total(trades, d.rows.length, d.moves.length) : []), [d, trades]);
  if (!d) return <State m={data} err={err} />;
  if (!trades.length) return <Banner tone="n" title={`Nothing with a price in ${account}`}>Pick another account in the top bar.</Banner>;
  const g = gridOf(d.moves, d.rows), i = at[0], j = Math.max(0, d.moves.indexOf(at[1])), here = cells[i][j], nav = navOf(d.navs, trades.map((t) => t.account)), full = Math.max(1, ...g.rows.flatMap((r) => g.cols.map((c) => Math.abs(cells[r][c]))));
  const left = d.skipped.filter((s) => account === "All" || s.account === account), soft = trades.filter((t) => t.soft), late = (d.days ?? 0) !== +days;
  const who = makers(trades, i, j, 99).map((x) => ({ id: x.t.id, name: x.t.name, sub: account === "All" ? x.t.account : undefined, v: x.v, tip: `${x.t.name}, ${x.t.account}\nOpen it` }));
  const month = out.data?.status === "ok" ? out.data.views[account] : undefined, day0 = past.data?.status === "ok" ? past.data.worst[0] : undefined;
  const week0 = week.data?.status === "ok" ? week.data.worst[0] : undefined, ago = (r: typeof day0) => (r ? `${day(r.date, true)?.replace(/^\w+\s/, "")}, S&P ${pct(r.move, true)}` : "");
  const tile = (label: string, v: number | null | undefined, sub: string, to: string, why: string) => <button key={label} onClick={() => go(to)} title="Open the page behind it"><span className="muted">{label}</span><b className={`num ${signClass(v)}`}>{pnl0(v) ?? <Missing why={why} />}</b><em className="muted">{sub}</em></button>;
  return (
    <div className="bk bk-if fit">
      <section className="panel bk-grid">
        <div className="ph"><h3>What the whole book makes or loses</h3><Marks m={data} extra={left.length > 0 && <span className="wa" title={left.map((s) => `${s.name}: ${s.why}`).join("\n")}>{left.length} without a price left out</span>} /><Seg label="When" items={DAYS} value={days} onChange={setDays} /></div>
        <div className={`bk-heat ${late ? "late" : ""}`} style={{ gridTemplateColumns: `142px repeat(${g.cols.length}, minmax(0, 1fr))`, gridTemplateRows: `24px repeat(${g.rows.length}, minmax(0, 1fr))` }}>
          <span />{g.cols.map((c) => <b key={c} className="num h">{d.moves[c] ? `S&P ${signed(d.moves[c], "%")}` : "No move"}</b>)}
          {g.rows.map((r) => [<span key={r} className="muted" title={rowTip(d.rows[r])}>{rowName(d.rows[r])}</span>, ...g.cols.map((c) => { const v = cells[r][c], w = Math.round(9 + 46 * Math.sqrt(Math.abs(v) / full)); return (
            <button key={`${r}.${c}`} aria-pressed={r === i && c === j} className={`num ${r === i && c === j ? "on" : ""}`} style={{ background: Math.abs(v) < 1 ? undefined : `color-mix(in srgb, var(${v > 0 ? "--green" : "--red"}) ${w}%, var(--panel2))` }}
              title={`S&P ${signed(d.moves[c], "%") || "0%"}, ${volWords(d.rows[r], c)}${d.rows[r].key === "iv" ? "" : " points"}`} onClick={() => setAt([r, d.moves[c]])}>{pnl0(v)}</button>); })])}
        </div>
        <div className="bk-tiles">
          {tile("A usual month ends near", month?.mid, "the middle result", "risk/outcomes?s=month", out.err ?? out.data?.why ?? "still working it out")}
          {tile(`One month in ${SPAN.month.real} is worse than`, month?.in20, "every past month on today's trades", "risk/outcomes?s=month", out.err ?? out.data?.why ?? "still working it out")}
          {tile("The worst past day, again", day0?.pnl, ago(day0), "risk/stress?v=past", past.err ?? past.data?.why ?? "still working it out")}
          {tile("The worst past week, again", week0?.pnl, ago(week0), "risk/stress?v=past", week.err ?? week.data?.why ?? "still working it out")}
        </div>
      </section>
      <section className="panel bk-who">
        <h3>S&P {signed(d.moves[j], "%") || "unchanged"}, {d.rows[i].key === "crash" ? "in a crash" : d.rows[i].key === "usual" ? "as it usually goes" : volWords(d.rows[i], j)}</h3>
        <div className="big num"><b className={signClass(here)}>{pnl0(here)}</b><span className="muted">{nav ? `${pct((100 * here) / nav, true)} of net value` : "net value not known"}</span></div>
        {d.rows[i].key !== "iv" && !!ptsAt(d.rows[i], j) && <p className="muted note">Volatility {signed(ptsAt(d.rows[i], j))} points with it</p>}
        <h3>Which trades cause it</h3>
        <Bars both rows={who} pick={(r) => openTrade(r.id)} empty="No trade changes by a dollar here." rowH={31} />
        <p className="note muted">{soft.length > 0 && <span className="wa" title={soft.map((s) => `${s.name}: ${s.soft}`).join("\n")}>{soft.length} trade{soft.length > 1 ? "s" : ""} partly guessed. </span>}{+days > 0 && `The ${days} days' time value is in it. `}A model <Tag kind="heuristic" /> <span className="tip" title={OWN}>Why it isn't the limits' figure</span></p>
        <button className="btn wide" onClick={() => go("risk/hedges")}>What would make this smaller?</button>
      </section>
    </div>
  );
}
