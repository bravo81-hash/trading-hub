// Market on the phone in the new layout (C35): the PC's wall of eight tiles, by the same rules (desk/marketLogic.ts), from the hub's copy. A tile opens
// its picture and what it says; the pages the phone already had stand behind the tile they belong to.
import { useMemo, useState } from "react";
import { dm, points, tiles, type Pic, type Src, type Tile, type TileId } from "../../desk/marketLogic";
import { num } from "../../ui/fmt";
import { emptyText } from "../asof";
import { Chart, css } from "../chart";
import type { J } from "../data";
import { arr } from "../h";
import { MarketPage, MARKETS, type MarketSub } from "../Market";
import { Chip, MISSING } from "../ui";

const COLOR = ["--text", "--blue", "--amber"], CLS = { g: "up", a: "am", r: "dn", n: "" };
const VIEW: Record<TileId, string> = { spy: "market/regime", vol: "market/term", breadth: "market/breadth", em: "market/expected", sectors: "market/sectors", cross: "market/cross-asset", events: "desk/heads", watch: "market/watchlist" };
const MORE: Partial<Record<TileId, { at: MarketSub; label: string }[]>> = { spy: [{ at: "regime", label: "Regime and warnings" }], vol: [{ at: "vol", label: "Curve and gates" }, { at: "skew", label: "By strike" }], breadth: [{ at: "breadth", label: "All of breadth" }], em: [{ at: "moves", label: "Every name, and futures" }], sectors: [{ at: "regime", label: "Sector scores" }], cross: [{ at: "breadth", label: "Every pair" }] };
const HOME: Record<MarketSub, TileId | null> = { regime: "spy", vol: "vol", skew: "vol", breadth: "breadth", moves: "em", falling: null, funds: null };

export function wallOf(d: J, now: number): Tile[] {
  const m = d.market ?? {}, w = d.wall ?? {}, v = d.decision?.vol ?? {}, spy = arr(w.spy) as unknown as (string | number | null)[][], col = (i: number) => spy.map((r) => [r[0], r[i]]);
  const src: Src = { regime: m.regime, big: m.big_move?.signals ? m.big_move : undefined, asof: m.asof, size: m.readiness?.size ?? d.decision?.readiness?.size, spyLines: spy.length ? ["SPY", "50-day", "200-day"].map((name, i) => ({ name, pts: points(col(i + 1)) })) : [], term: m.term, gates: { ...v, limits: d.decision?.gates?.limits },
    breadth: d.breadth, expected: m.expected, expectedDay: m.expected_ts ? String(m.expected_ts).slice(0, 10) : null, sectors: w.sectors, cross: d.cross, heads: d.heads?.score ? d.heads : undefined, watch: w.watch, macro: arr(w.macro).length ? w.macro : undefined,
    why: Object.fromEntries((Object.keys(VIEW) as TileId[]).map((id) => [id, typeof d.missing?.[VIEW[id]] === "string" ? emptyText(d, VIEW[id], "") : null])) };
  return tiles(src, now);
}

function Mini({ p }: { p: Pic | null }) {
  if (!p) return <span className="pk-pic" />;
  if (p.kind === "line") {
    const v = p.lines.flatMap((l) => l.pts.map((x) => x[1])).filter((x): x is number => x != null), lo = Math.min(...v), hi = Math.max(...v);
    const path = (pts: [string, number | null][]) => { let pen = "M"; return pts.map(([, y], i) => { if (y == null) { pen = "M"; return ""; } const s = `${pen}${((200 * i) / Math.max(1, pts.length - 1)).toFixed(1)},${(3 + (54 * (hi - y)) / (hi - lo || 1)).toFixed(1)}`; pen = "L"; return s; }).join(" "); };
    return <svg className="pk-pic" viewBox="0 0 200 60" preserveAspectRatio="none" aria-hidden="true">{p.lines.map((l, i) => <path key={l.name} d={path(l.pts)} style={{ stroke: `var(${COLOR[i]})`, strokeWidth: i ? 1 : 1.8 }} />).reverse()}</svg>;
  }
  if (p.kind === "list") return <span className="pk-pic pk-rows">{p.rows.slice(0, 3).map((r, i) => <span key={i}><b className={`one ${CLS[r.tone]}`}>{r.a}</b></span>)}</span>;
  const m = Math.max(...p.rows.map((r) => Math.abs(r.v)), 1e-9), rows = p.rows.length > 4 && p.rows.some((r) => r.v < 0) ? [...p.rows.slice(0, 2), ...p.rows.slice(-2)] : p.rows.slice(0, 4);
  return <span className="pk-pic pk-rows num">{rows.map((r) => <span key={r.name} className="bar"><b className="one">{r.name}</b><i><i className={r.v < 0 ? "dn" : ""} style={{ width: `${(100 * Math.abs(r.v)) / m}%` }} /></i></span>)}</span>;
}

