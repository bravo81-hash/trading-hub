// One open trade: hold it, roll it or close it, side by side (24 Dec 2026, Bhavik: "what strike/delta, expiry to select was
// something I had to think, model and remodel"). Every strike and expiry it could be rolled to, priced from one reading, each
// one redrawn on the risk graph with one click. Used by Book › Manage and by Today for a stock trade. The rules and numbers
// come from stocks/roll.py. Nothing here places an order: Send to Stage makes a ticket, he transmits in TWS.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getJSON, postJSON } from "../../ui/api";
import { Banner, Info, ITabs, Missing, Pill, Tag, type Tone } from "../../ui/components";
import { day, num, pct, pnl0, signClass, timeET } from "../../ui/fmt";
import { useRows } from "../../ui/pagelist";
import { useHub } from "../../shell/context";
import { SendToStage } from "../index/send";
import { rootOf, sourceOf, closingCombos } from "../index/stage";
import { State } from "../risk/trades/common";
import { rollName } from "../today/list";
import { deltaFlip, flipText } from "../model/logic";
import { moving } from "../../shell/live";
import { useLive } from "../../shell/useLive";
import { LiveMark } from "../../ui/LiveBits";
import { LIVE_MS, type TradeGraph } from "../risk/trades/data";
import { Graph } from "../risk/trades/TradeGraph";
import { at, firstPick, flags, inWords, measuresFor, nearest, rollCombo, show, tint, type Board, type Cell, type LegView, type Measure } from "./logic";

const ACTION: Record<Board["advice"]["action"], { tone: Tone; word: string }> = { roll: { tone: "a", word: "ROLL" }, close: { tone: "r", word: "CLOSE" }, hold: { tone: "g", word: "HOLD" }, look: { tone: "n", word: "LOOK" } };
const SOURCE = { tws: "TWS", yahoo: "Yahoo, about 15 min late", demo: "demo prices" };
const RECHECK_MS = 60_000;
const url = (id: string, more = "") => `/api/manage/${encodeURIComponent(id)}${more}`;

/** The board of one trade: read once when opened, again when the prices are old, and on demand. */
export function useBoard(id: string, moves: boolean) {
  const { refreshTick } = useHub();
  const [b, setB] = useState<Board | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [reading, setReading] = useState(false);
  const [readErr, setReadErr] = useState<string | null>(null);
  const live = useRef(true), busy = useRef(false);
  const read = useCallback((force: boolean) => {
    if (busy.current) return;
    busy.current = true;
    setReading(true);
    postJSON<Board>(url(id, `/read${force ? "?force=true" : ""}`)).then((x) => { if (live.current) { setB(x); setReadErr(null); } })
      .catch((e) => { if (live.current) setReadErr(e.message); })
      .finally(() => { busy.current = false; if (live.current) setReading(false); });
  }, [id]);
  useEffect(() => {
    live.current = true;
    let failed = 0;
    const load = () => getJSON<Board>(url(id, "?live=true")).then((x) => {
      if (!live.current) return;
      setB(x); setErr(null);
      if (x.read_due && failed < 2) { failed += 1; read(false); }
    }).catch((e) => { if (live.current) setErr(e.message); });
    load();
    const t = window.setInterval(() => { if (!document.hidden) load(); }, moves ? 2 * LIVE_MS : RECHECK_MS);
    return () => { live.current = false; window.clearInterval(t); };
  }, [id, refreshTick, read, moves]);
  return { b, err, reading, readErr, read };
}

type Graphs = { before: TradeGraph; after: TradeGraph | null };

