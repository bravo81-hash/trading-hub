// Find, Index board (C32 step 3): the best SPX and RUT trade of every strategy side by side, each with its picture, its rules and its one way on.
// It took the place of the table of structures as the first look; the table is one click away (Every structure).
import { useId, useMemo } from "react";
import { useHub } from "../shell/context";
import { useRows } from "../ui/pagelist";
import { Missing, Pill } from "../ui/components";
import { num } from "../ui/fmt";
import { useGet, type J } from "../tabs/market/data";
import type { TradeGraph } from "../tabs/risk/trades/data";
import { acctQ } from "../tabs/today/keys";
import { go } from "./bookBits";
import { short } from "./bits";
import { cardName, gateRows, sketch } from "./findLogic";
import { ideaAt } from "./Ranked";

const STATE: Record<string, { tone: "g" | "a" | "r" | "n"; word: string }> = { pass: { tone: "g", word: "Open" }, wait: { tone: "a", word: "Wait" }, fail: { tone: "r", word: "Fails" }, watch: { tone: "n", word: "Watch only" }, none: { tone: "n", word: "None" } };
const exp = (e: string) => (/^\d{8}$/.test(e) ? short(`${e.slice(0, 4)}-${e.slice(4, 6)}-${e.slice(6)}`) : e.replace(/ \d\d\b/g, ""));

export default function IndexBoard() {
  const { account, shell } = useHub(), q = useGet(`/api/session/enter${acctQ(account)}`), cards: J[] = q.data?.cards ?? [], paused = (shell?.paused ?? []).includes("cal");
  if (!q.data) return <div className="fd-board fit"><section className="panel"><p className="muted">{q.err ? <><Missing why={q.err} /> {q.err}</> : "Scoring every structure…"}</p></section></div>;
  return (
    <div className="fd-ix fit">
      <p className={`fd-top ${q.data.verdict?.tone === "r" ? "dn" : q.data.verdict?.tone === "a" ? "wa" : "muted"}`}><b>{q.data.verdict?.label}</b> <span className="muted">{q.data.verdict?.why}</span>{paused && <button className="link" onClick={() => go("index/cal")} title="They lost money in your own trades, so you paused them. Set-up turns them back on.">Calendars are paused</button>}</p>
      <div className="fd-board" style={{ gridTemplateColumns: `repeat(${Math.max(1, cards.length)}, minmax(0, 1fr))` }}>{cards.map((c) => <Card key={c.id} c={c} />)}</div>
    </div>
  );
}

function Card({ c }: { c: J }) {
  const r: J | null = c.row ?? null, w = STATE[c.state] ?? STATE.none, sym = r?.sym ?? String(c.label).match(/\b(SPX|RUT)\b/)?.[1], gates = useMemo(() => gateRows(r?.gates ?? []), [r]), list = useRows(gates.length, 31), cut = gates.length > list.n ? list.n - 1 : gates.length;
  return (
    <section className="panel" aria-label={c.label}>
      <div className="h"><h3><b>{sym}</b> {cardName(c)}</h3><Pill tone={w.tone}>{w.word}</Pill></div>
      <span className="muted clip1" title={r?.strikes}>{r ? `${exp(r.expiry)} · ${r.dte} days · ${r.strikes}` : "No candidate"}</span>
      <p className="dk-say" title={c.why}>{c.why}</p>
      {r ? <Sketch id={r.id} /> : <div className="fd-pic" />}
      {r && <div className="fd-cash num"><span>{r.cost == null ? <Missing why="a leg has no price" /> : `${r.cost < 0 ? "You get" : "You pay"} $${num(Math.abs(r.cost))}`}</span><span className="muted">risks {r.max_loss != null ? `$${num(Math.abs(r.max_loss))}` : <Missing why="no worst case" />}</span></div>}
      <div className="fd-gates" ref={list.ref}>
        {gates.slice(0, cut).map((g) => <div key={g.name} title={g.tip}><b className={g.tone}>{g.mark}</b><span className="clip1">{g.name}</span><em className="num clip1">{g.value}</em></div>)}
        {cut < gates.length && <div className="muted"><b /><span>and {gates.length - cut} more</span></div>}
      </div>
      <button className={c.state === "pass" ? "go wide" : "btn wide"} disabled={!r} onClick={() => go(ideaAt(`c:${c.id}`))}>{!r ? "Nothing to open" : c.state === "watch" ? "Only to look at" : "Look at it"}</button>
    </section>
  );
}

function Sketch({ id }: { id: string }) {
  const q = useGet(`/api/index/board/graph?id=${encodeURIComponent(id)}`), g = q.data as TradeGraph | null, k = useId();
  const p = useMemo(() => (g?.status === "ok" ? sketch(g.levels, g.expiry, g.today, g.spot, g.view ?? null, 240, 160) : null), [g]);
  if (!p) return <div className="fd-pic"><p className="muted">{q.err ?? (g ? g.why ?? "No picture" : "Drawing…")}</p></div>;
  return (
    <svg className="fd-pic" viewBox="0 0 240 160" preserveAspectRatio="none" role="img" aria-label="Its result at expiry (amber) and today (white), by price">
      <clipPath id={`${k}u`}><rect x="0" y="0" width="240" height={p.zero} /></clipPath><clipPath id={`${k}d`}><rect x="0" y={p.zero} width="240" height={160 - p.zero} /></clipPath>
      <path className="up" d={p.up} clipPath={`url(#${k}u)`} /><path className="dn" d={p.up} clipPath={`url(#${k}d)`} />
      <line x1="0" x2="240" y1={p.zero} y2={p.zero} className="z" />{p.at != null && <line x1={p.at} x2={p.at} y1="0" y2="160" className="s" />}
      <path d={p.exp} className="e" />{p.now && <path d={p.now} className="n" />}
    </svg>
  );
}
