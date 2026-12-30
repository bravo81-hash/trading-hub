// One open trade on the new Desk (C32): the picture, its price chart, plan, story and legs in the middle; hold, roll or close beside it, compared
// in three columns, and the order right there. The numbers are Book › Manage's (api/manage.py); the advice is the trade's own plan.
import { useEffect, useMemo, useState } from "react";
import { useHub } from "../shell/context";
import { moving } from "../shell/live";
import { startRefresh } from "../shell/Refresh";
import { useLive } from "../shell/useLive";
import { getJSON, postJSON } from "../ui/api";
import { Missing, Pill, Tag } from "../ui/components";
import { num, pct, pnl0, signClass, timeET } from "../ui/fmt";
import { LiveMark } from "../ui/LiveBits";
import { useSend } from "../tabs/index/send";
import { closingCombos, rootOf, sourceOf } from "../tabs/index/stage";
import { tipOf, useBoard } from "../tabs/manage/Board";
import { at, firstPick, flags, rollCombo, type Board, type Cell } from "../tabs/manage/logic";
import type { J } from "../tabs/market/data";
import { TradePlan } from "../tabs/plan/PlanView";
import { LIVE_MS, type TradeGraph } from "../tabs/risk/trades/data";
import { Story } from "../tabs/story/Story";
import { useToday } from "../tabs/today/ctx";
import { Waiting } from "../tabs/today/Trade";
import { ACT, inTws, rollName, stockKey, ticketAt } from "../tabs/today/list";
import { goWith } from "../ui/route";
import { Head, LegTable, Prices, Seg, short, Skip, Tabs } from "./bits";
import { interp, stepName, window as part } from "./logic";
import { Checks, OrderBox, Send } from "./Order";
import { Payoff, Sliders } from "./Payoff";

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
type Act = "hold" | "roll" | "close";
type Tab = "pic" | "chart" | "plan" | "story" | "legs";
const TABS: { id: Tab; label: string }[] = [{ id: "pic", label: "Picture" }, { id: "chart", label: "Price chart" }, { id: "plan", label: "Plan" }, { id: "story", label: "Story" }, { id: "legs", label: "Legs" }];
const url = (id: string, more: string) => `/api/manage/${encodeURIComponent(id)}${more}`;
type Graphs = { before: TradeGraph; after: TradeGraph | null };

