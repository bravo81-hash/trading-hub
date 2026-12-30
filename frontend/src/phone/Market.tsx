import { useState } from "react";
import { day, num, pct } from "../ui/fmt";
import { MEASURES, type Key, type Smile, histOption, reading, strikeOption } from "../ui/smile";
import { Chart, css, Spark } from "./chart";
import type { J } from "./data";
import { arr, isNum, obj, when } from "./h";
import { Falling } from "./Falling";
import { FundTrend } from "./FundTrend";
import { Card, Chip, Dot, Limit, MISSING, Paged, Pills, Stat, useSub } from "./ui";

type P = { d: J; wide: boolean };

function Vol({ d, wide }: P) {
  const t = obj(d.market?.term), curves = arr(t.curves), ratio = obj(t.ratio), extra = obj(t.extra);
  const lim = obj(d.decision?.gates?.limits), vol = obj(d.decision?.vol);
  const colors = [css("--blue"), css("--dim"), css("--violet")];
  const curve = (
    <Card title="VIX term structure" right={<span className="dim">{day(t.date) ?? ""}</span>} grow>
      <Chart option={{
        grid: { left: 34, right: 8, top: 22, bottom: 20 }, tooltip: { trigger: "axis" },
        legend: { top: 0, right: 0, itemWidth: 12, textStyle: { fontSize: 10 } },
        xAxis: { type: "category", data: arr(curves[0]?.points).map((p) => p.name) }, yAxis: { type: "value", scale: true },
        series: curves.map((c, i) => ({ name: c.label, type: "line", data: arr(c.points).map((p) => p.v), symbol: "circle", symbolSize: 5,
          lineStyle: { color: colors[i % 3], type: i === 0 ? "solid" : "dashed" }, itemStyle: { color: colors[i % 3] } })),
      }} />
    </Card>
  );
  const hist = (
    <Card title="VIX / VIX3M, 1 year" right={<span className="dim">now {num(ratio.now, 3) ?? MISSING} · {pct(ratio.pct, false, 0)} pct</span>} grow>
      <Chart option={{
        grid: { left: 36, right: 24, top: 8, bottom: 20 }, tooltip: { trigger: "axis" },
        xAxis: { type: "category", data: arr(ratio.hist).map((p) => p[0]), axisLabel: { formatter: (s: string) => `${day(s)?.slice(-3) ?? ""} ’${s.slice(2, 4)}` } },
        yAxis: { type: "value", scale: true },
        series: [{ type: "line", data: arr(ratio.hist).map((p) => p[1]), lineStyle: { color: css("--teal") }, areaStyle: { opacity: 0.08 },
          markLine: { symbol: "none", label: { formatter: "{c}", fontSize: 9, color: css("--dim"), textBorderWidth: 0 }, data: [{ yAxis: lim.term ?? 0.9, lineStyle: { color: css("--amber") } }, { yAxis: lim.term_hard ?? 1, lineStyle: { color: css("--red") } }] } }],
      }} />
    </Card>
  );
  const gauges = (
    <Card title="Gates now" right={<span className="dim">{vol.src === "live" ? vol.said ?? "live" : vol.src ?? ""}</span>}>
      <div className="limits">
        <Limit label="VIX / VIX3M" value={vol.term} limit={lim.term ?? 0.9} hard={lim.term_hard ?? 1} />
        <Limit label="VIX9D / VIX" value={vol.front} limit={lim.front ?? 0.96} />
      </div>
      <div className="extra">
        {Object.entries(extra).map(([k, v]: [string, J]) => (
          <div key={k} className="xpct"><span>{k}</span><b className="num">{num(v.now, 1) ?? MISSING}</b>
            <div className="pl-bar"><b className="g" style={{ width: `${v.pct ?? 0}%`, background: "var(--blue)" }} /></div><em>{pct(v.pct, false, 0)} of 1y</em></div>
        ))}
      </div>
    </Card>
  );
  return wide ? <div className="grid2"><div className="col fill">{gauges}{curve}</div><div className="col fill">{hist}</div></div> : <div className="col fill">{gauges}{curve}{hist}</div>;
}

