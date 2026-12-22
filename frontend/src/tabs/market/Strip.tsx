// Market refresh control, and the detail views of the context strip: D1 regime (heuristic), D2 big-move (validated), D3 size call.
import { useState } from "react";
import { useCalendarsOn } from "../../shell/context";
import { postJSON } from "../../ui/api";
import { Missing, Pill, Table } from "../../ui/components";
import { num, pct } from "../../ui/fmt";
import { Fresh, J, kindTone, sizeLabel, sizeTone, useGet } from "./data";

/** Market's refresh control. The regime / big-move / readiness / VIX readings themselves are the shell's one context
 * strip (shell/ContextStrip.tsx) on every tab since 6 Dec; this file keeps their detail views. */
export function Strip({ onRefreshed }: { onRefreshed: () => void }) {
  const rd = useGet("/api/market/readiness");
  const reg = useGet("/api/market/regime");
  const [busy, setBusy] = useState<string | null>(null);
  const refresh = () => {
    setBusy("Refreshing sources…");
    postJSON<J>("/api/market/refresh").then((o) => {
      const bad = Object.entries(o).filter(([, v]) => v && typeof v === "object" && "error" in (v as object)).map(([k]) => k);
      setBusy(bad.length ? `Failed: ${bad.join(", ")} (kept last good data)` : null);
      reg.reload(); rd.reload(); onRefreshed();
    }).catch((e) => setBusy(`Refresh failed: ${e.message}`));
  };
  return (
    <span style={{ display: "flex", gap: 8, alignItems: "center", marginLeft: "auto", minWidth: 0 }}>
      <span className="note" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", minWidth: 0 }} title={rd.data?.events_feed?.note || undefined}>{busy ?? (rd.data?.events_feed?.note || "")}</span>
      <span style={{ display: "inline-flex", gap: 6, flexShrink: 0, whiteSpace: "nowrap" }}><Fresh src="cboe" label="CBOE" /> <Fresh src="yahoo" label="Yahoo" /></span>
      
      <button className="btn" style={{ whiteSpace: "nowrap", flexShrink: 0, padding: "4px 10px" }} title="Refresh market data: pulls CBOE, Yahoo, calendars and breadth members. Missing sources stay missing (never zero)." onClick={refresh} disabled={!!busy && busy.startsWith("Refreshing")}>↻ Refresh</button>
    </span>
  );
}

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

export function ReadinessDetail({ r }: { r: J }) {
  const cals = useCalendarsOn();
  return (
    <div style={{ display: "grid", gap: 8 }}>
      <p>{r.why}</p>
      <Table rows={r.inputs as J[]} rowKey={(i) => i.name} columns={[
        { key: "n", label: "Input", render: (i) => i.name },
        { key: "r", label: "Reading", render: (i) => <span className="muted">{i.reading}</span> },
        { key: "d", label: "5% drop odds", align: "r", render: (i) => <span className="num">{i.dd5 == null ? <Missing why="too few cases" /> : pct(i.dd5, false, 0)}</span> },
        { key: "c", label: "n", align: "r", render: (i) => <span className="num">{i.n ?? <Missing why="too few cases" />}</span> }]} />
      <Table rows={(r.strategies as J[]).filter((s) => cals || !String(s.name).startsWith("Calendar"))} rowKey={(s) => s.name} columns={[
        { key: "n", label: "Structure", render: (s) => s.name },
        { key: "z", label: "Size", render: (s) => <span title={s.size}><Pill tone={sizeTone(s.size)}>{sizeLabel(s.size)}</Pill></span> },
        { key: "w", label: "Why", render: (s) => <span className="note">{s.notes.join(" · ")}</span> }]} />
      {r.opportunities?.length > 0 && <div className="note">Opportunities: {r.opportunities.join("; ")}</div>}
      {r.events?.length > 0 && <div className="note">High-impact releases in 3 days: {r.events.map((e: J) => e.title).join(", ")}</div>}
    </div>
  );
}

export { kindTone };
