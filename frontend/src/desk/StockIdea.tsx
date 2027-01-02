// One stock idea in Find (C32 step 3): the structure the scan built, its picture, why, its plan, and the same order box as every other trade.
import { useMemo, useState } from "react";
import { useHub } from "../shell/context";
import { FillLine } from "../ui/fill";
import { crossings, priceText } from "../ui/riskDraw";
import { day, num, pct, pnl0, signClass } from "../ui/fmt";
import { Missing, Pill, Tag } from "../ui/components";
import { useSend } from "../tabs/index/send";
import type { CheckLine } from "../tabs/index/stage";
import { useGet, type J } from "../tabs/market/data";
import { TicketPlan } from "../tabs/plan/Draft";
import type { TradeGraph } from "../tabs/risk/trades/data";
import { useToday } from "../tabs/today/ctx";
import { IdeaPx } from "../tabs/stocks/IdeaPx";
import { onStage, ticketAt } from "../tabs/today/list";
import { Head, LegTable, Prices, short, Tabs } from "./bits";
import { interp } from "./logic";
import { Checks, Made, OrderBox, PickAccount, Send } from "./Order";
import { TradePic } from "./Payoff";

type Tab = "pic" | "why" | "chart" | "plan" | "legs";
const exp8 = (e: string) => String(e ?? "").replace(/-/g, "").slice(0, 8);
const WORD: Record<string, { tone: "g" | "a" | "b" | "n"; word: string; say: string }> = { Take: { tone: "g", word: "Passes", say: "Passes every rule" }, Watch: { tone: "a", word: "Look first", say: "One thing to weigh" }, Held: { tone: "b", word: "You hold it", say: "You have this stock already" }, Skip: { tone: "n", word: "No trade", say: "No structure passed" } };

export function StockIdea({ r, demo, old }: { r: J | undefined; demo: boolean; /** Why the scan is too old to trust, or null. */ old: string | null }) {
  const [i, setI] = useState(0);
  if (!r) return <section className="panel dk-pic wide"><p className="muted">This stock isn't in the last scan any more.</p></section>;
  const cards: J[] = [r.best, ...(r.alts ?? [])].filter(Boolean), c = cards[i];
  if (!c?.legs?.length) return (
    <>
      <section className="panel dk-pic"><Head label={r.ticker} sub={<Sub r={r} />} right={<span />} /><Prices symbol={r.ticker} /></section>
      <section className="panel dk-act"><div className="dk-why"><Pill tone="n">No trade</Pill></div><p className="dk-say">{r.skip_why ?? "No structure passed the checks."}</p><Reasons r={r} /><Foot t={r.ticker} /></section>
    </>);
  return <One key={i} r={r} c={c} i={i} cards={cards} pick={setI} demo={demo} old={old} />;
}

const Sub = ({ r }: { r: J }) => <><IdeaPx r={r} /> · {r.state ?? "no chart state"}{r.signal?.setup && r.signal.setup !== "No setup" ? ` · ${r.signal.setup}` : ""}</>;
const Reasons = ({ r }: { r: J }) => <div className="dk-rules fd-why">{(r.reasons ?? []).map((x: string) => <div key={x}><b className="muted">•</b><span>{x}</span></div>)}</div>;
const Foot = ({ t, card }: { t: string; card?: string }) => <div className="dk-foot"><a className="dk-a note" href={`#stocks/ticker?t=${encodeURIComponent(t)}${card ? `&s=${encodeURIComponent(card)}` : ""}`}>Everything on {t}, and every structure built</a></div>;

