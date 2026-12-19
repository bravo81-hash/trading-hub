/* Three fast workspaces (18 Dec 2026): /markets, /index, /stocks. Dense, dark, text >= 12px. */
import { ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { Chart } from "../ui/Chart";
import { getJSON, postJSON, setToken } from "../ui/api";
import "./workspaces.css";

type Tone = "g" | "a" | "r" | "n" | "b";
type Eff = { state: string; why: string; override: string | null; base: string };
type Clocks = { et: string; et_date: string; melbourne: string; melbourne_zone: string; phase: string; last_hour: string };
type Profile = {
  status: string; why?: string; spot: number; x: number[]; t0: number[]; expiry: number[];
  breakevens: number[]; max_profit: number | null; max_loss: number | null; unbounded_up?: boolean;
  greeks?: { delta?: number | null; gamma?: number | null; theta?: number | null; vega?: number | null } | null;
  calendar?: boolean;
};
type Leg = { qty: number; right: string; strike: number; expiry: string; mid?: number | null; delta?: number | null; src?: string };

const STATE_LABEL: Record<string, string> = { allowed: "ALLOWED", caution: "CAUTION", stand_down: "STAND DOWN", missing: "MISSING" };
const stateTone = (s: string): Tone => (s === "allowed" ? "g" : s === "caution" ? "a" : s === "stand_down" ? "r" : "n");

function FamPill({ f }: { f: Fam }) {
  if (f.reference && f.status === "allowed") return <Pill tone="b" title={"Reference playbook (not hub-tested). " + f.why}>REFERENCE</Pill>;
  return <Pill tone={stateTone(f.status)}>{STATE_LABEL[f.status] ?? f.status}</Pill>;
}

const money = (v: number | null | undefined, d = 0) =>
  v == null || Number.isNaN(v) ? "–" : (v < 0 ? "−$" : "$") + Math.abs(v).toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d });
const num = (v: number | null | undefined, d = 2) => (v == null || Number.isNaN(v) ? "–" : v.toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d }));
const pct = (v: number | null | undefined, d = 1) => (v == null ? "–" : (v > 0 ? "+" : "") + v.toFixed(d) + "%");
const exp = (e: string) => {
  const s = String(e).replace(/-/g, "");
  const m = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][Number(s.slice(4, 6)) - 1];
  return s.length >= 8 ? `${Number(s.slice(6, 8))} ${m} ${s.slice(2, 4)}` : e;
};

function Pill({ tone, children, title }: { tone: Tone; children: ReactNode; title?: string }) {
  return <span className={`ws-pill ${tone}`} title={title}>{children}</span>;
}

function Spark({ data, color = "var(--blue)", h = 34 }: { data?: (number | null)[]; color?: string; h?: number }) {
  const d = (data ?? []).filter((v): v is number => v != null);
  if (d.length < 2) return <div className="ws-spark-empty">no history</div>;
  const lo = Math.min(...d), hi = Math.max(...d), w = 160;
  const pts = d.map((v, i) => `${(i / (d.length - 1)) * w},${h - 3 - ((v - lo) / (hi - lo || 1)) * (h - 6)}`).join(" ");
  return <svg className="ws-spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" style={{ height: h }}><polyline points={pts} fill="none" stroke={color} strokeWidth="2" /></svg>;
}

// ------------------------------------------------------------------ shell
const WS = [
  { path: "/markets", label: "Markets" },
  { path: "/index", label: "Index · SPX / RUT" },
  { path: "/stocks", label: "Stocks" },
];