export function ManageBoard({ id }: { id: string }) {
  const ids = useMemo(() => [id], [id]), feed = useLive(ids), row = feed?.on ? feed.trades[id] : undefined, moves = moving(feed, ids);
  const { b, err, reading, readErr, read } = useBoard(id, moves);
  const { openDrawer } = useHub();
  const [sel, setSel] = useState<{ k: number; e: string } | null>(null);
  const [mine, setMine] = useState(false);   // he picked a cell himself: a new reading must not move it
  const [g, setG] = useState<Graphs | null>(null);
  const [gErr, setGErr] = useState<string | null>(null);
  const first = b ? firstPick(b) : null;
  useEffect(() => { if (!mine) setSel(first); }, [first?.k, first?.e, mine]);
  const cell = b && sel ? at(b.cells, sel.k, sel.e) : null, good = cell?.ok ? cell : null;
  const stamp = `${b?.chain?.fetched_at ?? ""}|${b?.as_of ?? ""}`;
  useEffect(() => {
    if (!b) return;
    let live = true, busy = false;
    const q = good ? `&strike=${good.strike}&expiry=${good.expiry}` : "";
    const load = () => {
      if (busy || document.hidden) return;
      busy = true;
      getJSON<Graphs>(url(id, `/graph?live=true${q}`)).then((x) => { if (live) { setG(x); setGErr(null); } }).catch((e) => { if (live) setGErr(e.message); }).finally(() => { busy = false; });
    };
    load();
    const t = moves ? window.setInterval(load, LIVE_MS) : 0;
    return () => { live = false; window.clearInterval(t); };
  }, [id, good?.strike, good?.expiry, stamp, b?.rollable, moves]);
  const pick = (k: number, e: string) => { setMine(true); setSel({ k, e }); };
  const shown = g?.after?.status === "ok" ? g.after : g?.before ?? null;
  const isRoll = shown !== null && shown === g?.after;
  const ghost = useMemo(() => (isRoll && g?.before.status === "ok" ? { label: "If you only hold", levels: g.before.levels, ys: g.before.expiry } : null), [g, isRoll]);
  const marks = useMemo(() => {
    if (!b) return [];
    const short = b.legs.find((l) => l.qty < 0), out = short && b.rollable ? [{ x: short.strike, label: `${short.strike} now`, tone: "--muted", top: true }] : [];
    if (isRoll && good && short && good.short_strike === short.strike) return [{ x: short.strike, label: `${short.strike} now and after`, tone: "--violet" }];
    return isRoll && good ? [...out, { x: good.short_strike, label: `${good.short_strike} new`, tone: "--violet" }] : out;
  }, [b, good, isRoll]);
  if (!b) return <div className="panel">{err ? <Banner tone="r" title="Couldn't load this trade">{err}</Banner> : <span className="muted">Loading the trade…</span>}</div>;
  const act = ACTION[b.advice.action], c = b.chain, made = row?.pnl ?? b.pnl, share = row?.pnl != null ? row.pct : b.pnl_pct;

  const stage = (kind: "roll" | "close") => {
    const roll = kind === "roll" && good ? rollCombo(good) : null;
    openDrawer({ title: `${roll ? "Roll" : "Close"} ${b.name}`, sub: `${b.account} · ${b.underlying}`, body: roll
      ? <SendToStage bare rolling lots0={roll.lots} source="stocks" combos={[roll.combo]} symbol={rootOf(b.underlying)} account={b.account} strategy={b.kind} name={rollName(b.name)}
          note={`${inWords(good!, day)}. One order: both sides fill together or not at all.`} />
      : <SendToStage bare closing source={sourceOf(b.underlying)} combos={closingCombos(b.strategy ?? "", b.legs)} symbol={rootOf(b.underlying)} account={b.account} strategy={b.strategy ?? "close"} name={`Close ${b.name}`}
          note={sourceOf(b.underlying) === "stocks" ? "Closes the options only: any shares you hold with them stay." : undefined} /> });
  };

  return (
    <div className="mg">
      <div className="panel mg-top">
        <Pill tone={act.tone}><span style={{ fontSize: 13 }}>{act.word}</span></Pill>
        <div className="mg-why"><b>{b.advice.title} <span className="mg-name" title={b.name}>{b.name} · {b.account}</span></b><span className="why" title={b.advice.why}>{b.advice.why}</span></div>
        <div className="mg-facts num">
          <span><i>{b.underlying}</i> <b>{num(row?.spot ?? b.spot, 2) ?? <Missing why="no stock price" />}</b></span>
          <span title={b.why_no_pnl ?? "Everything this trade has made or lost, past rolls and commissions included"}><i>P&L</i> <b className={signClass(made)}>{pnl0(made) ?? <Missing why={b.why_no_pnl ?? "not priced"} />}</b>{share != null && <i> {pct(share, true, 0)}</i>} <LiveMark r={row} d={feed} /></span>
          <Events b={b} />
          {b.rollable && <span className="mg-read">{c ? <span title={`Option prices read ${timeET(c.fetched_at) ?? ""}`} className={c.source === "tws" ? "muted" : "wa"}>{SOURCE[c.source]}{c.source !== "demo" ? ` · ${timeET(c.fetched_at) ?? "?"}` : ""}</span> : null}
            <button className="btn" disabled={reading} onClick={() => read(true)} title="Read the option prices again">{reading ? "Reading…" : "Read again"}</button></span>}
        </div>
      </div>
      {b.rollable && <div className="panel mg-grid">
        {b.cells.length ? <Heat b={b} sel={sel} onPick={pick} mine={mine} suggested={() => { setMine(false); setSel(first); }} />
          : <div className="muted" style={{ padding: 8 }}>{readErr && !reading ? <Banner tone="r" title="No strikes to show">{readErr}</Banner>
            : reading ? "Reading every strike and expiry you could roll to. About 10 seconds." : b.legs.some((l) => l.open_price == null) ? "A leg has no entry price in the ONE report, so a roll can't be worked out." : "No strike or expiry to roll to was found."}</div>}
      </div>}
      <div className={`panel mg-graph ${b.rollable ? "" : "wide"}`}>
        {shown ? shown.status === "ok" ? <Graph t={shown} compact fill ghost={ghost} marks={marks} /> : <State m={null} err={shown.why ?? "not priced"} /> : <State m={null} err={gErr} />}
      </div>
      <div className="panel mg-cmp"><Compare b={b} c={good} /></div>
      <div className="panel mg-legs"><Legs legs={b.legs} /><Rules b={b} /></div>
      <div className="mg-foot">
        {b.rollable && <button className="go grn" disabled={!good || b.demo} onClick={() => stage("roll")} title={b.demo ? "Demo book: there is nothing real to roll" : good ? inWords(good, day) : "Pick a strike and expiry first"}>
          {good ? `Roll to ${good.short_strike}${good.order.legs[0].right} ${day(good.expiry)?.replace(/^\w+\s/, "")} on Stage` : "Roll on Stage"}</button>}
        <button className={b.advice.action === "close" ? "go" : "btn amb"} disabled={b.demo} onClick={() => stage("close")} title={b.demo ? "Demo book: there is nothing real to close" : "Make a closing ticket. Stage asks you to confirm it"}>Close on Stage</button>
        {good && <span className="note mg-words" title={good.gate ?? undefined}>{inWords(good, day)}{good.notes.length > 0 && <> · {good.notes.map((n) => <span key={n.id} className={n.bad ? "wa" : ""}>{n.text}. </span>)}</>}</span>}
        <span className="spacer" /><Tag kind="heuristic" /><Info text={`When to roll, 1% a month, and never rolling a put for a debit are the hub's own exit rules. Which strike it suggests is ${b.advice.tag}: 0.30 delta when the stock holds its exit line, 0.65 when it is below its 50-day. Prices are mids; later legs are model-priced.`} />
      </div>
    </div>
  );
}

