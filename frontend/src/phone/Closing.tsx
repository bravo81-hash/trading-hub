// How you close on the phone (I10, 27 Dec 2026): how much of its best result each closed trade kept, early against held, and what holding on would have made.
// The sums are the PC's (story/closeSum.ts).
import { useMemo, useState } from "react";
import { byStrategy, compare, headline, measured, median, share, staying, type Closed, type Side } from "../tabs/story/closeSum";
import { day, num, pct, pnl0, signClass } from "../ui/fmt";
import { emptyText } from "./asof";
import { Chart, css } from "./chart";
import type { J } from "./data";
import { arr, obj } from "./h";
import { Card, Chip, Paged, Pills, Stat } from "./ui";

const HUES = ["--blue", "--violet", "--teal", "--amber", "--green", "--red", "--muted"];
export function HowYouClose({ d, wide }: { d: J; wide: boolean }) {
  const x = obj(d.closing), all: Closed[] = arr(x.trades), [acct, setAcct] = useState("All"), [low, setLow] = useState<"early" | "kind" | "held">("early"), [cut, setCut] = useState("0.5");
  const rows = useMemo(() => all.filter((r) => acct === "All" || r.account === acct), [d, acct]);   // eslint-disable-line react-hooks/exhaustive-deps
  const m = useMemo(() => measured(rows), [rows]), s = useMemo(() => staying(rows), [rows]), c = useMemo(() => compare(rows, +cut), [rows, cut]), kinds = useMemo(() => byStrategy(rows), [rows]);
  const option = useMemo(() => ({ animation: false, grid: { left: 38, right: 14, top: 22, bottom: 18 }, legend: { type: "scroll", top: 0, left: 0, itemHeight: 7, itemWidth: 8 }, tooltip: { trigger: "item", formatter: (p: J) => (p.data?.r ? `<b>${p.data.r.name}</b><br/>${pnl0(p.data.r.pnl)} of ${p.data.r.approx ? "≈" : ""}${pnl0(p.data.r.max)}<br/>${num(p.data.r.days)} days in` : "") },
    xAxis: { type: "value", min: 0, max: 1, axisLabel: { formatter: (v: number) => `${Math.round(100 * v)}%` } }, yAxis: { type: "value", min: -1.5, max: 1.1, interval: 0.5, axisLabel: { formatter: (v: number) => (v > 1 ? "" : share(v)) } },
    series: [...kinds.slice(0, 7).map((kd, i) => ({ name: kd.name, type: "scatter", symbolSize: 8, itemStyle: { color: css(HUES[i]), opacity: 0.85 }, data: m.filter((r) => r.strategy === kd.name).map((r) => ({ value: [Math.min(1, r.used!), Math.max(-1.5, Math.min(1.1, r.kept!))], r })) })),
      { name: "", type: "scatter", data: [], markLine: { symbol: "none", silent: true, label: { show: false }, data: [{ yAxis: 0, lineStyle: { color: css("--dim") } }, { xAxis: +cut, lineStyle: { color: css("--amber"), type: "dashed" } }] } }] }), [m, kinds, cut]);
  if (!all.length) return <Card title="How you close" grow><div className="pempty">{x.why ?? emptyText(d, "story/closeSum", "Not in the PC's copy yet.")}</div></Card>;
  const gap = s.made - s.stay, wins = median(m.filter((r) => (r.pnl ?? 0) > 0).map((r) => r.kept!)), accts = ["All", ...new Set(all.map((r) => r.account))];
  const line = (label: string, f: (z: Side) => string) => <tr key={label}><th>{label}</th><td>{f(c.early)}</td><td>{f(c.late)}</td></tr>, say = (v: number | null, f: (v: number) => string | null) => (v == null ? "—" : f(v) ?? "—");
  const head = <>{accts.length > 2 && <Pills value={acct} on={setAcct} options={accts.map((a) => ({ id: a, label: a }))} />}<Card><div className="stats4"><Stat k="Kept" v={share(median(m.map((r) => r.kept!))) ?? "—"} sub="middle trade" /><Stat k="Winners kept" v={share(wins) ?? "—"} sub="middle winner" /><Stat k="Closing made" v={s.n ? pnl0(gap) : "—"} cls={signClass(gap)} sub="vs holding" /><Stat k="Better closed" v={s.n ? `${s.better} of ${s.n}` : "—"} sub={s.approx ? `${s.approx} approx` : "times"} /></div></Card></>;
  const chart = <Card title="Share of the best result kept" right={<span className="dim">by share of time used</span>} grow><Chart option={option} /></Card>;
  const foot = <Card grow title={<Pills small value={low} on={setLow} options={[{ id: "early", label: "Early or held" }, { id: "kind", label: "By strategy" }, { id: "held", label: "If held on" }]} />}>
    {low === "early" ? <><div className="rowx"><Pills small value={cut} on={setCut} options={["0.25", "0.5", "0.75"].map((v) => ({ id: v, label: `before ${100 * +v}%` }))} /><Chip t={c.verdict === "strong" ? "ok" : c.verdict === "weak" ? "warn" : "n"}>{c.verdict === "strong" ? "hardly luck" : c.verdict === "weak" ? "could be luck" : "too few"}</Chip></div>
      <table className="pcl num"><thead><tr><th /><th>Early</th><th>Held</th></tr></thead><tbody>{line("Trades", (z) => String(z.n))}{line("Won", (z) => say(z.won, (v) => pct(100 * v, false, 0)))}{line("Average result", (z) => say(z.avg, pnl0))}{line("Kept, winners", (z) => share(z.kept) ?? "—")}{line("Made per day held", (z) => say(z.perDay, pnl0))}</tbody></table></>
      : low === "kind" ? <Paged items={kinds} rowH={26} gap={2} empty="No trades." render={(r) => <div key={r.name} className="pcl-k num"><b>{r.name} <span className="dim">{r.n}</span></b><span>won {pct(100 * r.won, false, 0)}</span><span className={signClass(r.kept)}>kept {share(r.kept) ?? "—"}</span></div>} />
        : <Paged items={rows.filter((r) => r.stay != null)} rowH={26} gap={2} empty="No closed trade with one expiry that has passed." render={(r) => <div key={r.key} className="pcl-k num"><b>{r.name}</b><span>{day(r.to)?.replace(/^\w+\s/, "")}</span><span className={signClass((r.pnl ?? 0) - r.stay!)}>{pnl0((r.pnl ?? 0) - r.stay!)}</span></div>} />}</Card>;
  const note = <div className="dim tiny pnote">{headline(rows, (v) => pnl0(v)?.replace("+", "") ?? "")} A tent is meant to be closed far below its peak.{x.n > all.length ? ` The newest ${all.length} of ${x.n}.` : ""}</div>;
  return wide ? <div className="grid2"><div className="col fill">{head}{chart}</div><div className="col fill">{foot}{note}</div></div> : <div className="col fill">{head}{chart}{foot}{note}</div>;
}
