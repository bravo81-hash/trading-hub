// Book › Best and worst (24 Dec 2026, I9, an idea from OptionNet Explorer): how high and how low each open trade has been since entry, and how much of its best
// is left. A small line of its P&L, then the whole range against the plan's stop and target.
import { useMemo, useState } from "react";
import { Banner, Info, Missing, Pill } from "../../ui/components";
import { day, pnl0, signClass, timeET } from "../../ui/fmt";
import { Pager, useRows } from "../../ui/pagelist";
import { usePick } from "../../ui/pickbar";
import { goWith } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useGet } from "../market/data";
import type { ExitRow, Exits } from "../risk/trades/exits";
import { finding, gaveBack, rail, sorted, SORTS, SRC, upDays, type Edge, type Range, type RangeRow, type SortId } from "./range";

type Told = { range: Range | null; days: [string, number, number | null, string][]; pnl: number | null; why_none?: string | null };
type Row = RangeRow & { x: ExitRow; days: Told["days"]; why: string | null };
const sh = (d: string) => day(d)?.replace(/^\w+\s/, "") ?? d;
const when = (e: Edge) => (e.src === "now" ? "now" : `${sh(e.date)}${e.at ? `, ${timeET(e.at)}` : ""}`);
const tip = (what: string, e: Edge) => `${what} ${pnl0(e.usd)}, ${when(e)}: ${SRC[e.src]}`;
const HOW = "Since 24 December 2026 the hub notes each trade's highest and lowest P&L every few minutes in the US session, when every option has a live price. The days before are worked out from the daily closes, so a high or low inside such a day can be missing.";

export default function BestWorst() {
  const { account, refreshTick } = useHub();
  const e = useGet("/api/exits", refreshTick), s = useGet("/api/story/open", refreshTick), d = e.data as Exits | null, told = s.data as { trades: Record<string, Told>; why?: string } | null;
  const [by, setBy] = useState<SortId>("back");
  const mine = useMemo<Row[] | null>(() => (d?.status === "ok" && told ? d.trades.filter((r) => account === "All" || r.account === account).map((x) => { const t = told.trades[x.id];
    return { id: x.id, x, pnl: x.pnl, target: x.target, stop: x.stop, range: t?.range ?? null, days: t?.days ?? [], why: t ? t.why_none ?? "no price for any day yet" : "ONE's report has no fills for it yet" }; }) : null), [d, told, account]);
  const pick = usePick(mine, (r) => ({ name: r.x.name, ticker: r.x.underlying, strategy: r.x.strategy ?? r.x.shape, expiries: r.x.expiries ?? [r.x.expiry] }), true);
  const rows = useMemo(() => sorted(pick.rows ?? [], by), [pick.rows, by]), { ref, n, page, setPage } = useRows(rows.length, 46);
  if (!d || !told || !mine) { const err = e.err ?? s.err; return <Banner tone={err ? "r" : "n"} title={err ? "Couldn't load the trades" : d && told ? "No trades to show" : "Loading…"}>{err ?? d?.why ?? told?.why}</Banner>; }
  const known = mine.filter((r) => r.range), was = known.filter((r) => finding(r)?.label.endsWith("Was at target")).length, back = known.reduce((a, r) => a + (gaveBack(r) ?? 0), 0);
  return (
    <div className="pa eo bw fit panel">
      <div className="pa-top">
        <span className="big"><b>{known.some((r) => r.range!.best.src === "model") ? "≈" : ""}{pnl0(-back) ?? "—"}</b> given back from the best of each trade</span>{was > 0 && <span className="big"><b className="wa">{was}</b> {was > 1 ? "were" : "was"} at target before</span>}
        <span className="seg">{SORTS.map((x) => <button key={x.id} className={`chip ${by === x.id ? "on" : ""}`} onClick={() => { setBy(x.id); setPage(0); }}>{x.label}</button>)}</span>
        <span className="spacer" />{pick.bar}<Info text={HOW} />
      </div>
      <div className="pa-h"><span>Trade</span><span>Since entry</span><span className="axis"><b style={{ left: 0, color: "var(--red)" }}>Worst</b><b style={{ right: 0, color: "var(--green)" }}>Best</b></span><span>Now</span></div>
      <div className="pa-rows" ref={ref}>
        {rows.slice(page * n, (page + 1) * n).map((r) => <One key={r.id} r={r} />)}
        {!rows.length && <p className="muted" style={{ padding: 8 }}>{pick.on ? "No trade matches the filter." : "No open trades in this account."}</p>}
      </div>
      <div className="pa-foot"><span><i className="eo-dot" /> P&L now</span><span><i className="bw-k" /> From worst to best</span><span><i className="bw-t" style={{ background: "var(--red)" }} /> Stop</span><span><i className="bw-t" style={{ background: "var(--green)" }} /> Target</span><span>≈ worked out from daily prices</span>
        <span className="spacer" /><Pager total={rows.length} n={n} page={page} setPage={setPage} /></div>
    </div>
  );
}