function Events({ b }: { b: Board }) {
  const e = b.events, d = e.dividend;
  if (!b.rollable) return null;
  return <>
    <span title="A short option over an earnings date can gap through its strike"><i>Earnings</i> <b>{day(e.earnings)?.replace(/^\w+\s/, "") ?? <Missing why="earnings date unknown: check it before you sell" />}</b></span>
    {d?.date && <span title="A short call in the money can be exercised the day before"><i>Ex-div</i> <b>{day(d.date)?.replace(/^\w+\s/, "")}</b></span>}
  </>;
}

/** Strikes down, expiries across; one figure at a time, tinted from worst to best. */
function Heat({ b, sel, onPick, mine, suggested }: { b: Board; sel: { k: number; e: string } | null; onPick: (k: number, e: string) => void; mine: boolean; suggested: () => void }) {
  const ms = measuresFor(b.kind);
  const [mid, setMid] = useState(ms[0].id);
  const m = ms.find((x) => x.id === mid) ?? ms[0], c = b.chain!;
  const vals = b.cells.filter((x) => x.ok).map(m.of), must = [...b.picks.map((p) => p.strike), ...(sel ? [sel.k] : []), ...(b.spot != null ? [b.spot] : [])];
  const { ref, n } = useRows(c.strikes.length, 19, -1);
  const strikes = nearest([...c.strikes].sort((x, y) => y - x), Math.max(3, n - 1), must);
  const held = b.legs.find((l) => l.qty < 0)?.strike, spotRow = strikes.findIndex((k) => b.spot != null && k <= b.spot);
  const long = b.kind === "zebra" || b.kind === "call_spread";
  return (
    <>
      <div className="mg-picks">
        {b.picks.map((p) => <button key={p.id} className={`chip ${sel?.k === p.strike && sel.e === p.expiry ? "on" : ""}`} title={p.why} onClick={() => onPick(p.strike, p.expiry)}>
          <b>{p.label}</b> {p.strike} · {day(p.expiry)?.replace(/^\w+\s/, "")}</button>)}
        {!b.picks.length && <span className="wa" style={{ fontSize: 12.5 }}>No strike passes the rules: hold or close is the answer.</span>}
        {mine && b.picks.length > 0 && <button className="link" onClick={suggested}>back to suggested</button>}
      </div>
      <div className="mg-meas"><ITabs items={ms.map((x) => ({ id: x.id, label: <span title={x.tip}>{x.label}</span> }))} value={m.id} onChange={setMid} /><Info text={`${m.tip}. ${long ? "The strike is the long call's; the hub picks the short one to keep the shape." : "The strike is the option you sell."} The small grey number is its delta. Letters: E earnings before expiry, D early assignment before a dividend, W wide market, L locks in a loss.`} /></div>
      <div className="mg-fit" ref={ref}><table className="mg-heat num">
        <thead><tr><th>{long ? "Long" : "Strike"}</th>{c.expiries.map((x) => <th key={x.expiry} title={`${x.dte} days`}>{day(x.expiry)?.replace(/^\w+\s/, "")}<i>{x.dte}d</i></th>)}</tr></thead>
        <tbody>{strikes.map((k, i) => (
          <tr key={k} className={i === spotRow ? "spot" : ""} title={i === spotRow ? `The stock is at ${num(b.spot, 2)}, just above this line` : undefined}>
            <th>{k}{k === held && <i title="The strike you are short now">now</i>}</th>
            {c.expiries.map((x) => {
              const q = at(b.cells, k, x.expiry);
              if (!q?.ok) return <td key={x.expiry} className="none" title={q?.why ?? "not listed"}>·</td>;
              const v = m.of(q), t = tint(m, v, vals), on = sel?.k === k && sel.e === x.expiry, star = b.picks.find((p) => p.strike === k && p.expiry === x.expiry), f = flags(q);
              return <td key={x.expiry}><button className={`${on ? "on" : ""} ${star ? "star" : ""} ${f ? "bad" : ""}`} aria-pressed={on} onClick={() => onPick(k, x.expiry)}
                style={{ background: t ? `color-mix(in srgb, var(${t > 0 ? "--green" : "--red"}) ${Math.round(6 + 38 * Math.abs(t))}%, transparent)` : undefined }}
                title={[star ? `${star.label}: ${star.why}` : null, tipOf(q), ...q.notes.map((n) => n.text)].filter(Boolean).join("\n")}>{show(m, v)}{m.id !== "delta" && q.delta != null && <small>{Math.round(100 * Math.abs(q.delta))}</small>}{f && <sup>{f}</sup>}</button></td>;
            })}
          </tr>))}</tbody>
      </table></div>
    </>
  );
}

