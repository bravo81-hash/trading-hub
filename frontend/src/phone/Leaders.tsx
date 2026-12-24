// Ideas > Leaders on the phone (G31): the 20 strongest big stocks of the month, and whether the rule beat the index fund.
// The PC ranks them; the phone only shows the copy. Same words and lights as the PC page.
import { useState } from "react";
import { lights, movePct, SK_NAMES, spark, type Light } from "../tabs/stocks/leaderwords";
import { day, num } from "../ui/fmt";
import { emptyText } from "./asof";
import { Chart, css } from "./chart";
import type { J } from "./data";
import { arr, isNum, obj } from "./h";
import { Card, Chip, Dot, MISSING, Paged, Pills, Sheet, Stat, useSub } from "./ui";

const TONE: Record<Light, string> = { yes: "ok", no: "bad", mid: "warn", missing: "n" };
const WORD: Record<Light, string> = { yes: "yes", no: "no", mid: "in between", missing: "too young" };
const VIEWS = ["basket", "test"] as const;

export function Leaders({ d, wide, onWatch }: { d: J; wide: boolean; onWatch: (t: string) => void }) {
  const [s, set] = useSub("leaders", VIEWS), [open, setOpen] = useState<string | null>(null);
  const x = obj(d.leaders), rows = arr(x.rows), o = rows.find((r) => r.t === open);
  if (!rows.length) return <div className="pempty">{emptyText(d, "stocks/leaders", "Not ranked yet: press Rank again on the PC, Ideas › Stocks › Leaders.")}</div>;
  return (
    <div className="col fill">
      <Pills small value={s} on={set} options={[{ id: "basket", label: `The ${rows.length}` }, { id: "test", label: "Does it work?" }]} />
      {s === "test" ? <Test x={obj(x.test)} wide={wide} /> : <>
        <div className="rowx"><span className="dim tiny">Picked {day(x.pick_day) ?? MISSING}, next {day(x.next_pick) ?? MISSING}</span>
          {x.due && <Chip t="warn">rank again on the PC</Chip>}{arr(x.left).length > 0 && <span className="dn tiny">out: {arr(x.left).join(" ")}</span>}</div>
        <Paged items={rows} rowH={88} cols={wide ? 4 : 2} render={(r) => (
          <div key={r.t} className="idea" onClick={() => setOpen(r.t)}>
            <div className="tr-top"><b>{r.t}{r.new && <Chip t="n">new</Chip>}</b><span className="ldots">{lights(sk(r)).map((l, i) => <Dot key={i} t={TONE[l]} />)}</span></div>
            <svg className="lspark" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><polyline points={spark(arr(r.spark))} fill="none" stroke={(r.since_gain ?? 0) >= 0 ? "var(--green)" : "var(--red)"} strokeWidth={1.6} vectorEffect="non-scaling-stroke" /></svg>
            <div className="tr-bot num tiny"><span className="dim">year {movePct(r.gain)}</span><b className={(r.since_gain ?? 0) >= 0 ? "up" : "dn"}>{movePct(r.since_gain)}</b></div>
          </div>
        )} /></>}
      <Sheet open={!!o} onClose={() => setOpen(null)} title={o ? `${o.t} · ${o.name ?? ""}` : ""}>{o && <Stock r={o} keep={x.keep} onWatch={onWatch} />}</Sheet>
    </div>
  );
}

const sk = (r: J) => ({ avg: r.sk?.avg ?? null, rs: r.sk?.rs ?? null, cmo: r.sk?.cmo ?? null });

