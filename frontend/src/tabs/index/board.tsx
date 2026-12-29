// Index board (4 Dec redesign): every SPX/RUT structure in one ranked list on one 0-100 score, an edge heatmap, and the
// chosen trade's risk graph, score, gates and legs on the right. Fits one screen: the list pages, the detail uses tabs.
import { useEffect, useMemo, useState } from "react";
import { Dot, EnginePill, GATE_LABEL, GATE_TONE, Missing, Pill, SubTabs, Tag, Tile, type Tone } from "../../ui/components";
import { num, pct } from "../../ui/fmt";
import { useCalendarsOn, useHub } from "../../shell/context";
import { ok, useGet, type J } from "../market/data";
import { Graph } from "../risk/trades/TradeGraph";
import type { TradeGraph as TG } from "../risk/trades/data";
import { FILL_TIP, FillLine } from "../../ui/fill";
import { SendToStage } from "./send";
import { combosFor } from "./stage";

const GROUPS = [
  { id: "all", label: "All" }, { id: "a14", label: "A14 put BWB" }, { id: "f49", label: "F49 put fly" },
  { id: "fly", label: "Fly + call diagonal" }, { id: "put_bwb", label: "Put BWB" }, { id: "cal", label: "Calendars" },
] as const;
type Group = (typeof GROUPS)[number]["id"];
const TAG: Record<string, string> = { a14: "--blue", f49: "--violet", fly: "--teal", put_bwb: "--blue", put_cal: "--amber", call_cal: "--amber" };
// rows that fit the screen: the list never scrolls, it pages
const perPage = () => Math.max(5, Math.min(20, Math.floor((window.innerHeight - 650) / 31)));
const acctQ = (a: string) => (a && a !== "All" ? `?account=${encodeURIComponent(a)}` : "");
const usd0 = (x: number | null | undefined) => (x == null || !Number.isFinite(x) ? "—" : `${x < 0 ? "−" : ""}$${num(Math.abs(x), 0)}`);
// 13 Dec (sync audit #6): short family names for the snapshot's per-family gate dots
export const FAM_SHORT: Record<string, string> = { a14: "A14", f49: "F49", put_bwb: "BWB", fly: "Fly", cal: "Cal" };
/** The snapshot's VIX/VIX3M ratio (3 dp) and each family's gate (pass / one size down / blocked / missing): never recomputed here. */
export function GatesNow({ g }: { g: J | null | undefined }) {
  if (!g) return <span className="muted" title="Gates not known yet (decision snapshot not built)">gates —</span>;
  const fams: J[] = g.families ?? [];
  const tip = [`VIX/VIX3M ${ok(g.term) ? Number(g.term).toFixed(3) : "—"} (A14${fams.some((f) => f.family === "cal") ? " + calendars" : ""} needs < ${g.limits?.term ?? 0.9}; F49, BWB, fly go one size down ${g.limits?.term ?? 0.9}–${g.limits?.term_hard ?? 1}, blocked at ${g.limits?.term_hard ?? 1})`,
    `VIX9D/VIX ${ok(g.front) ? Number(g.front).toFixed(3) : "—"} (A14 needs < ${g.limits?.front ?? 0.96})`,
    ...fams.map((f) => `${f.label ?? f.family}: ${GATE_LABEL[f.gate] ?? f.gate}${f.flips ? ` · clears at ${f.flips}` : ""}`), `${g.src === "live" ? g.said ?? "live" : "last close"} · snapshot ${g.snapshot_id ?? "—"}`].join("\n");
  return (
    <span title={tip} style={{ display: "inline-flex", gap: 5, alignItems: "center", flexWrap: "nowrap", whiteSpace: "nowrap" }}>
      <b className={ok(g.term) && g.term >= (g.limits?.term ?? 0.9) ? "wa" : "up"}>{ok(g.term) ? Number(g.term).toFixed(3) : "—"}</b>
      {fams.map((f) => <span key={f.family} style={{ display: "inline-flex", alignItems: "center", gap: 2 }}><Dot tone={GATE_TONE[f.gate] ?? "n"} />{FAM_SHORT[f.family] ?? f.family}</span>)}
    </span>
  );
}
const scoreTone = (s: number): Tone => (s >= 75 ? "g" : s >= 60 ? "b" : s >= 45 ? "a" : "r");