export const tipOf = (q: Cell) => `${q.net >= 0 ? "Pays" : "Costs"} ${num(Math.abs(q.net), 2)} at the mid, ${q.natural >= 0 ? "pays" : "costs"} ${num(Math.abs(q.natural), 2)} right now · delta ${num(q.delta, 2) ?? "?"} · ${num(q.tv_day, 2)} time value a day${q.pct_month != null ? ` · ${num(q.pct_month, 1)}% a month` : ""}`;

type Line = { label: string; tip: string; hold: React.ReactNode; roll: React.ReactNode; close: React.ReactNode };
const usd = (x: number | null | undefined, why: string) => { const s = pnl0(x); return s ? <span className={signClass(x)}>{s}</span> : <Missing why={why} />; };
const bes = (o: { breakeven: number[] | null; breakeven_none: { short: string; text: string } | null }, why: string | null) =>
  o.breakeven?.length ? o.breakeven.map((x) => num(x, x < 1000 && o.breakeven!.length === 1 ? 2 : 0)).join(" / ") : o.breakeven_none ? <span title={o.breakeven_none.text}>{o.breakeven_none.short}</span> : <Missing why={why ?? "no volatility for the later leg"} />;

/** Hold, roll and close beside each other, in dollars for the whole position. */
function Compare({ b, c }: { b: Board; c: Cell | null }) {
  const h = b.hold, no = h.why ?? "not priced", short = b.legs.find((l) => l.qty < 0), dash = <span className="dim">—</span>;
  const r = (f: (x: Cell) => React.ReactNode) => (c ? f(c) : dash);
  const lines: Line[] = [
    { label: "Cash today", tip: "Paid to you (+) or by you (−), at the mid", hold: "$0", roll: r((x) => usd(x.cash, "no price")), close: usd(b.close.cash, "a leg has no price") },
    { label: "Breakeven", tip: "Stock price at the first expiry where the whole trade is at zero, past rolls counted", hold: bes(h, no), roll: r((x) => bes({ breakeven: x.after_breakeven, breakeven_none: x.after_breakeven_none }, null)), close: dash },
    { label: "Stock stays here", tip: "Total result at that expiry if the price does not move", hold: usd(h.flat, no), roll: r((x) => usd(x.after_flat, "not priced")), close: usd(b.close.pnl, "not every leg is priced") },
    { label: "Ends at your short strike", tip: "Total result at that expiry with the stock right at the strike you are short: about the best case", hold: usd(h.at_short, no), roll: r((x) => usd(x.after_at_short, "not priced")), close: usd(b.close.pnl, "not every leg is priced") },
    { label: "Worst case", tip: "The most the whole trade can lose by that expiry", hold: usd(h.worst, no), roll: r((x) => usd(x.after_worst, "not priced")), close: usd(b.close.pnl, "not every leg is priced") },
    { label: "Time value a day", tip: "What a day passing earns (+) or costs (−) now", hold: usd(h.theta, no), roll: r((x) => usd(x.after_theta, "not priced")), close: dash },
    { label: "Acts like", tip: "Delta: how many shares it moves like today", hold: h.delta == null ? <Missing why={no} /> : `${num(h.delta)} shares`, roll: r((x) => (x.after_delta == null ? dash : `${num(x.after_delta)} shares`)), close: "0 shares" },
  ];
  const cols = b.rollable ? 3 : 2;
  return (
    <table className="mg-cmpt num">
      <thead><tr><th>For the whole trade</th><th className={b.advice.action === "hold" ? "on" : ""}>Hold{short ? <i>to {day(b.expiry)?.replace(/^\w+\s/, "")}</i> : null}</th>
        {cols === 3 && <th className={b.advice.action === "roll" ? "on" : ""}>Roll{c && <i>{c.short_strike} · {day(c.expiry)?.replace(/^\w+\s/, "")}</i>}</th>}<th className={b.advice.action === "close" ? "on" : ""}>Close<i>today</i></th></tr></thead>
      <tbody>{lines.map((l) => <tr key={l.label}><td title={l.tip}>{l.label}</td><td>{l.hold}</td>{cols === 3 && <td>{l.roll}</td>}<td>{l.close}</td></tr>)}</tbody>
    </table>
  );
}

