// The Greeks over the same prices as the risk graph above them (C18, C20): the same colours, the same zoom, one line a date.
import type * as echarts from "echarts";
import { useEffect, useMemo, useState } from "react";
import { postJSON } from "../../../ui/api";
import { Chart } from "../../../ui/Chart";
import { num } from "../../../ui/fmt";
import type { Zoom } from "../../../ui/zoom";
import { tok } from "./common";
import { OneButton, useOneLook } from "./GreekTable";
import type { TradeGraph } from "./data";
import { askFor, atPrice, GREEKS, greekName, greekOf, greekText, idsOf, lineKey, perOf, showOf, WEIGHTED, type GreekId, type GreekLine, type LineKey, type Show } from "./greeks";

export type GreekView = { show: Show; weighted: boolean };
const KEY = "hub.greeks", WKEY = "hub.greeks.weighted", listeners = new Set<(s: GreekView) => void>();
const kept = (): GreekView => { try { return { show: showOf(localStorage.getItem(KEY)), weighted: localStorage.getItem(WKEY) !== "0" }; } catch { return { show: "first", weighted: true }; } };
/** One choice for every risk graph: he picks delta once and sees it everywhere. */
export function useGreekChoice(): [GreekView, (s: Partial<GreekView>) => void] {
  const [s, setS] = useState<GreekView>(kept);
  useEffect(() => { listeners.add(setS); return () => { listeners.delete(setS); }; }, []);
  return [s, (v) => { const n = { ...s, ...v }; try { localStorage.setItem(KEY, n.show); localStorage.setItem(WKEY, n.weighted ? "1" : "0"); } catch { /* private window */ } listeners.forEach((f) => f(n)); }];
}

export function GreekPick({ value, onChange }: { value: GreekView; onChange: (s: Partial<GreekView>) => void }) {
  const [one, setOne] = useOneLook();
  return <>
    {value.show !== "off" && <OneButton on={one} set={setOne} />}
    {value.show !== "off" && idsOf(value.show).some((id) => greekOf(id).w) && <button className={`chip gk-w ${value.weighted ? "on" : ""}`} aria-pressed={value.weighted} title={`${WEIGHTED}\nClick for ${value.weighted ? "plain" : "weighted"} vega.`} onClick={() => onChange({ weighted: !value.weighted })}>Weighted</button>}
    <select className={`chip gk-pick ${value.show !== "off" ? "on" : ""}`} aria-label="Greeks under the graph" title="The Greeks under the graph, over the same prices" value={value.show} onChange={(e) => onChange({ show: e.target.value as Show })}>
      <option value="first">1st degree</option><option value="second">2nd degree</option>{GREEKS.map((g) => <option key={g.id} value={g.id}>{g.label}</option>)}<option value="off">No Greeks</option></select></>;
}

export type GreekData = { levels: number[]; lines: GreekLine[] } | null;
/** The lines from the hub, for the panes and for what pops up over the graph. While he drags a slider or a strike the last ones stay, marked
 *  `late`; those of another trade (`key`) never do. */
export function useGreekLines(t: TradeGraph, key: string, want: boolean): { got: GreekData; err: string | null; late: boolean } {
  const ask = useMemo(() => { const a = want ? askFor(t) : null; return a && JSON.stringify(a); }, [t, want]);
  const [last, setLast] = useState<{ key: string; ask: string; got: GreekData; err: string | null } | null>(null);
  useEffect(() => {
    if (!ask) return;
    let live = true;
    const body = JSON.parse(ask);
    const w = window.setTimeout(() => postJSON<{ lines: GreekLine[] }>("/api/risk/greek-lines", body).then((x) => { if (live) setLast({ key, ask, got: { levels: body.levels, lines: x.lines }, err: null }); }).catch((e) => { if (live) setLast({ key, ask, got: null, err: e.message }); }), 60);
    return () => { live = false; window.clearTimeout(w); };
  }, [ask, key]);
  const mine = ask && last?.key === key ? last : null;
  return { got: mine?.got ?? null, err: mine?.err ?? null, late: !!mine?.got && mine.ask !== ask };
}
/** Today's Greeks at a price, for the pop-up: null when the lines don't reach it. */
export function readAt(d: GreekData, x: number): [string, string][] {
  const l = d?.lines[0];
  if (!d || !l) return [];
  return ([["Delta", "delta"], ["Vega", "vega"], ["Gamma", "gamma"], ["W vega", "wvega"], ["Theta", "theta"], ["W vanna", "wvanna"]] as [string, LineKey][]).flatMap(([k, id]) => { const v = l[id] && atPrice(d.levels, l[id], x); return v == null ? [] : [[k, greekText(v)] as [string, string]]; });
}