function Spark({ r }: { r: J }) {
  // the expiry shape, drawn from the legs: enough to tell a tent from a calendar at a glance
  const legs: J[] = r.legs ?? [];
  if (!legs.length) return null;
  const ks = legs.map((l) => l.strike as number);
  const lo = Math.min(...ks) * 0.97, hi = Math.max(...ks) * 1.03;
  const xs = Array.from({ length: 24 }, (_, i) => lo + ((hi - lo) * i) / 23);
  const first = legs.map((l) => l.expiry).sort()[0];
  const ys = xs.map((S) => legs.filter((l) => l.expiry === first).reduce((a, l) => a + l.qty * Math.max(0, l.right === "P" ? l.strike - S : S - l.strike), 0));
  const mn = Math.min(...ys), mx = Math.max(...ys), span = mx - mn || 1;
  const d = ys.map((y, i) => `${i ? "L" : "M"}${(i * 44) / 23},${22 - ((y - mn) / span) * 20}`).join(" ");
  return <svg width="44" height="24" aria-hidden="true" style={{ flexShrink: 0 }}><path d={d} fill="none" stroke="var(--blue)" strokeWidth="1.6" /></svg>;
}

export function BoardView() {
  const { account } = useHub();
  const cals = useCalendarsOn();
  const b = useGet(`/api/index/board${acctQ(account)}`);
  const d: J | null = b.data;
  const [group, setGroup] = useState<Group>("all");
  const [view, setView] = useState<"list" | "heat">("list");
  const [page, setPage] = useState(0);
  const [sel, setSel] = useState<string | null>(null);
  const [PER_PAGE, setPer] = useState(perPage);
  useEffect(() => { const f = () => setPer(perPage()); window.addEventListener("resize", f); return () => window.removeEventListener("resize", f); }, []);
  const rows: J[] = useMemo(() => (d?.rows ?? []).filter((r: J) => group === "all" || r.group === group), [d, group]);
  useEffect(() => setPage(0), [group]);
  useEffect(() => { if (d?.rows?.length && !d.rows.some((r: J) => r.id === sel)) setSel(d.rows[0].id); }, [d]);
  const cur: J | null = (d?.rows ?? []).find((r: J) => r.id === sel) ?? null;
  const pages = Math.max(1, Math.ceil(rows.length / PER_PAGE));
  const shown = rows.slice(page * PER_PAGE, (page + 1) * PER_PAGE);
  const pick = (id: string | null) => { if (!id) return; setSel(id); setView("list"); const i = rows.findIndex((r: J) => r.id === id); if (i >= 0) setPage(Math.floor(i / PER_PAGE)); };

  if (!d) return <p className="muted">{b.err ? <><Missing why={b.err} /> {b.err}</> : "Loading the board… (first load after a chain fetch takes a few seconds)"}</p>;
  if (d.status !== "ok") return <p className="muted"><Missing why={d.why} /> {d.why}</p>;
  const cx = d.context ?? {};
  const sym = (s: string) => cx.symbols?.[s];
  const counts: Record<string, number> = { all: d.rows.length };
  for (const r of d.rows) counts[r.group] = (counts[r.group] ?? 0) + 1;

  return (
    <div className="fit" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div className="tiles compact" style={{ gridTemplateColumns: "minmax(0, .8fr) minmax(0, .8fr) minmax(0, 1.35fr) minmax(0, 1.15fr) minmax(0, 1.45fr) minmax(0, .8fr)" }}>
        {(["SPX", "RUT"] as const).map((s) => (
          <Tile key={s} label={s} value={num(sym(s)?.spot, 0)} why="no chain for this ticker"
            sub={<>{ok(sym(s)?.week_sd) ? `±1σ week ${num(sym(s).week_sd, 0)} pts · ` : ""}{cx.iv_pct?.[s]
              ? <span title={`${cx.iv_pct[s].source} ${num(cx.iv_pct[s].iv, 1)}: higher than ${cx.iv_pct[s].pct}% of the last ${cx.iv_pct[s].days} days (IV rank ${cx.iv_pct[s].rank ?? "—"})`}>
                  IV pctl <b className={cx.iv_pct[s].pct >= 50 ? "up" : ""}>{cx.iv_pct[s].pct}</b></span>
              : <span title={`${s === "SPX" ? "VIX" : "RVX"} history under 120 days: Market refresh`}>IV pctl —</span>}</>} />
        ))}
        {(() => { const g: J | null = d.gates_now ?? null; const vx = g?.vix ?? cx.vix, v3 = g?.vix3m ?? cx.vix3m;
          return <Tile label="VIX / VIX3M" value={ok(vx) && ok(v3) ? `${num(vx, 1)} / ${num(v3, 1)}` : null} why="VIX history not loaded (Market refresh)"
            sub={<GatesNow g={g} />} />; })()}
        {/* 13 Dec (sync audit #4): the verdict's head as the value ("Manage only"), its tail and reason underneath; full text on hover */}
        <Tile label="Today" value={d.verdict?.label ? String(d.verdict.label).split(" · ")[0] : null} why="decision not built yet"
          valueClass={({ g: "up", r: "dn", a: "wa" } as Record<string, string>)[d.verdict?.tone ?? ""]}
          sub={<span title={[d.verdict?.label, d.verdict?.why].filter(Boolean).join("\n")}>{[String(d.verdict?.label ?? "").split(" · ").slice(1).join(" · "), d.verdict?.why].filter(Boolean).join(" · ")}</span>} />
        <Tile label="Events, next 3 weeks" value={cx.events ? (cx.events.length ? cx.events.slice(0, 2).map((e: J) => e.name.replace(/ \(.*\)/, "").replace(/ decision$/, "")).join(" · ") : "none") : null}
          why="economic calendar not loaded" sub={cx.events?.length ? cx.events.slice(0, 2).map((e: J) => e.date.slice(5)).join(" · ") + " (ET)" : undefined} />
        <Tile label="A14 entry day" value={cx.entry_day ? "Yes" : "No"} valueClass={cx.entry_day ? "up" : "muted"}
          sub={<span className={cx.chain_behind ? "dn" : undefined}>chain {d.chain_ts ? `${d.chain_ts.slice(5, 10)} ${d.chain_ts.slice(11, 16)} ET` : "not fetched"}{ok(cx.chain_age_min) ? ` · ${cx.chain_age_min < 90 ? `${Math.round(cx.chain_age_min)} min` : `${Math.round(cx.chain_age_min / 60)} h`} old` : ""}</span>} />
      </div>

      {/* 11 Dec 2026 (one verdict): the same strategy cards, sizes and states Today shows
          (one decision snapshot). The board's own ranking is the list below; it never names a second pick. */}
      <div style={{ display: "grid", gridTemplateColumns: `repeat(${Math.max(1, (d.cards ?? []).length)}, minmax(0, 1fr))`, gap: 10 }}>
        {(d.cards ?? []).map((c: J) => {
          const r = c.row;
          const tone = c.state === "pass" ? "green" : c.state === "fail" ? "red" : c.state === "wait" ? "amber" : "muted";
          return (
            <button key={c.id} className="panel" onClick={() => pick(r?.id ?? null)} disabled={!r}
              title={`${c.label}: ${c.why}${c.engine?.text ? `\n${c.engine.text}` : ""}`}
              style={{ textAlign: "left", display: "flex", gap: 8, alignItems: "center", minWidth: 0, borderColor: cur && r && r.id === cur.id ? "var(--blue)" : undefined, cursor: r ? "pointer" : "default" }}>
              {r && <Spark r={d.rows.find((x: J) => x.id === r.id)} />}
              <div style={{ minWidth: 0 }}>
                <div className="muted" style={{ fontSize: 11, textTransform: "uppercase", letterSpacing: ".01em", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{c.label}</div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: "2px 4px", alignItems: "center", margin: "2px 0", minWidth: 0 }}>
                  <EnginePill e={c.engine} />
                  {c.size && <span className="muted" style={{ fontSize: 11.5, whiteSpace: "nowrap" }}>{String(c.size).replace(/ size$/i, "").toLowerCase()}</span>}</div>
                <div style={{ fontWeight: 600, fontSize: 13, lineHeight: 1.25 }}>{r ? `${r.sym} ${r.strikes}` : "—"}</div>
                <div style={{ fontSize: 12, lineHeight: 1.3, color: `var(--${tone})`, display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
                  {c.state === "pass" ? "PASS" : c.state === "fail" ? "FAIL" : c.state === "wait" ? "WAIT" : c.state === "watch" ? "WATCH ONLY" : "NONE"} · {c.why}</div>
                {c.warn && <div className="wa" style={{ fontSize: 12, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }} title={c.warn}>! {c.warn}</div>}
              </div>
            </button>
          );
        })}
      </div>

      <div style={{ flex: 1, minHeight: 0, display: "grid", gridTemplateColumns: "minmax(0, 1.3fr) minmax(0, 1fr)", gap: 10 }}>
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0, overflow: "hidden" }}>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <SubTabs items={[{ id: "list", label: "Ranked list" }, { id: "heat", label: "Edge heatmap" }]} value={view} onChange={(v) => setView(v as "list" | "heat")} />
            <span style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
              {GROUPS.filter((g) => g.id !== "cal" || cals).map((g) => (
                <button key={g.id} className={`chip ${group === g.id ? "on" : ""}`} onClick={() => setGroup(g.id)}
                  style={{ borderColor: group === g.id ? "var(--blue)" : undefined }}>{g.label} <span className="muted">{counts[g.id] ?? 0}</span></button>
              ))}
            </span>
          </div>
          {cx.chain_behind && <div className="dn" style={{ fontSize: 12, fontWeight: 600 }}>⚠ Not live: {cx.chain_behind_why}. Press Refresh.</div>}
          {(d.rejected?.length || d.alerts?.alerts?.length || d.why_not_bwb || d.rows.some((r: J) => r.stale)) ? (
            <div className="bd-notes">
              {d.rows.some((r: J) => r.stale) && <span className="dn" title={[...new Set(d.rows.filter((r: J) => r.stale).map((r: J) => r.stale_why))].join("\n")}>
                ⚠ {d.rows.filter((r: J) => r.stale).length} of {d.rows.length} rows not rated: old quotes or model prices. Press Refresh.</span>}
              {d.alerts?.alerts?.length > 0 && <span className="dn"
                title={d.alerts.alerts.map((a: J) => `${a.name}: entered in ${a.from} (${a.ivts0}), now ${a.to} (${a.ivts}). ${a.what}`).join("\n") + `\n${d.alerts.basis}`}>
                ⚠ Regime worse since entry on {d.alerts.alerts.length} open {d.alerts.alerts.length === 1 ? d.alerts.alerts[0].strategy : "A14/F49"}: now {d.alerts.label}</span>}
              {(d.rejected?.length ?? 0) > 0 && <span className="wa"
                title={`Credit calendar, $0 risk or 100% P(profit): not ranked.\n${d.rejected.slice(0, 12).map((x: J) => `${x.sym} ${x.strikes ?? ""} ${x.kind ?? x.family ?? ""}: ${x.why}`).join("\n")}`}>
                ⚠ {d.rejected.length} impossible quote{d.rejected.length === 1 ? "" : "s"} left out</span>}
              {d.why_not_bwb && <span className="muted" title={d.why_not_bwb}>{d.why_not_bwb}</span>}
            </div>) : null}
          {view === "list" ? <BoardTable rows={shown} sel={sel} onPick={setSel} /> : <Heat d={d} group={group} onPick={pick} />}
          <div style={{ marginTop: "auto", display: "flex", gap: 6, alignItems: "center", fontSize: 12 }} className="muted">
            {view === "list" && <>
              <button className="chip" disabled={page === 0} onClick={() => setPage(page - 1)}>‹</button>
              <span style={{ whiteSpace: "nowrap" }}>Page {page + 1} of {pages}</span>
              <button className="chip" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>›</button>
            </>}
            <span style={{ marginLeft: "auto" }} title={d.basis}>{rows.length} candidates · score orders the shortlist, gates decide whether to trade · weights from the 2009–26 backtest</span>
          </div>
        </div>
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0, overflow: "hidden" }}>
          {cur ? <Detail r={cur} account={account} clash={d.clash_check} /> : <p className="muted">Pick a row.</p>}
        </div>
      </div>
    </div>
  );
}

