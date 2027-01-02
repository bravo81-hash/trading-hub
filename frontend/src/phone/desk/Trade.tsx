// One open trade on the phone's Desk (C32): its picture with hold, roll and close beside each other, then the same tabs as before. View only.
import { useMemo, useState } from "react";
import { day, num, pnl0, signClass } from "../../ui/fmt";
import { around, crossings, fitted, QUIET, type Around } from "../../ui/riskDraw";
import { useZoom } from "../../ui/ZoomBits";
import { Chart, css } from "../chart";
import type { J } from "../data";
import { arr, isNum } from "../h";
import { OwnAlerts, ownOf } from "../OwnAlerts";
import { IdeasTab, LegsTab, PlanTab, RiskGraph, StoryTab, WhyTab } from "../Trade";
import { MISSING, Sheet } from "../ui";
import { choices, nameOf, rollOf, tradeLine, type Choice } from "./logic";

const line = (name: string, xs: number[], ys: unknown, color: string, more: J = {}) => ({ name, type: "line", data: xs.map((x, i) => [x, arr(ys)[i]]), lineStyle: { color: css(color), width: 1.8, ...more }, itemStyle: { color: css(color) } });
const k = (v: number) => `${v < 0 ? "−" : ""}$${Math.abs(v) >= 1000 ? `${num(Math.abs(v) / 1000, Math.abs(v) % 1000 ? 1 : 0)}k` : num(Math.abs(v))}`;

/** Today in white, the end in green and red, half way in violet, with the strikes, breakevens, the usual range and the P&L now as on the PC
 *  (BUG-242). With a roll worked out: its end, and what he holds dashed. The Greeks are one tab on. */
function Picture({ t }: { t: J }) {
  const steps = arr(t.steps), roll = rollOf(t), rolled = roll?.after?.ys ? roll : null;
  const xs = (arr(t.levels).length ? arr(t.levels) : arr(t.xs).map((x) => (t.spot ?? 1) * (1 + (x as unknown as number)))) as unknown as number[];
  const zoom = useZoom(`desk:${t.id}`, xs, t.view, isNum(t.spot) ? t.spot : undefined);
  const option = useMemo(() => {
    const end = steps[steps.length - 1], mid = steps[Math.floor((steps.length - 1) / 2)], shade = rolled ? { xs: arr(t.ideas.levels) as unknown as number[], ys: rolled.after.ys as number[] } : { xs, ys: arr(end?.ys) as unknown as number[] };
    const ring: Around | null = isNum(t.spot) ? { levels: shade.xs, ys: shade.ys.length && shade.ys.every(isNum) ? shade.ys : null, spot: t.spot, tok: css, sd: t.sd, legs: rolled ? [] : arr(t.legs), now: isNum(t.pnl_now) ? t.pnl_now : null, rich: false } : null;
    return {
      ...(ring ? { fit: fitted(ring) } : {}), animation: false, grid: { left: 44, right: 12, top: 20, bottom: 20 }, tooltip: { trigger: "axis", formatter: (ps: J[]) => { const seen = arr(ps).filter((p) => p.seriesName && !p.seriesName.startsWith(QUIET) && isNum(p.value?.[1])); return seen.length ? [`<b>${num(seen[0].value[0], seen[0].value[0] < 1000 ? 1 : 0)}</b>`, ...seen.map((p) => `${p.marker}${p.seriesName} ${pnl0(p.value[1]) ?? MISSING}`)].join("<br/>") : ""; } },
      xAxis: { type: "value", min: xs[0], max: xs[xs.length - 1], splitLine: { show: false }, axisLabel: { formatter: (v: number) => num(v), showMinLabel: false, showMaxLabel: false } },
      yAxis: { type: "value", splitNumber: 4, axisLabel: { formatter: k } },
      series: [...(ring ? around(ring) : []),
        ...(end ? [line(rolled ? "What you hold, at its end" : "At the end", xs, end.ys, rolled ? "--muted" : "--green", rolled ? { type: "dashed" } : { width: ring ? 0 : 1.8 })] : []),
        ...(rolled ? [line("End of the roll", shade.xs, shade.ys, "--green", { width: ring ? 0 : 1.8 })] : []),
        ...(mid && mid !== end && mid !== steps[0] ? [line(`In ${mid.days} days`, xs, mid.ys, "--violet", { width: 1.4 })] : []),
        { ...line("Today", xs, steps[0]?.ys, "--text", { width: 2.6 }), z: 5 }],
    };
  }, [t, xs, steps]);   // eslint-disable-line react-hooks/exhaustive-deps
  const ends = (rolled ? rolled.after.ys : arr(steps[steps.length - 1]?.ys)) as number[], be = ends.length && ends.every(isNum) ? crossings(rolled ? (arr(t.ideas.levels) as unknown as number[]) : xs, ends) : [];
  if (!steps.length) return <div className="pempty">No picture of this trade in the copy.</div>;
  return (
    <>
      <div className="pd-pic"><Chart option={option} zoom={zoom} /></div>
      <p className="pd-say">The thick line is today, green and red is {rolled ? "the end of the roll, dashed is what you hold" : "the day it ends, violet is half way"}.{be.length ? ` It breaks even at ${be.map((x) => num(x, x < 100 ? 2 : 0)).join(" and ")}.` : ""}{t.model ? " Model prices." : ""}</p>
    </>
  );
}

