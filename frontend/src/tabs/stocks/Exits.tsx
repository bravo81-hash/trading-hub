// Exit plans for stocks (docs/research/EXITS.md, approved 5 Dec 2026): the plan on a scanner pass (Ideas → Exit plan) and
// a status per held ticker (Held plans). Kept light: one line per decision, the reasoning sits in tooltips and in
// Today → Rules. Advice only: nothing here places an order.
import { useEffect, useMemo, useState } from "react";
import { Column, Info, Missing, Pill, Tag, Th, Tile, useSorted, type Tone } from "../../ui/components";
import { usePick } from "../../ui/pickbar";
import { day, num } from "../../ui/fmt";
import { useGet } from "./data";
import { TradeStand } from "./TradeStand";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type J = any;
const px = (x: number | null | undefined) => (x == null || !Number.isFinite(x) ? null : num(x, 2));
const EFFECT: Record<string, Tone> = { tailwind: "g", headwind: "r", neutral: "n" };
const STATUS: Record<string, { tone: Tone; label: string }> = {
  act: { tone: "r", label: "Act" }, review: { tone: "a", label: "Review" }, hold: { tone: "g", label: "Hold" }, missing: { tone: "n", label: "No data" } };
const TagOf = ({ t }: { t?: string }) => (t === "tested" ? <Tag kind="validated" /> : t ? <Tag kind="heuristic" /> : null);
const perPage = () => Math.max(6, Math.min(16, Math.floor((window.innerHeight - 368) / 40)));

/** Driver map: one row per driver, correlation and trend, tailwind/headwind. Details in each row's tooltip. */
export function Drivers({ d, rows = 9 }: { d: J; rows?: number }) {
  if (!d || d.status !== "ok") return <p className="muted" style={{ fontSize: 12 }}><Missing why={d?.why ?? "no drivers"} /> {d?.why ?? "No drivers."}</p>;
  return (
    <>
      <table style={{ fontSize: 12 }}>
        <thead><tr><th>Driver</th><th className="r" title="120-session correlation of daily returns">Corr</th><th className="r" title="Beta: the stock's move per 1 unit of the driver's">Beta</th><th>Trend</th><th>For this position</th></tr></thead>
        <tbody>{(d.rows as J[]).slice(0, rows).map((r, k) => (
          <tr key={k} title={r.why ? `${r.label}: ${r.why}` : `${r.label}${r.n ? `, ${r.n} sessions` : ""}`}>
            <td>{r.sym ?? "—"} <span className="muted">{r.role}</span></td>
            <td className="r">{r.corr == null ? <Missing why={r.why ?? "missing"} /> : num(r.corr, 2)}</td>
            <td className="r">{r.beta == null ? "—" : num(r.beta, 2)}</td>
            <td>{r.trend == null ? <span className="muted">—</span> : r.trend === "up" ? "▲ above 50d" : "▼ below 50d"}</td>
            <td>{r.effect ? <Pill tone={EFFECT[r.effect]}>{r.effect}</Pill> : <span className="muted">—</span>}</td>
          </tr>))}
        </tbody>
      </table>
      <div className="muted" style={{ fontSize: 12, display: "flex", gap: 6, alignItems: "center" }}>
        {d.half_size ? <Pill tone="a">Half size, no adds</Pill> : <span>Drivers: context only</span>}
        <Info text={`${d.rule} ${d.basis}`} /> <Tag kind="heuristic" />
      </div>
    </>
  );
}

