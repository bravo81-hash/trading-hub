// The detail views behind the market readings (Readings.tsx): D1 regime (heuristic), D2 big-move (validated), D3 size call.
import { useState } from "react";
import { useCalendarsOn } from "../../shell/context";
import { Missing, Pill, Table } from "../../ui/components";
import { FitTable } from "../../ui/fit";
import { num, pct } from "../../ui/fmt";
import { J, kindTone, sizeLabel, sizeTone } from "./data";

export function RegimeDetail({ b }: { b: J }) {
  return (
    <div style={{ display: "grid", gap: 8 }}>
      <p>{b.lean}</p>
      <Table rows={Object.entries(b.indexes ?? {}) as [string, J][]} rowKey={([k]) => k} columns={[
        { key: "i", label: "Index", render: ([k]) => k },
        { key: "50", label: "vs 50d", align: "r", render: ([, v]) => <span className="num">{pct(v.vs50, true)}</span> },
        { key: "200", label: "vs 200d", align: "r", render: ([, v]) => <span className="num">{pct(v.vs200, true)}</span> },
        { key: "d", label: "Dist. days", align: "r", render: ([, v]) => <span className="num">{v.dist_days ?? <Missing why="no bars" />}</span> }]} />
      <div className="note">VIX {num(b.vix?.level, 2)} · 5-day change {num(b.vix?.chg5, 2, true)} · 1y rank {pct(b.vix?.pct_rank_1y, false, 0)}</div>
      {(b.notes ?? []).map((n: string) => <div key={n} className="note">{n}</div>)}
    </div>
  );
}

export function BigMoveDetail({ b }: { b: J }) {
  return (
    <div style={{ display: "grid", gap: 8 }}>
      {(b.banners ?? []).map((x: J, i: number) => <div key={i} className="card"><Pill tone={x.level === "danger" ? "r" : x.level === "warn" ? "a" : "b"}>{x.level}</Pill> {x.text}</div>)}
      <Table rows={b.signals as J[]} rowKey={(s) => s.id} columns={[
        { key: "s", label: "Signal", render: (s) => <>{s.on === null ? <Pill tone="n">unknown</Pill> : <Pill tone={s.on ? "a" : "n"}>{s.on ? "on" : "off"}</Pill>} {s.label}</> },
        { key: "v", label: "Now", render: (s) => <span className="muted">{s.value}</span> },
        { key: "h", label: "Hit rate", align: "r", render: (s) => <span className="num">{pct(s.precision_pct)}</span> },
        { key: "l", label: "Lift", align: "r", render: (s) => <span className="num">{num(s.lift, 1)}×</span> }]} />
      <div className="note">Independent signals on: {b.n_on} (nested signals counted once). Base rate {pct(b.base_rate_pct, false, 2)}.</div>
    </div>
  );
}

/** `page`: on a page, which must not scroll, each reason is cut to two lines; a click on the row shows all of it in place of
 *  the inputs. A drawer shows it whole. */
export function ReadinessDetail({ r, page }: { r: J; page?: boolean }) {
  const [pick, setPick] = useState<string | null>(null);
  const one = page ? (r.strategies as J[]).find((s) => s.name === pick) : undefined;
  const cals = useCalendarsOn();
  const Inputs = page ? FitTable<J> : Table<J>;
  return (
    <div style={{ display: "grid", gap: page ? 5 : 8 }}>
      <p>{r.why}</p>
      {one ? <div style={{ display: "grid", gap: 6, lineHeight: 1.45 }}>
        <div><b>{one.name}</b> <Pill tone={sizeTone(one.size)}>{sizeLabel(one.size)}</Pill> <button className="link" onClick={() => setPick(null)}>Back to the inputs</button></div>
        {(one.notes as string[]).map((n, i) => <div key={i}>• {n}</div>)}
      </div> : <Inputs rows={r.inputs as J[]} rowKey={(i) => i.name} columns={[
        { key: "n", label: "Input", render: (i) => <span className={page ? "rd-n" : undefined}>{i.name}</span> },
        { key: "r", label: "Reading", render: (i) => <span className="muted">{i.reading}</span> },
        { key: "d", label: "5% drop odds", align: "r", render: (i) => <span className="num">{i.dd5 == null ? <Missing why="too few cases" /> : pct(i.dd5, false, 0)}</span> },
        { key: "c", label: "n", align: "r", render: (i) => <span className="num">{i.n ?? <Missing why="too few cases" />}</span> }]} />}
      <Table rows={(r.strategies as J[]).filter((s) => cals || !String(s.name).startsWith("Calendar"))} rowKey={(s) => s.name}
        selected={one ? pick : null} onRowClick={page ? (s) => setPick(s.name === pick ? null : s.name) : undefined} columns={[
        { key: "n", label: "Structure", render: (s) => s.name },
        { key: "z", label: "Size", render: (s) => <span title={s.size} style={{ whiteSpace: "nowrap" }}><Pill tone={sizeTone(s.size)}>{sizeLabel(s.size)}</Pill></span> },
        { key: "w", label: "Why", render: (s) => <span className={page ? "note clip2" : "note"} title={page ? "Click for all of it" : undefined}>{s.notes.join(" · ")}</span> }]} />
      {r.opportunities?.length > 0 && <div className="note">Opportunities: {r.opportunities.join("; ")}</div>}
      {r.events?.length > 0 && <div className="note">High-impact releases in 3 days: {r.events.map((e: J) => e.title).join(", ")}</div>}
    </div>
  );
}

export { kindTone };