function BoardTable({ rows, sel, onPick }: { rows: J[]; sel: string | null; onPick: (id: string) => void }) {
  const th = { textAlign: "left" as const, fontWeight: 500, color: "var(--muted)", fontSize: 11, textTransform: "uppercase" as const, letterSpacing: ".04em", padding: "6px 4px", borderBottom: "1px solid var(--line)" };
  const td = { padding: "6px 4px", borderBottom: "1px solid var(--line2)", whiteSpace: "nowrap" as const, overflow: "hidden", textOverflow: "ellipsis" };
  const R = { ...td, textAlign: "right" as const };
  return (
    <table style={{ width: "100%", borderCollapse: "collapse", tableLayout: "fixed" }}>
      <thead><tr>
        <th style={{ ...th, width: "18%" }}>Structure</th><th style={{ ...th, width: "15%" }}>Strikes</th><th style={{ ...th, width: "14%" }}>Expiry</th>
        <th style={{ ...th, textAlign: "right", width: 66 }} title="Net at the mids: + debit you pay, − credit you receive (US$ per lot)">Cost</th>
        <th style={{ ...th, textAlign: "right", width: 50 }} title={`What crossing the bid/ask costs against the mid (US$ per lot). ${FILL_TIP}`}>Gap</th>
        <th style={{ ...th, textAlign: "right", width: 66 }}>Max loss</th><th style={{ ...th, textAlign: "right", width: 50 }}>θ / day</th>
        <th style={{ ...th, textAlign: "right", width: 48 }} title="P(profit): model, at the planned exit">POP</th><th style={{ ...th, width: 70 }}>Gates</th>
        <th style={{ ...th, textAlign: "right", width: 44 }} title="0 to 100, same scale for every structure">Score</th>
      </tr></thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.id} onClick={() => onPick(r.id)} style={{ cursor: "pointer", background: r.id === sel ? "var(--sel-bg)" : undefined, opacity: r.stale ? 0.55 : 1 }}>
            <td style={td}>
              <span style={{ padding: "1px 7px", borderRadius: 9, fontSize: 11, border: `1px solid var(${TAG[r.family]})`, color: `var(${TAG[r.family]})` }}>{r.kind}</span>{" "}
              <span className="muted">{r.sym}</span>{r.rule && <span className="up" style={{ fontSize: 11 }} title="Matches a rule card"> ✓</span>}
              {r.blocked && <span className="dn" style={{ fontSize: 11 }}> conflict</span>}
            </td>
            <td style={{ ...td, fontWeight: 600 }} title={valueTitle(r)}>{r.strikes}{r.value?.legs?.some((x: J) => x.tag) &&
              <span style={{ marginLeft: 5 }}>{r.value.legs.map((x: J, i: number) => <span key={i} style={{ marginRight: 1 }}><Dot tone={x.good === true ? "g" : x.good === false ? "r" : "n"} /></span>)}</span>}</td>
            <td style={td} className="muted" title={`${r.expiry} · ${r.dte} DTE`}>{String(r.expiry).replace(/ \d\d(?= \/|$)/g, "").replace(/ \/ /g, "/")}</td>
            <td style={R}>{usd0(r.cost)}</td>
            <td style={R} title={r.nat?.why ? `Missing: ${r.nat.why}` : `At bid/ask: cost ${usd0(r.nat?.cost)}, max loss ${usd0(r.nat?.max_loss)}`}>{usd0(r.nat?.slip)}</td>
            <td style={R}>{usd0(r.max_loss)}</td>
            <td style={{ ...R }} className={r.theta >= 0 ? "up" : "dn"}>{usd0(r.theta)}</td>
            <td style={R}>{pct(100 * r.pop, false, 0)}</td>
            <td style={td}>{r.gates.length ? r.gates.map((g: J, i: number) => <span key={i} title={`${g.name}: ${g.rule ?? ""}${g.flips ? ` · clears at ${g.flips}` : ""}`} style={{ marginRight: 1 }}><Dot tone={g.ok === true && !g.warn ? "g" : g.ok === false ? "r" : g.warn ? "a" : "n"} /></span>) : <span className="muted">—</span>}</td>
            <td style={{ ...R, fontWeight: 700 }} title={r.stale ? `Not rated: ${r.stale_why}` : r.unmeasured?.length ? `Not measured: ${r.unmeasured.join(", ")} (counted at a quarter of its weight, ${r.neutral_points} pts)` : undefined}>{r.stale ? <span className="muted">—</span> : <Pill tone={scoreTone(r.score)}>{r.score}</Pill>}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Heat({ d, group, onPick }: { d: J; group: Group; onPick: (id: string) => void }) {
  const cols: string[] = d.heat?.cols ?? [];
  const famIn = (f: string) => group === "all" || (group === "cal" ? f.endsWith("_cal") : f === group);
  const rows: J[] = (d.heat?.rows ?? []).filter((r: J) => famIn(r.family));
  const bg = (s: number) => (s >= 75 ? "var(--green-bg)" : s >= 60 ? "var(--teal-bg)" : s >= 45 ? "var(--amber-bg)" : "var(--red-bg)");
  const fg = (s: number) => (s >= 75 ? "var(--green)" : s >= 60 ? "var(--teal)" : s >= 45 ? "var(--amber)" : "var(--red)");
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6, minHeight: 0 }}>
      <p className="muted" style={{ fontSize: 12 }}>Best score per structure and first expiry. Click a cell to open that trade.</p>
      <table style={{ width: "100%", borderCollapse: "collapse", tableLayout: "fixed" }}>
        <thead><tr><th style={{ width: "28%", textAlign: "left", fontSize: 11, color: "var(--muted)", fontWeight: 500 }}>Structure</th>
          {cols.map((c) => <th key={c} style={{ fontSize: 11, color: "var(--muted)", fontWeight: 500 }}>{new Date(c + "T12:00:00").toLocaleDateString("en-AU", { day: "numeric", month: "short" })}</th>)}</tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name}><td style={{ fontSize: 12, padding: "4px 6px" }}>{r.name}</td>
              {r.cells.map((c: J, j: number) => c ? (
                <td key={j} onClick={() => onPick(c.id)} style={{ cursor: "pointer", textAlign: "center", fontWeight: 700, padding: "8px 2px", background: bg(c.score), color: fg(c.score), border: "2px solid var(--panel)" }}>{c.score}</td>
              ) : <td key={j} className="dim" style={{ textAlign: "center" }}>—</td>)}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted" style={{ fontSize: 11 }}>— = no candidate for that expiry. Green 75+, teal 60+, amber 45+, red below.</p>
    </div>
  );
}