function Stock({ r, keep, onWatch }: { r: J; keep: J; onWatch: (t: string) => void }) {
  const ls = lights(sk(r)), t = obj(r.traits);
  return <>
    <div className="stats3"><Stat k="Price" v={num(r.price, 2)} /><Stat k={`Since ${day(r.since) ?? MISSING}`} v={movePct(r.since_gain)} cls={(r.since_gain ?? 0) >= 0 ? "up" : "dn"} /><Stat k="Rank now" v={r.rank_now ?? MISSING} sub={`${r.rank ?? MISSING} when picked`} /></div>
    <Card title="The past year" grow><Chart option={{
      grid: { left: 40, right: 8, top: 8, bottom: 8 }, xAxis: { type: "category", show: false, data: arr(r.spark).map((_, i) => i) }, yAxis: { type: "value", scale: true },
      series: [{ type: "line", data: arr(r.spark), lineStyle: { color: css("--blue") }, areaStyle: { opacity: 0.08 },
        markLine: isNum(r.avg) ? { symbol: "none", silent: true, label: { formatter: "10-month average", position: "insideStartTop", fontSize: 10, color: css("--amber"), textBorderWidth: 0 }, lineStyle: { color: css("--amber") }, data: [{ yAxis: r.avg }] } : undefined }],
    }} /></Card>
    <Card title="Your SK template, monthly"><div className="stats3">{SK_NAMES.map((n, i) => <Stat key={n} k={n} v={<><Dot t={TONE[ls[i]]} /> {i === 2 && isNum(r.sk?.cmo) ? num(r.sk.cmo, 0) : WORD[ls[i]]}</>} />)}</div></Card>
    <Card title="Company accounts"><div className="stats3"><Stat k="Profit / assets" v={movePct(t.operating)} cls={isNum(t.operating) ? (t.operating > 0 ? "up" : "dn") : ""} /><Stat k="Assets grew" v={movePct(t.assets_up)} /><Stat k="New shares" v={movePct(t.shares_up)} /></div>
      {t.burning && <p className="tiny am">Loses money and grows its assets fast: small companies like this did worst from 1963 to 2009.</p>}</Card>
    <p className="tiny dim">Leaves at a month-end pick when it falls out of the best {keep ?? 40} or closes under its 10-month average.</p>
    <button className="plink" onClick={() => onWatch(r.t)}>+ watch</button>
  </>;
}

function Test({ x, wide }: { x: J; wide: boolean }) {
  const g = obj(x.growth), f = obj(x.fund), st = obj(x.stays);
  const color = { leaders: css("--green"), spy: css("--blue"), sk: css("--amber") };
  const chart = <Card title="$1 since 1995, after costs" right={<Chip t="n">heuristic</Chip>} grow><Chart option={{
    grid: { left: 40, right: 8, top: 24, bottom: 20 }, tooltip: { trigger: "axis", valueFormatter: (v: unknown) => `$${Number(v).toFixed(1)}` }, legend: { top: 0, itemWidth: 12 },
    xAxis: { type: "category", data: arr(g.m), axisLabel: { formatter: (s: string) => s.slice(0, 4) } }, yAxis: { type: "log", axisLabel: { formatter: "${value}", color: css("--dim"), fontSize: 10 }, splitLine: { lineStyle: { color: css("--line") } } },
    series: ([["leaders", "Leaders"], ["spy", "S&P 500 fund"], ["sk", "SK alone"]] as const).map(([k, name]) => ({ name, type: "line", data: arr(g[k]), lineStyle: { color: color[k] }, itemStyle: { color: color[k] } })),
  }} /></Card>;
  const list = arr(x.compare), top = Math.max(1, ...list.map((c) => c["2010-now"]?.year ?? 0));
  const bars = <Card title="A year since 2010" right={<span className="dim">worst fall</span>}>
    {list.map((c) => { const p = obj(c["2010-now"]); return <div key={c.key} className="ldr"><span>{c.label}</span><div className="pl-bar"><b className={c.key === "leaders" ? "g" : ""} style={{ width: `${((p.year ?? 0) / top) * 100}%`, background: c.key === "leaders" ? undefined : "var(--blue)" }} /></div><b className="num">{num(p.year, 1)}%</b><em className="num dn">{num(p.fall, 0)}%</em></div>; })}
  </Card>;
  const words = <p className="tiny dim">The lead over the index fund could be luck (t = {num(x.t, 2)}; about 2 is the usual bar), and only stocks that still trade were tested, which flatters it. {num(st.win, 0)}% of {num(st.n, 0)} stays made money. {f.t} does the same in one fund: {num(f.year, 1)}% a year since {f.since}, the S&amp;P 500 {num(f.spy_year, 1)}%.</p>;
  return wide ? <div className="grid2"><div className="col fill">{chart}</div><div className="col fill">{bars}{words}</div></div> : <div className="col fill">{chart}{bars}{words}</div>;
}