function TopBar({ here, clocks, tws, account, setAccount }: { here: string; clocks?: Clocks; tws?: { label: string; connected: boolean; detail?: string | null }; account: string; setAccount: (a: string) => void }) {
  const [tick, setTick] = useState(0);
  useEffect(() => { const id = window.setInterval(() => { if (!document.hidden) setTick((t) => t + 1); }, 30_000); return () => window.clearInterval(id); }, []);
  const now = useMemo(() => {
    const et = new Date().toLocaleTimeString("en-GB", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit" });
    const mel = new Date().toLocaleTimeString("en-GB", { timeZone: "Australia/Melbourne", hour: "2-digit", minute: "2-digit" });
    const zone = new Intl.DateTimeFormat("en-AU", { timeZone: "Australia/Melbourne", timeZoneName: "short" }).formatToParts(new Date()).find((p) => p.type === "timeZoneName")?.value ?? "";
    return { et, mel, zone };
  }, [tick, clocks]);
  return (
    <header className="ws-top">
      <a className="ws-brand" href="/markets">Trading Hub <span>workspaces</span></a>
      <nav className="ws-nav">
        {WS.map((w) => (
          <span key={w.path} className={`ws-navitem ${here === w.path ? "on" : ""}`}>
            <a href={w.path}>{w.label}</a>
          </span>
        ))}
        <span className="ws-navitem"><a href="/desk" title="Standalone Desk page">Desk HTML</a></span>
        <span className="ws-navitem"><a href="/#session" title="The full hub (all classic tabs)">Full hub</a></span>
      </nav>
      <span className="ws-spacer" />
      <span className="ws-clock" title={`Last-hour window: ${clocks?.last_hour ?? "14:30-16:00 ET"}`}>
        <b>{now.et}</b> ET · <b>{now.mel}</b> {now.zone}{clocks ? <span className="ws-phase">{clocks.phase.replace("_", " ")}</span> : null}
      </span>
      <span className={`ws-tws ${tws?.connected ? "live" : "off"}`} title={tws?.detail ?? "TWS read-only connection"}>{tws?.label ?? "…"}</span>
      <div className="ws-acct" role="group" aria-label="Account">
        {["MGN", "SMSF"].map((a) => <button key={a} className={account === a ? "on" : ""} onClick={() => setAccount(a)}>{a}</button>)}
      </div>
    </header>
  );
}

function Footer() {
  return <footer className="ws-foot">Research / education only — not personalised financial advice. Orders are only ever staged in TWS with transmit off.</footer>;
}

function useAccount(): [string, (a: string) => void] {
  const [a, setA] = useState(() => { try { return localStorage.getItem("ws.account") ?? "MGN"; } catch { return "MGN"; } });
  return [a, (x: string) => { setA(x); try { localStorage.setItem("ws.account", x); } catch { /* ignore */ } }];
}

function useShellToken() {
  useEffect(() => { getJSON<{ token: string }>("/api/shell").then((s) => setToken(s.token)).catch(() => { /* offline */ }); }, []);
}

// ------------------------------------------------------------------ risk profile (hero)
function RiskProfile({ p, title, sub, legs, shares, extra }: { p: Profile | null | undefined; title: ReactNode; sub?: ReactNode; legs?: Leg[]; shares?: number; extra?: ReactNode }) {
  const option = useMemo(() => {
    if (!p || p.status !== "ok") return null;
    const xy = (ys: number[]) => p.x.map((x, i) => [x, ys[i]]);
    const g = p.greeks ?? {};
    void g;
    return {
      animation: false,
      grid: { left: 64, right: 18, top: 34, bottom: 36 },
      legend: { top: 2, right: 8, textStyle: { fontSize: 13 } },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => money(v) },
      xAxis: { type: "value", min: p.x[0], max: p.x[p.x.length - 1], axisLabel: { fontSize: 12, formatter: (v: number) => v.toLocaleString("en-US", { maximumFractionDigits: 0 }) }, name: "Price", nameLocation: "middle", nameGap: 22, nameTextStyle: { fontSize: 12 } },
      yAxis: { type: "value", axisLabel: { fontSize: 12, formatter: (v: number) => (Math.abs(v) >= 1000 ? (v / 1000).toFixed(1) + "k" : String(Math.round(v))) }, splitLine: { lineStyle: { type: "dashed" } } },
      series: [
        { name: "Expiration", type: "line", data: xy(p.expiry), lineStyle: { width: 3, color: "#3fb950" }, itemStyle: { color: "#3fb950" },
          areaStyle: { color: "rgba(63,185,80,0.08)" },
          markLine: { symbol: "none", silent: true, label: { fontSize: 12, color: "#e6edf3" }, data: [
            { yAxis: 0, lineStyle: { color: "#8a96a6", type: "solid", width: 1 }, label: { show: false } },
            { xAxis: p.spot, lineStyle: { color: "#58a6ff", type: "dashed", width: 2 }, label: { formatter: `Spot ${num(p.spot, p.spot < 1000 ? 2 : 0)}`, position: "insideEndTop" } },
            ...(p.breakevens ?? []).slice(0, 4).map((b) => ({ xAxis: b, lineStyle: { color: "#e3a535", type: "dotted", width: 2 }, label: { formatter: `BE ${num(b, b < 1000 ? 1 : 0)}`, position: "insideEndBottom" } })),
          ] } },
        { name: "T+0", type: "line", data: xy(p.t0), lineStyle: { width: 2.4, color: "#b48cff", type: "dashed" }, itemStyle: { color: "#b48cff" } },
      ],
    };
  }, [p]);
  const g = p?.greeks ?? {};
  const unbounded = p?.unbounded_up;
  return (
    <section className="ws-card ws-hero">
      <div className="ws-card-h"><h2>{title}</h2><span className="ws-sub">{sub}</span><span className="ws-spacer" />{extra}</div>
      {!p ? <div className="ws-empty">Select a row to see its risk profile.</div>
        : p.status !== "ok" ? <div className="ws-empty">Risk profile missing: {p.why}</div>
        : <>
          <div className="ws-kpis">
            <div className="ws-kpi"><span>Max profit</span><b className="up">{unbounded ? "unlimited ↑" : money(p.max_profit)}</b></div>
            <div className="ws-kpi"><span>Max loss{p.calendar ? " (model)" : ""}</span><b className="dn">{money(p.max_loss)}</b></div>
            <div className="ws-kpi"><span>Breakeven{(p.breakevens?.length ?? 0) > 1 ? "s" : ""}</span><b>{(p.breakevens ?? []).length ? p.breakevens.slice(0, 3).map((b) => num(b, b < 1000 ? 1 : 0)).join(" · ") : "none in range"}</b></div>
            <div className="ws-kpi"><span>Delta Δ</span><b>{num(g.delta, 2)}</b></div>
            <div className="ws-kpi"><span>Gamma Γ</span><b>{num(g.gamma, 3)}</b></div>
            <div className="ws-kpi"><span>Theta Θ /day</span><b>{num(g.theta, 1)}</b></div>
            <div className="ws-kpi"><span>Vega ν</span><b>{num(g.vega, 1)}</b></div>
          </div>
          {option && <Chart option={option as never} style={{ height: 330 }} />}
          {legs && legs.length > 0 && (
            <table className="ws-legs"><thead><tr><th>Leg</th><th>Expiry</th><th>Strike</th><th>Mid</th><th>Price</th></tr></thead>
              <tbody>
                {shares ? <tr><td className="up">+{shares} shares</td><td>–</td><td>–</td><td>{num(p.spot)}</td><td>shares</td></tr> : null}
                {legs.map((l, i) => <tr key={i}><td className={l.qty > 0 ? "up" : "dn"}>{l.qty > 0 ? "+" : "−"}{Math.abs(l.qty)} {l.right === "C" ? "Call" : "Put"}</td><td>{exp(l.expiry)}</td><td>{num(l.strike, l.strike < 1000 ? 1 : 0)}</td><td>{num(l.mid)}</td><td>{l.src === "TWS" ? "TWS" : l.src === "model" ? "model" : ""}</td></tr>)}
              </tbody></table>
          )}
          <div className="ws-note">Model curves (Black-Scholes). Expiration curve is at the first expiry{p.calendar ? "; later legs keep their remaining time value" : ""}.</div>
        </>}
    </section>
  );
}

// ------------------------------------------------------------------ staging
async function stageTicket(body: Record<string, unknown>): Promise<string> {
  try {
    const r = await postJSON<{ id: number; clash_check?: { status?: string } }>("/api/workspaces/stage", body);
    return `Ticket #${r.id} created for Stage (transmit off). Confirm it on the hub's Stage tab.`;
  } catch (e) {
    return "Not staged: " + (e instanceof Error ? e.message : String(e));
  }
}