function Detail({ r, account, clash }: { r: J; account: string; clash?: J }) {
  const [tab, setTab] = useState<"risk" | "score" | "gates" | "legs" | "stage">("risk");
  const g = useGet(`/api/index/board/graph?id=${encodeURIComponent(r.id)}`);
  const t = g.data as TG | null;
  return (
    <>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
        <h2 style={{ fontSize: 16, margin: 0 }}>{r.sym} {r.strikes}</h2>
        <span className="muted" style={{ fontSize: 12 }}>{r.kind} · {r.expiry} · {r.dte} DTE · {r.source === "live" ? "live chain" : "model chain"}</span>
        <span style={{ marginLeft: "auto" }}>{r.stale ? <Pill tone="a">Not rated</Pill> : <Pill tone={scoreTone(r.score)}>Score {r.score}</Pill>}</span>
      </div>
      <FillLine f={r.nat} midMaxLoss={r.max_loss} />
      <SubTabs items={[{ id: "risk", label: "Risk graph" }, { id: "score", label: "Score" }, { id: "gates", label: "Gates and rules" }, { id: "legs", label: "Legs" }, { id: "stage", label: "Stage" }]}
        value={tab} onChange={(v) => setTab(v as typeof tab)} />
      <div style={{ flex: 1, minHeight: 0, overflow: tab === "risk" ? "hidden" : "auto" }}>
        {tab === "risk" && (t ? (t.status === "ok" ? <Graph t={t} compact fill /> : <p className="muted"><Missing why={(t as J).why} /> {(t as J).why}</p>)
          : <p className="muted">{g.err ?? "Loading…"}</p>)}
        {tab === "score" && <ScoreParts r={r} />}
        {tab === "gates" && <Gates r={r} />}
        {tab === "legs" && <Legs r={r} clash={clash} />}
        {tab === "stage" && (r.blocked
          ? <div className="dn" style={{ fontSize: 13 }}>Can't stage: a leg clashes with a position or the avoid list (see Gates and rules).</div>
          : <SendToStage bare combos={combosFor(r.family, r.kind, r.legs)} symbol={r.sym} account={account} strategy={r.family} name={`${r.kind} ${r.sym} ${r.strikes}`} maxLoss={r.max_loss} />)}
      </div>
    </>
  );
}

