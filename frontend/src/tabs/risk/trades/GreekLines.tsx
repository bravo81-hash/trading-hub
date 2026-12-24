// Delta, gamma, theta or vega over the same prices as the risk graph above it (C18): the same colours, the same zoom, one line a date.
import type * as echarts from "echarts";
import { useEffect, useMemo, useState } from "react";
import { postJSON } from "../../../ui/api";
import { Chart } from "../../../ui/Chart";
import { num } from "../../../ui/fmt";
import type { Zoom } from "../../../ui/zoom";
import { tok } from "./common";
import type { TradeGraph } from "./data";
import { askFor, GREEKS, greekText, type GreekId, type GreekLine, type Show } from "./greeks";

const KEY = "hub.greeks", listeners = new Set<(s: Show) => void>();
const kept = (): Show => { try { const v = localStorage.getItem(KEY) as Show | null; return v === "all" || GREEKS.some((g) => g.id === v) ? v! : "off"; } catch { return "off"; } };
/** One choice for every risk graph: he picks delta once and sees it everywhere. */
export function useGreekChoice(): [Show, (s: Show) => void] {
  const [s, setS] = useState<Show>(kept);
  useEffect(() => { listeners.add(setS); return () => { listeners.delete(setS); }; }, []);
  return [s, (v) => { try { localStorage.setItem(KEY, v); } catch { /* private window */ } listeners.forEach((f) => f(v)); }];
}

export function GreekPick({ value, onChange }: { value: Show; onChange: (s: Show) => void }) {
  return <select className={`chip gk-pick ${value !== "off" ? "on" : ""}`} aria-label="Greeks under the graph" title="Draw a Greek under the graph, over the same prices" value={value} onChange={(e) => onChange(e.target.value as Show)}>
    <option value="off">Greeks</option>{GREEKS.map((g) => <option key={g.id} value={g.id}>{g.label}</option>)}<option value="all">All four</option></select>;
}

/** `names`: the graph's own lines with their colours; one he has hidden above is hidden here too. */
export function GreekLines({ t, show, zoom, names }: { t: TradeGraph; show: Exclude<Show, "off">; zoom: Zoom; names: { label: string; color: string; on: boolean }[] }) {
  const ask = useMemo(() => { const a = askFor(t); return a && JSON.stringify(a); }, [t]);
  const [got, setGot] = useState<{ levels: number[]; lines: GreekLine[] } | null>(null), [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!ask) return;
    let live = true;
    const body = JSON.parse(ask);
    const w = window.setTimeout(() => postJSON<{ lines: GreekLine[] }>("/api/risk/greek-lines", body).then((x) => { if (live) { setGot({ levels: body.levels, lines: x.lines }); setErr(null); } }).catch((e) => { if (live) setErr(e.message); }), 60);
    return () => { live = false; window.clearTimeout(w); };
  }, [ask]);
  const ids = show === "all" ? GREEKS.map((g) => g.id) : [show];
  return <div className={`gk ${ids.length > 1 ? "all" : ""}`}>{ids.map((id) => <Strip key={id} id={id} got={got} err={err} spot={t.spot} zoom={zoom} names={names} small={ids.length > 1} />)}</div>;
}

function Strip({ id, got, err, spot, zoom, names, small }: { id: GreekId; got: { levels: number[]; lines: GreekLine[] } | null; err: string | null; spot: number; zoom: Zoom; names: { label: string; color: string; on: boolean }[]; small: boolean }) {
  const g = GREEKS.find((x) => x.id === id)!, key = names.map((n) => `${n.label}${n.on}`).join();
  const option = useMemo<echarts.EChartsOption>(() => ({
    animation: false, grid: { left: small ? 42 : 56, right: small ? 6 : 14, top: small ? 17 : 6, bottom: small ? 18 : 4 },
    tooltip: { trigger: "axis", formatter: (ps: unknown) => { const a = (Array.isArray(ps) ? ps : [ps]) as { value: [number, number]; marker: string; seriesName: string }[]; return a.length ? [`<b>${g.label} at ${num(a[0].value[0], 2)}</b> <span style="opacity:.7">${g.per}</span>`, ...a.map((p) => `${p.marker} ${p.seriesName} <b style="float:right;margin-left:14px">${greekText(p.value[1])}</b>`)].join("<br/>") : ""; } },
    xAxis: { type: "value", splitNumber: small ? 2 : undefined, axisLabel: { show: small, hideOverlap: true }, splitLine: { show: !small } }, yAxis: { type: "value", splitNumber: small ? 2 : 3, axisLabel: { formatter: greekText } },
    series: [
      ...(got?.lines ?? []).flatMap((l, i) => (names[i]?.on ? [{ name: names[i].label, type: "line" as const, showSymbol: false, data: got!.levels.map((x, k) => [x, l[id][k]]), lineStyle: { color: tok(names[i].color), width: i ? 1.4 : 2.1 }, itemStyle: { color: tok(names[i].color) } }] : [])),
      { name: "spot", type: "line" as const, data: [], markLine: { symbol: "none", silent: true, animation: false, label: { show: false }, data: [{ xAxis: spot, lineStyle: { color: tok("--amber"), type: "dotted" as const } }, { yAxis: 0, lineStyle: { color: tok("--muted"), type: "solid" as const, width: 1.1 } }] } },
    ],
  }), [got, id, key, spot, small]);   // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="gk-s"><b title={`${g.say} (${g.per})`}>{g.label}</b>{err ? <span className="muted clip1">{err}</span> : got ? <Chart option={option} zoom={zoom} bare style={{ flex: 1, height: "auto", minHeight: 0 }} /> : <span className="muted">Working it out…</span>}</div>;
}
