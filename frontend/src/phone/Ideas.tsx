// Ideas on the phone: what the hub would trade (Index, Stocks), the market behind it, the rules, and the Desk page.
import { day, num, pct } from "../ui/fmt";
import { emptyText } from "./asof";
import { Chart, css, Spark } from "./chart";
import type { J } from "./data";
import { arr, isNum, obj } from "./h";
import { useState } from "react";
import { Desk } from "./Desk";
import { Market } from "./Market";
import { Card, Chip, CloseNote, Dot, MISSING, Paged, Pills, Sheet, useSub } from "./ui";

type P = { d: J; wide: boolean; flagged: Set<string>; onNote: (ref: string, kind?: "note" | "flag" | "watch") => void };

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
        <div key={c.id} className="check"><Dot t={c.state} /><div><b>{c.label}</b><span className="dim tiny">{c.value}{wide && c.asof ? ` · ${c.asof}` : ""}</span></div></div>
      )} />
    </Card>
  );
  const fam = (
    <Card title="Strategy families" grow>
      <Paged items={fams} rowH={64} render={(f) => (
        <div key={f.family} className="fam"><div className="tr-top"><b><Dot t={f.state} /> {f.label}</b><span>{f.size}</span></div>
          <div className="syms">{Object.entries(obj(f.by_sym)).map(([s, x]: [string, J]) => <Chip key={s} t={x.state}>{s}: {x.size}</Chip>)}</div></div>
      )} />
    </Card>
  );
  return wide ? <div className="grid2"><div className="col fill">{head}{ck}</div><div className="col fill">{fam}</div></div> : <div className="col fill">{head}{ck}{fam}</div>;
}