/** The PC's volatility page (E7): by strike today against earlier days, and one reading over every recorded day. */
function Skew({ d, wide }: P) {
  const [sym, setSym] = useState<"SPX" | "RUT">("SPX"), [k, setK] = useState<Key>("skew");
  const s = d.market?.smile?.[sym] as Smile | undefined;
  const pick = <Pills small value={sym} on={setSym} options={[{ id: "SPX", label: "SPX" }, { id: "RUT", label: "RUT" }]} />;
  if (!s?.today) return <div className="col fill">{pick}<Card title="Volatility by strike" grow><p className="dim">{s?.why ?? "Not in the PC copy yet: it comes with the next hourly one."}</p></Card></div>;
  const say = reading(s.read[k], k), m = MEASURES.find((x) => x.key === k)!;
  const strikes = <Card title={`${sym} volatility by strike`} right={<span className="dim">{s.tenor} days · {day(s.today.date)}</span>} grow><Chart option={strikeOption(s, css, true)} /></Card>;
  const over = (
    <Card title="Against the recorded days" right={<span className="dim">{s.usual_days} days</span>} grow>
      <Pills small value={k} on={setK} options={MEASURES.map((x) => ({ id: x.key, label: x.label }))} />
      <p className="tiny skew-say"><b>{m.label} {num(s.read[k]?.now, 1) ?? MISSING}</b>{s.read[k]?.usual != null && ` (usual ${num(s.read[k].usual, 1)})`}. {say.text} <span className="dim">Describes, not a signal.</span></p>
      <Chart option={histOption(s, k, css, true)} />
    </Card>
  );
  return <div className="col fill">{pick}{wide ? <div className="grid2"><div className="col fill">{strikes}</div><div className="col fill">{over}</div></div> : <>{strikes}{over}</>}</div>;
}

function Regime({ d, wide }: P) {
  const r = obj(d.market?.regime), bm = obj(d.market?.big_move), st = obj(d.heads?.stress);
  const sec = Object.entries(obj(r.sectors)).filter(([, v]) => isNum(v)) as [string, number][];
  sec.sort((a, b) => b[1] - a[1]);
  const idx = Object.entries(obj(r.indexes));
  const banner = (
    <Card className={`verdict t-${r.tone === "red" ? "r" : r.tone === "green" ? "g" : "a"}`} title="Regime" right={<Chip t={r.validated ? "ok" : "n"}>{r.validated ? "validated" : "heuristic"}</Chip>}>
      <div className="vlabel"><Dot t={r.tone} /> {r.label ?? MISSING} <span className="dim">({r.points ?? "?"} pts)</span></div>
      <p className="vwhy">{r.lean}</p>
      <div className="idx">{idx.map(([k, v]: [string, J]) => (
        <div key={k} className="pstat"><span>{k}</span><b className="num">{num(v.close, 2)}</b><em className={(v.chg_pct ?? 0) >= 0 ? "up" : "dn"}>{pct(v.chg_pct, true)} on the day</em><em className={(v.vs200 ?? 0) >= 0 ? "up" : "dn"}>{pct(v.vs200, true)} vs 200d</em></div>))}</div>
    </Card>
  );
  const heat = (
    <Card title="Sectors (score)" grow>
      <div className="heat">{sec.map(([k, v]) => {
        const m = Math.max(1, ...sec.map((s) => Math.abs(s[1])));
        const a = Math.min(1, Math.abs(v) / m);
        return <div key={k} style={{ background: `color-mix(in srgb, ${v >= 0 ? "var(--green)" : "var(--red)"} ${Math.round(15 + a * 55)}%, var(--panel))` }}><b>{k}</b><span className="num">{num(v, 1)}</span></div>;
      })}</div>
    </Card>
  );
  const sig = (
    <Card title={`Big-move signals · ${bm.n_on ?? 0} on`} right={<span className="dim">base rate {pct(bm.base_rate_pct)}</span>} grow>
      <Paged items={arr(bm.signals)} rowH={34} render={(s) => (
        <div key={s.id} className="sig"><Dot t={s.on ? "act" : "n"} /><div><b>{s.label}</b><span className="dim tiny">{s.value} · hit {pct(s.precision_pct, false, 0)} · ×{num(s.lift, 1)}</span></div>{s.validated && <Chip t="ok">validated</Chip>}</div>
      )} />
      {arr(bm.banners).slice(0, 1).map((b, i) => <p key={i} className={`tiny ${b.level === "warn" ? "am" : "dim"}`}>{b.text}</p>)}
    </Card>
  );
  const stress = (
    <Card title={`Stress · ${st.n ?? "?"} of ${st.of ?? "?"} on`} right={<Chip t={st.level}>{st.level ?? MISSING}</Chip>}>
      <div className="stress">{arr(st.signals).map((s) => <span key={s.id} title={`${s.rule}\nnow ${s.reading}`} className={s.on ? "on" : ""}>{s.name}</span>)}</div>
      <Spark ys={arr(st.hist).map((h) => h.n)} w={260} h={26} color="var(--amber)" />
    </Card>
  );
  return wide ? <div className="grid2"><div className="col fill">{banner}{heat}</div><div className="col fill">{sig}{stress}</div></div>
    : <div className="col fill">{banner}{heat}{sig}</div>;
}