/** Ideas → Exit plan: stop, trail or target, size for a long scanner pass. */
export function ExitPlan({ ticker, state }: { ticker: string; state?: string | null }) {
  const g = useGet<J>(`/api/stocks/exit-plan?ticker=${encodeURIComponent(ticker)}${state ? `&state=${encodeURIComponent(state)}` : ""}`);
  const d = g.data;
  if (!d) return <p className="muted">{g.err ?? "Loading…"}</p>;
  const p = d.plan ?? {};
  return (
    <>
      {p.status === "ok" ? <>
        <div className="tiles compact" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
          <Tile label="Stop" info={`${p.stop.basis}. ${p.tested}`} value={px(p.stop.level)} sub={<>{num(p.r_pct, 1)}% · {num(p.r_atr, 1)} ATR <TagOf t={p.stop.tag} /></>} />
          {p.trail
            ? <Tile label="Trail" info={`No profit target: ${p.trail.basis}. Fixed targets cut the winners that pay for everything.`} value={px(p.trail.level)} sub={<>{p.entry < (p.trail.level ?? 0) ? "starts after a close above" : "close below the 50-day"} <TagOf t={p.trail.tag} /></>} />
            : <Tile label="Target" info={`${p.target?.basis}. Washouts are mean-reversion: take the bounce.${p.time ? ` Then ${p.time.basis} (judgement).` : ""}`} value={px(p.target?.level)} sub={<>{p.target?.basis} <TagOf t={p.target?.tag} /></>} />}
          <Tile label="Size" info={`${p.size.basis}. Same dollars at the stop on every trade, the A14 sizing logic. ${p.adds}`} value={p.size.shares_per_1k != null ? `${p.size.shares_per_1k} sh` : null} why="no R"
            sub={<>per $1,000 at risk · {p.size.risk_pct[0]}–{p.size.risk_pct[1]}% <TagOf t={p.size.tag} /></>} />
          <Tile label="Entry" info={`${p.entry_rule} ${p.never}`} value={px(p.entry)} sub={`${p.setup} · ATR ${num(p.atr, 2)} · ${p.date}`} />
        </div>
        <div className="muted" style={{ fontSize: 12 }}>{p.from_state ? "Default for this chart state (no scanner setup). " : ""}{p.kind === "trend" ? "Trend trade: let it run, out on the trail." : "Reversion trade: take the bounce, never add."} {p.size.half && <Pill tone="a">halved by drivers</Pill>} <Info text={p.evidence} /></div>
      </> : <p className="muted" style={{ fontSize: 12 }}><Missing why={p.why ?? "no plan"} /> {p.why}</p>}
      <Drivers d={d.drivers} rows={7} />
    </>
  );
}

const RANK: Record<string, number> = { act: 0, review: 1, hold: 2, missing: 3 };
const HEAD: Column<J>[] = ([["ticker", "Ticker", (r) => r.ticker], ["status", "Status", (r) => RANK[r.status]], ["close", "Close", (r) => r.close, "r"],
  ["line", "Line", (r) => r.line, "r", "Exit on a daily close below this line"], ["dist", "To line", (r) => r.line_dist_atr, "r", "Distance from the close to the line, in ATRs"],
  ["hard", "Hard", (r) => r.hard, "r", "The 200-day: the hard line"], ["exp", "Next expiry", (r) => firstExp(r), undefined, "The first of your option legs on this name to expire"], ["drivers", "Drivers", undefined]] as [string, string, ((r: J) => string | number | null) | undefined, "r"?, string?][])
  .map(([key, label, sort, align, title]) => ({ key, label, sort, align, title, render: () => null }));
const expsOf = (r: J): string[] => [...new Set(((r.trades ?? []) as J[]).flatMap((t) => t.expiries ?? []))] as string[];
const firstExp = (r: J): string | null => expsOf(r).sort()[0] ?? null;