const cell = (v: number | null, plain = false) => (v == null ? <span className="dim" title="Not every option has a price in this copy">{MISSING}</span> : Math.round(v) === 0 ? "$0" : <span className={plain ? "" : signClass(v)}>{pnl0(v)}</span>);
function Compare({ t }: { t: J }) {
  const cs = choices(t), on = String(t.do?.label ?? "").toLowerCase(), roll = cs.find((c) => c.id === "roll");
  const row = (label: string, f: (c: Choice) => React.ReactNode) => <tr><th>{label}</th>{cs.map((c) => <td key={c.id}>{f(c)}</td>)}</tr>;
  return (
    <div className="pd-cmp">
      <table className="num"><thead><tr><th />{cs.map((c) => <th key={c.id} className={c.id === on ? "on" : ""}>{c.label}</th>)}</tr></thead><tbody>
        {row("Cash today", (c) => cell(c.cash, true))}{row("Stays here", (c) => cell(c.flat))}{row("Falls 7%", (c) => cell(c.down))}{row("Ends", (c) => (c.id === "close" ? "today" : c.ends ? day(c.ends)?.replace(/^\w+\s/, "") : MISSING))}
      </tbody></table>
      <p className="dim tiny">{roll ? `The roll is the hub's idea "${roll.name}", at the middle price.` : "Prices to roll it are on the PC or the Mac."} Not a test of what works best.</p>
    </div>
  );
}

const TABS = [["pic", "Picture"], ["graph", "Greeks"], ["plan", "Plan"], ["story", "Story"], ["why", "Why"], ["ideas", "Ideas"], ["legs", "Legs"]] as const;
type Tab = (typeof TABS)[number][0];
let last: Tab = "pic";   // the tab stays while he goes from trade to trade

export function TradePage({ t, d, onNote, flagged }: { t: J; d: J; onNote: (ref: string, kind?: "note" | "flag") => void; flagged: boolean }) {
  const [tab, set] = useState<Tab>(last), [bell, setBell] = useState(false), n = nameOf(t), l = tradeLine(t), own = ownOf(d, String(t.id));
  const end = t.whole?.first ?? t.first_exp, left = t.whole?.next?.days;
  return (
    <div className="pd-trade">
      <header><div><h2><b>{n.name}</b> {n.rest.split(" · ")[0]}</h2><span className="dim">{[t.account, end && `ends ${day(end)?.replace(/^\w+\s/, "")}`, isNum(left) && t.whole?.next?.label ? `${String(t.whole.next.label).toLowerCase().replace(/ by$/, "")} in ${left} days` : ""].filter(Boolean).join(", ")}</span></div>
        <div className="r"><b className={`num ${signClass(t.pnl_now)}`}>{pnl0(t.pnl_now) ?? MISSING}</b><span className={`tg ${l.tag.tone}`}>{l.tag.text}</span></div></header>
      <nav className="pd-tabs" role="tablist">{TABS.map(([id, label]) => <button key={id} role="tab" aria-selected={id === tab} className={id === tab ? "on" : ""} onClick={() => { last = id; set(id); }}>{label}</button>)}</nav>
      <div className="pd-body" key={`${t.id}-${tab}`}>
        {tab === "pic" && <>{l.why && <p className="pd-why">{l.why}.</p>}<Picture t={t} /><Compare t={t} /></>}
        {tab === "graph" && <RiskGraph t={t} />}
        {tab === "plan" && <PlanTab t={t} d={d} />}
        {tab === "story" && <StoryTab t={t} d={d} />}
        {tab === "why" && <WhyTab t={t} d={d} />}
        {tab === "ideas" && <IdeasTab t={t} d={d} />}
        {tab === "legs" && <LegsTab t={t} />}
      </div>
      <div className="tactions"><button className="pbtn primary" onClick={() => onNote(t.id, "note")}>Leave a note for the hub</button>
        <button className="pbtn grow0" disabled={flagged} onClick={() => onNote(t.id, "flag")}>{flagged ? "Flagged" : "Flag"}</button>
        <button className="pbtn grow0" onClick={() => setBell(true)}>My alerts{own.length ? ` ${own.length}` : ""}</button></div>
      <p className="pd-view">View only. Orders are made on the PC or the Mac.</p>
      <Sheet open={bell} onClose={() => setBell(false)} title={`Your alerts on ${n.name} ${n.rest.split(" · ")[0]}`}><OwnAlerts d={d} trade={String(t.id)} /></Sheet>
    </div>
  );
}