function Moves({ d, wide }: P) {
  const ex = Object.entries(obj(d.market?.expected)).filter(([, v]: [string, J]) => isNum(v.spot));
  const fut = arr(d.heads?.futures);
  return (
    <div className={wide ? "grid2" : "col fill"}>
      <Card title="Futures since the cash close" grow={wide} right={<span className="dim">{fut[0]?.at ? when(fut[0].at).split(" · ").slice(1).join(" · ") : ""}</span>}>
        <div className={`futs${wide ? " tall" : ""}`}>{fut.map((f) => (
          <div key={f.sym} className="fut"><b>{f.sym}</b><span className={`num ${(f.chg ?? 0) >= 0 ? "up" : "dn"}`}>{pct(f.chg, true, 2)}</span><Spark ys={arr(f.spark)} w={wide ? 300 : 90} h={wide ? 70 : 24} zero /><span className="dim tiny">{f.index} ≈ {num(f.implied)}</span></div>
        ))}{!fut.length && <span className="dim">No futures in the PC copy.</span>}</div>
      </Card>
      <Card title="Expected moves (front expiry, ±1 SD)" grow right={<span className="dim">{d.market?.expected_ts ? when(d.market.expected_ts).split(" · ")[0] : ""}</span>}>
        <Paged items={ex} rowH={40} cols={wide ? 1 : 1} render={([s, v]: [string, J]) => {
          const e = arr(v.expiries).find((x) => isNum(x.sd)) ?? {};  // the front expiry can have no quote after hours
          const sdp = isNum(e.sd) ? (e.sd / v.spot) * 100 : null;
          return (
            <div key={s} className="em">
              <b>{s}</b>
              <div className="em-bar"><i style={{ width: `${Math.min(100, (sdp ?? 0) * 6)}%` }} /><span className="num">{isNum(e.sd) ? `±${num(e.sd, 1)} (${pct(sdp)})` : "no option quote"}</span></div>
              <span className="dim tiny">{isNum(e.sd) ? `${e.dte}d · IV ${pct(isNum(e.iv) ? e.iv * 100 : null, false, 0) ?? MISSING} · ` : ""}1d ±{num(v.day_sd, 1) ?? MISSING}</span>
            </div>
          );
        }} />
      </Card>
    </div>
  );
}

const BR_LINES: [string, string][] = [["SPX.20", "--teal"], ["SPX.50", "--blue"], ["SPX.200", "--violet"], ["NDX.50", "--amber"]];