// ------------------------------------------------------------------ markets
type Fam = { family?: string; key?: string; label: string; status: string; reference?: boolean; size?: string; why: string; flips?: string | null; desk?: string };
type Markets = {
  vol: { vix: number | null; vix3m: number | null; vix9d: number | null; term: number | null; front: number | null; src: string; asof: string };
  vol_shape?: string; spy: { close: number | null; sma50: number | null; sma200: number | null; vs50_pct?: number; above50: boolean | null; spark?: number[]; date: string | null; chg_pct?: number | null };
  market_label?: string; market_lean?: string; breadth: Record<string, { label: string; now: number; then5: number; date: string; spark: number[] }>;
  sectors: { sym: string; name: string; d1: number | null; d5: number | null; rs: number | null; ab50: boolean | null }[];
  index: { state: string; why: string; families: Fam[] }; stocks: { state: string; why: string; families: Fam[]; rejected: { key: string; label: string; why: string }[] };
  index_effective: Eff; stocks_effective: Eff; override: Record<string, string | null>;
  exit_alerts: { id: string; name: string; account: string; workspace: string; flags: { kind: string; tone: Tone; text: string }[]; pnl_now: number | null; total_pct: number | null }[];
  clocks: Clocks; tws: { label: string; connected: boolean }; positions_demo: boolean; term_curve: { names?: string[]; now?: (number | null)[] }; age_s: number; took_ms: number;
};

function OverrideCtl({ ws, eff, onDone }: { ws: "index" | "stocks"; eff: Eff; onDone: () => void }) {
  const set = async (value: string | null) => { await postJSON("/api/workspaces/regime-override", { workspace: ws, value }); onDone(); };
  return (
    <span className="ws-override" title="Manual override of the Markets verdict for this workspace only">
      <span>Override:</span>
      <button className={!eff.override ? "on" : ""} onClick={() => set(null)}>Auto</button>
      <button className={eff.override === "allow" ? "on" : ""} onClick={() => set("allow")}>Allow</button>
      <button className={eff.override === "stand_down" ? "on" : ""} onClick={() => set("stand_down")}>Stand down</button>
    </span>
  );
}

function MarketsPage() {
  const [account, setAccount] = useAccount();
  useShellToken();
  const [d, setD] = useState<Markets | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback((refresh = false) => getJSON<Markets>(`/api/workspaces/markets${refresh ? "?refresh=true" : ""}`).then((x) => { setD(x); setErr(null); }).catch((e) => setErr(String(e.message ?? e))), []);
  useEffect(() => { void load(); }, [load]);
  const prewarm = async () => {
    setBusy("Pre-warming web data…");
    try { await postJSON("/api/workspaces/prewarm"); } catch (e) { setBusy("Pre-warm failed: " + (e as Error).message); return; }
    let n = 0;
    const poll = async () => {
      const s = await getJSON<{ running: boolean }>("/api/system/update").catch(() => ({ running: false }));
      if (s.running && n++ < 90) { window.setTimeout(poll, 1000); return; }
      await load(true); setBusy(null);
    };
    window.setTimeout(poll, 800);
  };
  const term = d?.term_curve;
  const termOpt = term?.names ? {
    animation: false, grid: { left: 40, right: 10, top: 12, bottom: 24 },
    xAxis: { type: "category", data: term.names, axisLabel: { fontSize: 12 } },
    yAxis: { type: "value", scale: true, axisLabel: { fontSize: 12 } },
    tooltip: { trigger: "axis" },
    series: [{ type: "line", data: term.now, lineStyle: { width: 3 }, symbol: "circle", symbolSize: 8, label: { show: true, fontSize: 12, color: "#e6edf3", formatter: (p: { value: number }) => num(p.value, 1) } }],
  } : null;
  const spy = d?.spy;
  return (
    <div className="ws">
      <TopBar here="/markets" clocks={d?.clocks} tws={d?.tws} account={account} setAccount={setAccount} />
      <main className="ws-main">
        {err && <div className="ws-banner r">Could not load Markets: {err}</div>}
        {d && (
          <>
            <div className="ws-verdicts">
              {([["Index · SPX / RUT", d.index_effective, "/index"], ["Stocks", d.stocks_effective, "/stocks"]] as const).map(([label, eff, href]) => (
                <a key={label} href={href} className={`ws-verdict ${stateTone(eff.state)}`}>
                  <span className="ws-verdict-k">{label}</span>
                  <b>{STATE_LABEL[eff.state] ?? eff.state}</b>
                  <span className="ws-verdict-why">{eff.why}</span>
                </a>
              ))}
              <div className="ws-verdict n actions">
                <span className="ws-verdict-k">Market regime</span>
                <b>{d.market_label ?? "–"}</b>
                <span className="ws-verdict-why">{d.market_lean ?? ""}</span>
                <span className="ws-actions">
                  <button className="ws-btn" onClick={() => load(true)} title="Recompute the shared regime from saved data (no TWS)">Recompute</button>
                  <button className="ws-btn" onClick={prewarm} disabled={!!busy} title="Refresh market closes, breadth and macro bars from the web. Never touches TWS.">{busy ?? "Pre-warm (web only)"}</button>
                </span>
              </div>
            </div>

            <div className="ws-tiles">
              <div className="ws-tile"><span>SPY</span><b>{num(spy?.close)}</b><em className={spy?.above50 ? "up" : "dn"}>{spy?.above50 == null ? "50 SMA missing" : `${spy.above50 ? "above" : "below"} 50 SMA ${num(spy.sma50)} (${pct(spy.vs50_pct)})`}</em><Spark data={spy?.spark} color={spy?.above50 ? "var(--green)" : "var(--red)"} /></div>
              <div className="ws-tile"><span>VIX</span><b>{num(d.vol.vix)}</b><em>{d.vol.src === "live" ? "live" : "close"} {d.vol.asof ?? ""}</em></div>
              <div className="ws-tile"><span>VIX / VIX3M</span><b className={d.vol.term == null ? "" : d.vol.term < 0.9 ? "up" : d.vol.term < 1 ? "warn" : "dn"}>{num(d.vol.term, 3)}</b><em>VIX3M {num(d.vol.vix3m)} · gate &lt; 0.90</em></div>
              <div className="ws-tile"><span>VIX9D / VIX</span><b className={d.vol.front == null ? "" : d.vol.front < 0.96 ? "up" : "dn"}>{num(d.vol.front, 3)}</b><em>VIX9D {num(d.vol.vix9d)} · gate &lt; 0.96</em></div>
              {Object.entries(d.breadth).slice(0, 2).map(([k, b]) => (
                <div className="ws-tile" key={k}><span>{b.label}</span><b className={b.now >= 50 ? "up" : "dn"}>{num(b.now, 0)}%</b><em>5 sessions ago {num(b.then5, 0)}% · {b.date}</em><Spark data={b.spark} color={b.now >= 50 ? "var(--green)" : "var(--amber)"} /></div>
              ))}
            </div>

            <div className="ws-grid3">
              <section className="ws-card">
                <div className="ws-card-h"><h2>Index families</h2><Pill tone={stateTone(d.index.state)}>{STATE_LABEL[d.index.state]}</Pill></div>
                <table className="ws-table"><tbody>
                  {d.index.families.map((f) => <tr key={f.family} title={f.why}><td>{f.label}</td><td><Pill tone={stateTone(f.status)}>{STATE_LABEL[f.status]}</Pill></td><td className="ws-dim">{f.size}</td><td className="ws-dim">{f.flips ?? ""}</td></tr>)}
                </tbody></table>
              </section>
              <section className="ws-card">
                <div className="ws-card-h"><h2>Stock strategies (Desk)</h2><Pill tone={stateTone(d.stocks.state)}>{STATE_LABEL[d.stocks.state]}</Pill></div>
                <table className="ws-table"><tbody>
                  {d.stocks.families.map((f) => <tr key={f.key} title={f.why}><td>{f.label}</td><td><FamPill f={f} /></td><td className="ws-dim ws-clip">{f.why}</td></tr>)}
                  {d.stocks.rejected.map((f) => <tr key={f.key} title={f.why}><td className="ws-dim">{f.label}</td><td><Pill tone="n">REJECTED</Pill></td><td className="ws-dim ws-clip">{f.why}</td></tr>)}
                </tbody></table>
              </section>
              <section className="ws-card">
                <div className="ws-card-h"><h2>Exit / manage alerts</h2>{d.positions_demo && <Pill tone="a">DEMO book</Pill>}</div>
                {d.exit_alerts.length === 0 ? <div className="ws-empty">No open position is at a target, stop or regime exit.</div> : (
                  <table className="ws-table"><tbody>
                    {d.exit_alerts.map((a) => <tr key={a.id}><td><a href={`/${a.workspace}/manage`}>{a.name}</a><div className="ws-dim">{a.account}</div></td>
                      <td className={((a.total_pct ?? 0) >= 0) ? "up" : "dn"}>{pct(a.total_pct)}</td>
                      <td>{a.flags.map((f, i) => <Pill key={i} tone={f.tone} title={f.text}>{f.kind}</Pill>)}</td></tr>)}
                  </tbody></table>
                )}
              </section>
            </div>

            <div className="ws-grid2">
              <section className="ws-card">
                <div className="ws-card-h"><h2>VIX term structure</h2><span className="ws-sub">{d.vol_shape ?? ""}</span></div>
                {termOpt ? <Chart option={termOpt as never} style={{ height: 210 }} /> : <div className="ws-empty">Term structure missing</div>}
              </section>
              <section className="ws-card">
                <div className="ws-card-h"><h2>Sectors · 20-day relative strength vs SPY</h2></div>
                <div className="ws-sectors">
                  {[...d.sectors].sort((a, b) => (b.rs ?? -99) - (a.rs ?? -99)).map((s) => {
                    const v = s.rs ?? 0; const w = Math.min(50, Math.abs(v) * 4);
                    return <div className="ws-sec" key={s.sym} title={`${s.name}: 1d ${pct(s.d1)}, 5d ${pct(s.d5)}`}><span>{s.sym}</span><div className="ws-secbar"><i className={v >= 0 ? "pos" : "neg"} style={v >= 0 ? { left: "50%", width: w + "%" } : { right: "50%", width: w + "%" }} /></div><b className={v >= 0 ? "up" : "dn"}>{pct(s.rs)}</b></div>;
                  })}
                </div>
              </section>
            </div>
          </>
        )}
      </main>
      <Footer />
    </div>
  );
}

