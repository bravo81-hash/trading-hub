// Stocks ideas (4 Dec redesign): the scan and the options structurer in one ranked list. "Find ideas" runs both; each
// eligible ticker arrives with its best structure already built and priced. Fits one screen: the list pages, the
// detail uses tabs. Nothing here places an order: the Stage sub-tab (16 Dec 2026) only makes a Stage ticket.
import { useEffect, useMemo, useState } from "react";
import { getJSON, postJSON } from "../../ui/api";
import { Banner, Missing, Pill, SubTabs, Tag, Tile, type Tone } from "../../ui/components";
import { closeNote, num, pct } from "../../ui/fmt";
import { Graph } from "../risk/trades/TradeGraph";
import type { TradeGraph as TG } from "../risk/trades/data";
import { ReplayChart } from "./Detail";
import { ExitPlan } from "./Exits";
import { useGet } from "./data";
import { Spark } from "./parts";
import { StageCard } from "./StageCard";
import { FillLine } from "../../ui/fill";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
const FILTERS = [
  { id: "eligible", label: "Take + Watch" }, { id: "Take", label: "Take" }, { id: "Watch", label: "Watch" },
  { id: "Held", label: "Held" }, { id: "Skip", label: "No trade" },
] as const;
type F = (typeof FILTERS)[number]["id"];
const VTONE: Record<string, Tone> = { Take: "g", Watch: "a", Held: "b", Skip: "n" };
const perPage = () => Math.max(6, Math.min(20, Math.floor((window.innerHeight - 440) / 44)));
const usd = (x: number | null | undefined) => (x == null || !Number.isFinite(x) ? "—" : `${x < 0 ? "−" : ""}$${num(Math.abs(x), 0)}`);
const errText = (e: unknown) => String((e as Error)?.message ?? e);

