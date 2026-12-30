import { useState } from "react";
import { day, num, pct, pnl, signClass } from "../ui/fmt";
import { Chart, css } from "./chart";
import type { J } from "./data";
import { arr, isNum, obj } from "./h";
import { HowYouClose } from "./Closing";
import { PnlMonth } from "./PnlMonth";
import { dailyTotals } from "./Today";
import { Card, Chip, MISSING, Paged, Pills, Stat, useSub } from "./ui";

type P = { d: J; wide: boolean };

/** GitHub-style calendar of daily P&L (weeks across, Mon–Fri down). */
function DayGrid({ d }: { d: J }) {
  const rows = dailyTotals(d).filter((r) => r.d);
  const weeks: string[] = [...new Set(rows.map((r) => {
    const t = new Date(r.d + "T12:00:00Z"); t.setUTCDate(t.getUTCDate() - ((t.getUTCDay() + 6) % 7)); return t.toISOString().slice(0, 10);
  }))];
  const data = rows.map((r) => {
    const t = new Date(r.d + "T12:00:00Z"), mon = new Date(t); mon.setUTCDate(t.getUTCDate() - ((t.getUTCDay() + 6) % 7));
    return [weeks.indexOf(mon.toISOString().slice(0, 10)), (t.getUTCDay() + 6) % 7, r.v, r.d];
  }).filter((x) => (x[1] as number) < 5);
  const m = Math.max(1, ...data.map((x) => Math.abs((x[2] as number) ?? 0)));
  return <Chart option={{
    grid: { left: 28, right: 4, top: 4, bottom: 18 },
    tooltip: { formatter: (p: J) => `${day(p.value[3])}: ${pnl(p.value[2]) ?? "—"}` },
    xAxis: { type: "category", data: weeks, axisLabel: { formatter: (s: string) => (s.slice(8, 10) <= "07" ? day(s)?.slice(-3) ?? "" : ""), interval: 0, fontSize: 9 }, splitLine: { show: false } },
    yAxis: { type: "category", data: ["M", "T", "W", "T", "F"], inverse: true, axisLabel: { fontSize: 9 } },
    visualMap: { show: false, dimension: 2, min: -m, max: m, inRange: { color: [css("--red"), css("--panel2"), css("--green")] } },
    series: [{ type: "heatmap", data, itemStyle: { borderColor: css("--panel"), borderWidth: 2, borderRadius: 3 } }],
  }} />;
}

export function PnL({ d, wide }: P) {
  const names: string[] = arr(d.pnl?.names);
  const months = arr(d.pnl?.months).slice(-12);
  const weeks = arr(d.pnl?.weeks).slice(-16);
  const colors = [css("--blue"), css("--teal"), css("--violet")];
  const stack = (rows: J[], label: (k: string) => string) => ({
    grid: { left: 44, right: 6, top: 20, bottom: 20 }, tooltip: { trigger: "axis", valueFormatter: (x: number) => pnl(x) ?? "" },
    legend: { top: 0, right: 0, itemWidth: 10, textStyle: { fontSize: 10 } },
    xAxis: { type: "category", data: rows.map((r) => label(r.key)) }, yAxis: { type: "value", axisLabel: { formatter: (x: number) => `${Math.round(x / 1000)}k` } },
    series: names.map((n, i) => ({ name: n, type: "bar", stack: "a", data: rows.map((r) => r.acct?.[n]?.pnl ?? null), itemStyle: { color: colors[i % 3] } })),
  });
  const MO = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const half = <Card title="Daily P&L, last 6 months" grow><DayGrid d={d} /></Card>;
  const cal = arr(d.pnl?.calendar?.days).length ? <PnlMonth c={d.pnl.calendar} d={d} /> : half;   // an older copy from the PC has no calendar yet
  const mo = <Card title="Monthly P&L by account" grow><Chart option={stack(months, (k) => MO[+k.slice(5, 7) - 1] ?? k)} /></Card>;
  const wk = <Card title="Weekly P&L by account" grow><Chart option={stack(weeks, (k) => day(k)?.slice(4) ?? k)} /></Card>;
  const dd = obj(d.review?.drawdown), fl = obj(d.review?.fall);
  const ddc = <Card title="Drawdown from peak"><div className="stats4">{Object.entries(dd).map(([k, v]: [string, J]) => <Stat key={k} k={k} v={pct(isNum(v) ? v : v?.pct ?? v?.dd_pct ?? v?.now, true)} cls="dn" sub={fl[k]?.state === "over" ? `past your ${pct(fl[k].level, false, 0)}: stop and reassess` : fl[k]?.level != null ? `your level ${pct(fl[k].level, false, 0)}${fl[k].state === "unknown" ? ", not checked: old value" : ""}` : undefined} />)}</div></Card>;
  return wide ? <div className="grid2"><div className="col fill">{cal}{ddc}</div><div className="col fill">{mo}{wk}</div></div> : <div className="col fill">{cal}{mo}</div>;
}