/** Book → Stocks held → Exit plans: one row per held stock/ETF with its status, line and drivers. Paged, no scrolling. */
export function HeldPlans() {
  const g = useGet<J>("/api/stocks/held-plans");
  const d = g.data;
  const [sel, setSel] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const [per, setPer] = useState(perPage);
  useEffect(() => { const h = () => setPer(perPage()); window.addEventListener("resize", h); return () => window.removeEventListener("resize", h); }, []);
  const pick = usePick<J>(useMemo(() => d?.rows ?? [], [d]), (r) => ({ ticker: r.ticker, name: ((r.trades ?? []) as J[]).map((t) => t.name).join(" "), expiries: expsOf(r), strategy: null }), true);
  const sorted = useSorted(HEAD, pick.rows), rows: J[] = sorted.rows ?? [];
  useEffect(() => setPage(0), [sorted.at, rows.length]);
  useEffect(() => { if (rows.length && !rows.some((r) => r.ticker === sel)) setSel(rows[0].ticker); }, [rows]);
  if (!d) return <p className="muted">{g.err ?? "Loading…"}</p>;
  if (d.status !== "ok") return <p className="muted"><Missing why={d.why} /> {d.why}</p>;
  const pages = Math.max(1, Math.ceil(rows.length / per));
  const shown = rows.slice(page * per, (page + 1) * per);
  const cur = rows.find((r) => r.ticker === sel) ?? null;
  const c = d.counts ?? {};
  return (
    <div className="fit" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div className="tiles compact" style={{ gridTemplateColumns: "repeat(7, minmax(0, 1fr))" }}>
        <Tile label="Act" info="A rule already fired: below the 50- and 200-day, or a short put in the money." value={String(c.act ?? 0)} valueClass={c.act ? "dn" : undefined} />
        <Tile label="Review" info="Below the 50-day but above the 200-day: hold only with the line." value={String(c.review ?? 0)} />
        <Tile label="Hold" info="Above the 50-day: hold, exit on a daily close below the line." value={String(c.hold ?? 0)} />
        <Tile label="Exit rules fired" info="Trades where one of the hub's exit rules has fired: profit target, days left, the short strike, or a short call due to be rolled. Profit rules need option prices that aren't old, strike rules the last finished close; without them the rule says it can't be checked. Judgement rules. They don't change the status." value={d.trades_why ? null : String(c.rules ?? 0)} why={d.trades_why ?? undefined} valueClass={c.rules ? "dn" : undefined} />
        <Tile label="Event warnings" info="Short legs with earnings before they expire, or a short call at early-assignment risk before an ex-dividend date (extrinsic below the dividend + $0.05). Warnings only: they don't change the status. Judgement, not backtested." value={String(c.warn ?? 0)} valueClass={c.warn ? "dn" : undefined} />
        <Tile label="No bars" info="No daily bars yet: run a scan that includes My positions." value={String(c.missing ?? 0)} />
        <Tile label="Positions" info={d.basis} value={d.source ? "IBKR" : null} why="not loaded" sub={d.saved_at || d.date} />
      </div>
      <div style={{ flex: 1, minHeight: 0, display: "grid", gridTemplateColumns: "minmax(0, 1.45fr) minmax(0, 1fr)", gap: 10 }}>
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0, overflow: "hidden" }}>
          {pick.bar}
          <table style={{ fontSize: 12.5 }}>
            <thead><tr>{HEAD.map((c) => <Th key={c.key} c={c} s={sorted} />)}</tr></thead>
            <tbody>{shown.map((r) => {
              const s = STATUS[r.status] ?? STATUS.missing;
              const dr = (r.drivers?.rows ?? []) as J[];
              const n = (e: string) => dr.filter((x) => x.effect === e).length;
              return (
                <tr key={r.ticker} className={`click ${sel === r.ticker ? "sel" : ""}`} onClick={() => setSel(r.ticker)} title={r.why}>
                  <td><b>{r.ticker}</b> {(r.warnings ?? []).some((w: J) => w.level === "warn") && <span className="dn" title={(r.warnings as J[]).filter((w) => w.level === "warn").map((w) => w.text).join("\n")}>⚠</span>} <span className="muted">{(r.accounts ?? []).join(", ")}</span></td>
                  <td><Pill tone={s.tone}>{r.label ?? s.label}</Pill>{fired(r) > 0 && <> <span title={`${fired(r)} trade(s) with an exit rule fired`}><Pill tone="r">Rule fired</Pill></span></>}</td>
                  <td className="r">{px(r.close) ?? "—"}</td>
                  <td className="r" title={r.line_basis}>{px(r.line) ?? "—"}</td>
                  <td className="r">{r.line_dist_atr == null ? "—" : `${num(r.line_dist_atr, 1)} ATR`}</td>
                  <td className="r">{px(r.hard) ?? "—"}</td>
                  <td>{day(firstExp(r)) ?? <span className="muted">—</span>}</td>
                  <td>{r.drivers?.status === "ok" ? <><span className="up">{n("tailwind")}▲</span> <span className="dn">{n("headwind")}▼</span>{r.drivers.half_size && <> <Pill tone="a">no adds</Pill></>}</> : <span className="muted">—</span>}</td>
                </tr>);
            })}</tbody>
          </table>
          <div className="muted" style={{ marginTop: "auto", display: "flex", gap: 6, alignItems: "center", fontSize: 12 }}>
            <button className="chip" disabled={page === 0} onClick={() => setPage(page - 1)}>‹</button>
            <span>Page {page + 1} of {pages}</span>
            <button className="chip" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>›</button>
            <span style={{ marginLeft: "auto" }}>50-day trail <Tag kind="validated" /> · other lines <Tag kind="heuristic" /> <Info text={d.basis} /></span>
          </div>
        </div>
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0, overflow: "hidden" }}>
          {cur ? <HeldDetail key={cur.ticker} r={cur} why={d.trades_why} at={d.marks_at} /> : <p className="muted">{pick.on ? "No held stock matches the filter." : "Pick a row."}</p>}
        </div>
      </div>
    </div>
  );
}