function ScoreParts({ r }: { r: J }) {
  const parts: [string, J][] = Object.entries(r.parts ?? {});
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}><span style={{ fontSize: 30, fontWeight: 700 }}>{r.stale ? "—" : r.score}</span><span className="muted">{r.stale ? `not rated: ${r.stale_why}` : `of 100 · rank ${r.rank}`}</span></div>
      {parts.map(([k, p]) => (
        <div key={k} style={{ display: "grid", gridTemplateColumns: "190px 1fr 90px", gap: 10, alignItems: "center" }}>
          <span>{p.label} <Tag kind={p.basis === "validated" ? "validated" : String(p.basis).startsWith("model") ? "model" : "heuristic"} />{p.basis === "model, checked" && <span className="muted" style={{ fontSize: 11 }}> checked vs recorded quotes</span>}</span>
          <span style={{ height: 8, background: "var(--panel2)", borderRadius: 4, overflow: "hidden" }}>
            {p.v != null && <span style={{ display: "block", height: 8, width: `${100 * p.v}%`, background: p.v >= 0.66 ? "var(--green)" : p.v >= 0.33 ? "var(--amber)" : "var(--red)" }} />}
          </span>
          <span className="muted" style={{ textAlign: "right" }}>{p.points == null ? <><Missing why="not measurable for this shape (history covers single-expiry put butterflies); counted at a quarter of its weight" /> {p.neutral != null ? `~${p.neutral}` : "n/a"} / {p.out_of}</> : `${p.points} / ${p.out_of}`}</span>
          <span className="dim" style={{ gridColumn: "1 / -1", fontSize: 11.5, marginTop: -6 }}>
            {p.raw == null ? "missing: counted at a quarter of its weight, not rewarded for a gap in our data" : `${num(p.raw, 2)} ${p.unit}`}
            {k === "edge" && ` · exit day ${r.exit_days}, index spread at ${r.move_basis}`}
          </span>
        </div>
      ))}
      <p className="muted" style={{ fontSize: 11.5 }}>Weights {Object.values(r.parts).map((p: J) => p.weight).join(" / ")} (edge, P(profit), theta, history, fit) come from the 2009–26 backtest, fitted 2009–17 and tested 2018–26. P(profit) predicted returns negatively, so it is shown but weighs 0. Model parts use the chain's mids and IVs; history is the 2009+ replay (model, checked against recorded quotes).</p>
    </div>
  );
}