// ------------------------------------------------------------------ index + stocks
type Flag = { kind: string; tone: Tone; text: string };
type PosRow = { id: string; name: string; account: string; underlying: string; strategy: string; spot: number | null; pnl_now: number | null; total_pct: number | null; dte: number | null; legs: Leg[]; flags: Flag[]; profile: Profile; plan: { label?: string; why?: string } };
type Manage = { status: string; why?: string; demo: boolean; rows: PosRow[]; regime: Eff; clocks: Clocks; tws: { label: string; connected: boolean } };
type Cand = { id: string; family: string; kind: string; sym: string; strikes: string; expiry: string; dte: number; cost: number | null; max_loss: number | null; theta: number | null; pop: number | null; score: number | null; source: string; family_status: string | null; conflicts: { text?: string }[] | string[]; clash_blocked: boolean; blocked: boolean; smsf?: { status: string; note: string } | null; legs: Leg[] };
type NewIdx = { stand_down: boolean; inspected?: boolean; scanned: boolean; why?: string | null; rows: Cand[]; regime: Eff; families: Fam[]; clocks: Clocks; tws: { label: string; connected: boolean }; clash_check?: Record<string, { status: string; source?: string }>; chain_source?: string; fetch_errors?: string[]; took_ms?: number };

function SubTabs({ items, value, onChange }: { items: [string, string][]; value: string; onChange: (v: string) => void }) {
  return <div className="ws-subtabs">{items.map(([id, label]) => <button key={id} className={value === id ? "on" : ""} onClick={() => onChange(id)}>{label}</button>)}</div>;
}

function subFromPath(def: string) {
  const p = location.pathname.split("/")[2];
  return p || def;
}

function RegimeStrip({ eff, ws, reload, extra }: { eff?: Eff; ws: "index" | "stocks"; reload: () => void; extra?: ReactNode }) {
  if (!eff) return null;
  return (
    <div className={`ws-strip ${stateTone(eff.state)}`}>
      <Pill tone={stateTone(eff.state)}>{STATE_LABEL[eff.state] ?? eff.state}</Pill>
      <span className="ws-strip-why">{eff.why}</span>
      <span className="ws-spacer" />
      {extra}
      <OverrideCtl ws={ws} eff={eff} onDone={reload} />
      <a className="ws-link" href="/markets" title="Open the Markets workspace">Markets ›</a>
    </div>
  );
}

