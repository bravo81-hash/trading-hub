// Find on the phone in the new layout (C34): every new trade the hub sees in one list, what passes on top, and one page per idea with its picture
// and its reasons. The other pages are the ones the phone already had. View only: orders are made at the hub.
import { useState } from "react";
import { day, money, num, pnl0 } from "../../ui/fmt";
import { emptyText } from "../asof";
import { Chart, css } from "../chart";
import type { J } from "../data";
import { DipDetail } from "../Dips";
import { arr, isNum } from "../h";
import { FlagLink, IdeasPage, IndexChart, type IdeasProps } from "../Ideas";
import { ideaPrice } from "../../tabs/stocks/built";
import { Card, IdeaPrice, MISSING, Stat } from "../ui";
import { List } from "./Desk";
import { findAddress, findGroups, findOf, FINDS, phoneIdeas, scanOld } from "./finds";
import type { Idea } from "../../desk/findLogic";

const list = (x: unknown): string[] => (Array.isArray(x) ? x.map(String) : x ? [String(x)] : []);

function Top({ x, right }: { x: Idea; right?: string | null }) {
  return <header><div><h2><b>{x.name}</b> {x.rest}</h2><span className={`tg ${x.tag.tone}`}>{x.tag.text}</span></div>{right && <div className="r"><b className="num">{right}</b></div>}</header>;
}

function IndexPage({ x, c, p }: { x: Idea; c: J; p: IdeasProps }) {
  return (
    <div className="pd-trade"><Top x={x} right={c.size} />
      <p className="pf-why">{c.why}</p>{c.warn && c.warn !== c.why && <p className={`pf-why ${c.warn_tone === "r" ? "dn" : "am"}`}>{c.warn}</p>}
      <div className="pf-legs num">{c.what ?? MISSING}</div>
      <IndexChart d={p.d} />
      <div className="rowx"><span className="dim tiny">{isNum(c.score) ? `Score ${c.score}. ` : ""}{p.d.index?.model ? "Model prices, not live quotes. " : ""}{x.name === "SPX" ? "" : "The chart is SPX."}</span><FlagLink id={c.label} onNote={p.onNote} flagged={p.flagged} /></div>
    </div>);
}

function StockPage({ x, r, p }: { x: Idea; r: J; p: IdeasProps }) {
  const b = r.best ?? null, ys = arr(r.signal?.spark).filter(isNum) as unknown as number[], lo = Math.min(...ys), hi = Math.max(...ys), pad = (hi - lo) * 0.6, old = scanOld(p.d);
  const marks = ([["20-day", r.ma20, "--teal"], ["50-day", r.ma50, "--violet"], ["200-day", r.ma200, "--amber"], ["Support", r.support, "--green"]] as [string, unknown, string][]).filter(([, v]) => isNum(v) && (v as number) > lo - pad && (v as number) < hi + pad) as [string, number, string][];
  const why = r.verdict === "Skip" ? list(r.skip_why) : list(r.verdict_why);
  return (
    <div className="pd-trade"><Top x={x} right={ideaPrice(r, Date.now()).px} />
      {old && <p className="pf-why am">The scan is too old: {old}</p>}
      <p className="pf-why">{why.length ? why.join("; ") : r.signal?.setup ?? r.state ?? ""}</p>
      {b && arr(b.marks).filter((m) => m.tone === "a").slice(0, 2).map((m) => <p key={m.text} className="pf-why am">{m.text}</p>)}
      <p className="pf-legs">Price <IdeaPrice r={r} bare /></p>
      {ys.length > 1 ? <div className="pd-pic"><Chart option={{
        animation: false, grid: { left: 44, right: 62, top: 10, bottom: 10 }, tooltip: { show: false }, xAxis: { type: "category", data: ys.map((_, i) => i), axisLabel: { show: false }, axisTick: { show: false } },
        yAxis: { type: "value", scale: true, min: Math.min(lo, ...marks.map((m) => m[1])), max: Math.max(hi, ...marks.map((m) => m[1])), axisLabel: { formatter: (v: number) => num(v, v < 100 ? 1 : 0) } },
        series: [{ type: "line", data: ys, lineStyle: { color: css("--blue") }, markLine: { symbol: "none", silent: true, data: marks.map(([name, v, color]) => ({ yAxis: v, name, lineStyle: { color: css(color), type: "dashed" }, label: { formatter: name, color: css(color), fontSize: 11, position: "end" } })) } }],
      }} /></div> : <div className="pempty">No price chart in the copy.</div>}
      {b?.name && <div className="pf-legs num">{b.summary ?? b.name}</div>}
      {b?.name && <div className="stats4"><Stat k={b.kind === "credit" ? "You get" : "You pay"} v={isNum(b.net_mid) ? money(100 * Math.abs(b.net_mid)) : null} sub="a lot, at the mid" /><Stat k="Most lost" v={isNum(b.max_loss) ? pnl0(-100 * Math.abs(b.max_loss)) : null} cls="dn" />
        <Stat k="Most won" v={isNum(b.max_profit) ? pnl0(100 * b.max_profit) : "No cap"} cls="up" /><Stat k="Ends" v={day(b.expiry)?.replace(/^\w{3}\s/, "") ?? null} sub={b.dte != null ? `${b.dte} days` : undefined} /></div>}
      <ul className="pf-list">{list(r.reasons).map((t) => <li key={t}>{t}</li>)}</ul>
      <div className="rowx">{ys.length > 1 && <span className="dim tiny">Its last {ys.length} closes.</span>}<button className="plink" onClick={() => p.onNote(r.ticker, "watch")}>+ watch</button><FlagLink id={r.ticker} onNote={p.onNote} flagged={p.flagged} /></div>
    </div>);
}

