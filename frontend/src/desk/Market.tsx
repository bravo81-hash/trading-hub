// The new layout's Market (C35): one wall of eight tiles instead of eight pages. A tile opens in place: the others become the list on the left, its
// picture stands in the middle and what it says beside it. Everything the old pages had is one click further ("Every number"). Rules: marketLogic.ts.
import { useMemo, useState } from "react";
import { Chart } from "../ui/Chart";
import { Missing, Tag } from "../ui/components";
import { go, useRoute } from "../ui/route";
import { lineOption, tok, useGet } from "../tabs/market/data";
import { useStepKeys } from "../tabs/today/keys";
import { Seg } from "./bits";
import { useRows } from "../ui/pagelist";
import { addressOf, dm, fullOf, points, tileAt, tiles, type Pic, type Src, type Tile } from "./marketLogic";

const TONE = { g: "up", a: "wa", r: "dn", n: "" }, COLOR = ["--text", "--blue", "--amber"];

/** Its answers, one per old page. A part that fails says why on its own tile; the others stand. */
function useWall(): { ts: Tile[]; term: ReturnType<typeof useGet>["data"]; loading: boolean } {
  const reg = useGet("/api/market/regime"), rd = useGet("/api/market/readiness"), wn = useGet("/api/market/warnings"), spy = useGet("/api/market/ohlcv?symbol=AMEX:SPY&count=340"), term = useGet("/api/market/term"), br = useGet("/api/market/breadth"),
    em = useGet("/api/market/expected"), sec = useGet("/api/market/sectors"), cr = useGet("/api/market/cross-asset"), hd = useGet("/api/desk/heads"), wl = useGet("/api/market/watchlist"), mac = useGet("/api/stocks/macro");
  const all = [reg, term, br, em, sec, cr, hd, wl], ts = useMemo(() => {
    const b = spy.data?.bars, src: Src = { regime: reg.data?.banner, big: reg.data?.big_move, asof: reg.data?.asof, size: rd.data?.size, gates: rd.data?.gates_now, warnings: wn.data, spy: b ? b.d.map((d: string, i: number) => [d, b.c[i]]) : [], term: term.data, breadth: br.data,
      expected: em.data?.symbols, expectedDay: em.data?.ts ? String(em.data.ts).slice(0, 10) : null, sectors: sec.data, cross: cr.data, heads: hd.data, watch: wl.data?.watch, macro: mac.data?.rows,
      why: { spy: reg.err, vol: term.err, breadth: br.err, em: em.err, sectors: sec.err, cross: cr.err, events: hd.err, watch: wl.err } };
    return tiles(src, Date.now());
  }, [reg.data, reg.err, rd.data, wn.data, spy.data, term.data, term.err, br.data, br.err, em.data, em.err, sec.data, sec.err, cr.data, cr.err, hd.data, hd.err, wl.data, wl.err, mac.data]);
  return { ts, term: term.data, loading: all.some((x) => x.loading && !x.data) };
}

export default function Market() {
  const r = useRoute(), open = tileAt(`${r.tab}/${r.sub}`, r.params.one), { ts, term, loading } = useWall(), i = ts.findIndex((t) => t.id === open), on = ts[i];
  const to = (t: Tile | undefined) => go(t ? addressOf(t.id) : "market/spy"), step = (k: number) => to(ts[((i < 0 ? (k > 0 ? -1 : 0) : i) + k + ts.length) % ts.length]);
  useStepKeys({ j: () => step(1), k: () => step(-1), Escape: () => { if (on) to(undefined); } }, [i, ts]);
  if (!on) return <div className="mk-wall fit">{ts.map((t) => <Tile1 key={t.id} t={t} loading={loading} onOpen={() => to(t)} />)}</div>;
  return (
    <div className="dk mk fit">
      <aside className="panel dk-side" aria-label="The market, tile by tile">
        <div className="mk-list">{ts.map((t) => (
          <button key={t.id} className={`dk-row ${t === on ? "on" : ""}`} aria-current={t === on ? "step" : undefined} title={t.say} onClick={() => to(t)}>
            <span className="clip1"><i className={`mk-dot ${t.tone}`} /> {t.name}</span><b className="num">{t.value ?? <Missing why={t.miss} />}</b><span className="muted clip1">{t.sub}</span>{t.late && <em className="wa">{dm(t.date!)}</em>}</button>))}</div>
        <button className="btn wide" onClick={() => to(undefined)} title="Esc">All eight</button>
      </aside>
      <section className="panel dk-pic" aria-label={on.name}><Big key={on.id} t={on} term={term} loading={loading} /></section>
      <section className="panel dk-act" aria-label="What it says">
        <h3>What it says {on.kind && <Tag kind={on.kind} />}</h3><p>{on.say}</p>
        <div className="mk-facts num">{on.facts.map((f) => <div key={f.k}><span className="muted">{f.k}</span><b className={TONE[f.tone ?? "n"]}>{f.v ?? <Missing why={f.why ?? "not in this reading"} />}</b></div>)}</div>
        {on.date && <p className={on.late ? "wa note" : "muted note"}>{on.late ? `Old: ${on.id === "em" ? "quotes" : "closes"} of ${dm(on.date)}. Refresh above brings the newest.` : `${on.id === "em" ? "Quotes" : "Closes"} of ${dm(on.date)}`}</p>}
        <div className="dk-foot"><button className="btn wide" onClick={() => go(fullOf(on.id))}>Every number</button>{on.id === "cross" && <button className="btn wide" onClick={() => go("stocks/macro")}>Macro ETFs</button>}</div>
      </section>
    </div>);
}

