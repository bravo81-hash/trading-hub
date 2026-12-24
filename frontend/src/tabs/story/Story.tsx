// One trade told from its first fill (24 Dec 2026, from Optiverse's timeline): what was done, how it stood each day, and why it made or lost money.
import { useEffect, useMemo, useRef, useState } from "react";
import { Banner, Info, ITabs, Pill, Tag } from "../../ui/components";
import { day, num, pct, pnl, pnl0, signClass } from "../../ui/fmt";
import { useGet } from "../market/data";
import { sh } from "../plan/Parts";
import { DayGraph, LifeChart, WhyBars } from "./Charts";
import { edgeText, SRC } from "./range";
import { dayOf, legText, PARTS, plain, STEP_ICON, STEP_TONE, type Split, type StoryData } from "./logic";

const HOW = "Each option is priced by the model at the trade's own fills, today's prices and the prices the hub kept, with the volatility between them filled in. The days in between are the model's, except the green dots: those the hub recorded that day. The model's days already know the volatility of the next fill, a moment within a day is a point on the way to that day's close, a long trade shows about 60 days of its life, and a stock's older prices can be lowered by the dividends paid since. So a day in between can be off. The result itself is real.";
const HOW_WHY = "Between two fills the hub knows the price of the underlying, the time and each option's volatility at both ends. The result is shared out between those three by changing them one at a time, in every order, and taking the average. Commissions stand on their own.";

export function Story({ id, k, demo }: { id?: string; k?: string; demo?: boolean }) {
  const q = new URLSearchParams({ ...(id && { id }), ...(k && { key: k }), ...(demo && { demo: "true" }) }).toString();
  const g = useGet(`/api/story/one?${q}`);
  const s = g.data as StoryData | null;
  if (!s) return <div className="panel">{g.err ? <Banner tone="n" title="No story for this trade yet">{g.err}</Banner> : <span className="muted">Reading its fills…</span>}</div>;
  if (s.status !== "ok" || !s.replay?.days.length) return <div className="panel"><Banner tone="n" title="This trade can't be replayed yet">{s.why_none ?? s.split?.why ?? "No daily prices for the days it was on."}</Banner></div>;
  return <Told s={s} />;
}