export function Edge({ d, wide }: P) {
  const r = obj(d.review), ov = obj(r.overview), dis = obj(r.discipline);
  const edge = arr(r.edge).filter((e) => e.strategy);
  const bars = (
    <Card title="Expectancy per trade (R) by strategy" grow>
      <Chart option={{
        grid: { left: 70, right: 30, top: 4, bottom: 16 }, tooltip: { trigger: "axis", formatter: (p: J) => { const e = edge[p[0].dataIndex]; return `${e.strategy}: ${num(e.expectancy_r, 2)} R · n ${e.n} · win ${pct(e.win_rate * 100, false, 0)}<br/>${e.judge ?? ""}`; } },
        xAxis: { type: "value" }, yAxis: { type: "category", data: edge.map((e) => e.strategy), axisLabel: { fontSize: 10 } },
        series: [{ type: "bar", data: edge.map((e) => ({ value: e.expectancy_r, itemStyle: { color: (e.expectancy_r ?? 0) >= 0 ? css("--green") : css("--red"), borderRadius: 2 } })),
          barMaxWidth: 18, label: { show: true, position: "right", fontSize: 9, color: css("--dim"), textBorderWidth: 0, formatter: (p: J) => `n ${edge[p.dataIndex].n}` } }],
      }} />
    </Card>
  );
  const tiles = (
    <Card title="Closed trades"><div className="stats4">
      <Stat k="Trades" v={num(ov.n)} sub={`${ov.open ?? "?"} open`} />
      <Stat k="Win rate" v={pct((ov.win_rate ?? NaN) * 100, false, 0)} />
      <Stat k="Total P&L" v={pnl(ov.pnl)} cls={signClass(ov.pnl)} />
      <Stat k="Rules followed" v={pct((dis.rate ?? NaN) * 100, false, 0)} sub={`${num(dis.mean_r_followed, 2) ?? MISSING} vs ${num(dis.mean_r_broken, 2) ?? MISSING} R`} />
    </div></Card>
  );
  const curve = arr(ov.curve);
  const cum = curve.map((p) => (isNum(p.v) ? p.v : null));  // the PC sends the running total already
  const cc = (
    <Card title="Closed-trade P&L, running total" grow>
      <Chart option={{
        grid: { left: 46, right: 6, top: 8, bottom: 20 }, tooltip: { trigger: "axis", valueFormatter: (x: number) => pnl(x) ?? "" },
        xAxis: { type: "category", data: curve.map((p) => p.d), axisLabel: { formatter: (s: string) => day(s)?.slice(4) ?? s } },
        yAxis: { type: "value", axisLabel: { formatter: (x: number) => `${Math.round(x / 1000)}k` } },
        series: [{ type: "line", data: cum, lineStyle: { color: css("--violet") }, areaStyle: { opacity: 0.1 } }],
      }} />
    </Card>
  );
  return wide ? <div className="grid2"><div className="col fill">{tiles}{bars}</div><div className="col fill">{cc}</div></div> : <div className="col fill">{tiles}{bars}</div>;
}

export function Journal({ d, wide }: P) {
  const r = obj(d.review);
  const [s, set] = useSub("journal", ["recent", "due"] as const);
  return (
    <div className="col fill">
      <Pills value={s} on={set} options={[{ id: "recent", label: "Recent closes" }, { id: "due", label: "Reviews due", n: arr(r.due).length }]} />
      {s === "recent" ? (
        <Paged items={arr(r.recent)} rowH={54} cols={wide ? 2 : 1} render={(t, i) => (
          <div key={i} className="jrow"><div className="tr-top"><b>{t.strategy ?? "?"} · {t.ticker}</b><span className={`num ${signClass(t.pnl)}`}>{pnl(t.pnl) ?? MISSING}</span></div>
            <div className="dim tiny">closed {day(t.close) ?? "?"} · {t.dit ?? "?"} days · {isNum(t.ret) ? pct(t.ret * (Math.abs(t.ret) < 2 ? 100 : 1), true) : ""}{t.adjustments ? ` · ${t.adjustments} adj` : ""}</div></div>
        )} empty="No closed trades in the PC copy." />
      ) : (
        <Paged items={arr(r.due)} rowH={60} cols={wide ? 2 : 1} render={(x, i) => (
          <div key={i} className="jrow"><div className="tr-top"><b>{x.strategy} · {x.ticker}</b><span className="dim">{day(x.exit)}</span></div>
            <div className="tiny">{arr(x.why).map((w: string) => <Chip key={w} t="warn">{w}</Chip>)}</div></div>
        )} empty="No journal reviews due." />
      )}
    </div>
  );
}

