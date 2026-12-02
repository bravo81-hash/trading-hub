// Regime & readiness strip: D1 banner (heuristic), D2 big-move signals (validated), D3 size call.
import { useState } from "react";
import { postJSON } from "../../ui/api";
import { Info, Missing, Pill, Table, Tag, Tile } from "../../ui/components";
import { num, pct } from "../../ui/fmt";
import { useHub } from "../../shell/context";
import { Fresh, J, bandTone, kindTone, sizeLabel, sizeTone, toneOf, unknownSize, useGet } from "./data";

export function Strip({ onRefreshed }: { onRefreshed: () => void }) {
  const { openDrawer } = useHub();
  const reg = useGet("/api/market/regime");
  const rd = useGet("/api/market/readiness");
  const [busy, setBusy] = useState<string | null>(null);
  const banner = reg.data?.banner, big = reg.data?.big_move, r = rd.data;
  const refresh = () => {
    setBusy("Refreshing sources…");
    postJSON<J>("/api/market/refresh").then((o) => {
      const bad = Object.entries(o).filter(([, v]) => v && typeof v === "object" && "error" in (v as object)).map(([k]) => k);
      setBusy(bad.length ? `Failed: ${bad.join(", ")} (kept last good data)` : null);
      reg.reload(); rd.reload(); onRefreshed();
    }).catch((e) => setBusy(`Refresh failed: ${e.message}`));
  };
  const on = (big?.signals ?? []).filter((s: J) => s.on);
  const unk = (big?.signals ?? []).filter((s: J) => s.on === null).length;
  return (
    <div className="tiles" style={{ gridTemplateColumns: "1.3fr 1.5fr 1.2fr 1fr 1fr" }}>
      <Tile label="Regime" info="SPY/QQQ/IWM vs 50/200-day and VIX level (PV). Context, not timing."
        value={banner?.label ?? null} why={reg.err ?? "no SPY/QQQ/IWM bars yet"}
        valueClass={banner ? ({ green: "up", red: "dn", amber: "" } as Record<string, string>)[banner.tone] : undefined}
        sub={banner ? <><Pill tone={toneOf(banner.tone)}>{banner.points >= 0 ? "+" : ""}{banner.points} pts</Pill> <Tag kind="heuristic" /> <span title={banner.lean}>{banner.lean.split(":")[0]}</span></> : undefined}
        onClick={banner ? () => openDrawer({ title: "Regime banner", sub: "heuristic tally (PV)", body: <RegimeDetail b={banner} /> }) : undefined}>
        <div className="sub"><Fresh src="yahoo" label="Yahoo" /></div>
      </Tile>
      <Tile label="Big-move signals" info="Seven signals validated out of sample: a >3% SPX session within 3 days (FLY, 1990-2026). Direction is a coin flip."
        value={big ? `${big.n_on} of ${big.signals.length - unk} on` + (unk ? ` (${unk} can't check)` : "") : null} why={reg.err ?? "no SPX/VIX history yet"}
        valueClass={big?.strong_cluster ? "dn" : big?.cluster ? "" : undefined}
        sub={big ? <><Tag kind="validated" /> {on.length ? on.map((s: J) => <Pill key={s.id} tone="a">{s.id}</Pill>) : <span>base rate {pct(big.base_rate_pct)}</span>}</> : undefined}
        onClick={big ? () => openDrawer({ title: "Big-move signals", sub: "validated · SPX >3% in 3 sessions", body: <BigMoveDetail b={big} /> }) : undefined}>
        <div className="sub"><Fresh src="cboe" label="CBOE" /></div>
      </Tile>
      <Tile label="Trade readiness" info="One size call for new premium-selling trades: the highest historical 5% drawdown odds among the inputs (OD)."
        value={sizeLabel(r?.size)} why={rd.err ?? "no VIX conditions yet"}
        valueClass={r ? ({ g: "up", r: "dn", a: "", n: "", b: "" } as Record<string, string>)[sizeTone(r.size)] : undefined}
        sub={r ? <><Tag kind="heuristic" /> {unknownSize(r.size) ? <><Pill tone="a">can't check</Pill> <span title={r.why}>{r.size.replace("Unknown: ", "")}</span></>
          : <span title={r.why}>5% drop odds {pct(r.risk, false, 0)} (normally {pct(r.base, false, 0)})</span>}</> : undefined}
        onClick={r ? () => openDrawer({ title: "Trade readiness", sub: `as of ${r.date}`, body: <ReadinessDetail r={r} /> }) : undefined}>
        <div className="sub"><Fresh src="cboe" label="CBOE" /> <Fresh src="yahoo" label="Yahoo" /></div>
      </Tile>
      <Tile label="VIX / VIX3M" info="Term-structure band used by every size rule."
        value={num(r?.ivts, 3)} why={rd.err ?? "no VIX3M yet"}
        sub={r ? <Pill tone={bandTone(r.ivts_band?.band)}>{r.ivts_band?.label}</Pill> : undefined}>
        <div className="sub"><Fresh src="cboe" label="CBOE" /></div>
      </Tile>
      <div className="panel kpi">
        <div className="lab">Data<Info text="Pulls CBOE, Yahoo, calendars and breadth members. Missing sources stay missing (never zero)." /></div>
        <button className="btn" onClick={refresh} disabled={!!busy && busy.startsWith("Refreshing")} style={{ marginTop: 6 }}>Refresh market data</button>
        <div className="sub">{busy ?? (r?.events_feed?.note || "Calendar feed ok")}</div>
      </div>
    </div>
  );
}

function RegimeDetail({ b }: { b: J }) {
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

function BigMoveDetail({ b }: { b: J }) {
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
  return (
    <div style={{ display: "grid", gap: 8 }}>
      <p>{r.why}</p>
      <Table rows={r.inputs as J[]} rowKey={(i) => i.name} columns={[
        { key: "n", label: "Input", render: (i) => i.name },
        { key: "r", label: "Reading", render: (i) => <span className="muted">{i.reading}</span> },
        { key: "d", label: "5% drop odds", align: "r", render: (i) => <span className="num">{i.dd5 == null ? <Missing why="too few cases" /> : pct(i.dd5, false, 0)}</span> },
        { key: "c", label: "n", align: "r", render: (i) => <span className="num">{i.n ?? <Missing why="too few cases" />}</span> }]} />
      <Table rows={r.strategies as J[]} rowKey={(s) => s.name} columns={[
        { key: "n", label: "Structure", render: (s) => s.name },
        { key: "z", label: "Size", render: (s) => <span title={s.size}><Pill tone={sizeTone(s.size)}>{sizeLabel(s.size)}</Pill></span> },
        { key: "w", label: "Why", render: (s) => <span className="note">{s.notes.join(" · ")}</span> }]} />
      {r.opportunities?.length > 0 && <div className="note">Opportunities: {r.opportunities.join("; ")}</div>}
      {r.events?.length > 0 && <div className="note">High-impact releases in 3 days: {r.events.map((e: J) => e.title).join(", ")}</div>}
    </div>
  );
}

export { kindTone };
