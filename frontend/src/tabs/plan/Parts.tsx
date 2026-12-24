// The pictures a trade plan is made of: its calendar, its money line, its price ladder, its rules with how near each one is, and how it
// tends to end. Used by the Modeler, Stage, Book › Manage and Book › Trade plans.
import { useEffect, useRef, useState } from "react";
import { Info, Missing } from "../../ui/components";
import { day, num, pct, pnl0 } from "../../ui/fmt";
import { about, days, ICON, ladder, leftOut, moneyLine, place, span, TONE, type Mark, type Odds, type Plan, type Rule } from "./logic";

export const sh = (d: string) => day(d)?.replace(/^\w+\s/, "") ?? d;
export const px = (v: number) => num(v, v < 1000 ? (v % 1 ? 1 : 0) : 0) ?? "";
export const inDays = (n: number) => (n === 0 ? "today" : n === 1 ? "tomorrow" : n < 0 ? `${-n} days ago` : `in ${n} days`);

/** How wide the element is now. */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null), [w, setW] = useState(600);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(120, Math.round(e.contentRect.width))));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return { ref, w };
}

const markTone = (m: Mark) => (m.kind === "time" ? "--red" : m.kind === "roll" ? "--amber" : m.kind === "event" ? "--violet" : m.kind === "macro" ? "--dim" : m.kind === "enter" ? "--blue" : "--muted");

/** Entry to expiry, with today on it and every date something has to be done by. */
export function Timeline({ p, lanes = 2 }: { p: Plan; lanes?: number }) {
  const { ref, w } = useWidth(), { from, to, cut } = span(p), whole = Math.max(days(from, to), 1);
  const at = place(p.marks, from, to, w, lanes), used = Math.max(0, ...at.map((m) => m.lane)) + 1, here = Math.min(Math.max(days(from, p.today) / whole, 0), 1), fresh = p.entered === p.today;
  return (
    <div className={`pl-time ${fresh ? "fresh" : ""}`} ref={ref} style={{ "--lanes": used } as React.CSSProperties} role="img" aria-label={`From ${sh(from)} to ${sh(to)}: ${p.marks.map((m) => `${m.label} ${sh(m.date)}`).join(", ")}`}>
      <div className="line"><i style={{ width: `${100 * here}%` }} /></div>
      {p.marks.filter((m) => m.start && m.start <= to).map((m) => { const a = Math.max(days(from, m.start!) / whole, 0), b = days(from, m.date) / whole; return <i key={`w${m.date}`} className="win" style={{ left: `${100 * a}%`, width: `${100 * Math.max(b - a, 0)}%` }} />; })}
      {at.map((m, i) => (
        <span key={i} className="mk" style={{ left: `${100 * m.x}%`, color: `var(${markTone(m)})` }} title={`${m.label}, ${day(m.date)} (${inDays(days(p.today, m.date))})${m.event ? `. The date itself: ${day(m.event)}` : ""}`}>
          <i className="dot">{ICON[m.kind]}</i>
          {m.lane >= 0 && <span className="lb num" style={{ top: 24 + 17 * m.lane, left: m.dx, transform: "translateX(-50%)" }}><b>{m.label}</b> {sh(m.date)}</span>}
        </span>))}
      {!fresh && <span className={`now num${here > 0.85 ? " late" : ""}`} style={{ left: `${100 * here}%` }}><b>Today</b></span>}
      {cut && <span className="cut num" style={here > 0.6 ? { right: `calc(${100 * (1 - here)}% + ${here > 0.85 ? 48 : 8}px)` } : undefined}>Long leg to {sh(p.last)} {p.last.slice(0, 4)} →</span>}
    </div>
  );
}

/** From the stop to the target, with today's P&L on it. */
export function MoneyLine({ p, pnl, why }: { p: Plan; pnl: number | null; why?: string | null }) {
  const m = moneyLine(p, pnl);
  if (!m) return <p className="muted pl-none">{p.why_no_prices ? `No dollar amounts: ${p.why_no_prices}.` : "No limit on one side, so there is no line to draw. Set your own target and stop to get one."}</p>;
  const zero = m.at(0), at = m.at(pnl ?? 0);
  return (
    <div className="pl-money num">
      <div className="bar"><i className="red" style={{ width: `${100 * zero}%` }} /><i className="grn" style={{ left: `${100 * zero}%`, width: `${100 * (1 - zero)}%` }} />
        <i className="fill" style={{ left: `${100 * Math.min(zero, at)}%`, width: `${100 * Math.abs(at - zero)}%`, background: `var(${(pnl ?? 0) >= 0 ? "--green" : "--red"})` }} />
        {m.decide != null && <i className="tick" style={{ left: `${100 * m.at(m.decide)}%`, background: "var(--amber)" }} title={`Decide at ${pnl0(m.decide)}`} />}
        <i className="tick zero" style={{ left: `${100 * zero}%` }} />
        {pnl != null && <i className="ptr" style={{ left: `${100 * at}%` }} />}</div>
      <div className="ends"><span className="dn"><b>{pnl0(m.lo)}</b> {m.stop != null ? "stop" : "the most it can lose"}</span>
        <span>{pnl != null ? <><b className={pnl >= 0 ? "up" : "dn"}>{pnl0(pnl)}</b> now</> : why ? <Missing why={why} /> : "$0 at entry"}</span>
        <span className="up"><b>{pnl0(m.hi)}</b> {m.target != null ? "target" : "the most it can make"}</span></div>
    </div>
  );
}

