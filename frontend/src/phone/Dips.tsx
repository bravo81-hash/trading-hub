// Index dips on the phone (G30): the PC's answer for SPY, QQQ and IWM at the next US open, to look at. Orders go into TWS by hand.
import { useEffect, useState } from "react";
import { dipAt, dipLine, dipLoad, dipPill, opensAt, type DipRow } from "../tabs/stocks/dipwords";
import { day, money, num, pct, signClass } from "../ui/fmt";
import { emptyText } from "./asof";
import { Chart, css, Spark } from "./chart";
import type { J } from "./data";
import { arr } from "./h";
import { Card, Chip, Dot, Paged, Sheet, Stat } from "./ui";

const VIEW = "stocks/bounce?live=false";
const T: Record<string, string> = { g: "ok", a: "warn", r: "fail", b: "blue", n: "n" };
const TEST: Record<string, string> = { trend: "Over 200-day", rising50: "50-day rising", rsi2: "RSI(2) under 10" };

function Say({ r }: { r: DipRow & { over: boolean } }) {
  if (r.over) return <Chip t="warn">Old answer</Chip>;
  const p = dipPill(r);
  return <Chip t={T[p.tone]}>{p.text}</Chip>;
}
const words = (r: DipRow & { over: boolean }) => (r.over ? "A newer US day has closed since. The PC's next copy brings the new answer." : r.status !== "ok" ? r.why ?? "No answer from the PC." : dipLine(r));

function Shares({ r }: { r: DipRow }) {
  const xs = arr(r.accounts);
  if (r.passed || (r.action !== "buy" && r.action !== "add")) return null;
  if (!xs.length) return <span className="dim tiny">Shares not known: TWS wasn't connected.</span>;
  return <div className="syms">{xs.map((a) => <Chip key={a.name} t={a.n == null || a.why ? "warn" : "n"}>{a.name}: <b className="num">{a.n == null ? "—" : `${num(a.n)} shares`}</b></Chip>)}</div>;
}

function Tests({ r }: { r: DipRow }) {
  return <div className="syms">{arr(r.tests).map((x) => <span key={x.key} className="tiny dim"><Dot t={x.pass ? "ok" : "n"} /> {TEST[x.key]}{x.key === "rsi2" ? ` (${num(x.value, 1)})` : ""}</span>)}</div>;
}

/** One ETF: the answer, the picture, and how many shares per account. */
export function DipDetail({ r: raw }: { r: DipRow }) {
  const r = dipAt(raw, Date.now()), c = r.chart, t = r.trade;
  const mark = (xs: [string, number][], color: string, down = false) => arr(xs).map(([d, y]) => ({ coord: [d, y], itemStyle: { color: css(color) }, symbol: "triangle", symbolRotate: down ? 180 : 0, symbolSize: 10 }));
  return (
    <div className="tdetail">
      <div className="rowx"><Say r={r} />{r.strict && <Chip t="n">strict signal too</Chip>}<span className="dim tiny">after {day(r.as_of) ?? "—"}</span></div>
      <p>{words(r)}</p>
      {r.status === "ok" && <><Tests r={r} />
        {c && <div style={{ flex: 1, minHeight: 170 }}><Chart option={{
          grid: [{ left: 40, right: 8, top: 8, height: "56%" }, { left: 40, right: 8, top: "74%", bottom: 18 }], tooltip: { trigger: "axis" },
          xAxis: [{ type: "category", data: c.t, axisLabel: { show: false } }, { type: "category", data: c.t, gridIndex: 1, axisLabel: { formatter: (s: string) => day(s)?.slice(4) ?? s } }],
          yAxis: [{ type: "value", scale: true }, { type: "value", min: 0, max: 100, interval: 50, gridIndex: 1 }],
          series: [{ name: "Close", type: "line", data: c.c, lineStyle: { color: css("--blue") }, markPoint: { label: { show: false }, data: [...mark(c.buys, "--green"), ...mark(c.adds, "--teal"), ...mark(c.sells, "--amber", true)] } },
            { name: "200-day", type: "line", data: c.sma200, lineStyle: { color: css("--amber"), width: 1.2 } },
            { name: "RSI(2)", type: "line", data: c.rsi2, xAxisIndex: 1, yAxisIndex: 1, lineStyle: { color: css("--violet"), width: 1.2 }, markLine: { symbol: "none", silent: true, label: { show: false }, data: [{ yAxis: 10, lineStyle: { color: css("--green") } }, { yAxis: 70, lineStyle: { color: css("--amber") } }] } }],
        }} /></div>}
        <span className="tiny dim"><b style={{ color: "var(--blue)" }}>Close</b> · <b style={{ color: "var(--amber)" }}>200-day</b> · <b style={{ color: "var(--violet)" }}>RSI(2)</b>, buy under 10, sell over 70</span>
        <Shares r={r} />
        {!r.passed && (r.action === "buy" || r.action === "add") && arr(r.accounts).filter((a) => a.why).map((a) => <span key={a.name} className="tiny dim">{a.name}: {a.why}</span>)}
        {t?.buy != null && <div className="stats4"><Stat k="Bought" v={money(t.buy)} sub={day(t.buy_day)} /><Stat k="Since then" v={pct(t.move_pct, true)} cls={signClass(t.move_pct)} sub="in the test" /><Stat k="Time left" v={r.action === "sell" ? "ends" : `${t.days_left} days`} /><Stat k="Close" v={money(r.price)} /></div>}
      </>}
    </div>
  );
}

export function Dips({ d, wide }: { d: J; wide: boolean }) {
  const rows: DipRow[] = arr(d.dips?.rows);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 30_000); return () => clearInterval(t); }, []);
  const [sel, setSel] = useState<string | null>(null);
  const at = rows.map((r) => dipAt(r, now)), it = at.find((r) => r.ticker === sel) ?? (wide ? at[0] : undefined), due = at.find((r) => r.due), load = dipLoad(d.dips ?? {});
  const list = (
    <div className="col fill">
      {due && !due.over && <Card title={due.passed ? "This open has passed" : "Orders in TWS before"} right={<span className="dim tiny">{d.dips?.size?.half ? "half size, first 20 trades" : "full size"}</span>}><div className="vlabel num">{opensAt(due.due)} <span className="dim tiny">{due.due?.et}</span></div>{load && <span className={`tiny ${load.over ? "wa" : "dim"}`}>{load.text}</span>}</Card>}
      <Paged items={at} rowH={118} render={(r) => (
        <div key={r.ticker} className={`trow ${wide && it?.ticker === r.ticker ? "sel" : ""}`} onClick={() => setSel(r.ticker)}>
          <div className="tr-top"><b>{r.ticker}{r.strict && <span className="dim tiny">strict too</span>}</b><Spark ys={arr(r.chart?.c)} w={84} h={24} /><Say r={r} /></div>
          <span className="dim tiny clamp2">{words(r)}</span>
          {r.over ? null : (r.action === "buy" || r.action === "add") && !r.passed ? <Shares r={r} /> : <Tests r={r} />}
        </div>)} empty={emptyText(d, VIEW, "The PC's copy has no dips in it yet.")} />
    </div>
  );
  if (wide) return <div className="grid2">{list}<div className="col fill">{it && <Card title={`${it.ticker} dip`} grow><DipDetail r={it} /></Card>}</div></div>;
  return <>{list}<Sheet open={!!it} onClose={() => setSel(null)} title={it ? `${it.ticker} dip` : ""}>{it && <DipDetail key={it.ticker} r={it} />}</Sheet></>;
}