function ManageView({ kind, account }: { kind: "index" | "stocks"; account: string }) {
  const [d, setD] = useState<Manage | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const load = useCallback(() => getJSON<Manage>(`/api/workspaces/${kind}/manage?account=${encodeURIComponent(account || "All")}`).then(setD).catch((e) => setMsg(String(e.message ?? e))), [kind, account]);
  useEffect(() => { void load(); }, [load, account]);
  const [refreshing, setRefreshing] = useState(false);
  const refreshMarks = async () => {
    setRefreshing(true); setMsg(null);
    try {
      const r = await postJSON<{ ok: boolean; error?: string | null; index: Manage; stocks: Manage }>(`/api/workspaces/manage/refresh?account=${encodeURIComponent(account || "All")}`, {});
      setD(kind === "index" ? r.index : r.stocks);
      if (!r.ok && r.error) setMsg(r.error);
    } catch (e) { setMsg("Refresh failed: " + (e as Error).message); await load(); }
    setRefreshing(false);
  };
  const rows = d?.rows ?? [];
  const cur = rows.find((r) => r.id === sel) ?? rows[0];
  const closeStage = async () => {
    if (!cur) return;
    const legs = cur.legs.map((l) => ({ qty: -l.qty, right: l.right, strike: l.strike, expiry: l.expiry }));
    const net = cur.legs.reduce((s, l) => s + l.qty * (l.mid ?? 0), 0);
    setMsg(await stageTicket({ source: kind === "index" ? "index" : "stocks", symbol: cur.underlying, account: cur.account, name: `Close ${cur.name}`, strategy: cur.strategy, quantity: 1, closing: true,
      combos: [{ name: "Close", legs, limit: Math.round(-net * 100) / 100 }] }));
  };
  return (
    <>
      <RegimeStrip eff={d?.regime} ws={kind} reload={load} extra={<button className="ws-btn" disabled={refreshing} onClick={refreshMarks} title="Fetch fresh positions and option marks from TWS (read-only)">{refreshing ? "Refreshing…" : "Reload"}</button>} />
      <div className="ws-split">
        <RiskProfile p={cur?.profile} title={cur ? `Risk profile · ${cur.name}` : "Risk profile"} sub={cur ? `${cur.account} · spot ${num(cur.spot)}${d?.demo ? " · DEMO book" : ""}` : ""} legs={cur?.legs}
          extra={cur && <button className="ws-btn stage" onClick={closeStage} title="Creates a Stage ticket that closes this trade. Nothing is transmitted.">Stage close (transmit off)</button>} />
        <section className="ws-card">
          <div className="ws-card-h"><h2>{kind === "index" ? "Open SPX / RUT trades" : "Open stock / ETF trades"}</h2><span className="ws-sub">{rows.length} trade{rows.length === 1 ? "" : "s"}</span>{d?.demo && <Pill tone="a">DEMO book</Pill>}</div>
          {msg && <div className="ws-msg">{msg}</div>}
          {d && d.status !== "ok" && <div className="ws-empty">{d.why}</div>}
          {d && d.status === "ok" && rows.length === 0 && <div className="ws-empty">{kind === "stocks" ? "No open stock or ETF option trades in the Risk book. Connect TWS and refresh positions to see live holdings." : "No open index trades."}</div>}
          {rows.length > 0 && (
            <table className="ws-table rows">
              <thead><tr><th>Trade</th><th>P&L</th><th>DTE</th><th>Flags</th></tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.id} className={cur?.id === r.id ? "sel" : ""} onClick={() => setSel(r.id)} title={r.plan?.why ?? ""}>
                  <td><b>{r.name}</b><div className="ws-dim">{r.account} · {r.legs.map((l) => `${l.qty > 0 ? "+" : "−"}${Math.abs(l.qty)} ${num(l.strike, 0)}${l.right}`).join(" ")}</div></td>
                  <td className={(r.total_pct ?? 0) >= 0 ? "up" : "dn"}>{pct(r.total_pct)}<div className="ws-dim">{money(r.pnl_now)}</div></td>
                  <td>{r.dte ?? "–"}</td>
                  <td>{r.flags.map((f, i) => <Pill key={i} tone={f.tone} title={f.text}>{f.kind}</Pill>)}<div><a className="ws-vislab" href={`/desk?vislab=${encodeURIComponent(r.id)}`} onClick={(e) => e.stopPropagation()} title="Open this trade in the Desk Visual Lab (same tab)">Visual Lab</a></div></td>
                </tr>))}</tbody>
            </table>
          )}
          {cur && <ul className="ws-flaglist">{cur.flags.map((f, i) => <li key={i}><Pill tone={f.tone}>{f.kind}</Pill> {f.text}</li>)}</ul>}
        </section>
      </div>
    </>
  );
}