function Ranked(p: IdeasProps & { old: boolean; now: number }) {
  const { d, wide } = p, [sel, setSel] = useState<string | null>(null), ideas = phoneIdeas(d, p.old, p.now), gs = findGroups(ideas), first = gs[0]?.rows[0]?.id ?? null;
  const id = sel && ideas.some((x) => x.id === sel) ? sel : wide ? first : null, x = ideas.find((y) => y.id === id), key = id?.slice(2);
  const none = (["decision", "stocks/ideas", "stocks/bounce?live=false"] as const).map((v) => emptyText(d, v, "")).find(Boolean) || "The hub's copy has no new trade in it.";
  const dip = x?.src === "Dips" ? arr(d.dips?.rows).find((r) => r.ticker === key) : null, card = x?.src === "Index" ? arr(d.decision?.cards).find((c) => String(c.id) === key) : null, stock = x?.src === "Stocks" ? arr(d.stocks?.ideas).find((r) => r.ticker === key) : null;
  const page = x && (card ? <IndexPage key={id} x={x} c={card} p={p} /> : stock ? <StockPage key={id} x={x} r={stock} p={p} /> : dip ? <Card key={id} title={`${dip.ticker} dip`} grow><DipDetail r={dip} /></Card> : null);
  const left = <div className="pd-left"><List gs={gs} sel={wide ? id : null} onPick={(l) => setSel(l.id)} empty={none} /></div>;
  if (wide) return <div className="pd wide pf-two">{left}<div className="pd-right">{page ?? <div className="pempty">Pick an idea on the left.</div>}</div></div>;
  return page ? <div className="pd one-col"><button className="pd-back" onClick={() => setSel(null)}>‹ Back to the list</button>{page}</div> : left;
}

export function Find(p: IdeasProps & { old: boolean; now: number }) {
  const [at, setAt] = useState(() => findAddress(localStorage.getItem("hubPhone.sub.ideas"))), cur = findOf(at);
  const go = (x: string) => { localStorage.setItem("hubPhone.sub.ideas", x); setAt(x); window.dispatchEvent(new Event("hubphone:sub")); };
  return (
    <div className="pd pb">
      <nav className="pd-switch three" role="tablist">{FINDS.map((x) => <button key={x.at} role="tab" aria-selected={x === cur} className={x === cur ? "on" : ""} onClick={() => go(x.at)}>{x.label}</button>)}</nav>
      {cur.more.length > 0 && <div className="pb-more">{[{ at: cur.at, label: "All" }, ...cur.more].map((m) => <button key={m.at} className={m.at === at ? "on" : ""} onClick={() => go(m.at)}>{m.label}</button>)}</div>}
      {at === "ranked" ? <div className="pf-fill"><Ranked {...p} /></div> : <IdeasPage at={at} {...p} />}
    </div>);
}