function Tile1({ t, loading, onOpen }: { t: Tile; loading: boolean; onOpen: () => void }) {
  return (
    <button className="panel mk-tile" onClick={onOpen} aria-label={`${t.name}: ${t.value ?? "not known"}. ${t.say}`}>
      <span className="h"><span><i className={`mk-dot ${t.tone}`} /> {t.name}</span>{t.date && <em className={t.late ? "wa" : "muted"} title={t.late ? "Older than the last finished session" : "Closes of this day"}>{dm(t.date)}</em>}</span>
      <span className="v"><b className="num">{t.value ?? (loading ? "…" : <Missing why={t.miss} />)}</b> <span className="muted clip1">{t.sub}</span></span>
      <Mini p={t.pic} miss={loading ? "Reading…" : t.miss} />
      <span className="say">{t.value == null ? "" : t.say}</span>
    </button>);
}

function Mini({ p, miss }: { p: Pic | null; miss: string }) {
  const rows = useRows(p && p.kind !== "line" ? p.rows.length : 0, 21);
  if (!p) return <span className="mk-pic none muted">{miss}</span>;
  if (p.kind === "line") {
    const v = p.lines.flatMap((l) => l.pts.map((x) => x[1])).filter((x): x is number => x != null), lo = Math.min(...v, p.mark?.at ?? Infinity), hi = Math.max(...v, p.mark?.at ?? -Infinity), Y = (y: number) => 4 + (92 * (hi - y)) / (hi - lo || 1);
    const path = (pts: [string, number | null][]) => { let pen = "M"; return pts.map(([, y], i) => { if (y == null) { pen = "M"; return ""; } const s = `${pen}${((300 * i) / Math.max(1, pts.length - 1)).toFixed(1)},${Y(y).toFixed(1)}`; pen = "L"; return s; }).join(" "); };
    return <svg className="mk-pic" viewBox="0 0 300 100" preserveAspectRatio="none" aria-hidden="true">{p.mark && <line x1="0" x2="300" y1={Y(p.mark.at)} y2={Y(p.mark.at)} />}{p.lines.map((l, i) => ({ l, i })).reverse().map(({ l, i }) => <path key={l.name} d={path(l.pts)} style={{ stroke: `var(${COLOR[i]})`, strokeWidth: i ? 1.2 : 2 }} />)}</svg>;
  }
  if (p.kind === "list") return <span className="mk-pic mk-rows" ref={rows.ref as never}>{p.rows.slice(0, rows.n).map((r, i) => <span key={i}><b className={`clip1 ${TONE[r.tone]}`}>{r.a}</b><em className="muted clip1" title={r.b}>{r.b.split(" · ")[0]}</em></span>)}</span>;
  // the ends say more than the middle when there is no room for all
  const n = Math.max(2, rows.n), cut = p.rows.length > n && p.rows.some((r) => r.v < 0) ? [...p.rows.slice(0, Math.ceil(n / 2)), ...p.rows.slice(-Math.floor(n / 2))] : p.rows.slice(0, n), m = Math.max(...p.rows.map((r) => Math.abs(r.v)), 1e-9);
  return <span className="mk-pic mk-rows bars num" ref={rows.ref as never}>{cut.map((r) => <span key={r.name}><b className="clip1">{r.name}</b><i><i className={r.v < 0 ? "dn" : ""} style={{ width: `${(100 * Math.abs(r.v)) / m}%` }} /></i><em>{r.text}</em></span>)}</span>;
}

