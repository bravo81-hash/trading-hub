// Ideas on the phone: what the hub would trade (Index, Stocks), the market behind it, and every strategy (Strategies.tsx).
import { day, num, pct } from "../ui/fmt";
import { emptyText } from "./asof";
import { Chart, css, Spark } from "./chart";
import type { J } from "./data";
import { Dips } from "./Dips";
import { arr, isNum, obj } from "./h";
import { useState } from "react";
import { Leaders } from "./Leaders";
import { Market } from "./Market";
import { Strategies } from "./Strategies";
import { scanOld } from "./desk/finds";
import { chartsOld } from "../tabs/stocks/built";
import { todo } from "./todo";
import { Card, Chip, Dot, IdeaPrice, MISSING, Paged, Pills, Sheet, useSub } from "./ui";

type P = IdeasProps;
export type IdeasProps = { d: J; wide: boolean; flagged: Set<string>; onNote: (ref: string, kind?: "note" | "flag" | "watch") => void };

/** Today › Go / no-go: the day's verdict, the checks behind it and the size each strategy is allowed. */
export function GoNoGo({ d, wide }: { d: J; wide: boolean }) {
  const dec = obj(d.decision), v = obj(dec.verdict), rd = obj(dec.readiness);
  const checks = arr(d.session?.checks);
  const fams = arr(dec.families);
  const risk = isNum(rd.risk) ? rd.risk : null, base = isNum(rd.base) ? rd.base : null;
  const head = (
    <Card className={`verdict t-${v.tone ?? "n"}`} title="Verdict" right={<b>{v.size ?? ""}</b>}>
      <div className="vlabel"><Dot t={v.tone} /> {v.label ?? MISSING}</div>
      <p className="vwhy">{v.why}</p>
      {risk != null && base != null && (
        <div className="rrisk"><span className="dim tiny">5-day 5% drop odds now {pct(risk, false, 0)} vs usual {pct(base, false, 0)}</span>
          <div className="pl-bar"><b className={risk > base * 1.5 ? "r" : "a"} style={{ width: `${Math.min(100, risk * 2)}%` }} /><i style={{ left: `${Math.min(100, base * 2)}%` }} /></div>
          <span className="dim tiny">{rd.why}</span></div>
      )}
    </Card>
  );
  const ck = (
    <Card title="Checks, as the PC last saw them" grow>
      <Paged items={checks} rowH={46} cols={wide ? 1 : 2} render={(c) => (
        <div key={c.id} className="check"><Dot t={c.state} /><div><b>{c.label}</b><span className="dim tiny" title={c.sub}>{c.value ?? c.because ?? c.sub ?? MISSING}{wide && c.asof ? ` · ${c.asof}` : ""}</span></div></div>
      )} />
    </Card>
  );
  const fam = (
    <Card title="Strategy families" grow>
      <Paged items={fams} rowH={64} render={(f) => (
        <div key={f.family} className="fam"><div className="tr-top"><b><Dot t={f.state} /> {f.label}</b><span>{f.size}</span></div>
          {f.warn && <div className={`tiny ${f.warn_tone === "r" ? "dn" : "wa"}`} title={f.warn}>! {f.warn}</div>}
          <div className="syms">{Object.entries(obj(f.by_sym)).map(([s, x]: [string, J]) => <Chip key={s} t={x.state}>{s}: {x.size}</Chip>)}</div></div>
      )} />
    </Card>
  );
  return wide ? <div className="grid2"><div className="col fill">{head}{ck}</div><div className="col fill">{fam}</div></div> : <div className="col fill">{head}{ck}{fam}</div>;
}

export function IndexChart({ d }: { d: J }) {
  const ch = obj(d.session?.charts), spx = arr(ch.spx), band = obj(ch.band);
  return (
    <Card title="SPX, 60 sessions, ±1 SD week" right={<span className="dim">VIX {num(band.vix, 1)}</span>} grow>
      <Chart option={{
        grid: { left: 44, right: 8, top: 8, bottom: 20 }, tooltip: { trigger: "axis" },
        xAxis: { type: "category", data: spx.map((p) => p[0]), axisLabel: { formatter: (s: string) => day(s)?.slice(4) ?? s } },
        yAxis: { type: "value", scale: true },
        series: [{ type: "line", data: spx.map((p) => p[1]), lineStyle: { color: css("--blue") },
          markArea: isNum(band.spot) && isNum(band.sd_week) ? { silent: true, itemStyle: { color: css("--blue"), opacity: 0.08 }, data: [[{ yAxis: band.spot - band.sd_week }, { yAxis: band.spot + band.sd_week }]] } : undefined }],
      }} />
    </Card>
  );
}