const fired = (r: J) => ((r.trades ?? []) as J[]).filter((t) => t.state === "fired").length;

/** Name, structures, status, why, and what fired: the top of a held stock's detail. */
export function HeldTop({ r }: { r: J }) {
  const s = STATUS[r.status] ?? STATUS.missing;
  return (
    <>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
        <h2 style={{ fontSize: 16, margin: 0 }}>{r.ticker}</h2>
        <span className="muted" style={{ fontSize: 12 }}>{(r.structures ?? []).join(" · ")}</span>
        <span style={{ marginLeft: "auto" }}><Pill tone={s.tone}>{r.label ?? s.label}</Pill></span>
      </div>
      <div style={{ fontSize: 12.5 }}>{r.why}</div>
      {r.early && <div className="wa" style={{ fontSize: 12.5 }}>{r.early}</div>}
      {(r.flags ?? []).map((f: J, k: number) => <div key={k} className="dn" style={{ fontSize: 12.5 }}>● {f.text}</div>)}
      {(r.warnings ?? []).map((w: J, k: number) => <div key={`w${k}`} className={w.level === "warn" ? "dn" : "muted"} style={{ fontSize: 12 }} title={w.tag}>{w.level === "warn" ? "⚠" : "?"} {w.text}</div>)}
    </>
  );
}

export function HeldLevels({ r }: { r: J }) {
  return (
    <>
      {r.close != null && <div className="tiles compact" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
        <Tile label={r.close_kind === "early" ? "Price before the close" : r.close_kind === "undated" ? "Price, time unknown" : r.close_kind === "forming" ? "Price today" : "Close"} value={px(r.close)} sub={r.date} />
        <Tile label="20 / 50 / 200" value={[r.ma20, r.ma50, r.ma200].map((x: number | null) => (x == null ? "—" : num(x, 0))).join(" / ")} />
        <Tile label="20-day low" value={px(r.low20)} />
        <Tile label="ATR" value={px(r.atr)} sub={r.dist_atr != null ? `${num(r.dist_atr, 1)} ATR from the 50-day` : undefined} />
      </div>}
      {(r.rules ?? []).length > 0 && <div className="muted" style={{ fontSize: 12, display: "flex", gap: 6, alignItems: "center" }}>
        How the structure gets out <Info text={(r.rules as string[]).join(" ")} />
      </div>}
      <Drivers d={r.drivers} rows={7} />
    </>
  );
}

function HeldDetail({ r, why, at }: { r: J; why?: string | null; at?: string | null }) {
  const [tab, setTab] = useState<"trade" | "stock">((r.trades ?? []).length ? "trade" : "stock");
  return (
    <>
      <HeldTop r={r} />
      <div className="itabs">
        <button className={tab === "trade" ? "on" : ""} onClick={() => setTab("trade")}>Where it stands</button>
        <button className={tab === "stock" ? "on" : ""} onClick={() => setTab("stock")}>Levels & drivers</button>
      </div>
      {tab === "trade" ? <TradeStand trades={r.trades ?? []} why={why} at={at} /> : <HeldLevels r={r} />}
      {tab === "trade" && (r.trades ?? []).length > 0 && <a className="btn" style={{ marginTop: "auto", alignSelf: "start" }} href={`#risk/manage?t=${encodeURIComponent(r.ticker)}`} title="Hold, roll or close it: every strike and expiry priced, on the risk graph">Roll or close {r.ticker} →</a>}
    </>
  );
}