function IndexNew({ account }: { account: string }) {
  const [d, setD] = useState<NewIdx | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [prof, setProf] = useState<Profile | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [inspect, setInspect] = useState(false);
  const load = useCallback(() => getJSON<NewIdx>(`/api/workspaces/index/new?account=${account}`).then(setD).catch((e) => setMsg(String(e.message ?? e))), [account]);
  useEffect(() => { void load(); }, [load]);
  const scan = async (sym: string, override = false) => {
    setBusy(sym); setMsg(null);
    try {
      const r = await postJSON<NewIdx>("/api/workspaces/index/scan", { sym, account, override });
      setD(r); setSel(null); setProf(null);
    } catch (e) { setMsg("Scan failed: " + (e as Error).message); }
    setBusy(null);
  };
  const rows = d?.rows ?? [];
  const cur = rows.find((r) => r.id === sel) ?? rows[0];
  useEffect(() => {
    if (!cur) { setProf(null); return; }
    let live = true;
    getJSON<{ profile: Profile }>(`/api/workspaces/index/profile?id=${encodeURIComponent(cur.id)}&account=${account}`).then((r) => { if (live) setProf(r.profile); }).catch(() => { if (live) setProf(null); });
    return () => { live = false; };
  }, [cur?.id, account]);
  const stage = async () => {
    if (!cur) return;
    const net = cur.legs.reduce((s, l) => s + l.qty * (l.mid ?? 0), 0);
    setMsg(await stageTicket({ source: "index", symbol: cur.sym, account, name: `${cur.kind} ${cur.sym} ${cur.strikes}`, strategy: cur.family, quantity: 1,
      combos: [{ name: cur.kind, legs: cur.legs.map((l) => ({ qty: l.qty, right: l.right, strike: l.strike, expiry: l.expiry, tradingClass: (l as Leg & { tradingClass?: string }).tradingClass })), limit: Math.round(net * 100) / 100 }] }));
  };
  const sd = d?.stand_down && !inspect;
  return (
    <>
      <RegimeStrip eff={d?.regime} ws="index" reload={load} extra={<>
        <button className="ws-btn primary" disabled={!!busy || !!sd} onClick={() => scan("SPX", inspect)}>{busy === "SPX" ? "Scanning SPX…" : "Scan SPX"}</button>
        <button className="ws-btn primary" disabled={!!busy || !!sd} onClick={() => scan("RUT", inspect)}>{busy === "RUT" ? "Scanning RUT…" : "Scan RUT"}</button>
        <button className="ws-btn" disabled={!!busy || !!sd} onClick={() => scan("FLY", inspect)} title="Fetch SPX FLY strategy chains (fly, put BWB, put/call calendars)">{busy === "FLY" ? "Scanning FLY…" : "Scan FLY"}</button>
      </>} />
      {(d?.stand_down || d?.inspected) && (
        <div className="ws-banner r big">
          <b>STAND DOWN — no new index trades</b>
          <span>{d.regime.why}. {d.inspected ? "Inspecting the scan only: nothing can be staged." : "No option-chain scan was run."}</span>
          {!inspect && <button className="ws-btn" onClick={() => setInspect(true)}>Override: inspect anyway</button>}
        </div>
      )}
      {msg && <div className="ws-msg">{msg}</div>}
      {!sd && d && !d.scanned && (
        <div className="ws-card ws-empty tall">Nothing scanned yet. Press <b>Scan SPX</b>, <b>Scan RUT</b>, or <b>Scan FLY</b>: each button fetches only that symbol or strategy group when TWS is connected, and checks your legs across all linked accounts.</div>
      )}
      {!sd && d?.scanned && (
        <div className="ws-split">
          <RiskProfile p={prof} title={cur ? `Risk profile · ${cur.kind} ${cur.sym}` : "Risk profile"} sub={cur ? `${cur.strikes} · ${cur.expiry} · ${cur.dte} DTE` : ""} legs={cur?.legs}
            extra={cur && <button className="ws-btn stage" disabled={cur.blocked || !!d.inspected} onClick={stage} title={d.inspected ? "STAND DOWN: inspecting only, new index trades are not staged" : cur.blocked ? "Blocked: leg clash or SMSF rule" : "Create a Stage ticket (transmit off)"}>{d.inspected ? "Inspect only (STAND DOWN)" : cur.blocked ? "Blocked" : "Stage (transmit off)"}</button>} />
          <section className="ws-card">
            <div className="ws-card-h"><h2>Candidates</h2><span className="ws-sub">{rows.length} · {d.chain_source ?? "saved board"}</span></div>
            <div className="ws-dim ws-pad">Clash check (all accounts): {Object.entries(d.clash_check ?? {}).map(([k, v]) => `${k} ${v.status === "not_checked" ? "not checked" : "checked"}${v.source ? ` (${v.source})` : ""}`).join(" · ")}</div>
            {rows.length === 0 && <div className="ws-empty">{d.why}</div>}
            {rows.length > 0 && (
              <table className="ws-table rows">
                <thead><tr><th>Structure</th><th>DTE</th><th>Cost</th><th>Score</th><th>Status</th></tr></thead>
                <tbody>{rows.map((r) => (
                  <tr key={r.id} className={`${cur?.id === r.id ? "sel" : ""} ${r.blocked ? "blocked" : ""}`} onClick={() => setSel(r.id)}>
                    <td><b>{r.kind} · {r.sym}</b><div className="ws-dim">{r.strikes} · {r.expiry}</div></td>
                    <td>{r.dte}</td><td>{money(r.cost)}</td><td>{num(r.score, 1)}</td>
                    <td>{r.clash_blocked && <Pill tone="r" title={JSON.stringify(r.conflicts)}>CLASH</Pill>}{r.smsf?.status === "Blocked" && <Pill tone="r" title={r.smsf.note}>SMSF ✕</Pill>}
                      {r.family_status && <Pill tone={stateTone(r.family_status)}>{STATE_LABEL[r.family_status]}</Pill>}</td>
                  </tr>))}</tbody>
              </table>
            )}
          </section>
        </div>
      )}
    </>
  );
}

function IndexPage() {
  const [account, setAccount] = useAccount();
  useShellToken();
  const [sub, setSub] = useState(() => (subFromPath("manage") === "new" ? "new" : "manage"));
  const [meta, setMeta] = useState<Markets | null>(null);
  useEffect(() => { getJSON<Markets>("/api/workspaces/markets").then(setMeta).catch(() => setMeta(null)); }, []);
  const change = (s: string) => { setSub(s); history.replaceState(null, "", `/index/${s}`); };
  return (
    <div className="ws">
      <TopBar here="/index" clocks={meta?.clocks} tws={meta?.tws} account={account} setAccount={setAccount} />
      <main className="ws-main">
        <SubTabs items={[["manage", "Manage existing"], ["new", "New trades"]]} value={sub} onChange={change} />
        {sub === "manage" ? <ManageView kind="index" account={account} /> : <IndexNew account={account} />}
      </main>
      <Footer />
    </div>
  );
}

type ScreenRow = { ticker: string; state: string; close: number; score: number; iv: number | null; hv20: number | null; iv_regime: string; iv_basis: string; rs20: number | null; rvol: number | null; pos20: number | null; pick: string | null; pick_label: string | null; backups: { key: string; label: string }[]; why: string; spark: number[]; date: string };
type Screen = { regime: Eff; rows: ScreenRow[]; eligible: number; screened: number; no_bars_n: number; lists: string[]; available_lists: Record<string, number>; families: Fam[]; clocks: Clocks; tws: { label: string; connected: boolean }; took_ms: number; basis: string; stand_down: boolean };
type Strat = { key: string; label: string; note: string; legs: Leg[]; shares: number; net: number; net_usd: number; profile: Profile; smsf?: { status: string; note: string } | null; clash_blocked: boolean; clash_status: string; reference?: boolean; regime_status?: string | null; regime_why?: string | null; unavailable?: boolean; unavailable_why?: string | null; stage: Record<string, unknown> };
type StockProf = { status: string; why?: string; ticker: string; spot: number; bar_date: string; chart_state: string; hv20: number | null; iv: number | null; pick: string | null; pick_label: string | null; pick_why: string; selected: string; badge: { kind: string; text: string }; strategies: Strat[]; regime: Eff };