const SIGN = { fired: { c: "dn", s: "●" }, soon: { c: "wa", s: "●" }, ok: { c: "muted", s: "○" }, missing: { c: "muted", s: "?" } };
/** What the trade's own exit rules say: the plan's levels for an index trade, the stock rules one by one for the others. */
function Rules({ b }: { b: Board }) {
  const p = b.plan;
  if (p) return (
    <div className="mg-rules"><b>Exit plan{p.custom ? " (yours)" : ""}</b>
      <div className="num">Target {pct(p.tp, true) ?? "none"} · {p.stop != null ? `stop ${pct(p.stop, true)}` : p.decide != null ? `decide at ${pct(p.decide, true)}` : "no stop"} · {p.time_dte != null ? `out by ${p.time_dte} day${p.time_dte === 1 ? "" : "s"} to expiry (${p.dte} now)` : `${p.dte} days to expiry`}</div>
      {p.how && <div className="muted" title={p.how}>{p.how}</div>}
      <a className="link" href="#risk/plans">Change the plan →</a></div>);
  return <div className="mg-rules"><b>Exit rules</b>{b.stand.checks.slice(0, 5).map((c) => <div key={c.id} title={c.text}><span className={SIGN[c.state].c}>{SIGN[c.state].s}</span> {c.text}</div>)}</div>;
}