function Big({ p }: { p: Pic }) {
  const option = useMemo(() => {
    if (p.kind === "line") { const days = p.lines[0].pts.map((x) => x[0]); return { grid: { left: 42, right: 8, top: 24, bottom: 20 }, tooltip: { trigger: "axis" }, legend: { top: 0, right: 0, itemWidth: 12, textStyle: { fontSize: 11 } }, xAxis: { type: "category", data: days.map(dm) }, yAxis: { type: "value", scale: true },
      series: p.lines.map((l, i) => { const m = new Map(l.pts); return { name: l.name, type: "line", data: days.map((d) => m.get(d) ?? null), lineStyle: { color: css(COLOR[i]), width: i ? 1.2 : 1.8 }, itemStyle: { color: css(COLOR[i]) } }; }) }; }
    const rs = p.kind === "bars" ? [...p.rows].reverse() : [], neg = rs.some((r) => r.v < 0);
    return { grid: { left: 6, right: 50, top: 4, bottom: 18, containLabel: true }, tooltip: { show: false }, xAxis: { type: "value", boundaryGap: neg ? ["22%", 0] : 0, axisLabel: { formatter: (v: number) => `${num(v)}%`, hideOverlap: true } }, yAxis: { type: "category", data: rs.map((r) => r.name) },
      series: [{ type: "bar", barMaxWidth: 18, data: rs.map((r) => ({ value: r.v, itemStyle: { color: css(neg ? (r.v < 0 ? "--red" : "--green") : "--blue") }, label: { show: true, position: r.v < 0 ? "left" : "right", formatter: r.text, color: css("--muted"), fontSize: 11 } })) }] };
  }, [p]);
  if (p.kind === "list") return <div className="pk-list num">{p.rows.slice(0, 7).map((r, i) => <div key={i}><b className={CLS[r.tone]}>{r.a}</b><span className="dim">{r.b}</span></div>)}</div>;
  return <div className="pd-pic"><Chart option={option} /></div>;
}

function Page({ t, onMore }: { t: Tile; onMore: (at: MarketSub) => void }) {
  return (
    <div className="pd-trade">
      <header><div><h2><b>{t.name}</b></h2><span className="dim tiny">{t.sub}</span></div><div className="r"><b className={`num ${CLS[t.tone]}`}>{t.value ?? MISSING}</b>{t.date && <span className={t.late ? "am tiny" : "dim tiny"}>{t.id === "em" ? "quotes" : "closes"} of {dm(t.date)}</span>}</div></header>
      <p className="pf-why">{t.value == null ? t.miss : t.say} {t.kind && <Chip t="n">heuristic</Chip>}</p>
      {t.pic ? <Big p={t.pic} /> : <div className="pempty">{t.miss}</div>}
      <div className="pk-facts num">{t.facts.map((f) => <div key={f.k}><span className="dim">{f.k}</span><b className={CLS[f.tone ?? "n"]}>{f.v ?? MISSING}</b></div>)}</div>
      {MORE[t.id] && <div className="pk-more">{MORE[t.id]!.map((m) => <button key={m.at} onClick={() => onMore(m.at)}>{m.label}</button>)}</div>}
    </div>);
}

export function Market(p: { d: J; wide: boolean; now: number; go: (s: string, sub?: string) => void }) {
  const [at, setAt] = useState<string>(() => { const s = localStorage.getItem("hubPhone.sub.market"); return s && (MARKETS as readonly string[]).includes(s) ? s : "wall"; }), [open, setOpen] = useState<TileId | null>(null), ts = useMemo(() => wallOf(p.d, p.now), [p.d, p.now]);
  const to = (x: string) => { localStorage.setItem("hubPhone.sub.market", x); setAt(x); }, own = at === "wall" || at === "falling" || at === "funds", home = own ? null : HOME[at as MarketSub], on = ts.find((t) => t.id === open) ?? (p.wide ? ts[0] : undefined);
  if (!own) return <div className="pd pb"><button className="pd-back" onClick={() => { to("wall"); setOpen(home); }}>‹ Back to {ts.find((t) => t.id === home)?.name ?? "the wall"}</button><MarketPage at={at as MarketSub} {...p} /></div>;
  const wall = <div className="pk-wall">{ts.map((t) => (
    <button key={t.id} className={`pk-tile${p.wide && t === on ? " sel" : ""}`} onClick={() => setOpen(t.id)} aria-label={`${t.name}: ${t.value ?? "not known"}. ${t.say}`}>
      <span className="h"><i className={`pdot ${t.tone}`} /><span className="one">{t.name}</span>{t.late && <em className="am">{dm(t.date!)}</em>}</span>
      <b className="num one">{t.value ?? MISSING}</b><span className="dim one">{t.value == null ? t.miss : t.sub}</span><Mini p={t.pic} /></button>))}</div>;
  return (
    <div className="pd pb">
      {(at !== "wall" || !open || p.wide) && <div className="pb-more">{([["wall", "The wall"], ["falling", "Falling market"], ["funds", "Fund trend"]] as const).map(([id, label]) => <button key={id} className={at === id ? "on" : ""} onClick={() => { to(id); setOpen(null); }}>{label}</button>)}</div>}
      {at !== "wall" ? <MarketPage at={at as MarketSub} {...p} /> : p.wide ? <div className="pk-two">{wall}{on && <Page key={on.id} t={on} onMore={to} />}</div>
        : on ? <><button className="pd-back" onClick={() => setOpen(null)}>‹ Back to the wall</button><Page t={on} onMore={to} /></> : wall}
    </div>);
}