function Index({ d, wide, onNote, flagged }: P) {
  const cards = arr(d.decision?.cards), cells = arr(d.index?.cells);
  const chart = <IndexChart d={d} />;
  const list = (
    <Card title="Index candidates" right={<span className="dim">{d.index?.model ? "model prices" : "live chain"}</span>} grow>
      <Paged items={cards.length ? cards : cells} rowH={wide ? 92 : 84} render={(c, i) => (
        <div key={c.id ?? i} className="icard"><div className="tr-top"><b><Dot t={c.state ?? (c.checks_ok ? "ok" : "fail")} /> {c.label ?? `${c.sym} ${c.structure}`}</b><span>{c.size ?? (c.rank ? `#${c.rank}` : "")}</span></div>
          <div className="dim tiny">{c.what ?? c.best?.label ?? ""}{isNum(c.score) ? ` · score ${c.score}` : ""}</div>
          <div className="tr-bot"><span className={c.warn ? `tiny ${c.warn_tone === "r" ? "dn" : "wa"}` : "dim tiny"}>{c.warn ? `! ${c.warn}` : c.why ?? (c.checks_n ? `${c.checks_passed}/${c.checks_n} checks` : "")}</span>{c.label && <FlagLink id={c.label} {...{ onNote, flagged }} />}</div></div>
      )} empty={emptyText(d, "index/pick", "No Index candidates in the PC copy.")} />
    </Card>
  );
  return wide ? <div className="grid2"><div className="col fill">{list}</div><div className="col fill">{chart}</div></div> : <div className="col fill">{chart}{list}</div>;
}

function Stocks({ d, wide, onNote, flagged }: P) {
  const rows = arr(d.stocks?.ideas);
  const counts = obj(d.stocks?.idea_counts), rg = obj(d.stocks?.regime), old = scanOld(d), part = old ? null : chartsOld(d.stocks?.ideas_run);
  return (
    <div className="col fill">
      <div className="rowx">{Object.entries(counts).map(([k, v]) => <Chip key={k} t={k === "Take" ? "ok" : k === "Watch" ? "warn" : "n"}>{k} {String(v)}</Chip>)}
        <span className="dim tiny">{rg.label ? `${rg.label} · ` : ""}{d.stocks?.ideas_at ?? ""}</span>{old && <span className="am tiny">The scan is too old: {old}</span>}{part && <span className="am tiny">{part}</span>}</div>
      <Paged items={rows} rowH={92} cols={wide ? 2 : 1} render={(r) => {
        const sg = obj(r.signal);
        return (
          <div key={r.ticker} className="idea">
            <div className="tr-top"><b>{r.ticker}</b><Chip t={r.verdict === "Take" ? (old ? "warn" : "ok") : r.verdict === "Watch" ? "warn" : "n"}>{r.verdict ?? r.state}</Chip><span className="num"><IdeaPrice r={r} /></span></div>
            <div className="idea-mid"><Spark ys={arr(sg.spark)} w={96} h={28} /><div className="tiny"><b>{sg.setup ?? r.state}</b><br /><span className="dim">{sg.one_line ?? ""}</span></div></div>
            <div className="tr-bot"><span className="dim tiny">{r.best?.name ?? [r.skip_why ?? r.verdict_why ?? []].flat().join("; ")}</span>
              <button className="plink" onClick={() => onNote(r.ticker, "watch")}>+ watch</button><FlagLink id={r.ticker} {...{ onNote, flagged }} /></div>
          </div>
        );
      }} empty={emptyText(d, "stocks/ideas", "No ideas in the PC copy.")} />
    </div>
  );
}

export function FlagLink({ id, onNote, flagged }: { id: string; onNote: P["onNote"]; flagged: Set<string> }) {
  return flagged.has(id) ? <span className="flagged tiny">⚑ flagged</span> : <button className="plink" onClick={() => onNote(id, "flag")}>⚑ flag</button>;
}

const NONE = new Set<string>();
export const IDEAS = ["index", "stocks", "dips", "leaders", "market", "strategies"] as const;

/** One of these pages, by the address it is remembered under. */
export function IdeasPage({ at, ...p }: P & { at: string }) {
  return at === "index" ? <Index {...p} /> : at === "stocks" ? <Stocks {...p} /> : at === "dips" ? <Dips d={p.d} wide={p.wide} /> : at === "leaders" ? <Leaders d={p.d} wide={p.wide} onWatch={(t) => p.onNote(t, "watch")} />
    : at === "market" ? <Market {...p} /> : <Strategies d={p.d} wide={p.wide} />;
}

export function Ideas(p: P) {
  const [s, set] = useSub("ideas", IDEAS);
  return (
    <div className="screen">
      <Pills value={s} on={set} options={[{ id: "index", label: "Index" }, { id: "stocks", label: "Stocks", n: obj(p.d.stocks?.idea_counts).Take }, { id: "dips", label: "Dips", n: todo(p.d, NONE).filter((x) => x.kind === "dip").length }, { id: "leaders", label: "Leaders" }, { id: "market", label: "Market" }, { id: "strategies", label: "Strategies" }]} />
      <IdeasPage at={s} {...p} />
    </div>
  );
}