function Gates({ r }: { r: J }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      {r.gates.length ? r.gates.map((x: J, i: number) => (
        <div key={i} style={{ display: "flex", gap: 8, fontSize: 13 }} title={x.flips ? `Clears at ${x.flips}` : undefined}><Dot tone={x.ok === true && !x.warn ? "g" : x.ok === false ? "r" : x.warn ? "a" : "n"} /><span>{x.warn && x.text ? x.text : x.rule ?? x.name}</span>
          <span className="muted" style={{ marginLeft: "auto" }}>{x.value == null ? "" : typeof x.value === "number" ? num(x.value, 2) : String(x.value)}</span></div>
      )) : <p className="muted">This scanner reports no separate gates.</p>}
      {(r.conflicts ?? []).map((c: J, i: number) => <div key={`c${i}`} className={c.blocking ? "dn" : "muted"} style={{ fontSize: 12.5 }}>● {c.text}</div>)}
      {r.smsf && r.smsf.status !== "Allowed" && <div className="dn" style={{ fontSize: 12.5 }}>SMSF {r.smsf.status}: {r.smsf.note}</div>}
      {(r.notes ?? []).slice(0, 3).map((n: string, i: number) => <p key={`n${i}`} className="muted" style={{ fontSize: 12, lineHeight: 1.4, maxHeight: 64, overflow: "hidden" }} title={n}>{n}</p>)}
    </div>
  );
}