/** `plan`: its row in today's list, when it has one. `stock`: the ticker, when he is here because of the stock's own exit line. */
export function Held({ id, plan, stock, top }: { id: string; plan: J | null; stock?: { ticker: string; why: string; log: J | null } | null; top?: React.ReactNode }) {
  const ids = useMemo(() => [id], [id]), feed = useLive(ids), row = feed?.on ? feed.trades[id] : undefined, moves = moving(feed, ids);
  const { b, err, reading, readErr, read } = useBoard(id, moves), { refreshTick, account } = useHub();
  const [tab, setTab] = useState<Tab>("pic"), [act, setAct] = useState<Act | null>(null), [sel, setSel] = useState<{ k: number; e: string } | null>(null);
  const [days, setDays] = useState(0), [dv, setDv] = useState(0), [g, setG] = useState<Graphs | null>(null), [gErr, setGErr] = useState<string | null>(null);
  const first = b ? firstPick(b) : null, pick = sel ?? first, cell = b && pick ? at(b.cells, pick.k, pick.e) : null, good = cell?.ok ? cell : null;
  const does: Act = act ?? (b?.advice.action === "roll" && b.rollable ? "roll" : b?.advice.action === "close" ? "close" : "hold"), stamp = `${b?.chain?.fetched_at ?? ""}|${b?.as_of ?? ""}|${refreshTick}`;
  useEffect(() => {
    if (!b) return;
    let live = true, busy = false;
    const q = `${good ? `&strike=${good.strike}&expiry=${good.expiry}` : ""}&days=${days}&dv=${dv}`;
    const load = () => { if (busy || document.hidden) return; busy = true; getJSON<Graphs>(url(id, `/graph?live=true${q}`)).then((x) => { if (live) { setG(x); setGErr(null); } }).catch((e) => { if (live) setGErr(e.message); }).finally(() => { busy = false; }); };
    const wait = window.setTimeout(load, 120), t = moves ? window.setInterval(load, LIVE_MS) : 0;      // the sliders ask once he rests
    return () => { live = false; window.clearTimeout(wait); window.clearInterval(t); };
  }, [id, good?.strike, good?.expiry, stamp, moves, days, dv, !!b]);   // eslint-disable-line react-hooks/exhaustive-deps
  const refresh = () => { read(true); void startRefresh({ steps: ["positions", "risk"], account }); };
  if (!b) return <><section className="panel dk-pic">{top}<p className={err ? "dn" : "muted"}>{err ?? "Loading the trade…"}</p></section><section className="panel dk-act" /></>;
  const made = row?.pnl ?? b.pnl, share = row?.pnl != null ? row.pct : b.pnl_pct, shown = does === "roll" && g?.after?.status === "ok" ? g.after : g?.before ?? null, ready = shown?.status === "ok" && !!shown.steps?.length;
  const main = days || dv ? shown?.dated ?? null : null, here = ready ? (main ? interp(shown!.levels, main, shown!.spot) : made) : null;
  const dit = plan?.dit != null ? ` · day ${plan.dit}` : "", away = plan?.plan?.basis && plan.plan.basis !== "live";
  return (
    <>
      <section className="panel dk-pic" aria-label={b.name}>
        {top}
        <Head label={b.name} sub={<>{b.account} · {short(b.expiry)} · {b.dte} day{b.dte === 1 ? "" : "s"} left{dit} <LiveMark r={row} d={feed} />{!row?.live && b.age_min != null && <span className={away ? "wa" : ""}> · prices from {timeET(b.as_of) ?? "?"}</span>}</>} pnl={made} share={share} why={b.why_no_pnl ?? "not every leg has a price"} />
        <Tabs items={TABS} value={tab} onChange={setTab} />
        {tab === "pic" && <>
          <Sliders days={days} setDays={setDays} most={ready ? shown!.steps![shown!.steps!.length - 1].days : 30} dv={dv} setDv={setDv} here={here} />
          {ready ? <Payoff id={`${id}|${shown === g?.after}`} levels={shown!.levels} spot={shown!.spot} steps={shown!.steps!} view={shown!.view} now={shown === g?.after ? interp(shown!.levels, shown!.steps![0].ys, shown!.spot) : made} main={main} mainLabel={days ? stepName({ label: "", days }) : "Today, volatility moved"}
            ghost={shown === g?.after && g?.before.status === "ok" ? { levels: g.before.levels, ys: g.before.expiry } : null} /> : <p className={gErr || shown ? "wa dk-fill" : "muted dk-fill"}>{gErr ?? shown?.why ?? "Drawing the trade…"}</p>}
          {b.rollable ? <RollGrid b={b} sel={pick} reading={reading} err={readErr} ghost={does === "roll" && !!good} onPick={(k, e) => { setSel({ k, e }); setAct("roll"); }} read={() => read(true)} /> : ready && <Four g={shown!} />}
        </>}
        {tab === "chart" && <Prices symbol={rootOf(b.underlying)} />}
        {tab === "plan" && <div className="dk-fill dk-page"><TradePlan id={id} /></div>}
        {tab === "story" && <div className="dk-fill dk-page"><Story id={id} /></div>}
        {tab === "legs" && <div className="dk-fill"><LegTable legs={b.legs} />{plan?.tws?.order && <><h3>The same order in words, for TWS</h3><pre className="tws">{plan.tws.order}</pre></>}</div>}
      </section>
      <Actions key={id} b={b} act={does} setAct={setAct} cell={good} g={g} plan={plan} stock={stock} refresh={refresh} />
    </>
  );
}