function Index({ d, wide, onNote, flagged }: P) {
  const cards = arr(d.decision?.cards), cells = arr(d.index?.cells);
  const ch = obj(d.session?.charts), spx = arr(ch.spx), band = obj(ch.band);
  const chart = (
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
  const list = (
    <Card title="Index candidates" right={<span className="dim">{d.index?.model ? "model prices" : "live chain"}</span>} grow>
      <Paged items={cards.length ? cards : cells} rowH={wide ? 92 : 84} render={(c, i) => (
        <div key={c.id ?? i} className="icard"><div className="tr-top"><b><Dot t={c.state ?? (c.checks_ok ? "ok" : "fail")} /> {c.label ?? `${c.sym} ${c.structure}`}</b><span>{c.size ?? (c.rank ? `#${c.rank}` : "")}</span></div>
          <div className="dim tiny">{c.what ?? c.best?.label ?? ""}{isNum(c.score) ? ` · score ${c.score}` : ""}</div>
          <div className="tr-bot"><span className="dim tiny">{c.why ?? (c.checks_n ? `${c.checks_passed}/${c.checks_n} checks` : "")}</span>{c.label && <FlagLink id={c.label} {...{ onNote, flagged }} />}</div></div>
      )} empty={emptyText(d, "index/pick", "No Index candidates in the PC copy.")} />
    </Card>
  );
  return wide ? <div className="grid2"><div className="col fill">{list}</div><div className="col fill">{chart}</div></div> : <div className="col fill">{chart}{list}</div>;
}

function Stocks({ d, wide, onNote, flagged }: P) {
  const rows = arr(d.stocks?.ideas);
  const counts = obj(d.stocks?.idea_counts), rg = obj(d.stocks?.regime);
  return (
    <div className="col fill">
      <div className="rowx">{Object.entries(counts).map(([k, v]) => <Chip key={k} t={k === "Take" ? "ok" : k === "Watch" ? "warn" : "n"}>{k} {String(v)}</Chip>)}
        <span className="dim tiny">{rg.label ? `${rg.label} · ` : ""}{d.stocks?.ideas_at ?? ""}</span></div>
      <Paged items={rows} rowH={92} cols={wide ? 2 : 1} render={(r) => {
        const sg = obj(r.signal);
        return (
          <div key={r.ticker} className="idea">
            <div className="tr-top"><b>{r.ticker}</b><Chip t={r.verdict === "Take" ? "ok" : r.verdict === "Watch" ? "warn" : "n"}>{r.verdict ?? r.state}</Chip><span className="num">{num(r.close, 2)}<CloseNote kind={r.close_kind} /></span></div>
            <div className="idea-mid"><Spark ys={arr(sg.spark)} w={96} h={28} /><div className="tiny"><b>{sg.setup ?? r.state}</b><br /><span className="dim">{sg.one_line ?? ""}</span></div></div>
            <div className="tr-bot"><span className="dim tiny">{r.best?.label ?? r.best?.name ?? r.verdict_why ?? ""}</span>
              <button className="plink" onClick={() => onNote(r.ticker, "watch")}>+ watch</button><FlagLink id={r.ticker} {...{ onNote, flagged }} /></div>
          </div>
        );
      }} empty={emptyText(d, "stocks/ideas", "No ideas in the PC copy.")} />
    </div>
  );
}

function FlagLink({ id, onNote, flagged }: { id: string; onNote: P["onNote"]; flagged: Set<string> }) {
  return flagged.has(id) ? <span className="flagged tiny">⚑ flagged</span> : <button className="plink" onClick={() => onNote(id, "flag")}>⚑ flag</button>;
}

const VERDICT_T: Record<string, string> = { same: "ok", matches: "ok", differs: "warn", rejected: "fail", untested: "n" };

function Rules({ d, wide }: { d: J; wide: boolean }) {
  const rows = arr(d.playbooks);
  const [open, setOpen] = useState<J | null>(null);
  const line = (k: string, a?: string, b?: string) => (
    <div key={k} className="cmp"><span className="dim tiny">{k}</span><p><b className="tiny">Hub rule</b> {a ?? MISSING}</p><p className="dim"><b className="tiny">Playbook</b> {b ?? MISSING}</p></div>
  );
  return (
    <div className="col fill">
      <Card className="verdict t-n"><p className="vwhy">The hub rule is the rule. A playbook that differs is reference only, not tested in the hub. Tap a card for the side-by-side.</p></Card>
      <Paged items={rows} rowH={wide ? 92 : 84} cols={wide ? 2 : 1} render={(r) => (
        <div key={r.id} className="rulecard" onClick={() => setOpen(r)}>
          <div className="tr-top"><b>{r.name}</b><Chip t={VERDICT_T[r.verdict] ?? "n"}>{r.verdict_label ?? r.verdict ?? MISSING}</Chip></div>
          <div className="rule3"><span><i>Entry</i>{r.hub?.entry ?? MISSING}</span><span><i>Target</i>{r.hub?.target ?? MISSING}</span><span><i>Defense</i>{r.hub?.defense ?? MISSING}</span></div>
        </div>
      )} empty="No playbooks in the PC copy." />
      <Sheet open={!!open} onClose={() => setOpen(null)} title={open?.name ?? ""}>
        {open && <>
          <div className="rowx"><Chip t={VERDICT_T[open.verdict] ?? "n"}>{open.verdict_label ?? open.verdict}</Chip><Chip t={open.hub?.status === "tested" ? "ok" : "n"}>hub rule {open.hub?.status ?? "?"}</Chip></div>
          {line("Entry", open.hub?.entry, open.book?.entry)}
          {line("Target", open.hub?.target, open.book?.target)}
          {line("Defense", open.hub?.defense, open.book?.defense)}
          {(open.book?.best_time || open.book?.worst_time) && <div className="cmp"><span className="dim tiny">Timing (playbook)</span><p className="up">{open.book?.best_time}</p><p className="dn">{open.book?.worst_time}</p></div>}
          {arr(open.differences).length > 0 && <div className="cmp"><span className="dim tiny">Differences</span>{arr(open.differences).map((x: string, i: number) => <p key={i}>• {x}</p>)}</div>}
          <p className="tiny dim">Source: {open.book?.source ?? MISSING}. Hub basis: {open.hub?.basis ?? MISSING}</p>
        </>}
      </Sheet>
    </div>
  );
}

export const IDEAS = ["index", "stocks", "market", "rules", "desk"] as const;

export function Ideas(p: P) {
  const [s, set] = useSub("ideas", IDEAS);
  return (
    <div className="screen">
      <Pills value={s} on={set} options={[{ id: "index", label: "Index" }, { id: "stocks", label: "Stocks", n: obj(p.d.stocks?.idea_counts).Take }, { id: "market", label: "Market" }, { id: "rules", label: "Rules" }, { id: "desk", label: "Desk" }]} />
      {s === "index" && <Index {...p} />}
      {s === "stocks" && <Stocks {...p} />}
      {s === "market" && <Market {...p} />}
      {s === "rules" && <Rules {...p} />}
      {s === "desk" && <Desk d={p.d} wide={p.wide} />}
    </div>
  );
}