/** `names`: the graph's own lines with their colours; one he has hidden above is hidden here too. `stack`: one under the other, each lined up with the graph. */
export function GreekLines({ spot, view, got, err, zoom, names, stack = false, right = 14, late = false, say }: { say?: (x: number) => string; spot: number; view: GreekView; got: GreekData; err: string | null; zoom: Zoom; names: { label: string; color: string; on: boolean }[]; stack?: boolean; right?: number; late?: boolean }) {
  const ids = idsOf(view.show), small = ids.length > 1 && !stack;
  return <div className={`gk ${small ? "all" : ""} ${stack ? "stack" : ""} ${late ? "late" : ""}`}>{ids.map((id) => <Strip key={id} id={id} weighted={view.weighted} got={got} err={err} spot={spot} zoom={zoom} names={names} small={small} right={right} stack={stack} say={say} />)}</div>;
}

function Strip({ id, weighted, got, err, spot, zoom, names, small, right, stack, say }: { say?: (x: number) => string; id: GreekId; weighted: boolean; got: GreekData; err: string | null; spot: number; zoom: Zoom; names: { label: string; color: string; on: boolean }[]; small: boolean; right: number; stack: boolean }) {
  const g = greekOf(id), line = lineKey(id, weighted), name = greekName(id, weighted), raw = line === "wvega", per = perOf(id, weighted), key = names.map((n) => `${n.label}${n.on}`).join();
  const now = got && atPrice(got.levels, got.lines[0]?.[line] ?? [], spot);
  const option = useMemo<echarts.EChartsOption>(() => ({
    animation: false, grid: { left: small ? 40 : 56, right: small ? 14 : right, top: small ? 17 : 6, bottom: small ? 18 : 4 },
    tooltip: { trigger: "axis", formatter: (ps: unknown) => { const a = (Array.isArray(ps) ? ps : [ps]) as { value: [number, number]; marker: string; seriesName: string }[]; return a.length ? [`<b>${name} at ${say?.(a[0].value[0]) ?? num(a[0].value[0], 2)}</b> <span style="opacity:.7">${say ? "" : per}</span>`, ...a.map((p) => `${p.marker} ${p.seriesName} <b style="float:right;margin-left:14px">${greekText(p.value[1])}</b>`)].join("<br/>") : ""; } },
    xAxis: { type: "value", ...(say && { unit: "%" }), splitNumber: small ? 2 : undefined, axisLabel: { show: small, hideOverlap: true }, splitLine: { show: !small } }, yAxis: { type: "value", splitNumber: small ? 2 : 3, axisLabel: { formatter: greekText } },
    series: [
      ...(got?.lines ?? []).flatMap((l, i) => (names[i]?.on && l[line] ? [{ name: names[i].label, type: "line" as const, showSymbol: false, data: got!.levels.map((x, k) => [x, l[line][k]]), lineStyle: { color: tok(names[i].color), width: i ? 1.3 : 2.2 }, itemStyle: { color: tok(names[i].color) }, z: i ? 2 : 4 }] : [])),
      ...(raw && got?.lines[0] ? [{ name: "Today, not weighted", type: "line" as const, showSymbol: false, data: got.levels.map((x, k) => [x, got.lines[0].vega[k]]), lineStyle: { color: tok("--muted"), width: 1.2, type: "dotted" as const }, itemStyle: { color: tok("--muted") }, z: 1 }] : []),
      { name: "spot", type: "line" as const, data: [], markLine: { symbol: "none", silent: true, animation: false, label: { show: false }, data: [{ xAxis: spot, lineStyle: { color: tok("--amber"), type: "dotted" as const } }, { yAxis: 0, lineStyle: { color: tok("--muted"), type: "solid" as const, width: 1.1 } }] },
        markPoint: { symbol: "circle", symbolSize: 6, silent: true, animation: false, itemStyle: { color: tok("--amber") }, label: { show: false }, data: now != null ? [{ name: "now", coord: [spot, now] }] : [] } },
    ],
  }), [got, id, weighted, key, spot, small, right, now]);   // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="gk-s"><b title={weighted && g.w ? `${g.say}\n${WEIGHTED}` : `${g.say} (${g.per})`}>{name}{stack && now != null && <em className="num"> {greekText(now)}</em>}</b>{err ? <span className="muted clip1">{err}</span> : got ? <Chart option={option} zoom={zoom} bare style={{ flex: 1, height: "auto", minHeight: 0 }} /> : <span className="muted">Working it out…</span>}</div>;
}