function Four({ g }: { g: TradeGraph }) {
  const be: number[] = []; g.expiry.forEach((y, i) => { if (i && (g.expiry[i - 1] < 0) !== (y < 0)) be.push(g.levels[i - 1] + ((g.levels[i] - g.levels[i - 1]) * -g.expiry[i - 1]) / (y - g.expiry[i - 1])); });
  const t = (l: string, v: string | null, tip: string, c = "") => <div title={tip}><span>{l}</span><b className={`num ${c}`}>{v ?? <Missing why="not priced" />}</b></div>;
  const k = g.greeks;
  return <div className="dk-four">{t("Moves with 1% up", pnl0(k.dollar_delta_1pct), "What a 1% rise makes or loses now", signClass(k.dollar_delta_1pct))}{t("A day passing", pnl0(k.theta), "Theta: what one day makes or costs now", signClass(k.theta))}{t("Volatility up 1", pnl0(k.wvega ?? k.vega), "Vega, weighted for how far off each expiry is", signClass(k.wvega ?? k.vega))}{t("Breaks even at", be.length ? be.slice(0, 2).map((x) => num(x)).join(" and ") : "nowhere", "Prices where it ends at zero at the first expiry")}</div>;
}

const ROWS = 3, COLS = 5;
/** Where to roll: expiries down, strikes across, each with its cash and delta. The arrows move the window over the rest. */
function RollGrid({ b, sel, onPick, reading, err, read, ghost }: { b: Board; sel: { k: number; e: string } | null; onPick: (k: number, e: string) => void; reading: boolean; err: string | null; read: () => void; ghost: boolean }) {
  const short0 = b.legs.find((l) => l.qty < 0), down = short0?.right !== "C", c = b.chain, [at0, setAt] = useState<{ x: number; y: number } | null>(null);
  if (!c || !b.cells.length) return <div className="dk-roll"><p className={err ? "wa" : "muted"}>{err ? `No strikes to show: ${err}` : reading ? "Reading every strike and expiry you could roll to. About 10 seconds." : "No strike or expiry to roll to was found."}</p></div>;
  const ks = [...c.strikes].sort((x, y) => (down ? y - x : x - y)), es = c.expiries.map((x) => x.expiry);
  const near = b.spot != null ? ks.reduce((p, k) => (Math.abs(k - b.spot!) < Math.abs(p - b.spot!) ? k : p), ks[0]) : ks[0], home = { x: ks.indexOf(part(ks, sel?.k ?? near, COLS)[0]), y: es.indexOf(part(es, sel?.e ?? null, ROWS)[0]) };
  const o = at0 ?? home, X = ks.slice(o.x, o.x + COLS), Y = c.expiries.slice(o.y, o.y + ROWS), move = (dx: number, dy: number) => setAt({ x: Math.max(0, Math.min(ks.length - COLS, o.x + dx)), y: Math.max(0, Math.min(es.length - ROWS, o.y + dy)) });
  const stale = c.source !== "tws";
  return (
    <div className="dk-roll">
      <div className="t"><b>Pick where to roll.</b> <span className="muted">{ghost ? "Dashed: the trade you have now." : `Later is down, ${down ? "lower" : "higher"} strikes are right. Green pays you.`}</span><span className="spacer" />{stale && <span className="wa">{c.source === "demo" ? "demo prices" : "Yahoo, 15 min late"}</span>}<button className="link" disabled={reading} onClick={read} title={`Option prices read ${timeET(c.fetched_at) ?? "?"}`}>{reading ? "Reading…" : "Read again"}</button></div>
      <div className="g num" style={{ gridTemplateColumns: `72px repeat(${X.length}, minmax(0, 1fr))` }}>
        <span className="mv"><button onClick={() => move(-COLS + 1, 0)} disabled={o.x <= 0} aria-label={down ? "Higher strikes" : "Lower strikes"} title={down ? "Higher strikes" : "Lower strikes"}>‹</button><button onClick={() => move(COLS - 1, 0)} disabled={o.x + COLS >= ks.length} aria-label={down ? "Lower strikes" : "Higher strikes"} title={down ? "Lower strikes" : "Higher strikes"}>›</button><button onClick={() => move(0, -1)} disabled={o.y <= 0} aria-label="Earlier" title="Earlier">▴</button><button onClick={() => move(0, 1)} disabled={o.y + ROWS >= es.length} aria-label="Later" title="Later">▾</button></span>
        {X.map((k) => <b key={k} className="k">{num(k, k % 1 ? 1 : 0)}{k === short0?.strike && <i title="The strike you are short now"> now</i>}</b>)}
        {Y.map((e) => [<span key={e.expiry} className="e"><b>{short(e.expiry)}</b><i>{e.dte} days</i></span>, ...X.map((k) => {
          const q = at(b.cells, k, e.expiry), on = sel?.k === k && sel.e === e.expiry;
          if (!q?.ok) return <span key={`${k}${e.expiry}`} className="no" title={q?.why ?? "not listed"}>·</span>;
          const f = flags(q), star = b.picks.find((p) => p.strike === k && p.expiry === e.expiry);
          return <button key={`${k}${e.expiry}`} className={on ? "on" : ""} aria-pressed={on} title={[star ? `${star.label}: ${star.why}` : null, tipOf(q), ...q.notes.map((n) => n.text)].filter(Boolean).join("\n")} onClick={() => onPick(k, e.expiry)}><b className={q.cash > 0 ? "up" : "muted"}>{pnl0(q.cash)}</b><i>Δ {num(q.delta == null ? null : Math.abs(q.delta), 2) ?? "?"}{f && <sup className="wa">{f}</sup>}</i></button>;
        })])}
      </div>
    </div>
  );
}