function StocksScreen({ account, onOpen }: { account: string; onOpen: (t: string, s?: string | null) => void }) {
  const [lists, setLists] = useState("Liquid 100,Sector ETFs");
  const [d, setD] = useState<Screen | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [only, setOnly] = useState(true);
  const load = useCallback(() => getJSON<Screen>(`/api/workspaces/stocks/screen?account=${account}&lists=${encodeURIComponent(lists)}&limit=60`).then((x) => { setD(x); setErr(null); }).catch((e) => setErr(String(e.message ?? e))), [account, lists]);
  useEffect(() => { void load(); }, [load]);
  const rows = (d?.rows ?? []).filter((r) => !only || r.pick);
  return (
    <>
      <RegimeStrip eff={d?.regime} ws="stocks" reload={load} extra={<>
        <select className="ws-select" value={lists} onChange={(e) => setLists(e.target.value)} aria-label="Watchlists">
          <option value="Liquid 100,Sector ETFs">Liquid 100 + Sector ETFs</option>
          <option value="Liquid 100">Liquid 100</option>
          <option value="Sector ETFs">Sector ETFs</option>
          <option value="Russell 2000 liquid (small caps)">Russell 2000 liquid</option>
          <option value="Crypto stocks">Crypto stocks</option>
        </select>
        <label className="ws-check"><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> eligible only</label>
        <button className="ws-btn" onClick={load}>Re-screen</button>
      </>} />
      {err && <div className="ws-banner r">{err}</div>}
      {d?.stand_down && <div className="ws-banner r big"><b>STAND DOWN — no new stock trades</b><span>{d.regime.why}</span></div>}
      <div className="ws-screen">
        <section className="ws-card">
          <div className="ws-card-h"><h2>Stage 1 · fast screen</h2><span className="ws-sub">{d ? `${d.eligible} eligible of ${d.screened} with bars · ${d.no_bars_n} without saved bars · ${Math.round(d.took_ms)} ms · no option chains` : "loading…"}</span></div>
          <table className="ws-table rows">
            <thead><tr><th>Ticker</th><th>Chart state</th><th>#1 Desk play</th><th>IV / HV</th><th>RS 20d</th><th>RVOL</th><th>20D range</th><th>30 bars</th><th></th></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.ticker} onClick={() => onOpen(r.ticker, r.pick)}>
                <td><b>{r.ticker}</b><div className="ws-dim">{num(r.close)}</div></td>
                <td>{r.state}</td>
                <td>{r.pick_label ? <b>{r.pick_label}</b> : <span className="ws-dim">none</span>}<div className="ws-dim ws-clip">{r.backups.length ? "backup: " + r.backups.map((b) => b.label).join(", ") : r.why}</div></td>
                <td>{r.iv != null ? `IV ${num(r.iv, 0)}%` : "IV –"} <span className="ws-dim">vs HV {num(r.hv20, 0)}%</span><div><Pill tone={r.iv_regime === "Rich" ? "a" : r.iv_regime === "Cheap" ? "b" : "n"} title={r.iv_basis}>{r.iv_regime}</Pill></div></td>
                <td className={(r.rs20 ?? 0) >= 0 ? "up" : "dn"}>{pct(r.rs20)}</td>
                <td>{num(r.rvol, 2)}</td>
                <td>{r.pos20 == null ? "–" : `${r.pos20}%`}</td>
                <td className="ws-sparkcell"><Spark data={r.spark} h={26} color={(r.rs20 ?? 0) >= 0 ? "var(--green)" : "var(--red)"} /></td>
                <td><button className="ws-btn" onClick={(e) => { e.stopPropagation(); onOpen(r.ticker, r.pick); }}>Profile ›</button></td>
              </tr>))}</tbody>
          </table>
          {d && <div className="ws-note">{d.basis}</div>}
        </section>
        <section className="ws-card">
          <div className="ws-card-h"><h2>Desk strategies now</h2></div>
          <table className="ws-table"><tbody>{(d?.families ?? []).map((f) => <tr key={f.key} title={f.why}><td>{f.label}</td><td><FamPill f={f} /></td></tr>)}</tbody></table>
        </section>
      </div>
    </>
  );
}