/** Each leg as a bar: the part already in the money, and the part that is only time and melts by expiry. */
function Legs({ legs }: { legs: LegView[] }) {
  const max = Math.max(0.01, ...legs.map((l) => (l.intrinsic ?? 0) + (l.extrinsic ?? 0))), flip = deltaFlip(legs);
  return (
    <>
      <div className="mg-key"><b>Your legs</b>{flip && <span title={flipText(flip)}><Pill tone={flip.state === "over" ? "r" : "a"}>{flip.state === "over" ? "A rise now costs you" : "Short delta near the long"}</Pill></span>}<span><i className="in" />Intrinsic</span><span><i className="ex" />Time value</span></div>
      <div className="mg-bars num">{legs.map((l) => {
        const left = l.qty < 0 && l.open_price && l.extrinsic != null ? (100 * l.extrinsic) / l.open_price : null;
        return (
          <div key={`${l.strike}${l.right}${l.expiry}`} title={`Opened at ${num(l.open_price, 2) ?? "?"}, now ${num(l.mid, 2) ?? "no price"}${l.bid != null ? ` (${num(l.bid, 2)} × ${num(l.ask, 2)})` : ""}${l.iv != null ? `, IV ${pct(100 * l.iv, false, 0)}` : ""}`}>
            <span className={l.qty < 0 ? "dn" : "up"}>{num(l.qty, 0, true)} {num(l.strike, l.strike % 1 ? 1 : 0)}{l.right}</span>
            <span className="muted">{day(l.expiry)?.replace(/^\w+\s/, "")} · {l.dte}d</span>
            {l.intrinsic == null || l.extrinsic == null ? <span className="bar"><Missing why="no bid and ask for this leg" /></span>
              : <span className="bar"><i className="in" style={{ width: `${(100 * l.intrinsic) / max}%` }} /><i className="ex" style={{ width: `${(100 * l.extrinsic) / max}%` }} /></span>}
            <span className="v">{num(l.intrinsic, 2) ?? "—"} + <b>{num(l.extrinsic, 2) ?? "—"}</b></span>
            <span className="muted">Δ {num(l.delta, 2) ?? "—"}</span>
            <span className={left != null && left <= 20 ? "wa" : "muted"}>{left != null ? `${num(left)}% left` : ""}</span>
          </div>);
      })}</div>
    </>
  );
}