function Actions({ b, act, setAct, cell, g, plan, stock, refresh }: { b: Board; act: Act; setAct: (a: Act) => void; cell: Cell | null; g: Graphs | null; plan: J | null; stock?: { ticker: string; why: string; log: J | null } | null; refresh: () => void }) {
  const { tickets, changed, goNext, next, clearFlags, notes, go } = useToday(), { refreshTick } = useHub(), [skip, setSkip] = useState(false), [err, setErr] = useState<string | null>(null), [sending, setSending] = useState(false);
  const p = plan?.plan, word = p && ACT[p.act] ? ACT[p.act] : { tone: ({ roll: "a", close: "r", hold: "g", look: "n" } as const)[b.advice.action], label: { roll: "Roll", close: "Close", hold: "Hold", look: "Look" }[b.advice.action] };
  const logged: J = plan?.log ?? stock?.log ?? null, was = logged && logged.status !== "open" ? logged : null;
  const t: J | null = tickets.find((x) => x.account === b.account && ((x.closing && !x.standing && x.name === `Close ${b.name}`) || (x.rolling && x.name === rollName(b.name))) && ["new", "confirmed", "staging", "staged"].includes(x.status) && !["cancelled", "dropped", "part_off", "ended"].includes(inTws(x)?.id ?? "")) ?? null;
  const key = plan?.key ?? (stock ? stockKey(stock.ticker) : null);
  const log = (status: "done" | "skipped" | "open", note?: string) => key && postJSON("/api/session/log", { kind: "manage", key, label: plan ? `${word.label} ${b.name}` : `Exit ${stock!.ticker} (stock)`, status, note, ...(plan && { account: b.account }), data: plan ? { act: p.act, pnl: plan.pnl_now, why: p.why } : { why: stock!.why } })
    .then(() => { setErr(null); setSkip(false); if (status !== "open" && plan) clearFlags(plan.key); changed(); if (status !== "open") goNext(); }).catch((e) => setErr(e.message));
  const at7 = (x: TradeGraph | null | undefined) => (x?.status === "ok" ? interp(x.levels, x.expiry, x.spot * 0.93) : null), usd = (v: number | null | undefined, why: string) => (v == null ? <Missing why={why} /> : <span className={signClass(v)}>{pnl0(v)}</span>);
  const no = b.hold.why ?? "not priced", rolls = b.rollable, none = <span className="dim" title="Pick a strike and a date first">·</span>, R = (v: React.ReactNode) => (cell ? v : none);
  const rows: [string, string, React.ReactNode, React.ReactNode, React.ReactNode][] = [
    ["Cash today", "Paid to you, or by you, at the middle of bid and ask", "$0", R(usd(cell?.cash, "no price")), usd(b.close.cash, "a leg has no price")],
    ["If it stays here", "The whole trade's result at its first expiry with the price where it is now", usd(b.hold.flat, no), R(usd(cell?.after_flat, "not priced")), usd(b.close.pnl, "not every leg is priced")],
    ["If it falls 7%", "The same with the price 7% lower", usd(at7(g?.before), no), R(usd(at7(g?.after), "not priced")), usd(b.close.pnl, "not every leg is priced")],
    ["Ends", "Its first expiry", short(b.expiry), R(cell ? short(cell.expiry) : ""), "today"]];
  const col = (a: Act) => (act === a ? "on" : ""), flag = plan ? notes.find((n) => n.kind === "flag" && n.ref === plan.key) : null, must = p ? p.act === "exit" || p.act === "close" : !!stock;
  return (
    <section className="panel dk-act" aria-label="What to do">
      <div className="dk-why"><Pill tone={word.tone}>{word.label}</Pill><b>{p ? cap(String(p.label && p.label !== word.label ? p.label : b.advice.title).replace(`${word.label}: `, "")) : b.advice.title}</b></div>
      <p className="muted dk-say" title={[p?.why, p?.how, b.advice.why, stock?.why].filter(Boolean).join("\n")}>{stock?.why ?? p?.why ?? b.advice.why}{p?.unverified && <span className="wa"> The P&L is not verified: a leg has no bid and ask.</span>}</p>
      {flag && <p className="wa dk-flag">From your phone: “{flag.text || "look at this in the last hour"}” <button className="link" onClick={() => clearFlags(plan!.key)}>Clear</button></p>}
      <Seg label="Hold, roll or close" value={act} onChange={setAct} items={[{ id: "hold", label: "Hold" }, ...(rolls ? [{ id: "roll" as Act, label: "Roll" }] : []), { id: "close", label: "Close" }]} />
      <table className={`dk-cmp num ${rolls ? "" : "two"}`}><tbody>{rows.map(([l, tip, h, r, c]) => <tr key={l}><td title={tip}>{l}</td><td className={col("hold")}>{h}</td>{rolls && <td className={col("roll")}>{r}</td>}<td className={col("close")}>{c}</td></tr>)}</tbody></table>
      {t && !sending ? <Waits t={t} go={go} />
        : act === "roll" ? (cell ? <Going key="roll" kind="roll" b={b} cell={cell} setBusy={setSending} refresh={refresh} /> : <p className="muted dk-mid">Pick a strike and a date under the picture.</p>)
          : act === "close" ? <Going key="close" kind="close" b={b} cell={null} setBusy={setSending} refresh={refresh} />
            : <div className="dk-mid"><PlanLine p={p} b={b} /><Waiting id={b.id} tick={refreshTick} /></div>}
      <div className="dk-foot">
        {err && <p className="dn">{err}</p>}
        {!key ? null : was ? <p className="muted">{was.status === "done" ? "Done" : "Skipped"} at {String(was.ts).slice(11, 16)} New York{was.note ? `: “${was.note}”` : ""} <button className="link" onClick={() => log("open")}>Undo</button></p>
          : <>{act === "hold" && !must && !skip && <button className="go wide" onClick={() => log("done")}>Keep it, looked at today</button>}<Skip label={t ? "Done with this one" : "Skip, with a note"} open={skip && !t} setOpen={(o) => (t && o ? log("done") : setSkip(o))} put={(n) => log("skipped", n)} /></>}
        <p className="note"><button className="link" onClick={() => goWith("model", "trade", { t: b.underlying, base: b.id })} title="Change its legs in the Modeler and see both pictures">Change in the Modeler</button> · {t || act === "hold" ? (next ? <button className="link" onClick={goNext}>Next: {next.label}</button> : "Nothing is left on the list") : "You press Transmit in TWS."}</p>
      </div>
    </section>
  );
}

