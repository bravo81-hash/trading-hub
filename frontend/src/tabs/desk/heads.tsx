// Heads-up (D5), shown in Today → Book and events: events, overnight futures and VX, leader spillover, the 11 stress signals, feed health.
// Information only: nothing here sizes, gates or ranks.
import { useState } from "react";
import { postJSON } from "../../ui/api";
import { Missing, Pill, Table, Tag, V } from "../../ui/components";
import type { Tone } from "../../ui/components";
import { day, num, pct, timeET } from "../../ui/fmt";
import { J, useGet } from "../market/data";

const LV: Record<string, Tone> = { red: "r", amber: "a", green: "g", calm: "g", unknown: "n" };
// Fits one panel (no scrolling, Bhavik 4 Dec): three views, one at a time.
type View = "events" | "stress" | "hours";
const VIEWS: { id: View; label: string }[] = [{ id: "events", label: "Events" }, { id: "stress", label: "Stress & leaders" }, { id: "hours", label: "Top 10 out of hours" }];
const TOP = ["CPI", "FOMC", "Payrolls", "Election"];

/** Today → Book and events's right panel (was Desk → Heads-up). The event and stress levels are in the shell's context strip;
 * this panel holds the lists behind them, one view at a time, so the Brief fits one screen. */
export function HeadsUpPanel() {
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
  const tabs = (
    <div className="itabs" role="tablist" style={{ alignItems: "center" }}>
      {VIEWS.map((x) => <button key={x.id} role="tab" aria-selected={view === x.id} className={view === x.id ? "on" : ""} onClick={() => setView(x.id)}>{x.label}</button>)}
      <span style={{ marginLeft: "auto", display: "flex", gap: 8, alignItems: "center", fontSize: 11.5 }} className="muted">
        {busy ?? (d?.ts ? `as of ${timeET(d.ts, true)}` : "never fetched")}
        <button className="btn" style={{ padding: "2px 9px" }} onClick={refresh} disabled={busy === "Refreshing…"}>Refresh</button>
      </span>
    </div>
  );
  if (!d) return <div className="panel" style={{ minHeight: 0 }}>{tabs}<Missing why={h.err ?? "loading"} /> {h.err ?? "Loading the heads-up…"}</div>;
  const n = d.overnight, st = d.stress, s = d.score;
  const down = Object.values(d.feeds as Record<string, J>).filter((f) => !f.ok);
  // high impact = the feed's importance flag or a top-tier kind; every bill-auction tranche hides behind "All"
  const high: J[] = (d.macro as J[]).filter((e) => (e.importance ?? 0) >= 1 || TOP.includes(e.kind));
  const macro: J[] = allMacro ? d.macro : high;
  // releases and S&P/leader earnings in one time-ordered list
  const earn: J[] = (d.feeds.scan.ok ? d.earnings : []).filter((e: J) => allMacro || e.top || (e.weight ?? 0) >= 0.5)
    .map((e: J) => ({ date: e.when ?? e.date, title: `${e.sym} earnings`, zones: e.zones, earn: e }));
  const events = [...macro.map((e) => ({ ...e })), ...earn].sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const hidden = d.macro.length - macro.length;
  return (
    <div className="panel" style={{ display: "flex", flexDirection: "column", minHeight: 0, overflow: "hidden" }}>
      {tabs}
      {down.length > 0 && <div className="note wa" style={{ marginTop: 6 }} title={down.map((f) => `${f.name}: ${f.err ?? "no copy yet, or too old"}`).join("\n")}>{down.length} feed(s) down or stale: {down.map((f) => f.name).join(", ")}</div>}
      <div style={{ flex: 1, minHeight: 0, overflow: "hidden", marginTop: 6 }}>
        {view === "events" && <>
          <Table rows={events.slice(0, 9)} rowKey={(e: J) => `${e.date}${e.title}`} empty={allMacro ? "No releases in the next two weeks." : "No high-impact releases or large reports in the next two weeks."} columns={[
            { key: "w", label: "When (ET · Melbourne)", render: (e: J) => <span className="note">{e.zones ?? timeET(e.date, true)}</span> },
            { key: "t", label: "What", render: (e: J) => e.earn ? <><b>{e.title}</b> <span className="muted">{num(e.earn.weight, 2)}% of S&P · {e.earn.session}{e.earn.firm ? "" : " (unconfirmed)"}</span></> : <>{TOP.includes(e.kind) ? <b>{e.title}</b> : e.title}</> },
            { key: "k", label: "", render: (e: J) => e.earn ? (e.earn.top ? <Pill tone="a">top 10</Pill> : null) : TOP.includes(e.kind) ? <Pill tone="r">top tier</Pill> : null }]} />
          <div className="note" style={{ marginTop: 6 }}>
            {events.length > 9 && <>+{events.length - 9} later · </>}
            {!d.feeds.scan.ok && <span className="wa">earnings feed unavailable · </span>}
            <a onClick={() => setAllMacro((a) => !a)}>{allMacro ? "High impact only" : `Show all ${d.macro.length} releases${hidden ? ` (${hidden} lower-impact hidden)` : ""}`}</a>
            {d.feed_note && <> · {d.feed_note}</>}
          </div>
        </>}
        {view === "stress" && <div className="grid2" style={{ minHeight: 0 }}>
          <div style={{ minWidth: 0 }}>
            <div className="note" style={{ marginBottom: 4 }}>Stress signals {st.n == null ? "" : <><Pill tone={LV[st.level] ?? "n"}>{st.n} of {st.of}</Pill> above {st.pct}% of the last year</>} <Tag kind="heuristic" /></div>
            <Table rows={st.signals} rowKey={(x: J) => x.id} missingWhy="no SPX history yet" columns={[
              { key: "n", label: "Signal", render: (x: J) => <>{x.on === null ? <Pill tone="n">no data</Pill> : <Pill tone={x.on ? "a" : "n"}>{x.on ? "on" : "off"}</Pill>} <span title={`${x.rule} · ${x.reading}`}>{x.name}</span></> },
              { key: "y", label: "Fired, 1y", align: "r", render: (x: J) => <V v={pct(x.rate)} why="no reading in the last year" /> }]} />
          </div>
          <div style={{ minWidth: 0 }}>
            <div className="note" style={{ marginBottom: 4 }} title="A live break (−7% or −3σ) by a top-10 S&P issuer or SMH is an alert; the rest are shown only.">Leaders, last two sessions</div>
            <Table rows={d.leaders.rows} rowKey={(x: J) => x.sym} missingWhy="no leader bars yet" empty="No leader bars yet: refresh." columns={[
              { key: "s", label: "Name", render: (x: J) => <b title={x.groups.join(", ")}>{x.sym}</b> },
              { key: "m", label: "Moves", render: (x: J) => <span className="num">{x.moves.map((m: J) => `${pct(m.ret, true)}${m.z != null ? ` (${num(m.z, 1, true)}σ)` : ""}`).join(" · ")}</span> },
              { key: "a", label: "", render: (x: J) => x.alert ? <Pill tone="r">break</Pill> : x.broke ? <Pill tone="a">break</Pill> : null }]} />
          </div>
        </div>}
        {view === "hours" && <>
          <div className="note" style={{ marginBottom: 6, display: "grid", gap: 2 }}>
            <span>Futures since the {n.close ? `${timeET(n.close)} ET` : ""} cash close: {n.futures.length ? n.futures.map((f: J) => `${f.sym} ${pct(f.chg, true, 2) ?? "—"}`).join(" · ") : <Missing why={d.feeds.futures.err ?? "no futures reading yet"} />}</span>
            <span>VIX futures (settle): {n.vx ? `${num(n.vx.front.px, 2)} → ${num(n.vx.second.px, 2)} · spread ${num(n.vx.spread, 2, true)} (prev ${num(n.vx.prev_spread, 2, true) ?? "—"}) · ${day(n.vx.date)}` : <Missing why={d.feeds.vx.err ?? "no settlement file yet"} />}</span>
            <span>S&P reporting in 24 / 48 trading hours: {s.pct24 == null ? <Missing why="earnings feed down" /> : `${pct(s.pct24)} / ${pct(s.pct48)}`}</span>
          </div>
          <Table rows={n.movers} rowKey={(x: J) => x.sym} missingWhy="earnings feed unavailable" empty="No weights yet." columns={[
            { key: "s", label: "Top 10", render: (x: J) => <><b>{x.sym}</b> <span className="muted">{x.name}</span></> },
            { key: "w", label: "% S&P", align: "r", render: (x: J) => <span className="num">{num(x.weight, 2)}</span> },
            { key: "m", label: n.session, align: "r", render: (x: J) => x.move == null ? <Missing why="no quote this session" /> : <span className={`num ${x.alert ? "dn" : ""}`}>{pct(x.move, true)}</span> }]} />
        </>}
      </div>
      <div className="note" style={{ marginTop: 6 }}>{d.validated}. Information only: the size call, gates and pick never read this panel.</div>
    </div>
  );
}