function Told({ s }: { s: StoryData }) {
  const { days, xs } = s.replay!, last = days.length - 1;
  const [at, setAt] = useState(last), [run, setRun] = useState(false);
  const [side, setSide] = useState<"all" | "day" | "legs">("all");
  const i = Math.min(at, last), d = days[i], timer = useRef(0);
  useEffect(() => { if (!run) return; timer.current = window.setInterval(() => setAt((x) => Math.min(x + 1, last)), Math.max(90, Math.min(420, 9000 / days.length))); return () => window.clearInterval(timer.current); }, [run, last, days.length]);
  useEffect(() => { if (run && i >= last) setRun(false); }, [run, i, last]);
  const go = (n: number) => { setRun(false); setAt(Math.max(0, Math.min(last, n))); };
  const steps = useMemo(() => s.steps.map((x) => ({ x, i: dayOf(days, x.date) })), [s, days]);
  const cur = [...steps].reverse().find((x) => x.i <= i)?.x ?? steps[0]?.x;
  const first = d.held.length ? d.held.reduce((a, l) => (l.expiry < a ? l.expiry : a), d.held[0].expiry) : null;
  const split: Split | null = side === "day" ? s.today : s.split;
  return (
    <div className="panel sy">
      <div className="sy-head num">
        <span className="big"><b className={signClass(s.pnl)}>{pnl(s.pnl) ?? "—"}</b> {s.open ? "so far" : "result"}{s.margin && s.pnl != null ? <i> {pct((100 * s.pnl) / s.margin, true)} of margin</i> : null}</span>
        {s.range && s.replay!.days.length > 1 && <span className="sy-bw"><span title={`Highest so far: ${SRC[s.range.best.src]}`}>best <b className={signClass(s.range.best.usd)}>{edgeText(s.range.best, sh)}</b></span><span title={`Lowest so far: ${SRC[s.range.worst.src]}`}>worst <b className={signClass(s.range.worst.usd)}>{edgeText(s.range.worst, sh)}</b></span></span>}
        <span className="muted">{s.strategy} · {day(s.from)} to {s.open ? "today" : day(s.to)} · {s.steps.length} step{s.steps.length > 1 ? "s" : ""}</span>
        {s.partial && <Pill tone="a"><span title="ONE's last report doesn't have this trade, so the hub starts from the legs that are on. Export the report again to see earlier adjustments.">earlier adjustments not in the report</span></Pill>}
        {s.off != null && <Pill tone="a"><span title="The fills in ONE's report and the hub's prices don't add up to the P&L shown. Usually a fill missing from the report.">{pnl0(s.off)} off ONE's figure</span></Pill>}
        <span className="spacer" /><Info text={HOW} /><Tag kind="model" />
      </div>
      <div className="sy-body">
        <div className="sy-col">
          {days.length > 1 ? <LifeChart s={s} at={i} go={go} /> : <p className="muted sy-none">{s.split.ok ? "Opened today: the days fill in from tomorrow." : `The hub has no daily prices of ${s.ticker} for the days before today, so only today can be shown.`}</p>}
          <div className="sy-play">
            <button className="btn go" onClick={() => { if (!run && i >= last) setAt(0); setRun(!run); }} aria-label={run ? "Pause" : "Play"} title={run ? "Pause" : "Play the trade from its first day"}>{run ? "❚❚" : "▶"}</button>
            <button className="btn" disabled={i === 0} onClick={() => go(i - 1)} aria-label="Day before">‹</button>
            <input type="range" min={0} max={last} value={i} onChange={(e) => go(+e.target.value)} aria-label="Day of the trade" />
            <button className="btn" disabled={i === last} onClick={() => go(i + 1)} aria-label="Next day">›</button>
            <b className="num">{day(d.d)}</b>
          </div>
          <div className="sy-steps">{steps.map(({ x, i: n }, j) => (
            <button key={j} className={x === cur ? "on" : ""} style={{ ["--t" as string]: `var(${STEP_TONE[x.kind]})` }} onClick={() => go(n)} title={[x.title, day(x.date), x.on.length ? `on: ${x.on.map(legText).join(", ")}` : "", x.off.length ? `off: ${x.off.map(legText).join(", ")}` : "", x.early ? "more than 90 minutes before the close: its price of the underlying is estimated" : ""].filter(Boolean).join("\n")}>
              <i>{STEP_ICON[x.kind]}</i><span><b>{x.title}</b><em className="num">{sh(x.date)} · {x.cash >= 0 ? "took in" : "paid"} ${num(Math.abs(x.cash))}</em></span></button>))}</div>
        </div>
        <div className="sy-col">
          <h4>{day(d.d)}: <span className="num">{s.ticker} {num(d.s, d.s < 1000 ? 2 : 0)}</span><em className={`num ${signClass(d.pnl)}`}>{pnl0(d.pnl) ?? "—"}</em></h4>
          {d.now ? <DayGraph xs={xs} view={s.replay!.view} d={d} first={first} /> : <p className="muted sy-none">{d.held.length ? "Not every option has a price for this day." : "Closed: nothing was left on at the end of this day."}</p>}
          <div className="sy-legs num">{d.held.map((l, j) => <span key={j} className={l.qty < 0 ? "dn" : "bl"}>{legText(l)} <i>{sh(l.expiry)}</i></span>)}</div>
          <div className="sy-tabs"><ITabs items={[{ id: "all", label: "Why, since entry" }, ...(s.open ? [{ id: "day" as const, label: "Since last close" }] : []), { id: "legs", label: "By option" }]} value={side} onChange={setSide} /><Info text={HOW_WHY} /></div>
          {side === "legs" ? <LegBars split={s.split} /> : split?.ok ? <><p className="sy-say">{plain(split)}</p><WhyBars p={split} total={split.pnl!} /></> : <p className="muted sy-none">{split?.why ?? "Not known."}</p>}
        </div>
      </div>
    </div>
  );
}

/** Each option's own result, as a bar from the middle. */
function LegBars({ split }: { split: Split }) {
  const legs = [...(split.legs ?? [])].sort((a, b) => Math.abs(b.pnl) - Math.abs(a.pnl)).slice(0, 7), top = Math.max(1, ...legs.map((l) => Math.abs(l.pnl)));
  if (!legs.length) return <p className="muted sy-none">{split.why ?? "Not known."}</p>;
  return <div className="sy-lb num">{legs.map((l, i) => (
    <div key={i} title={PARTS.filter((p) => p.id !== "costs" && l[p.id] != null).map((p) => `${p.label} ${pnl0(l[p.id])}`).join("\n")}>
      <span className={l.qty < 0 ? "dn" : "bl"}>{legText(l)} <i className="muted">{sh(l.expiry)}</i></span>
      <span className="bar"><i style={{ [l.pnl >= 0 ? "left" : "right"]: "50%", width: `${(50 * Math.abs(l.pnl)) / top}%`, background: `var(${l.pnl >= 0 ? "--green" : "--red"})` }} /></span>
      <b className={signClass(l.pnl)}>{pnl0(l.pnl)}</b></div>))}</div>;
}