function PlanLine({ p, b }: { p: J; b: Board }) {
  if (!p) return <div className="dk-rules">{b.stand.checks.filter((c) => c.text !== b.advice.why).slice(0, 6).map((c) => <div key={c.id}><b className={{ fired: "dn", soon: "wa", ok: "up", missing: "muted" }[c.state]}>{{ fired: "✕", soon: "!", ok: "✓", missing: "?" }[c.state]}</b><span>{c.text}</span></div>)}</div>;
  const r = (l: string, v: React.ReactNode) => <div><span className="muted">{l}</span><b className="num">{v}</b></div>;
  return <div className="dk-plan">{r("Target", p.tp != null ? <>{pct(p.tp, true)}{p.lv?.tp != null && ` · ${pnl0(p.lv.tp)}`}</> : "none")}{r(p.stop != null ? "Stop" : "Decide at", p.stop != null ? <>{pct(p.stop, true)}{p.lv?.stop != null && ` · ${pnl0(p.lv.stop)}`}</> : p.decide != null ? pct(p.decide, true) : "none")}{r("Out by", p.time_dte != null ? `${p.time_dte} days left (${p.dte} now)` : `${p.dte} days left now`)}<Tag kind="heuristic" /></div>;
}

/** The order that closes or rolls it, already on its way. */
function Waits({ t, go }: { t: J; go: (at: string) => void }) {
  const w = inTws(t);
  return <div className="dk-mid"><div className="dk-box"><div className="h"><b>{t.status === "new" ? "Made, not sent yet" : t.status !== "staged" ? "Going to TWS…" : w?.id === "filled" ? "Filled" : w?.id === "working" ? "Working in TWS" : "In TWS: press Transmit there"}</b></div><p className="muted">{t.rolling ? "The roll" : "The close"}, ticket #{t.id}. {t.status === "new" ? "Open it to confirm or cancel it." : w?.id === "filled" ? "Record it in ONE after the close." : "The hub follows it in Orders below."}</p></div><button className={t.status === "new" ? "go wide" : "btn wide"} onClick={() => go(ticketAt(t.id))}>Open this order</button></div>;
}