export function Evidence({ d, wide }: P) {
  const e = obj(d.evidence), feats = arr(e.features), trades = arr(e.trades);
  const [k, setK] = useState<string | null>(null);
  const f = feats.find((x) => x.key === k) ?? feats[0];
  const pts = (win: boolean) => trades.filter((t) => !!t.win === win && isNum(t[f?.key]) && isNum(t.ret_pct)).map((t) => [t[f.key], t.ret_pct, t.strategy, t.date]);
  const r = obj(f?.rule);
  const scatter = (
    <Card title={f ? `${f.label} at entry vs result` : "Evidence"} right={<span className="dim">{e.n ?? 0} closed trades</span>} grow>
      {f ? <Chart option={{
        grid: { left: 36, right: 30, top: 22, bottom: 20 },
        tooltip: { trigger: "item", formatter: (q: J) => `${q.value[2]} ${q.value[3]}<br/>${f.label} ${num(q.value[0], 3)} → ${num(q.value[1], 1)}%` },
        xAxis: { type: "value", scale: true },
        yAxis: { type: "value", axisLabel: { formatter: "{value}%" } },
        series: [
          { type: "scatter", data: pts(true), symbolSize: 8, itemStyle: { color: css("--green") },
            markLine: isNum(r.threshold) ? { symbol: "none", label: { formatter: `skip ${r.side} ${num(r.threshold, 3)}`, fontSize: 9, position: "end", color: css("--amber") }, lineStyle: { color: css("--amber"), type: "dashed" }, data: [{ xAxis: r.threshold }] } : undefined },
          { type: "scatter", data: pts(false), symbolSize: 8, itemStyle: { color: css("--red") } },
        ],
      }} /> : <div className="pempty">No evidence in the PC copy (it needs closed trades from the ONE report).</div>}
      {f && <p className="tiny">{isNum(r.threshold) ? <>Skipping entries {r.side} <b>{num(r.threshold, 3)}</b> would have skipped {r.skipped_losers} losers and {r.skipped_winners} winners: kept <b className={signClass(r.pnl_kept)}>{pnl(r.pnl_kept)}</b>, skipped <b className={signClass(r.pnl_skipped)}>{pnl(r.pnl_skipped)}</b>.</> : "No split found for this input."} <span className="dim">Small sample: a lead to test, not a rule.</span></p>}
    </Card>
  );
  const list = (
    <Card title="Winners vs losers at entry (median)" grow>
      <Paged items={feats} rowH={44} render={(x) => {
        const hi = Math.max(Math.abs(x.win_median ?? 0), Math.abs(x.loss_median ?? 0)) || 1;
        return (
          <div key={x.key} className={`evf${x.key === f?.key ? " on" : ""}`} onClick={() => setK(x.key)}>
            <b className="tiny">{x.label}</b>
            <div className="evbars"><i className="g" style={{ width: `${Math.abs(x.win_median ?? 0) / hi * 100}%` }} /><i className="r" style={{ width: `${Math.abs(x.loss_median ?? 0) / hi * 100}%` }} /></div>
            <span className="tiny num"><span className="up">{num(x.win_median, 2)}</span> / <span className="dn">{num(x.loss_median, 2)}</span></span>
          </div>
        );
      }} empty="No inputs to compare." />
      <div className="rowx">{arr(e.by_strategy).map((s) => <Chip key={s.strategy} t={(s.pnl ?? 0) >= 0 ? "ok" : "fail"}>{s.strategy} {s.wins}/{s.n} · {pnl(s.pnl)}</Chip>)}</div>
    </Card>
  );
  return wide ? <div className="grid2"><div className="col fill">{list}</div><div className="col fill">{scatter}</div></div> : <div className="col fill">{scatter}{list}</div>;
}

export function Review(p: P) {
  const [s, set] = useSub("review", ["pnl", "edge", "closing", "evidence", "journal"] as const);
  return (
    <div className="screen">
      <Pills value={s} on={set} options={[{ id: "pnl", label: "P&L" }, { id: "edge", label: "Edge" }, { id: "closing", label: "Closing" }, { id: "evidence", label: "Evidence" }, { id: "journal", label: "Journal" }]} />
      {s === "pnl" && <PnL {...p} />}
      {s === "edge" && <Edge {...p} />}
      {s === "closing" && <HowYouClose {...p} />}
      {s === "evidence" && <Evidence {...p} />}
      {s === "journal" && <Journal {...p} />}
    </div>
  );
}