function StockProfile({ account, ticker, strat, onBack }: { account: string; ticker: string; strat: string | null; onBack: () => void }) {
  const [d, setD] = useState<StockProf | null>(null);
  const [key, setKey] = useState<string | null>(strat);
  const [msg, setMsg] = useState<string | null>(null);
  const [sym, setSym] = useState(ticker);
  useEffect(() => {
    setD(null);
    getJSON<StockProf>(`/api/workspaces/stocks/profile/${encodeURIComponent(ticker)}?account=${account}${strat ? "&strategy=" + strat : ""}`).then((x) => { setD(x); setKey(x.selected); }).catch((e) => setMsg(String(e.message ?? e)));
  }, [ticker, strat, account]);
  const cur = d?.strategies.find((s) => s.key === key) ?? d?.strategies[0];
  const modelled = d?.badge.kind !== "live";
  const stage = async () => { if (cur) setMsg(await stageTicket({ ...cur.stage, account })); };
  const standDown = d?.regime?.state === "stand_down";
  const unavailable = !!cur?.unavailable;
  const stageOff = modelled || standDown || unavailable || !!cur?.clash_blocked || cur?.smsf?.status === "Blocked" || !!cur?.shares;
  const stageWhy = standDown ? "STAND DOWN: new stock trades are not staged" : unavailable ? "Unavailable: " + (cur?.unavailable_why ?? "the chain cannot build this structure") : modelled ? "MODELLED prices: connect TWS and load the live chain before staging" : cur?.shares ? "Collar includes shares: stage the option legs manually in TWS" : "Create a Stage ticket (transmit off)";
  const stageText = standDown ? "STAND DOWN: no new trades" : unavailable ? "Unavailable" : modelled ? "Modelled: connect TWS to stage" : cur?.clash_blocked ? "Blocked: clash" : cur?.smsf?.status === "Blocked" ? "Blocked: SMSF" : "Stage (transmit off)";
  return (
    <>
      <div className="ws-strip n">
        <button className="ws-btn" onClick={onBack}>‹ Back to screen</button>
        <form onSubmit={(e) => { e.preventDefault(); if (sym.trim()) history.pushState(null, "", `/stocks/profile?t=${sym.trim().toUpperCase()}`); window.dispatchEvent(new PopStateEvent("popstate")); }} className="ws-inline">
          <input className="ws-select" value={sym} onChange={(e) => setSym(e.target.value)} aria-label="Ticker" style={{ width: 90 }} />
          <button className="ws-btn" type="submit">Load</button>
        </form>
        {d && <Pill tone={d.badge.kind === "live" ? "g" : "a"} title={d.badge.text}>{d.badge.kind === "live" ? "TWS LIVE CHAIN" : "MODELLED"}</Pill>}
        {d && <span className="ws-strip-why">{d.badge.text}</span>}
      </div>
      {msg && <div className="ws-msg">{msg}</div>}
      {d && d.status !== "ok" && <div className="ws-empty">{d.why}</div>}
      {d && d.status === "ok" && standDown && <div className="ws-banner r big"><b>STAND DOWN: no new stock trades</b><span>{d.regime.why}</span></div>}
      {d && d.status === "ok" && (
        <div className="ws-split">
          <RiskProfile p={cur?.profile} title={`Risk profile · ${d.ticker} · ${cur?.label ?? ""}`} sub={`spot ${num(d.spot)} (${d.bar_date}) · ${cur ? (cur.net >= 0 ? "debit " : "credit ") + money(Math.abs(cur.net_usd)) : ""}`} legs={cur?.legs} shares={cur?.shares}
            extra={cur && <button className="ws-btn stage" disabled={stageOff} onClick={stage} title={stageWhy}>{stageText}</button>} />
          <section className="ws-card">
            <div className="ws-card-h"><h2>{d.ticker} · Desk strategies</h2><span className="ws-sub">{d.chart_state}</span></div>
            <div className="ws-pad ws-dim">Markets pick: <b>{d.pick_label ?? "none"}</b> · {d.pick_why} · HV20 {num(d.hv20, 0)}%{d.iv != null ? ` · IV ${num(d.iv, 0)}%` : ""}</div>
            <table className="ws-table rows">
              <thead><tr><th>Strategy</th><th>Net</th><th>Max loss</th><th>Regime</th></tr></thead>
              <tbody>{d.strategies.map((s) => (
                <tr key={s.key} className={cur?.key === s.key ? "sel" : ""} onClick={() => setKey(s.key)} title={s.note}>
                  <td><b>{s.label}</b>{s.key === d.pick && <Pill tone="b">#1</Pill>}{s.unavailable && <Pill tone="a" title={s.unavailable_why ?? ""}>UNAVAILABLE</Pill>}<div className="ws-dim">{s.legs.map((l) => `${l.qty > 0 ? "+" : "−"}${Math.abs(l.qty)} ${num(l.strike, 1)}${l.right}`).join(" ")}</div></td>
                  <td>{money(s.net_usd)}</td>
                  <td className="dn">{money(s.profile?.max_loss)}</td>
                  <td>{s.regime_status && (s.reference && s.regime_status === "allowed" ? <Pill tone="b" title={"Reference playbook (not hub-tested). " + (s.regime_why ?? "")}>REFERENCE</Pill> : <Pill tone={stateTone(s.regime_status)} title={s.regime_why ?? ""}>{STATE_LABEL[s.regime_status]}</Pill>)}{s.smsf && s.smsf.status !== "Allowed" && <Pill tone="a" title={s.smsf.note}>SMSF {s.smsf.status}</Pill>}</td>
                </tr>))}</tbody>
            </table>
            {cur?.unavailable && <div className="ws-banner a"><b>Unavailable on this chain</b><span>{cur.unavailable_why}. Not stageable: the legs shown are not the intended structure.</span></div>}
            {cur && <div className="ws-note">{cur.note}. Clash check (all accounts): {cur.clash_status.replace("_", " ")}.</div>}
          </section>
        </div>
      )}
    </>
  );
}

function StocksPage() {
  const [account, setAccount] = useAccount();
  useShellToken();
  const read = () => ({ sub: subFromPath("screen"), q: new URLSearchParams(location.search) });
  const [loc, setLoc] = useState(read);
  useEffect(() => { const f = () => setLoc(read()); window.addEventListener("popstate", f); return () => window.removeEventListener("popstate", f); }, []);
  const [meta, setMeta] = useState<Markets | null>(null);
  useEffect(() => { getJSON<Markets>("/api/workspaces/markets").then(setMeta).catch(() => setMeta(null)); }, []);
  const go = (path: string) => { history.pushState(null, "", path); setLoc(read()); };
  const sub = loc.sub === "manage" ? "manage" : loc.sub === "profile" ? "profile" : "screen";
  return (
    <div className="ws">
      <TopBar here="/stocks" clocks={meta?.clocks} tws={meta?.tws} account={account} setAccount={setAccount} />
      <main className="ws-main">
        <SubTabs items={[["screen", "Screen & new trades"], ["manage", "Manage existing"]]} value={sub === "manage" ? "manage" : "screen"} onChange={(s) => go(`/stocks/${s}`)} />
        {sub === "manage" ? <ManageView kind="stocks" account={account} />
          : sub === "profile" ? <StockProfile account={account} ticker={(loc.q.get("t") ?? "AAPL").toUpperCase()} strat={loc.q.get("s")} onBack={() => go("/stocks/screen")} />
          : <StocksScreen account={account} onOpen={(t, s) => go(`/stocks/profile?t=${t}${s ? "&s=" + s : ""}`)} />}
      </main>
      <Footer />
    </div>
  );
}

export default function Workspace({ path }: { path: string }) {
  useEffect(() => { document.documentElement.dataset.theme = "dark"; document.title = "Trading Hub · " + path.slice(1); }, [path]);
  if (path.startsWith("/index")) return <IndexPage />;
  if (path.startsWith("/stocks")) return <StocksPage />;
  return <MarketsPage />;
}