function Big({ t, term, loading }: { t: Tile; term: ReturnType<typeof useGet>["data"]; loading: boolean }) {
  const [look, setLook] = useState<"time" | "curve">("time"), p = t.pic, curve = t.id === "vol" && look === "curve" && term?.curves?.length;
  const option = useMemo(() => {
    if (curve) return { tooltip: { trigger: "axis" as const }, legend: { top: 0, right: 0, itemWidth: 14, itemHeight: 6 }, grid: { left: 42, right: 14, top: 28, bottom: 24 }, xAxis: { type: "category" as const, data: term.curves[0].points.map((x: { name: string }) => x.name) }, yAxis: { type: "value" as const, scale: true },
      series: term.curves.map((c: { label: string; points: { v: number }[] }, i: number) => ({ name: c.label, type: "line" as const, data: c.points.map((x) => x.v), symbol: "circle", symbolSize: 6, showSymbol: true, lineStyle: { type: i ? "dashed" as const : "solid" as const, color: tok(COLOR[i % 3]) }, itemStyle: { color: tok(COLOR[i % 3]) } })) };
    if (p?.kind === "line") { const days = p.lines[0].pts.map((x) => x[0]), of = (pts: ReturnType<typeof points>) => { const m = new Map(pts); return days.map((d) => m.get(d) ?? null); };
      return { ...lineOption(days.map(dm), p.lines.map((l, i) => ({ name: l.name, data: of(l.pts), color: tok(COLOR[i]) })), { marks: p.mark ? [p.mark.at] : undefined, digits: t.id === "breadth" ? 0 : 2 }), grid: { left: 46, right: 14, top: 28, bottom: 24 } }; }
    if (p?.kind === "bars") { const rs = [...p.rows].reverse(), neg = rs.some((r) => r.v < 0); return { tooltip: { show: false }, grid: { left: 8, right: 56, top: 6, bottom: 22, containLabel: true }, xAxis: { type: "value" as const, name: "", boundaryGap: (neg ? ["14%", 0] : [0, 0]) as [string | number, string | number], axisLabel: { formatter: (v: number) => `${v}%` } }, yAxis: { type: "category" as const, data: rs.map((r) => r.name) },
      series: [{ type: "bar" as const, barMaxWidth: 24, data: rs.map((r) => ({ value: Number(r.v.toFixed(2)), itemStyle: { color: tok(neg ? (r.v < 0 ? "--red" : "--green") : "--blue") }, label: { show: true, position: r.v < 0 ? "left" as const : "right" as const, formatter: r.text, color: tok("--muted") } })) }] }; }
    return null;
  }, [p, curve, term, t.id]);
  return (
    <>
      <div className="dk-head"><div><h2><b>{t.name}</b> {t.sub}</h2><span className="muted">{p?.kind === "bars" ? p.unit.replace(/^% /, "In %, ").replace("±%", "Up or down, one standard deviation, by expiry") : p?.kind === "line" ? "The last half year" : t.id === "events" ? "Soonest first, New York and Melbourne time" : "Nearest its trigger first"}</span></div><div className="r"><b className={`num ${TONE[t.tone]}`}>{t.value ?? <Missing why={t.miss} />}</b></div></div>
      {t.id === "vol" && term?.curves?.length > 0 && <Seg label="Which picture" value={look} onChange={setLook} items={[{ id: "time", label: "Half a year" }, { id: "curve", label: "The curve today" }]} />}
      {p?.kind === "list" ? <div className="mk-big-list num">{p.rows.map((r, i) => <div key={i}><b className={TONE[r.tone]}>{r.a}</b><span className="muted">{r.b}</span></div>)}</div>
        : option ? <Chart option={option} style={{ flex: "1 1 0", minHeight: 0 }} /> : <p className="dk-fill muted">{loading ? "Reading…" : t.miss}</p>}
    </>);
}