function One({ r }: { r: Row }) {
  const x = r.range, at = rail(r), f = finding(r), back = gaveBack(r), pc = (v: number) => `${100 * at!(v)}%`;
  const end = (e: Edge, what: string, cls: string) => <span className={`num end ${cls}`} title={tip(what, e)}>{e.src === "model" && <i>≈</i>}{pnl0(e.usd)}<i className="d">{e.src === "now" ? "now" : sh(e.date)}</i></span>;
  return (
    <div className="pa-row">
      <button className="who" onClick={() => goWith("risk", "manage", { id: r.id, v: "story" })} title={`${r.x.name} (${r.x.account})\nClick for its whole story`}><b>{r.x.underlying}</b><span className="nm">{r.x.name}</span></button>
      <Spark days={r.days} range={x} target={r.target} />
      <span className="eo-rail">{x && at ? <>{end(x.worst, "Worst", signClass(x.worst.usd))}
        <span className="track"><i className="zero" style={{ left: pc(0) }} title="Breakeven" /><i className="bw-run l" style={{ left: pc(Math.min(0, x.worst.usd)), width: `${100 * (at(Math.min(0, x.best.usd)) - at(Math.min(0, x.worst.usd)))}%` }} /><i className="bw-run g" style={{ left: pc(Math.max(0, x.worst.usd)), width: `${100 * (at(Math.max(0, x.best.usd)) - at(Math.max(0, x.worst.usd)))}%` }} />
          {r.stop != null && <i className="tick" style={{ left: pc(r.stop), background: "var(--red)" }} title={`Stop ${pnl0(r.stop)}`} />}{r.target != null && <i className="tick" style={{ left: pc(r.target), background: "var(--green)" }} title={`Target ${pnl0(r.target)}`} />}
          {r.pnl != null && <i className="eo-dot" style={{ left: pc(r.pnl) }} title={`Now ${pnl0(r.pnl)}`} />}</span>
        {end(x.best, "Best", `r ${signClass(x.best.usd)}`)}</> : <Missing why={r.why ?? "no price yet"} />}</span>
      <span className="eo-w"><b className={`num ${signClass(r.pnl)}`}>{pnl0(r.pnl) ?? <Missing why={r.x.why_no_pnl ?? "not priced"} />}</b>
        {f ? <span title={f.tip}><Pill tone={f.tone}>{f.label}</Pill></span> : <span className="muted clip1">{x ? upDays(x) : ""}</span>}{back != null && back >= 25 && <span className="muted num bw-b" title="Its best less what it stands at now">{pnl0(-back)} off best</span>}</span>
    </div>
  );
}

const W = 200, H = 34;
/** Its P&L at each close since entry, green over zero and red under it, with the best and the worst marked. */
function Spark({ days, range, target }: { days: Told["days"]; range: Range | null; target: number | null }) {
  const pts = days.filter((d): d is [string, number, number, string] => d[2] != null);
  if (pts.length < 2 || !range) return <span className="muted bw-s">{range ? "opened today" : ""}</span>;
  const hi = Math.max(range.best.usd, 0), lo = Math.min(range.worst.usd, 0), t0 = Date.parse(pts[0][0]), t1 = Date.parse(pts[pts.length - 1][0]);
  const X = (d: string) => 4 + ((Date.parse(d) - t0) / (t1 - t0 || 1)) * (W - 8), Y = (v: number) => 4 + ((hi - v) / (hi - lo || 1)) * (H - 8), z = Y(0), id = `bw${Math.round(t0 / 1e7)}${Math.round(hi)}${Math.round(lo)}`.replace(/\W/g, "_");
  const line = pts.map((p) => `${X(p[0]).toFixed(1)},${Y(p[2]).toFixed(1)}`).join(" "), area = `${X(pts[0][0])},${z} ${line} ${X(pts[pts.length - 1][0])},${z}`;
  return (
    <svg className="bw-s" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label="Profit and loss since entry">
      <clipPath id={`${id}u`}><rect width={W} height={z} /></clipPath><clipPath id={`${id}d`}><rect y={z} width={W} height={H - z} /></clipPath>
      <polygon points={area} fill="var(--green)" opacity=".3" clipPath={`url(#${id}u)`} /><polygon points={area} fill="var(--red)" opacity=".3" clipPath={`url(#${id}d)`} />
      <line x1="0" x2={W} y1={z} y2={z} stroke="var(--line)" />{target != null && target > 0 && target <= hi && <line x1="0" x2={W} y1={Y(target)} y2={Y(target)} stroke="var(--green)" strokeDasharray="3 3" />}
      <polyline points={line} fill="none" stroke="var(--text)" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
      {[range.best, range.worst].map((e, i) => <circle key={i} cx={Math.min(W - 4, Math.max(4, X(e.date)))} cy={Y(e.usd)} r="3" fill={`var(${i ? "--red" : "--green"})`}><title>{tip(i ? "Worst" : "Best", e)}</title></circle>)}
    </svg>
  );
}