/** Hover text for the cheap/rich dots: each leg's IV against the fitted smile (heuristic). */
function valueTitle(r: J): string {
  const v = r.value;
  if (!v) return r.strikes;
  if (v.status !== "ok") return `${r.strikes}\nLeg value: ${v.why}`;
  return [r.strikes, ...v.legs.map((x: J) => `${x.qty > 0 ? "+" : ""}${x.qty} ${x.strike}${x.right}: ${x.tag == null ? x.why : `${x.tag} ${x.diff > 0 ? "+" : ""}${x.diff} vol pts`}`),
    `Net ${v.net_pts > 0 ? "+" : ""}${v.net_pts} pts in your favour. ${v.basis}`].join("\n");
}

function Legs({ r, clash }: { r: J; clash?: J }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      {r.legs.map((l: J, i: number) => (
        <div key={i} style={{ display: "flex", gap: 10, fontSize: 13 }}>
          <span className={l.qty > 0 ? "up" : "dn"} style={{ width: 28 }}>{l.qty > 0 ? `+${l.qty}` : l.qty}</span>
          <span style={{ width: 80 }}>{num(l.strike, 0)}{l.right}</span><span className="muted">{l.expiry} {l.tradingClass ?? ""}</span>
          {r.value?.legs?.[i]?.tag ? <span title={`IV ${r.value.legs[i].iv} vs smile ${r.value.legs[i].fit} (heuristic)`}
            style={{ color: `var(--${r.value.legs[i].good === true ? "green" : r.value.legs[i].good === false ? "red" : "muted"})` }}>
            {r.value.legs[i].tag} {r.value.legs[i].diff > 0 ? "+" : ""}{r.value.legs[i].diff}</span> : null}
          <span className="muted" style={{ marginLeft: "auto" }}>{l.mid != null ? `mid ${num(l.mid, 2)}` : "no quote"}</span>
        </div>
      ))}
      {r.value?.status === "ok" && <div className="muted" style={{ fontSize: 12 }}>Leg value vs the smile: net {r.value.net_pts > 0 ? "+" : ""}{r.value.net_pts} vol pts in your favour (+ = selling rich, buying cheap). <Tag kind="heuristic" /></div>}
      <div className={clash?.status === "live" ? "muted" : "dn"} style={{ fontSize: 12 }}
        title="Leg clash check (A13): opposite side of a held contract or the avoid list blocks; Stage refuses it too">
        Leg clash {clash?.status === "live" ? `checked: ${clash.scope}` : `not checked${clash?.note ? ` (${clash.note})` : ""}`}
      </div>
    </div>
  );
}