function Breadth({ d, wide }: P) {
  const ser = obj(d.breadth?.series), cr = obj(d.cross), can = obj(cr.canary);
  const tiles = ["SPX.20", "SPX.50", "SPX.200", "NDX.50", "SPX.AD", "SPX.NL"].map((k) => ({ k, ...obj(ser[k]) })).filter((x) => isNum(x.now));
  const lines = BR_LINES.filter(([k]) => ser[k]);
  const chart = (
    <Card title="% of members above their average" right={<span className="dim">{day(ser["SPX.50"]?.date) ?? ""} · {d.breadth?.state ?? ""}</span>} grow>
      {lines.length ? <Chart option={{
        grid: { left: 28, right: 8, top: 22, bottom: 20 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => `${v?.toFixed?.(0)}%` },
        legend: { top: 0, right: 0, itemWidth: 12, textStyle: { fontSize: 10 } },
        xAxis: { type: "category", data: arr(ser[lines[0][0]].hist).map((h) => h[0]), axisLabel: { formatter: (x: string) => day(x)?.slice(4) ?? x } },
        yAxis: { type: "value", min: 0, max: 100 },
        series: lines.map(([k, c]) => ({ name: k.replace("SPX.", "S&P ").replace("NDX.", "NDX ") + "d", type: "line", data: arr(ser[k].hist).map((h) => h[1]),
          lineStyle: { color: css(c) }, itemStyle: { color: css(c) },
          ...(k === "SPX.50" ? { markLine: { symbol: "none", label: { show: false }, data: [{ yAxis: 50 }], lineStyle: { color: css("--dim"), type: "dashed" } } } : {}) })),
      }} /> : <div className="pempty">Breadth isn't in the PC copy yet (it rebuilds hourly).</div>}
    </Card>
  );
  const nums = (
    <Card title="Breadth now vs 5 days ago">
      <div className="brtiles">{tiles.map((t) => {
        const ch = isNum(t.then5) ? t.now - t.then5 : null;
        return <div key={t.k} className="pstat"><span>{String(t.label ?? t.k).replace("S&P 500 ", "S&P ").replace("Nasdaq 100 ", "NDX ")}</span>
          <b className="num">{num(t.now, t.k === "SPX.NL" ? 1 : 0)}{t.k === "SPX.AD" ? "" : "%"}</b>
          <em className={ch == null ? "dim" : (t.k === "SPX.NL" ? ch <= 0 : ch >= 0) ? "up" : "dn"}>{ch == null ? MISSING : `${ch >= 0 ? "+" : ""}${num(ch, 1)} in 5d`}</em></div>;
      })}{!tiles.length && <span className="dim">No breadth in the PC copy.</span>}</div>
    </Card>
  );
  const cross = (
    <Card title="Cross-asset" right={<Chip t={String(can.state ?? "").startsWith("100% risk on") ? "ok" : "warn"}>{can.state ?? MISSING}</Chip>} grow>
      <Paged items={arr(cr.pairs)} rowH={wide ? 64 : 42} render={(x) => (
        <div key={x.pair} className="xa"><div><b>{x.pair}</b><span className="dim tiny">{x.desc}</span></div>
          <Spark ys={arr(x.v)} w={wide ? 170 : 110} h={wide ? 48 : 30} color={x.above ? "var(--green)" : "var(--red)"} />
          <span className={`tiny ${x.above ? "up" : "dn"}`}>{x.above ? "above" : "below"} 20d</span></div>
      )} empty="No cross-asset pairs in the PC copy." />
      {can.sleeve && <p className="tiny dim">Canary sleeve: {can.sleeve} · EEM {num(can.EEM, 2)} · AGG {num(can.AGG, 2)}</p>}
    </Card>
  );
  return wide ? <div className="grid2"><div className="col fill">{nums}{chart}</div><div className="col fill">{cross}</div></div>
    : <div className="col fill">{nums}{chart}{cross}</div>;
}

/** The coming releases and earnings: Today › Events. */
export function Events({ d, wide }: P) {
  const ev = [
    ...arr(d.heads?.macro).map((m) => ({ at: m.date, what: m.title, sub: [m.period, m.forecast != null ? `fcst ${m.forecast}` : "", m.previous != null ? `prev ${m.previous}` : ""].filter(Boolean).join(" · "), imp: m.importance ?? 0 })),
    ...arr(d.heads?.earnings).map((e) => ({ at: e.when, what: `${e.sym} earnings`, sub: `${e.name ?? ""} · ${e.session ?? ""}${e.weight ? ` · ${num(e.weight, 2)}% of SPX` : ""}`, imp: e.top ? 2 : 1 })),
  ].filter((e) => e.at).sort((a, b) => String(a.at).localeCompare(String(b.at)));
  const s = obj(d.heads?.score);
  return (
    <div className="col fill">
      <Card className={`verdict t-${s.level === "green" ? "g" : s.level === "red" ? "r" : "a"}`}>
        <div className="vlabel"><Dot t={s.level} /> Event risk next 24 h: {s.level ?? MISSING}</div>
        <p className="vwhy">{arr(s.why).join(" ")}</p>
      </Card>
      <Paged items={ev} rowH={60} cols={wide ? 2 : 1} render={(e, i) => (
        <div key={i} className="evrow"><Dot t={e.imp >= 2 ? "act" : e.imp >= 1 ? "warn" : "n"} /><div><b>{e.what}</b><span className="dim tiny">{when(e.at)}</span><span className="dim tiny">{e.sub}</span></div></div>
      )} empty="No events in the PC's feed." />
    </div>
  );
}

export const MARKETS = ["vol", "skew", "regime", "breadth", "moves", "falling", "funds"] as const;
export type MarketSub = (typeof MARKETS)[number];
/** One of these pages, by the name it is remembered under. */
export function MarketPage({ at, ...p }: P & { at: MarketSub }) {
  return at === "vol" ? <Vol {...p} /> : at === "skew" ? <Skew {...p} /> : at === "falling" ? <Falling {...p} /> : at === "funds" ? <FundTrend {...p} /> : at === "regime" ? <Regime {...p} /> : at === "breadth" ? <Breadth {...p} /> : <Moves {...p} />;
}
export function Market(p: P) {
  const [s, set] = useSub("market", MARKETS);
  return (
    <div className="screen inner">
      <Pills small value={s} on={set} options={[{ id: "vol", label: "Vol" }, { id: "skew", label: "Skew" }, { id: "regime", label: "Regime" }, { id: "breadth", label: "Breadth" }, { id: "moves", label: "Moves" }, { id: "falling", label: "Falling" }, { id: "funds", label: "Funds" }]} />
      <MarketPage at={s} {...p} />
    </div>
  );
}
export { Stat };