const PX_TONE = { spot: "--blue", short: "--red", long: "--green", breakeven: "--muted", chart: "--amber", target: "--green", stop: "--red" };
/** The prices that matter, to scale, highest on top. */
export function PriceLadder({ p, most = 9 }: { p: Plan; most?: number }) {
  const xs = ladder(p, most);
  if (xs.length < 2) return <p className="muted pl-none">No price to draw.</p>;
  const hi = xs[0].price, lo = xs[xs.length - 1].price, y = (v: number) => (hi - v) / (hi - lo || 1);
  // labels keep at least one row between them: pushed down from the top, then back up from the bottom
  const row = 1 / (xs.length > 1 ? Math.max(xs.length - 1, 8) : 1), ys = xs.map((x) => y(x.price));
  for (let i = 1; i < ys.length; i++) ys[i] = Math.max(ys[i], ys[i - 1] + row);
  for (let i = ys.length - 1, max = 1; i >= 0; i--, max -= row) ys[i] = Math.min(ys[i], max);
  return (
    <div className="pl-ladder num">
      <i className="axis" />
      {xs.map((x, i) => (
        <span key={i} className={`rung ${x.kind}`} style={{ top: `${100 * ys[i]}%`, color: `var(${PX_TONE[x.kind]})` }}><i /><b>{px(x.price)}</b><span>{x.label}{x.kind !== "spot" && p.spot ? <em> {pct(100 * (x.price / p.spot - 1), true, 1)}</em> : null}</span></span>))}
    </div>
  );
}

/** One rule: what it is, what to do, and how near it is. */
export function RuleRow({ r, live }: { r: Rule; live: boolean }) {
  const st = r.state ?? "info", tone = live && st !== "info" ? TONE[st] : r.kind === "target" ? "--green" : r.hard ? "--red" : "--amber";
  const amount = r.usd != null ? pnl0(r.usd) : r.price != null ? px(r.price) : r.date ? sh(r.date) : r.ratio != null ? r.ratio.toFixed(2) : null;
  const more = [r.do, r.now && live ? `Now: ${r.now}.` : null, r.close_at ? `Order to leave: ${r.close_at.side} it at ${r.close_at.price.toFixed(2)}.` : null, `Where this comes from: ${r.tag}.`].filter(Boolean).join("\n");
  return (
    <div className={`pl-rule ${live ? st : ""}`} style={{ "--t": `var(${tone})` } as React.CSSProperties} title={more}>
      <i className="ic">{ICON[r.kind]}</i>
      <div className="tx"><b>{r.title}{r.tag === "your own value" && <span className="mine"> yours</span>}</b><span>{live && r.now && (st === "fired" || st === "soon" || st === "missing") ? r.now : r.do}</span></div>
      <div className="am num">{amount && <b>{amount}</b>}{live && r.near != null ? <span className="near" title={`${Math.round(100 * r.near)}% of the way`}><i style={{ width: `${Math.max(3, 100 * r.near)}%` }} /></span>
        : r.close_at ? <span>{r.close_at.side} at {r.close_at.price.toFixed(2)}</span> : r.at && (r.at.dn ?? r.at.up) != null ? <span>≈ {[r.at.dn, r.at.up].filter((v): v is number => v != null).map(px).join(" / ")}</span> : null}</div>
    </div>
  );
}

const HOW = "A simulation, not a test: 2,000 random paths as wild as the options price them, with no trend, closed by this plan's own target, stop and date at each day's close. Rolls, adjustments, VIX rules, earnings and trading costs are left out. The shares are the model's at today's volatility, to the nearest 5%: not a forecast, and not proof of an edge.";
/** Target first, stop first or date first. */
export function OddsBar({ o }: { o: Odds }) {
  const parts = [{ k: "target", v: o.target, t: "Target first", c: "--green" }, { k: "tw", v: o.time_win, t: "Date, in profit", c: "--teal" }, { k: "tl", v: o.time_loss, t: "Date, at a loss", c: "--amber" }, { k: "stop", v: o.stop, t: "Stop first", c: "--red" }].filter((x): x is typeof x & { v: number } => x.v != null && x.v >= 0.005), not = leftOut(o);
  return (
    <div className="pl-odds num">
      <div className="hd"><b className="clip1">How it ends</b><Info text={not ? `${HOW}\n${not}` : HOW} /><span className="muted" title={not ?? undefined}>{about(o.win)} in profit · about {Math.round(o.days)} days{o.left_out?.length ? " · exits only" : ""}{o.target == null ? " · no target set" : ""}{o.stop == null ? " · no stop set" : ""}</span></div>
      <div className="bar">{parts.map((x) => <i key={x.k} style={{ width: `${100 * x.v}%`, background: `var(${x.c})` }} title={`${x.t}: ${about(x.v)}`}>{x.v >= 0.08 ? about(x.v) : ""}</i>)}</div>
      <div className="key">{parts.map((x) => <span key={x.k}><i style={{ background: `var(${x.c})` }} />{x.t}</span>)}</div>
    </div>
  );
}