function Going({ kind, b, cell, setBusy, refresh }: { kind: "roll" | "close"; b: Board; cell: Cell | null; setBusy: (x: boolean) => void; refresh: () => void }) {
  const { changed } = useToday(), roll = kind === "roll" && cell ? rollCombo(cell) : null, source = roll ? "stocks" as const : sourceOf(b.underlying);
  const combos = useMemo(() => (roll ? [roll.combo] : closingCombos(b.strategy ?? "", b.legs)), [kind, cell, b.legs, b.strategy]);   // eslint-disable-line react-hooks/exhaustive-deps
  const s = useSend({ combos, symbol: rootOf(b.underlying), account: b.account, source, ...(roll ? { rolling: true, lots0: roll.lots, strategy: b.kind, name: rollName(b.name) } : { closing: true, strategy: b.strategy ?? "close", name: `Close ${b.name}` }) });
  return <><OrderBox s={s} combos={combos} sizes={!!roll && roll.lots > 1} /><Checks s={s} more={roll && cell!.notes.length ? cell!.notes.filter((n) => n.bad).map((n) => ({ id: n.id, label: { earnings: "Earnings", dividend: "Dividend", wide: "Wide market", locks_loss: "Locks a loss", debit: "Pays, not gets" }[n.id], state: "warn" as const, text: n.text })) : []} />
    <Send s={s} symbol={rootOf(b.underlying)} demo={b.demo} onBusy={setBusy} onSent={changed} refresh={refresh} /></>;
}
