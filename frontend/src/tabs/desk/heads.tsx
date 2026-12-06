// Desk → Heads-up (D5): event risk, overnight futures and VX, leader spillover, the 11 stress signals, feed health.
// Information only: nothing here sizes, gates or ranks.
import { useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Missing, Panel, Pill, Table, Tag, Tile, V } from "../../ui/components";
import type { Tone } from "../../ui/components";
import { day, num, pct, timeET } from "../../ui/fmt";
import { J, useGet } from "../market/data";

const LV: Record<string, Tone> = { red: "r", amber: "a", green: "g", calm: "g", unknown: "n" };
// The page fits one screen (no scrolling, Bhavik 4 Dec): the lists below the tiles are three views, one at a time.
type View = "events" | "stress" | "hours";
const VIEWS: { id: View; label: string }[] = [{ id: "events", label: "Events" }, { id: "stress", label: "Stress & leaders" }, { id: "hours", label: "Top 10 out of hours" }];
const TOP = ["CPI", "FOMC", "Payrolls", "Election"];

export function HeadsUp() {
  const h = useGet("/api/desk/heads");
  const [busy, setBusy] = useState<string | null>(null);
  const [view, setView] = useState<View>("events");
  const [allMacro, setAllMacro] = useState(false);
  const refresh = () => {
    setBusy("Refreshing…");
    postJSON<J>("/api/desk/heads/refresh").then((o) => { setBusy(o.failed?.length ? `Failed: ${o.failed.join(", ")} (kept last good copy)` : null); h.reload(); })
      .catch((e) => setBusy(`Refresh failed: ${e.message}`));
  };
  const d = h.data;
  if (!d) return <Panel title="Heads-up"><Missing why={h.err ?? "loading"} /></Panel>;
  const s = d.score, n = d.overnight, st = d.stress;
  const down = Object.values(d.feeds as Record<string, J>).filter((f) => !f.ok);
  // high impact = the feed's importance flag or a top-tier kind; every bill-auction tranche hides behind "All"
  const high: J[] = (d.macro as J[]).filter((e) => (e.importance ?? 0) >= 1 || TOP.includes(e.kind));
  const macro: J[] = allMacro ? d.macro : high;
  return (
    <>
      <Banner tone="n" title="Information only">{d.validated}. The size call, gates and today's pick never read this page.</Banner>
      {down.length > 0 && <Banner tone="a" title={`${down.length} feed(s) down or stale`}>{down.map((f, i) => <span key={f.name} title={f.err ?? "no copy yet, or older than its limit"}>{i ? " · " : ""}{f.name}</span>)}</Banner>}
      <div className="tiles">
        <Tile label="Event risk, next sessions" value={cap(s.level)} valueClass={s.level === "red" ? "dn" : s.level === "green" ? "up" : undefined}
          sub={<span title={s.why.join(" · ")}>{s.why[0]}{s.feeds_down.length ? ` · ${s.feeds_down.join(" and ")} feed down` : ""}</span>} />
        <Tile label="S&P reporting" value={s.pct24 == null ? null : `${pct(s.pct24)} / ${pct(s.pct48)}`} why="earnings feed down" sub="weight in 24 / 48 trading hours" />
        <Tile label="Futures since the cash close" value={n.futures.length ? n.futures.map((f: J) => `${f.sym} ${pct(f.chg, true, 2) ?? "—"}`).join(" · ") : null}
          why={d.feeds.futures.err ?? "no futures reading yet"} sub={n.close ? `vs ${timeET(n.close)} close · ${n.session}` : undefined} />
        <Tile label="VIX futures (settle)" value={n.vx ? `${num(n.vx.front.px, 2)} → ${num(n.vx.second.px, 2)}` : null} why={d.feeds.vx.err ?? "no settlement file yet"}
          sub={n.vx ? `spread ${num(n.vx.spread, 2, true)} (prev ${num(n.vx.prev_spread, 2, true) ?? "—"}) · ${day(n.vx.date)}` : undefined} />
        <Tile label="Stress signals" value={st.n == null ? null : `${st.n} of ${st.of}`} why="no SPX history yet"
          valueClass={st.level === "red" ? "dn" : st.level === "calm" ? "up" : undefined}
          sub={st.n == null ? undefined : <><Pill tone={LV[st.level] ?? "n"}>{st.level}</Pill> above {st.pct}% of the last year</>} />
        <div className="panel kpi">
          <div className="lab">Feeds</div>
          <button className="btn" onClick={refresh} disabled={busy === "Refreshing…"} style={{ marginTop: 6 }}>Refresh heads-up</button>
          <div className="sub">{busy ?? (d.ts ? `as of ${timeET(d.ts, true)}` : "never fetched")}</div>
        </div>
      </div>
      {d.alerts.length > 0 && <Banner tone="a" title="Heads-up alerts">{d.alerts.join(" · ")}</Banner>}
      <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
        {VIEWS.map((x) => <button key={x.id} className={`chip ${view === x.id ? "on" : ""}`} style={{ borderColor: view === x.id ? "var(--blue)" : undefined }} onClick={() => setView(x.id)}>{x.label}</button>)}
      </div>
      {view === "events" && <div className="grid2">
        <Panel title="Macro releases (ET · Melbourne)" right={<span style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <span className="note">{d.feed_note}</span>
          <button className="chip" onClick={() => setAllMacro((a) => !a)} title="High impact: CPI, FOMC, payrolls and anything the calendar marks high">{allMacro ? `All ${d.macro.length}` : `High impact ${high.length} of ${d.macro.length}`}</button></span>}>
          <Table rows={macro.slice(0, 10)} rowKey={(e: J) => `${e.date}${e.title}`} empty={allMacro ? "No releases in the next two weeks." : "No high-impact releases in the next two weeks."} columns={[
            { key: "w", label: "When", render: (e: J) => <span className="note">{e.zones ?? timeET(e.date, true)}</span> },
            { key: "t", label: "Release", render: (e: J) => <>{e.title} {e.kind && TOP.includes(e.kind) && <Pill tone="r">top tier</Pill>}</> }]} />
          {macro.length > 10 && <p className="note" style={{ marginTop: 4 }}>+{macro.length - 10} later in the next two weeks</p>}
        </Panel>
        <Panel title="Earnings this week" right={d.weights_asof ? <span className="note">S&P weights {day(d.weights_asof)}</span> : <Tag kind="heuristic" />}>
          <Table rows={d.feeds.scan.ok ? d.earnings.slice(0, 10) : null} rowKey={(e: J) => e.sym} missingWhy="earnings feed unavailable (see the feeds banner)"
            empty="No S&P 500 or leader reports in the next week." columns={[
              { key: "s", label: "Name", render: (e: J) => <><b>{e.sym}</b> {e.top && <Pill tone="a">top 10</Pill>}</> },
              { key: "w", label: "When", render: (e: J) => <span className="note">{e.zones} · {e.session}{e.firm ? "" : " (unconfirmed)"}</span> },
              { key: "p", label: "% S&P", align: "r", render: (e: J) => <span className="num">{num(e.weight, 2)}</span> }]} />
          {d.feeds.scan.ok && d.earnings.length > 10 && <p className="note" style={{ marginTop: 4 }}>+{d.earnings.length - 10} later this week
            {(d.earnings as J[]).slice(10).some((e) => e.top) && <b className="wa"> incl. top 10: {(d.earnings as J[]).slice(10).filter((e) => e.top).map((e) => e.sym).join(", ")}</b>}</p>}
        </Panel>
      </div>}
      {view === "stress" && <div className="grid2">
        <Panel title="Stress signals (11)" right={<Tag kind="heuristic" />} info="Each row's rule and how often it fired over the last year. 'no data' means the input is missing, never off.">
          <Table rows={st.signals} rowKey={(x: J) => x.id} missingWhy="no SPX history yet" columns={[
            { key: "n", label: "Signal", render: (x: J) => <>{x.on === null ? <Pill tone="n">no data</Pill> : <Pill tone={x.on ? "a" : "n"}>{x.on ? "on" : "off"}</Pill>} <span title={x.rule}>{x.name}</span></> },
            { key: "g", label: "Group", render: (x: J) => <span className="muted">{x.group}</span> },
            { key: "r", label: "Reading", render: (x: J) => <span className="note">{x.reading}</span> },
            { key: "y", label: "Fired, 1y", align: "r", render: (x: J) => <V v={pct(x.rate)} why="no reading in the last year" /> }]} />
        </Panel>
        <Panel title="Leaders, last two sessions" info="A live break (−7% or −3σ) by a top-10 S&P issuer or SMH is an alert; the rest are shown only.">
          <Table rows={d.leaders.rows} rowKey={(x: J) => x.sym} missingWhy="no leader bars yet" empty="No leader bars yet: refresh the heads-up." columns={[
            { key: "s", label: "Name", render: (x: J) => <><b>{x.sym}</b> <span className="muted">{x.groups.join(", ")}</span></> },
            { key: "m", label: "Moves", render: (x: J) => <span className="num">{x.moves.map((m: J) => `${pct(m.ret, true)}${m.z != null ? ` (${num(m.z, 1, true)}σ)` : ""}`).join(" · ")}</span> },
            { key: "a", label: "", render: (x: J) => x.alert ? <Pill tone="r">break</Pill> : x.broke ? <Pill tone="a">break</Pill> : x.expired ? <span className="muted">expired {x.expired}</span> : null }]} />
        </Panel>
      </div>}
      {view === "hours" && <Panel title="Top 10 out of hours">
        <Table rows={n.movers} rowKey={(x: J) => x.sym} missingWhy="earnings feed unavailable" empty="No weights yet." columns={[
          { key: "s", label: "Name", render: (x: J) => <><b>{x.sym}</b> <span className="muted">{x.name}</span></> },
          { key: "w", label: "% S&P", align: "r", render: (x: J) => <span className="num">{num(x.weight, 2)}</span> },
          { key: "m", label: n.session, align: "r", render: (x: J) => x.move == null ? <Missing why="no quote this session" /> : <span className={`num ${x.alert ? "dn" : ""}`}>{pct(x.move, true)}</span> }]} />
      </Panel>}
    </>
  );
}

const cap = (x: string) => x.charAt(0).toUpperCase() + x.slice(1);