function One({ r, c, i, cards, pick, demo, old }: { r: J; c: J; i: number; cards: J[]; pick: (i: number) => void; demo: boolean; old: string | null }) {
  const { account: acct, shell } = useHub(), { tickets, go, changed } = useToday(), account = acct === "All" ? null : acct, first = (shell?.accounts ?? []).find((a) => a !== "All") ?? "";
  const [tab, setTab] = useState<Tab>("pic"), [sending, setSending] = useState(false), t: string = r.ticker;
  const legs = useMemo(() => c.legs.map((l: J) => ({ qty: l.qty, right: l.right, strike: l.strike, expiry: exp8(l.expiry), mid: l.mid ?? null })), [c.legs]), combos = useMemo(() => [{ name: c.name, legs }], [c.name, legs]);
  const strikes = legs.map((l: J) => `${l.qty > 0 ? "+" : "−"}${Math.abs(l.qty)} ${l.strike}${l.right}`).join(" / "), name = `${c.name} ${t} ${strikes} ${legs[0].expiry}`, max = c.max_loss > 0 ? 100 * c.max_loss : null, strategy = c.key ?? c.kind ?? "stocks";
  const s = useSend({ combos, symbol: t, account: acct, strategy, source: "stocks", name, maxLoss: max }), lots = s.lots;
  const q = useGet(`/api/stocks/ideas/graph?ticker=${encodeURIComponent(t)}&i=${i}`), g = q.data as TradeGraph | null, ready = g?.status === "ok" && !!g.steps?.length;
  const falls = ready ? interp(g!.levels, g!.expiry, g!.spot * 0.93) : null, take = r.verdict === "Take", w = take && old ? { tone: "a" as const, word: "Old scan", say: "It passed when it was scanned" } : WORD[r.verdict] ?? WORD.Skip, why: string[] = [...(old ? [`The scan is too old: ${old}`] : []), ...(r.verdict_why ?? [])], tk: J | null = account ? tickets.find((x) => !x.closing && !x.rolling && x.account === account && x.name === name && onStage(x)) ?? null : null;
  const marks: J[] = c.marks ?? [], red = marks.some((m) => m.tone === "r");
  const barred = account === "SMSF" && c.smsf === "Blocked", cash = account ? c.cash?.[account] : null;
  const more: CheckLine[] = [{ id: "liq", label: "Bid and ask", state: c.liquidity === "PASS" ? "ok" : "warn", text: c.liquidity === "PASS" ? "close together" : c.liquidity_note ?? c.liquidity ?? "not known" },
    { id: "earn", label: "Earnings", state: c.earnings_span || c.earnings_short ? "warn" : c.earnings ? "ok" : "info", text: c.earnings ? `${day(String(c.earnings).slice(0, 10)) ?? c.earnings}${c.earnings_span || c.earnings_short ? ", inside the trade" : ""}` : "no date known" },
    ...(cash?.text ? [{ id: "cash", label: "Cash behind it", state: cash.level === "short" ? "warn" as const : "ok" as const, text: cash.text }] : [])];
  const tile = (l: string, v: string | null, miss: string, tip: string, cls = "") => <div title={tip}><span>{l}</span><b className={`num ${cls}`}>{v ?? <Missing why={miss} />}</b></div>, last = c.legs.map((l: J) => String(l.expiry)).sort()[0];
  return (
    <>
      <section className="panel dk-pic" aria-label={`${t} ${c.name}`}>
        <Head label={`${t} ${c.name}`} sub={<Sub r={r} />} right={<div className="r"><b className="num">{c.rr != null ? `${num(c.rr, 1)} to 1` : "—"}</b><span className="muted">most won for most lost</span></div>} />
        <Tabs value={tab} onChange={setTab} items={[{ id: "pic", label: "Picture" }, { id: "why", label: "Why" }, { id: "chart", label: "Price chart" }, { id: "plan", label: "Plan" }, { id: "legs", label: "Legs" }]} />
        {tab === "pic" && (ready ? <><TradePic g={g!} name={`${t} ${c.name}`} /><FillLine f={c.nat} midMaxLoss={max} /></> : <p className={`dk-fill ${q.err ? "wa" : "muted"}`}>{q.err ?? (g ? g.why : "Drawing the trade…")}</p>)}
        {tab === "pic" && <div className="dk-four">{tile("Breaks even at", ready ? crossings(g!.levels, g!.expiry).map(priceText).join(" and ") || "nowhere" : null, "not priced", "At its first expiry, as on the graph")}{tile("A day passing", pnl0(c.greeks?.theta), "not priced", "Theta for one lot", signClass(c.greeks?.theta))}{tile("Per 1% up", c.greeks?.delta != null && (r.spot ?? r.close) ? pnl0((c.greeks.delta * (r.spot ?? r.close)) / 100) : null, "not priced", "What one lot gains when the stock rises 1%", signClass(c.greeks?.delta))}{tile("Volatility", r.iv?.pctile != null ? `${num(r.iv.pctile, 0)} of 100` : r.iv?.ratio != null ? `${num(r.iv.ratio, 2)}× usual` : null, r.iv?.pct_why ?? "no option volatility", r.iv?.pctile != null ? "Where it stands in the past year: 0 is cheapest" : "Option volatility against how much the stock really moved. Its place in the past year isn't known yet")}</div>}
        {tab === "why" && <div className="dk-fill dk-page"><Reasons r={r} />{(c.rules ?? []).length > 0 && <div className="dk-rules"><h3>Getting out</h3>{c.rules.map((x: string) => <div key={x}><b className="muted">•</b><span>{x}</span></div>)}</div>}{(c.notes ?? []).length > 0 && <div className="dk-rules muted"><h3>Notes</h3>{c.notes.map((x: string) => <div key={x}><b>•</b><span>{x}</span></div>)}</div>}<p className="note">Chart states and verdicts are rules of thumb <Tag kind="heuristic" /></p></div>}
        {tab === "chart" && <Prices symbol={t} />}
        {tab === "plan" && <div className="dk-fill dk-page"><TicketPlan body={{ source: "stocks", symbol: t, account: account ?? first, strategy, quantity: lots, max_loss: max, combos }} own={s.plan.own} why={s.plan.why} put={(own, y) => s.setPlan({ own, why: y })} open setOpen={(o) => { if (!o) setTab("pic"); }} /></div>}
        {tab === "legs" && <div className="dk-fill"><LegTable legs={c.legs} /><FillLine f={c.nat} midMaxLoss={max} /></div>}
      </section>
      <section className="panel dk-act" aria-label="The order">
        <div className="dk-why"><Pill tone={w.tone}>{w.word}</Pill><b>{w.say}</b></div>
        <p className={`dk-say ${red ? "dn" : why.length ? "wa" : "muted"}`} title={why.join("\n")}>{why.length ? why.join("; ") : `${r.state ?? "The chart"}: ${c.name.toLowerCase()} suits it best.`}</p>
        {marks.filter((m) => m.tone === "a").slice(0, 2).map((m) => <p key={m.text} className="wa dk-flag" title={m.basis === "missing" ? "Not known" : `${m.basis[0].toUpperCase()}${m.basis.slice(1)}`}>{m.text}</p>)}
        {cards.length > 1 && <div className="dk-which">{cards.map((x, k) => <button key={k} className={`chip ${k === i ? "on" : ""}`} title={x.summary} onClick={() => pick(k)}>{x.name}</button>)}</div>}
        <div className="dk-four two">{tile("Best", c.max_profit != null ? pnl0(100 * c.max_profit * lots) : null, "it has no cap", "The most it makes at its first expiry", "up")}{tile("Falls 7%", falls != null ? pnl0(falls * lots) : null, "not priced", "Its result at expiry with the stock 7% lower", signClass(falls))}{tile("Ties up", max != null ? `$${num(max * lots)}` : null, "no worst case", "The most it can lose, about what it holds back")}{tile("Ends", short(last), "no expiry", `${c.dte} days. The Plan tab says when to be out`)}</div>
        {!account ? <PickAccount /> : tk && !sending ? <Made t={tk} account={account} open={() => go(ticketAt(tk.id))} />
          : barred ? <p className="dn">Not allowed in SMSF: {c.smsf_note ?? "blocked"}</p>
            : <><OrderBox s={s} combos={combos} sizes /><Checks s={s} more={more} /><Send s={s} symbol={t} against={take && !old ? null : why.join("; ") || w.say} demo={demo} onBusy={setSending} onSent={changed} /></>}
        <Foot t={t} card={c.key} />
      </section>
    </>
  );
}