export function IdeasView({ account, onOpenTicker }: { account: string; onOpenTicker?: (t: string, prefer?: string | null) => void }) {
  const [bump, setBump] = useState(0);
  const g = useGet<J>("/api/stocks/ideas", bump);
  const d: J | null = g.data;
  const [f, setF] = useState<F>("eligible");
  const [page, setPage] = useState(0);
  const [sel, setSel] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [demo, setDemo] = useState(false);
  const [per, setPer] = useState(perPage);
  useEffect(() => { const h = () => setPer(perPage()); window.addEventListener("resize", h); return () => window.removeEventListener("resize", h); }, []);
  const rows: J[] = useMemo(() => (d?.rows ?? []).filter((r: J) => (f === "eligible" ? r.verdict === "Take" || r.verdict === "Watch" : r.verdict === f)), [d, f]);
  useEffect(() => setPage(0), [f]);
  useEffect(() => { if (rows.length && !rows.some((r) => r.ticker === sel)) setSel(rows[0].ticker); }, [rows]);
  const cur = (d?.rows ?? []).find((r: J) => r.ticker === sel) ?? null;
  const pages = Math.max(1, Math.ceil(rows.length / per));
  const shown = rows.slice(page * per, (page + 1) * per);

  // 5 Dec: Find ideas is one job on the hub (scan, then structures). The page only polls it, so a reload or a second
  // press joins the running job instead of starting over, and the line says how far it has got.
  const [job, setJob] = useState<J | null>(null);
  const busy = job?.state === "running";
  useEffect(() => {
    let live = true;
    let t: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      try {
        const j = await getJSON<J>("/api/stocks/job");
        if (!live) return;
        setJob(j);
        if (j.state === "running") t = setTimeout(poll, 1500);
        else if (j.state === "done") setBump((b) => b + 1);
        else if (j.state === "error") setErr(j.error);
      } catch (e) { if (live) setErr(errText(e)); }
    };
    if (busy || job == null) poll();
    return () => { live = false; if (t) clearTimeout(t); };
  }, [busy]);
  const find = async () => {
    setErr(null);
    try { setJob(await postJSON<J>("/api/stocks/find", { account, demo })); } catch (e) { setErr(errText(e)); }
  };
  const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.round(s) % 60).padStart(2, "0")}`;
  const head = (
    <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
      <button className="btn primary" onClick={find} disabled={!!busy}
        title={`Scan ~500 names, then build structures from read-only option chains. Runs on the hub (about ${mmss(job?.typical_s ?? 1050)} on the trading PC); a reload joins it.`}>
        {busy ? "Working…" : "Find ideas"}</button>
      <label className="muted" style={{ fontSize: 12 }}><input type="checkbox" checked={demo} onChange={(e) => setDemo(e.target.checked)} /> demo data</label>
      {onOpenTicker && <OpenAny onOpen={(t) => onOpenTicker(t, null)} />}
      {busy && <FindProgress job={job} mmss={mmss} />}
      {d?.status === "ok" && <BuiltAt d={d} />}
    </div>
  );
  if (!d || d.status !== "ok") return (
    <div style={{ display: "grid", gap: 10 }}>
      {head}
      {err && <Banner tone="r" title={err} />}
      <p className="muted">{d ? <><Missing why={d.why ?? d.note} /> {d.why ?? d.note}</> : g.err ?? "Loading…"}</p>
    </div>
  );
  const c = d.counts ?? {};
  const counts: Record<string, number> = { eligible: (c.Take ?? 0) + (c.Watch ?? 0), ...c };
  return (
    <div className="fit" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      {head}
      {err && <Banner tone="r" title={err} />}
      <div className="tiles compact ideas-kpis" style={{ gridTemplateColumns: "repeat(6, minmax(0, 1fr))" }}>
        <Tile label="Market for stocks" value={d.regime?.label ?? d.regime?.state ?? (typeof d.regime === "string" ? d.regime : null)} why="no regime in the scan" sub={d.regime?.detail ?? d.regime?.why ?? undefined} />
        <Tile label="Worth a trade" value={`${c.Take ?? 0} take · ${c.Watch ?? 0} watch`} sub={`of ${d.rows.length} screened${d.n_scanned ? `, ${d.n_scanned} scanned` : ""}`} />
        <Tile label="Earnings inside a trade" value={String(d.rows.filter((r: J) => r.best?.earnings_span || r.best?.earnings_short).length)} sub="those are Watch, not Take" />
        <Tile label="Orders" value="Stage only" sub="transmit off · verify every price in TWS" />
        <Tile label="Held names" value={String(c.Held ?? 0)} sub="Book → Stocks held has their exit lines" />
        <Tile label="IV percentile known" value={`${d.rows.filter((r: J) => r.iv?.pctile != null).length} of ${d.rows.length}`} sub="IV sweep saves a day at a time" />
      </div>
      <div className="ideas-split">
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0, overflow: "hidden" }}>
          <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
            {FILTERS.map((x) => <button key={x.id} className={`chip ${f === x.id ? "on" : ""}`} style={{ borderColor: f === x.id ? "var(--blue)" : undefined }} onClick={() => setF(x.id)}>{x.label} <span className="muted">{counts[x.id] ?? 0}</span></button>)}
          </div>
          <IdeasTable rows={shown} sel={sel} onPick={setSel} onOpen={onOpenTicker ? (t) => onOpenTicker(t, (d?.rows ?? []).find((x: J) => x.ticker === t)?.best?.key ?? null) : undefined} />
          <div className="muted" style={{ marginTop: "auto", display: "flex", gap: 6, alignItems: "center", fontSize: 12 }}>
            <button className="chip" disabled={page === 0} onClick={() => setPage(page - 1)}>‹</button>
            <span>Page {page + 1} of {pages}</span>
            <button className="chip" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>›</button>
            <span style={{ marginLeft: "auto" }} title={d.basis}>Verdict = rules on the built structure <Tag kind="heuristic" /></span>
          </div>
        </div>
        <div className="panel ideas-detail" style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0, overflow: "hidden" }}>
          {cur ? <IdeaDetail r={cur} account={account} onOpen={onOpenTicker ? () => onOpenTicker(cur.ticker, cur.best?.key ?? null) : undefined} /> : <p className="muted">Pick a row.</p>}
        </div>
      </div>
    </div>
  );
}

/** Grok 8 Dec: open any ticker in the drawer (the old Ticker page's "type a ticker" box). Not a finalist = read-only quick check there. */
function OpenAny({ onOpen }: { onOpen: (t: string) => void }) {
  const [v, setV] = useState("");
  const go = () => { const t = v.trim().toUpperCase(); if (t) { onOpen(t); setV(""); } };
  return (
    <span className="open-any">
      <input value={v} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") go(); }} placeholder="Any ticker…" aria-label="open a ticker" maxLength={12} />
      <button className="btn" onClick={go} disabled={!v.trim()} title="Open its chart, call and structures in the drawer">Open ⤢</button>
    </span>
  );
}

const STAGES = [{ id: "scan", label: "Scan prices & volume" }, { id: "structures", label: "Build structures" }];

/** 8 Dec: stage, percent and ETA for the Find ideas job (ETA from the last real run's stage times on this PC). */
function FindProgress({ job, mmss }: { job: J; mmss: (s: number) => string }) {
  const i = Math.max(0, STAGES.findIndex((x) => x.id === job.stage));
  const frac = job.stage === "queued" ? 0 : (i + Math.max(0, Math.min(1, job.pct ?? 0))) / STAGES.length;
  const label = job.stage === "queued" ? "Waiting for the last run to finish" : `${i + 1}/2 · ${STAGES[i]?.label ?? job.stage}`;
  return (
    <span className="find-prog" title={job.msg || undefined}>
      <span className="fp-bar"><i style={{ width: `${Math.round(frac * 100)}%` }} /></span>
      <b>{label}</b> <span>{Math.round((job.pct ?? 0) * 100)}%</span>
      <span className="muted">{mmss(job.secs ?? 0)} gone{job.eta_s != null ? ` · ~${mmss(job.eta_s)} left` : ""}</span>
    </span>
  );
}

/** "built Tue 8 Dec 15:42 ET", amber with the reason when it predates the last finished session. */
function BuiltAt({ d }: { d: J }) {
  const t = d.built_at ? new Date(d.built_at) : null;
  const when = t ? t.toLocaleString("en-US", { timeZone: "America/New_York", weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) + " ET" : null;
  // 11 Dec: in market hours the ideas must hold today's forming bar; say which bar the list is built on.
  const bar = d.last_bar ? String(d.last_bar).slice(5, 10) : null;
  const why = d.stale ? (d.restored ? "kept from before the hub restart"
    : d.today_missing ? `no bar for today: newest candle ${bar}. The hub re-runs Find ideas in the session`
    : d.sessions_behind ? `newest candle ${bar}, ${d.sessions_behind} session${d.sessions_behind === 1 ? "" : "s"} behind`
    : `older than the last session (${d.last_session})`) : null;
  return (
    <span className={`built-at ${d.stale ? "stale" : ""}`} title={`${d.at ?? ""}${why ? `\nStale: ${why}. Press Find ideas for today's.` : ""}`}>
      {d.stale && "⚠ "}built {when ?? <Missing why="this build has no time on it" />}{why && <> · {why}</>}
      {!d.stale && d.intraday && <> · <span className="wa" title="Today's candle is still forming: high, low, close and volume move until 16:00 ET">intraday · forming bar</span></>}
      {d.not_closes > 0 && <> · <span className="wa" title="Built before that session closed, or from saved bars with no time on them. Find ideas reads them again.">{d.not_closes === d.rows.length ? "" : `${d.not_closes} of ${d.rows.length} `}prices not the day's close</span></>}
      <span className="muted"> · {d.data_source ?? ""} · {d.account}{d.demo && <> · <Tag kind="model" /> demo</>}</span>
    </span>
  );
}

function IvCell({ iv }: { iv: J }) {
  // 11 Dec: a bare "—" next to a ratio read as a broken percentile. While the percentile builds up, show what IS known
  // (IV ÷ HV, labelled) and say the percentile is still building; with neither, a plain missing mark with the reason.
  if (iv?.pctile == null) return iv?.ratio != null
    ? <span className="muted" title={`IV percentile not known yet: ${iv?.pct_why ?? "too little IV history"}. Showing IV ÷ HV instead.`}>IV/HV <b>{num(iv.ratio, 2)}×</b></span>
    : <Missing why={iv?.pct_why ?? "no IV history"} />;
  return <span title={`IV percentile ${num(iv.pctile, 0)} (${iv.pct_source}); IV rank ${iv.rank != null ? num(iv.rank, 0) : "—"}`}>
    <b className={iv.pctile >= 70 ? "dn" : iv.pctile <= 30 ? "up" : ""}>{num(iv.pctile, 0)}</b>
    <span className="muted" style={{ fontSize: 11 }}> rk {iv.rank != null ? num(iv.rank, 0) : "—"}</span></span>;
}

function IdeasTable({ rows, sel, onPick, onOpen }: { rows: J[]; sel: string | null; onPick: (t: string) => void; onOpen?: (t: string) => void }) {
  const th = { textAlign: "left" as const, fontWeight: 500, color: "var(--muted)", fontSize: 11, textTransform: "uppercase" as const, letterSpacing: ".04em", padding: "6px 6px", borderBottom: "1px solid var(--line)" };
  const td = { padding: "5px 6px", borderBottom: "1px solid var(--line2)", whiteSpace: "nowrap" as const, overflow: "hidden", textOverflow: "ellipsis" };
  const R = { ...td, textAlign: "right" as const };
  return (
    <table className="ideas-tbl" style={{ width: "100%", borderCollapse: "collapse", tableLayout: "fixed" }}>
      <thead><tr>
        <th style={{ ...th, width: 74 }}>Ticker</th><th className="lp" style={{ ...th, width: 92 }}>3 months</th><th style={{ ...th, width: "17%" }}>Chart</th>
        <th className="lp" style={{ ...th, width: 70 }} title="IV percentile: share of the past year's days with lower IV (rank as the small number)">IV pctl</th>
        <th style={th}>Suggested trade</th><th style={{ ...th, textAlign: "right", width: 70 }} title="Net at the mids, US$ per structure: + debit, − credit">Cost</th>
        <th className="lp" style={{ ...th, textAlign: "right", width: 70 }}>Max loss</th><th style={{ ...th, textAlign: "right", width: 46 }}>R:R</th><th style={{ ...th, width: 64 }}>Verdict</th>
      </tr></thead>
      <tbody>
        {rows.map((r) => {
          const b = r.best;
          return (
            <tr key={r.ticker} onClick={() => (r.ticker === sel && onOpen ? onOpen(r.ticker) : onPick(r.ticker))} onDoubleClick={() => onOpen?.(r.ticker)} title={onOpen ? "Click: details on the right · click again or double-click: open the ticker" : undefined} style={{ cursor: "pointer", background: r.ticker === sel ? "var(--sel-bg)" : undefined }}>
              <td style={{ ...td, fontWeight: 650 }}>{r.ticker}{r.held && <span style={{ fontSize: 11, marginLeft: 4 }}><Pill tone="b">held</Pill></span>}</td>
              <td className="lp" style={td}><Spark vals={r.signal?.spark} /></td>
              <td style={td} title={(r.reasons ?? []).join("\n")}>{r.state ?? "—"}<div className="muted" style={{ fontSize: 11, overflow: "hidden", textOverflow: "ellipsis" }}>{r.signal?.one_line ?? r.tier ?? ""}</div></td>
              <td className="lp" style={td}><IvCell iv={r.iv} /></td>
              <td style={td} title={b?.summary ?? r.skip_why ?? ""}>{b ? <><span style={{ padding: "1px 7px", borderRadius: 9, fontSize: 11, border: "1px solid var(--blue)", color: "var(--blue)" }}>{b.name}</span>
                <div style={{ fontSize: 12, overflow: "hidden", textOverflow: "ellipsis" }}>{b.summary}</div></> : <span className="muted" style={{ fontSize: 12 }}>{r.skip_why}</span>}</td>
              <td style={R}>{b ? usd(100 * b.net_mid) : "—"}</td>
              <td className="lp" style={R}>{b ? usd(100 * b.max_loss) : "—"}</td>
              <td style={{ ...R, fontWeight: 600 }}>{b?.rr != null ? num(b.rr, 1) : "—"}</td>
              <td style={td} title={(r.verdict_why ?? []).join("; ")}><Pill tone={VTONE[r.verdict]}>{r.verdict === "Skip" ? "No trade" : r.verdict}</Pill></td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function IdeaDetail({ r, account, onOpen }: { r: J; account: string; onOpen?: () => void }) {
  const [tab, setTab] = useState<"trade" | "exit" | "chart" | "rules" | "stage">("trade");
  const [i, setI] = useState(0);
  useEffect(() => setI(0), [r.ticker]);
  const cards: J[] = [r.best, ...(r.alts ?? [])].filter(Boolean);
  const c = cards[i] ?? null;
  const gr = useGet<TG>(c ? `/api/stocks/ideas/graph?ticker=${encodeURIComponent(r.ticker)}&i=${i}` : null);
  return (
    <>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
        <h2 style={{ fontSize: 16, margin: 0 }}>{r.ticker}</h2>
        <span className="muted" style={{ fontSize: 12 }}>{num(r.close, 2)}{closeNote(r.close_kind) && <span className={r.close_kind === "forming" ? undefined : "wa"}> {closeNote(r.close_kind)}</span>} · {r.state}{r.signal?.setup ? ` · ${r.signal.setup}` : ""}</span>
        <span style={{ marginLeft: "auto", display: "flex", gap: 8, alignItems: "center" }}>
          {onOpen && <button className="btn" onClick={onOpen} title="Chart with replay, the call, and every structure built for this ticker">Open ticker ⤢</button>}
          <Pill tone={VTONE[r.verdict]}>{r.verdict === "Skip" ? "No trade" : r.verdict}</Pill></span>
      </div>
      <SubTabs items={[{ id: "trade", label: "Trade and risk" }, { id: "exit", label: "Exit plan" }, { id: "chart", label: "Chart and why" }, { id: "rules", label: "Rules and notes" }, ...(cards.length ? [{ id: "stage", label: "Stage" }] : [])]} value={tab} onChange={(v) => setTab(v as typeof tab)} />
      <div style={{ flex: 1, minHeight: 0, overflow: "hidden", display: "flex", flexDirection: "column", gap: 8 }}>
        {tab === "trade" && (cards.length ? <>
          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            {cards.map((x, k) => (
              <button key={k} className="chip" onClick={() => setI(k)} style={{ justifyContent: "flex-start", borderRadius: 8, padding: "5px 8px", borderColor: k === i ? "var(--blue)" : undefined, background: k === i ? "var(--sel-bg)" : undefined }}>
                <b style={{ minWidth: 150, textAlign: "left" }}>{x.name}</b><span className="muted" style={{ fontSize: 12, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{x.summary}</span>
                <span className="muted" style={{ marginLeft: "auto", fontSize: 12, whiteSpace: "nowrap" }}>{usd(100 * x.net_mid)} · max loss {usd(100 * x.max_loss)}{k === 0 && r.best ? " · suggested" : ""}</span>
              </button>
            ))}
          </div>
          {c && <FillLine f={c.nat} midMaxLoss={c.max_loss == null ? null : 100 * c.max_loss} />}
          {gr.data ? (gr.data.status === "ok" ? <Graph t={gr.data} compact fill /> : <p className="muted"><Missing why={(gr.data as J).why} /> {(gr.data as J).why}</p>)
            : <p className="muted">{gr.err ?? "Loading…"}</p>}
        </> : <p className="muted">{r.skip_why}</p>)}
        {tab === "stage" && c && <StageCard ticker={r.ticker} card={c} account={account} warn={r.verdict === "Watch" ? r.verdict_why : undefined} />}
        {tab === "exit" && <ExitPlan ticker={r.ticker} state={r.state} />}
        {tab === "chart" && <>
          <ReplayChart ticker={r.ticker} back={0} height={Math.max(220, window.innerHeight - 640)} />
          <div className="tiles compact" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
            <Tile label="20 / 50 / 200 MA" value={[r.ma20, r.ma50, r.ma200].map((x) => num(x, 0) ?? "—").join(" / ")} />
            <Tile label="Support" value={num(r.support, 2)} why="no support level" sub={r.signal?.invalidation ? `invalid below ${num(r.signal.invalidation, 2)}` : undefined} />
            <Tile label="IV / HV20" value={r.iv?.iv != null ? `${num(r.iv.iv, 0)} / ${num(r.iv.hv20, 0)}` : null} why="no IV" sub={r.iv?.regime ?? undefined} />
            <Tile label="IV percentile" value={r.iv?.pctile != null ? num(r.iv.pctile, 0) : null} why={r.iv?.pct_why ?? "no IV history"} sub={r.iv?.pct_source ?? undefined} />
          </div>
          {(r.reasons ?? []).slice(0, 3).map((x: string, k: number) => <p key={k} className="muted" style={{ fontSize: 12 }}>• {x}</p>)}
        </>}
        {tab === "rules" && c && <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 12.5 }}>
          {(r.verdict_why ?? []).map((x: string, k: number) => <div key={`v${k}`} className="dn">● {x}</div>)}
          <div><b>Liquidity</b> {c.liquidity ?? "—"} <span className="muted">{c.liquidity_note}</span></div>
          <div><b>{c.cash ? "SMSF" : "Account"}</b> {c.smsf ?? "—"} <span className="muted">{c.smsf_note}</span></div>
          {c.cash && account !== "SMSF" && <div><b>MGN</b> <span className={c.cash.MGN.level === "short" ? "dn" : "muted"}>{c.cash.MGN.text}</span></div>}
          {c.earnings && <div><b>Earnings</b> {String(c.earnings)}</div>}
          {(c.rules ?? []).map((x: string, k: number) => <div key={`r${k}`}>• {x}</div>)}
          {(c.notes ?? []).slice(0, 4).map((x: string, k: number) => <div key={`n${k}`} className="muted">• {x}</div>)}
          <p className="muted">Greeks per structure: Δ {num(c.greeks?.delta, 1)} · θ {num(c.greeks?.theta, 2)} · ν {num(c.greeks?.vega, 2)}. Verify every price in TWS before acting.</p>
        </div>}
      </div>
    </>
  );
}
