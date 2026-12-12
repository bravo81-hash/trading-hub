// Market sub-tab views (D4a-f, E1-E4, D6, D7). Panels only use the shared ui/ kit and theme tokens.
import { ReactNode, useMemo, useState } from "react";
import { postJSON } from "../../ui/api";
import { Chart } from "../../ui/Chart";
import { Banner, Column, ITabs, Info, Missing, Panel, Pill, SubTabs, Table, Tag, Tile, V } from "../../ui/components";
import { usePaged } from "../../ui/paged";
import { day, num, pct, signClass, timeET } from "../../ui/fmt";
import { useHub } from "../../shell/context";
import { ReadinessDetail } from "./Strip";
import { Fresh, J, kindTone, lineOption, ok, sizeLabel, sizeTone, tok, unknownSize, useGet } from "./data";

export const Grid = ({ cols, children }: { cols: string; children: ReactNode }) => (
  <div style={{ display: "grid", gridTemplateColumns: cols, gap: 12, alignItems: "start", minWidth: 0 }}>{children}</div>
);
// No answer and no error yet = still loading, never "no data".
const Err = ({ e }: { e: string | null }) => (e === null ? <p className="muted">Loading…</p>
  : <p className="muted"><Missing why={e} /> {e} Use “Refresh market data”.</p>);
const src = (s: string) => <span className="note">{s}</span>;
const sp = (x: number | null | undefined, d = 1) => <V v={pct(x, true, d)} why="not enough history" className={signClass(x)} />;

const rank = (c: J) => (c.active ? 2 : c.active === null ? 1 : 0); // active first, then can't-check, then off

// ------------------------------------------------------------------ D4a SPY & warnings
export function SpyWarnings() {
  const w = useGet("/api/market/warnings");
  const v = useGet("/api/market/vix-conditions");
  const rd = useGet("/api/market/readiness");
  const spy = useGet("/api/market/ohlcv?symbol=AMEX:SPY&count=180");
  const b = spy.data?.bars;
  const sma = useMemo(() => (b ? b.c.map((_: number, i: number) => (i < 19 ? null : b.c.slice(i - 19, i + 1).reduce((a: number, x: number) => a + x, 0) / 20)) : []), [b]);
  const last = b ? b.c[b.c.length - 1] : null, prev = b ? b.c[b.c.length - 2] : null;
  const [left, setLeft] = useState<"spy" | "vix">("spy");
  const [right, setRight] = useState<"warn" | "ready">("warn");
  const sorted = useMemo(() => (v.data ? [...v.data.conditions].sort((a: J, c: J) => rank(c) - rank(a)) : null), [v.data]);
  const nActive = sorted?.filter((c: J) => c.active).length ?? 0;
  const [conds, condPager] = usePaged(sorted, 12);
  return (
    <>
      <div className="tiles">
        <Tile label="SPY" value={num(last, 2)} why={spy.data?.error ?? "no SPY bars"} sub={ok(last) && ok(prev) ? sp(100 * (last / prev - 1), 2) : undefined} />
        <Tile label="Market warnings" info="Five tested warnings plus breadth (2010+). More warnings = rougher weeks, not direction." value={w.data ? `${w.data.total6} of 6${w.data.unknown?.length ? ` (${w.data.unknown.length} can't check)` : ""}` : null} why={w.err ?? "no SPY bars"}
          sub={w.data?.total_stats ? <>5% drop odds {pct(w.data.total_stats.dd5, false, 0)} · n {w.data.total_stats.n}</> : undefined} />
        <Tile label="Rotation (20d)" info="Offense (XLK, XLY, XLC) minus defense (XLP, XLU, XLV), 20-session returns." value={w.data?.rotation ? w.data.rotation.state : null} why={w.err ?? "no sector bars"}
          sub={w.data?.rotation ? <>{num(w.data.rotation.value, 1, true)} pts</> : undefined} />
        <Tile label="VIX conditions size" value={sizeLabel(v.data?.size)} why={v.err ?? "no VIX history"} sub={v.data ? <><Tag kind="heuristic" /> {unknownSize(v.data.size) ? <Pill tone="a">can't check</Pill> : null} <span title={v.data.size}>{v.data.size_why}</span></> : undefined} />
        <Tile label="Prefer" info="RVX − VIX spread: rich RUT premium favours RUT, thin favours SPX." value={v.data ? v.data.prefer ?? "either" : null} why={v.err ?? "no RVX"} sub={v.data ? <>RVX − VIX {num(v.data.readings.rvx_spread, 2, true)}</> : undefined} />
      </div>
      <Grid cols="minmax(0, 1fr) minmax(0, 1fr)">
        <Panel title={<ITabs items={[{ id: "spy", label: "SPY · 20-day average" }, { id: "vix", label: <>VIX conditions{nActive > 0 && <> <Pill tone="a">{nActive} active</Pill></>}</> }]} value={left} onChange={setLeft} />}
          right={left === "spy" ? <Fresh src="yahoo" label="Yahoo" /> : <span style={{ display: "inline-flex", gap: 8, alignItems: "center" }}>{condPager}<Info text="Which VIX / SPX / RUT / credit conditions are active, and what followed them since 1990 (21 sessions)." /><Tag kind="heuristic" /> <Fresh src="cboe" label="CBOE" /></span>}>
          {left === "spy" && (b ? <Chart style={{ height: 470 }} option={lineOption(b.d, [{ name: "SPY", data: b.c, color: tok("--text") }, { name: "20D SMA", data: sma, color: tok("--blue"), dash: true }])} /> : <Err e={spy.data ? spy.data.error ?? "no SPY bars" : spy.err} />)}
          {left === "vix" && (v.data ? <>
            <Table columns={[
              { key: "a", label: "", render: (c: J) => (c.active === null ? <Missing why={c.why ?? "input not loaded yet"} /> : <Pill tone={c.active ? kindTone(c.kind) : "n"}>{c.active ? c.kind : "off"}</Pill>) },
              { key: "l", label: "Condition", render: (c: J) => <span title={c.advice}>{c.label}</span> },
              { key: "r", label: "SPX 21d", align: "r", render: (c: J) => sp(c.stats?.ret21) },
              { key: "d", label: "≥5% drop", align: "r", render: (c: J) => <V v={pct(c.stats?.dd5, false, 0)} why="fewer than 5 cases" /> },
              { key: "n", label: "n", align: "r", render: (c: J) => <span className="num">{c.stats?.n ?? "—"}</span> },
            ] as Column<J>[]} rows={conds} rowKey={(c: J) => c.id} />
            {v.data.timing?.map((t: string) => <div key={t} className="note">{t}</div>)}
          </> : <Err e={v.err} />)}
        </Panel>
        <Panel title={<ITabs items={[{ id: "warn", label: "Warnings" }, { id: "ready", label: "Readiness by structure" }]} value={right} onChange={setRight} />}
          right={right === "warn" ? <span style={{ display: "inline-flex", gap: 8, alignItems: "center" }}><Info text="Same rules as the Market Warnings Pine script (OD)." /><Fresh src="yahoo" label="Yahoo" /></span>
            : rd.data ? <span title={rd.data.size}><Pill tone={sizeTone(rd.data.size)}>{sizeLabel(rd.data.size)}</Pill></span> : undefined}>
          {right === "warn" && (w.data ? <Table columns={[
            { key: "l", label: "Warning", render: (c: J) => c.label },
            { key: "o", label: "Now", render: (c: J) => (c.on === null ? <Missing why={c.why ?? "input not loaded yet"} /> : <Pill tone={c.on ? "a" : "g"}>{c.on ? "on" : "off"}</Pill>) },
            { key: "d", label: "5% drop odds", align: "r", render: (c: J) => <V v={pct(c.stats?.dd5, false, 0)} why="fewer than 10 cases" /> },
          ] as Column<J>[]} rows={w.data.components} rowKey={(c: J) => c.id} /> : <Err e={w.err} />)}
          {right === "ready" && (rd.data ? <ReadinessDetail r={rd.data} /> : <Err e={rd.err} />)}
        </Panel>
      </Grid>
    </>
  );
}

// ------------------------------------------------------------------ D4b breadth
const members = (m: J): string => {
  try { const o = typeof m === "string" ? JSON.parse(m) : m; return o ? `${o.spx} S&P · ${o.ndx} NDX members` : "members: —"; } catch { return "members: —"; }
};
export function Breadth() {
  const { data, err } = useGet("/api/market/breadth");
  const s = data?.series;
  const k = ["BR.SPX.20", "BR.SPX.50", "BR.SPX.200"];
  const dates = s?.["BR.SPX.50"]?.hist?.map((p: J) => p.d) ?? [];
  const at = (key: string) => { const m = new Map((s?.[key]?.hist ?? []).map((p: J) => [p.d, p.v])); return dates.map((d: string) => (m.get(d) as number) ?? null); };
  return (
    <>
      <div className="tiles">
        {[...k, "BR.NDX.50", "BR.SPX.AD", "BR.SPX.NL"].map((key) => {
          const x = s?.[key];
          return <Tile key={key} label={x?.label ?? key} value={pct(x?.now, key === "BR.SPX.AD", 0)} why={x?.why ?? err ?? "breadth not computed yet"}
            sub={ok(x?.now) && ok(x?.then5) ? <>5 sessions ago {pct(x.then5, false, 0)} <span className={signClass(x.now - x.then5)}>{x.now > x.then5 ? "▲" : x.now < x.then5 ? "▼" : "="}</span></> : undefined} />;
        })}
      </div>
      <Panel title="% of S&P 500 members above their moving averages" info="Computed from the S&P 500 members (Wikipedia list + Yahoo closes). 80 = stretched, 20 = washed out." right={<>{src(members(data?.members))} <Fresh src="members" label="Members" /> <Fresh src="breadth" label="Prices" /></>}>
        {dates.length ? <Chart style={{ height: 260 }} option={lineOption(dates, [{ name: "> 20D", data: at(k[0]) }, { name: "> 50D", data: at(k[1]) }, { name: "> 200D", data: at(k[2]) }], { yMin: 0, yMax: 100, marks: [20, 80], digits: 1 })} />
          : <Err e={data ? s?.["BR.SPX.50"]?.why ?? "no breadth series" : err} />}
      </Panel>
    </>
  );
}

// ------------------------------------------------------------------ D4c volatility + E1-E4
export function Volatility() {
  const { openDrawer } = useHub();
  const v = useGet("/api/market/volatility");
  const t = useGet("/api/market/term");
  const [sym, setSym] = useState<"SPX" | "RUT">("SPX");
  const sk = useGet(`/api/market/skew?symbol=${sym}&tenor=30`);
  const [bump, setBump] = useState(0);
  const rec = useGet("/api/market/recorder", bump);
  const [msg, setMsg] = useState<string | null>(null);
  const post = (url: string, what: string) => {
    setMsg(`${what}…`);
    postJSON<J>(url).then(() => { setMsg(null); setBump((x) => x + 1); }).catch((e) => setMsg(`${what} failed: ${e.message}`));
  };
  const d = v.data;
  // 13 Dec (sync audit #7): VIX9D/VIX and VIX/VIX3M tiles both read the decision snapshot's gates_now so they share one clock
  const gq = useGet("/api/market/readiness");
  const gn: J | null = gq.data?.gates_now ?? null;
  const fr = gn?.front ?? d?.r9, fmax = gn?.limits?.front ?? 0.96, fok: boolean | null | undefined = gn?.front_gate?.ok;
  const tr = gn?.term ?? d?.ivts, tband = gq.data?.ivts_band ?? d?.ivts_band;
  const recAt = etToday(rec.data?.record_at_et ?? "15:40");
  return (
    <>
      <div className="tiles">
        <Tile label="VIX" value={num(d?.vix, 2)} why={v.err ?? "no VIX"} sub={d ? <>z20 {num(d.vix_z20, 2, true)} · {pct(d.vix_pct_1y, false, 0)} pct 1y</> : undefined} />
        <Tile label="VIX9D / VIX" value={num(fr, 3)} why={v.err ?? "no VIX9D"} valueClass={fok === false ? "dn" : fok ? "up" : undefined}
          info={`A14's front gate: VIX9D/VIX under ${fmax} (backtest 2009-26, held out of sample). Above 1.00 the front end is inverted.${gn?.front_gate?.flips ? ` Clears at ${gn.front_gate.flips}.` : ""} From the decision snapshot${gn?.snapshot_id ? ` ${gn.snapshot_id}` : ""}.`}
          sub={ok(fr) ? <span title={gn?.front_gate?.rule ?? undefined}>{fok === false ? `A14 gate fails (${fmax}+)` : fok ? `A14 gate passes (< ${fmax})` : `gate ${fmax} · not known`}{fr >= 1 ? " · inverted" : ""}</span> : undefined} />
        <Tile label="VIX / VIX3M" value={num(tr, 3)} why={v.err ?? "no VIX3M"} sub={tband?.label} />
        <Tile label="Curve" value={d?.shape ?? null} why={v.err ?? "no curve"} sub={d ? `as of ${day(d.date)}` : undefined} />
        <Tile label="VVIX" value={num(d?.vvix, 1)} why="no VVIX" sub={d ? <>{pct(d.vvix_pct_1y, false, 0)} pct 1y</> : undefined} />
        <Tile label="SPX · VIX − RV20" value={num(d?.spx_vrp, 1, true)} why="no realised vol" valueClass={signClass(d?.spx_vrp)} sub={d ? <>realised {num(d.spx_rv20, 1)}</> : undefined} />
        <Tile label="RUT · RVX − RV20" value={num(d?.rut_vrp, 1, true)} why="no RVX / RUT" valueClass={signClass(d?.rut_vrp)} sub={d ? <>RVX {num(d.rvx, 1)}</> : undefined} />
      </div>
      <Grid cols="1fr 1fr 1fr">
        <Panel title="Term structure" info="SPX vol indices at fixed maturities (CBOE). E1." right={<Fresh src="cboe" label="CBOE" />}>
          {t.data && !t.data.error ? <>
            <Chart style={{ height: 200 }} option={{
              tooltip: { trigger: "axis" }, legend: { top: 0, right: 0, itemWidth: 14, itemHeight: 6 }, grid: { left: 36, right: 10, top: 22, bottom: 22 },
              xAxis: { type: "category", data: t.data.curves[0].points.map((p: J) => p.name) }, yAxis: { type: "value", scale: true },
              series: t.data.curves.map((c: J, i: number) => ({ name: c.label, type: "line", data: c.points.map((p: J) => p.v), lineStyle: { type: i ? "dashed" : "solid" } })),
            }} />
            <Table columns={[
              { key: "l", label: "Spread", render: (r: J) => r[0] },
              { key: "n", label: "Now", align: "r", render: (r: J) => <span className="num">{num(r[1].now, 2, true)}</span> },
              { key: "z", label: "z (1y)", align: "r", render: (r: J) => <V v={num(r[1].z, 2, true)} why="under 30 days of history" /> },
            ] as Column<J>[]} rows={Object.entries(t.data.spreads)} rowKey={(r: J) => r[0]} />
          </> : <Err e={t.data ? t.data.error ?? "no term structure" : t.err} />}
        </Panel>
        <Panel title="Skew & IV" info="30-day points from the recorded surface (E3), plus IBKR IV30 and CBOE SKEW / RVX." right={<SubTabs items={[{ id: "SPX", label: "SPX" }, { id: "RUT", label: "RUT" }]} value={sym} onChange={setSym} />}>
          {sk.data ? <>
            <Table columns={[
              { key: "k", label: "Metric", render: (r: J) => <>{r[0]} {r[1].src === "recorded" ? <Tag kind="model" /> : null}</> },
              { key: "n", label: "Now", align: "r", render: (r: J) => <span className="num">{num(r[1].now, 2)}</span> },
              { key: "z", label: "z", align: "r", render: (r: J) => <V v={num(r[1].z, 2, true)} why="needs 21 recorded days" /> },
            ] as Column<J>[]} rows={[...Object.entries(sk.data.current), ...Object.entries(sk.data.proxies)]} rowKey={(r: J) => r[0]} empty="Nothing recorded yet." />
            <div className="note">{sk.data.recorded_days} recorded days{sk.data.date ? ` · last snapshot ${day(sk.data.date)}` : ""}</div>
          </> : <Err e={sk.err} />}
        </Panel>
        <Panel title="Surface recorder" info="SPX and RUT option surface, once per session at 15:40 ET, through the read-only TWS connection (E2)."
          right={<><Fresh src="recorder" label="Recorder" /> <button className="btn" onClick={() => post("/api/market/record", "Recording")}>Record now</button></>}>
          <div className="note" style={{ marginBottom: 6 }} title="Automatic: the hub records SPX and RUT by itself each trading day between 15:40 and 16:15 ET, retrying every minute, as long as the hub and TWS are running then. A day the PC is off or asleep is missed for good (option quotes vanish after the close). Record now is only for a missed or failed session.">
            Automatic each trading day at {timeET(recAt, true)} while the hub and TWS run{rec.data?.last_record ? ` · last ${timeET(rec.data.last_record, true)}` : " · nothing recorded yet"}</div>
          {rec.data?.missed?.length > 0 && <Banner tone="a" title={`Missed ${rec.data.missed.length} session${rec.data.missed.length > 1 ? "s" : ""}: the hub or TWS was not running at 15:40 ET`}>{rec.data.missed.map((d: string) => day(d)).join(" · ")}</Banner>}
          {msg && <div className="note">{msg}</div>}
          <Table columns={[
            { key: "s", label: "Symbol", render: (r: J) => r.symbol },
            { key: "d", label: "Session", render: (r: J) => day(r.date) },
            { key: "t", label: "Taken", render: (r: J) => timeET(r.ts, true) },
            { key: "q", label: "Quotes", align: "r", render: (r: J) => <span className="num">{r.n_quotes}</span> },
          ] as Column<J>[]} rows={rec.data?.snaps ?? null} rowKey={(r: J) => r.symbol + r.date} empty="No snapshots yet (TWS must be connected at 15:40 ET)." missingWhy={rec.err ?? "not loaded"} />
        </Panel>
      </Grid>
    </>
  );
}

/** Today's HH:MM New York time as an ISO instant (handles EST/EDT), so it can be shown in ET and Melbourne. */
function etToday(hm: string): string {
  const [h, m] = hm.split(":").map(Number);
  const ny = (d: Date) => Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })
    .formatToParts(d).filter((p) => p.type !== "literal").map((p) => [p.type, Number(p.value)]));
  const t = ny(new Date());
  let guess = Date.UTC(t.year, t.month - 1, t.day, h + 5, m);
  const g = ny(new Date(guess));
  guess -= ((g.hour - h) * 60 + (g.minute - m)) * 60000;
  return new Date(guess).toISOString();
}

// ------------------------------------------------------------------ D4d sectors
export function Sectors() {
  const { data, err } = useGet("/api/market/sectors");
  if (!data) return <Panel title="Sectors"><Err e={err} /></Panel>;
  const live = data.rows.filter((r: J) => !r.na && ok(r.rs)).sort((a: J, b: J) => b.rs - a.rs);
  return (
    <>
      <div className="tiles">
        <Tile label="Risk appetite" value={data.risk_on == null ? null : data.risk_on ? "Offense leading" : "Defense leading"} why="not enough sector bars" sub={<>{num(data.offdef, 1, true)} pts over 20 days</>} />
        <Tile label="Leadership" value={`${data.beat} of ${data.live}`} sub={`sectors beat SPY (20d) · ${data.above50} above 50-day`} />
        <Tile label="RUT-heavy sectors" info="Financials, Industrials, Health Care vs SPY." value={num(data.rut_sectors_rs, 1, true)} why="not enough data" valueClass={signClass(data.rut_sectors_rs)} sub="pts vs SPY, 20 days" />
        <Tile label="SPY 20d" value={pct(data.spy20, true)} valueClass={signClass(data.spy20)} />
      </div>
      <Grid cols="1fr 1.3fr">
        <Panel title="Offense ÷ defense · 90 sessions" info="XLK+XLY+XLC vs XLP+XLU+XLV, rebased to 100. Rising = money moving into risk." right={<Fresh src="yahoo" label="Yahoo" />}>
          {data.ratio.vals ? <Chart style={{ height: 200 }} option={lineOption(data.ratio.dates, [{ name: "Offense ÷ defense", data: data.ratio.vals, color: data.risk_on ? tok("--green") : tok("--amber"), area: true }], { digits: 1 })} /> : <Err e="sector bars missing" />}
          <Chart style={{ height: 230 }} option={{
            tooltip: { trigger: "axis", axisPointer: { type: "shadow" } }, grid: { left: 44, right: 10, top: 6, bottom: 18 },
            xAxis: { type: "value" }, yAxis: { type: "category", data: live.map((r: J) => r.sym).reverse() },
            series: [{ type: "bar", data: live.map((r: J) => ({ value: Number(r.rs.toFixed(2)), itemStyle: { color: r.rs >= 0 ? tok("--green") : tok("--red") } })).reverse() }],
          }} />
        </Panel>
        <Panel title="Returns and breadth" info="Strength vs SPY (RS) and % of members above 50-day. ‘thin’: ETF above its 50-day while most members aren't.">
          <Table columns={[
            { key: "n", label: "Sector", render: (r: J) => <>{r.name} <span className="muted">{r.sym}</span></> },
            { key: "1", label: "1D", align: "r", render: (r: J) => sp(r.d1, 2) },
            { key: "5", label: "5D", align: "r", render: (r: J) => sp(r.d5) },
            { key: "20", label: "20D", align: "r", render: (r: J) => sp(r.d20) },
            { key: "rs", label: "RS 20D", align: "r", render: (r: J) => <>{sp(r.rs)} <span className="muted">#{r.rsRank ?? "—"}</span></> },
            { key: "t", label: "Trend", render: (r: J) => (r.na ? <Missing why="no bars" /> : <><Pill tone={r.ab20 ? "g" : "r"}>20</Pill> <Pill tone={r.ab50 ? "g" : "r"}>50</Pill></>) },
            { key: "b", label: "Breadth", align: "r", render: (r: J) => <>{<V v={pct(r.br, false, 0)} why="no member breadth for this ETF" />}{r.thin && <Pill tone="a">thin</Pill>}</> },
          ] as Column<J>[]} rows={data.rows} rowKey={(r: J) => r.sym} />
        </Panel>
      </Grid>
    </>
  );
}

// ------------------------------------------------------------------ D4e cross-asset + D6 calendar + D7 seasonality
export function CrossCalendar() {
  const x = useGet("/api/market/cross-asset");
  const [calDays, setCalDays] = useState("14");
  const [calAll, setCalAll] = useState<"key" | "all">("key");
  const c = useGet(`/api/market/calendar?days=${calDays}`);
  const [sym, setSym] = useState("SPX");
  const s = useGet(`/api/market/seasonality?sym=${sym}&lookback=20`);
  const [exp, setExp] = useState("");
  const rp = useGet(exp ? `/api/market/releases-past?expiry=${exp}` : null);
  const cn = x.data?.canary;
  const [right, setRight] = useState<"cal" | "season">("cal");
  const calRows = c.data?.result ? c.data.result.filter((r: J) => calAll === "all" || r.importance === 1 || r.source === "schedule") : null;
  const [cal, calPager] = usePaged(calRows, 12);
  return (
    <Grid cols="minmax(0, 0.8fr) minmax(0, 1.2fr)">
      <div style={{ display: "grid", gap: 12, minWidth: 0 }}>
        <Panel title="Cross-asset ratios · 90 sessions" info="Ratio vs its 20-day average: above = the first leg leading." right={<Fresh src="yahoo" label="Yahoo" />}>
          {x.data ? <Grid cols="1fr 1fr 1fr">{x.data.pairs.map((p: J) => (
            <div key={p.pair} className="card">
              <div><b>{p.pair}</b> <span className="note">{p.desc}</span> {p.na ? <Missing why="bars missing" /> : <Pill tone={p.above ? "g" : "r"}>{p.above ? "above" : "below"}</Pill>}</div>
              {!p.na && <Chart style={{ height: 70 }} option={{ ...lineOption(p.dates, [{ name: p.pair, data: p.vals, color: tok("--text") }, { name: "20D", data: p.sma, color: tok("--blue"), dash: true }], { digits: 4 }), legend: undefined, grid: { left: 4, right: 4, top: 4, bottom: 4 }, xAxis: { type: "category", data: p.dates, show: false }, yAxis: { type: "value", scale: true, show: false } }} />}
            </div>))}</Grid> : <Err e={x.err} />}
        </Panel>
        <Panel title="Canary · 13612W momentum" info="EEM and AGG momentum (12×1m + 4×3m + 2×6m + 12m). Both positive = full risk on." right={cn?.state ? <Pill tone={cn.state.startsWith("Full") ? "g" : cn.state.startsWith("100") ? "r" : "a"}>{cn.state}</Pill> : <Tag kind="heuristic" />}>
          {cn ? <><div className="tiles">{["EEM", "AGG", "IEF"].map((k) => <Tile key={k} label={k} value={num(cn[k], 3, true)} why="needs a year of bars" valueClass={signClass(cn[k])} />)}</div>
            <div className="note">Protection sleeve: {cn.sleeve ?? "—"}</div></> : <Err e={x.err} />}
        </Panel>
      </div>
      <Panel title={<ITabs items={[{ id: "cal", label: "Economic calendar" }, { id: "season", label: "Seasonality" }]} value={right} onChange={setRight} />}
        right={right === "cal"
          ? <span style={{ display: "inline-flex", gap: 6, alignItems: "center", flexWrap: "wrap", justifyContent: "flex-end" }}>{calPager}<SubTabs items={[{ id: "key", label: "High impact" }, { id: "all", label: "All" }]} value={calAll} onChange={setCalAll} /> <SubTabs items={[{ id: "7", label: "1 wk" }, { id: "14", label: "2 wks" }, { id: "45", label: "6 wks" }]} value={calDays} onChange={setCalDays} /></span>
          : <SubTabs items={["SPX", "NDX", "RUT", "DJI", "VIX"].map((id) => ({ id, label: id }))} value={sym} onChange={setSym} />}>
        {right === "cal" && <>
          <div style={{ display: "flex", gap: 6, alignItems: "center", marginBottom: 4, minWidth: 0 }}>
            <Info text="Forex Factory this week, TradingView after it, the official schedule where neither has the event (D6)." />
            <span className="note" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", minWidth: 0 }} title={c.data?.note || undefined}>{c.data?.note ?? ""}</span>
            <span style={{ marginLeft: "auto", display: "inline-flex", gap: 6, whiteSpace: "nowrap", flexShrink: 0 }}><Fresh src="forexfactory" label="FF" /> <Fresh src="tradingview_cal" label="TV" /> <Fresh src="fed_fomc" label="Fed" /></span>
          </div>
          <Table columns={[
            { key: "w", label: "When (ET · Melbourne)", render: (r: J) => <span className="num" style={{ whiteSpace: "nowrap" }}>{r.zones}</span> },
            { key: "t", label: "Event", render: (r: J) => <>{r.title} {r.kind && <Pill tone={r.importance ? "r" : "a"}>{r.kind}</Pill>}</> },
            { key: "f", label: "Forecast", align: "r", render: (r: J) => <V v={r.forecast} why="no forecast in the feed" /> },
            { key: "p", label: "Previous", align: "r", render: (r: J) => <V v={r.previous} why="no previous in the feed" /> },
            { key: "s", label: "Source", render: (r: J) => <span className="note">{r.source}</span> },
          ] as Column<J>[]} rows={cal} rowKey={(r: J) => r.date + r.title} missingWhy={c.err ?? "not loaded"} empty="No events in the window." />
          <div style={{ marginTop: 8, display: "flex", gap: 8, alignItems: "center" }}>
            <span className="note">Releases before expiry:</span>
            <input className="chip" type="date" value={exp} onChange={(e) => setExp(e.target.value)} aria-label="expiry date" />
            {rp.data && (rp.data.events == null ? <><Missing why="release dates unavailable (feed down or stale)" /> <span className="note">dates unavailable: not a clean window</span></>
              : <span className="note">{rp.data.events.length ? rp.data.events.map((e: J) => `${e.kind} ${day(e.date)}`).join(", ") : "none known"}{rp.data.beyond ? " · runs past the known release dates" : ""}</span>)}
          </div>
        </>}
        {right === "season" && (s.data && !s.data.error ? <>
          <div className="note">Average path of past years vs this year (D7). Descriptive statistics, not a signal.</div>
          <Chart style={{ height: 300 }} option={lineOption(seasonDays(s.data), [
            { name: `Average (${s.data.n_years}y)`, data: s.data.path.avg, color: tok("--blue") }, { name: "Median", data: s.data.path.median, color: tok("--dim"), dash: true },
            { name: String(s.data.cur), data: s.data.path.cur, color: tok("--text") }], { digits: 2 })} />
          <Table columns={[
            { key: "h", label: "Next", render: (r: J) => `${r.h} sessions` },
            { key: "m", label: "Mean", align: "r", render: (r: J) => sp(r.mean, 2) },
            { key: "u", label: "% up", align: "r", render: (r: J) => <span className="num">{pct(r.up, false, 0)}</span> },
            { key: "w", label: "Worst", align: "r", render: (r: J) => sp(r.worst) },
          ] as Column<J>[]} rows={s.data.forward} rowKey={(r: J) => String(r.h)} />
          <div className="note">{s.data.cycle_now} year · {s.data.unit} · history from {day(s.data.history_from, true)}</div>
        </> : <Err e={s.data?.error ?? s.err} />)}
      </Panel>
    </Grid>
  );
}

const seasonDays = (d: J): string[] => {
  const ticks: { i: number; label: string }[] = d.month_ticks ?? [];
  return d.path.avg.map((_: number, i: number) => { const t = [...ticks].reverse().find((x) => x.i <= i); return t ? `${t.label} d${i - t.i + 1}` : `d${i + 1}`; });
};

// ------------------------------------------------------------------ D4f accounts & watchlist
const KIND_TONE: Record<string, "g" | "r" | "n"> = { "1": "g", "2": "g", "-1": "r", "-2": "r", "0": "n" };
export function AccountsWatch() {
  const { data, err } = useGet("/api/market/watchlist");
  return (
    <Grid cols="1.6fr 1fr">
      <Panel title="Watchlist signals" info="STFS weekly setup + daily trigger, and Bollinger(20,2) + RSI(14) extremes (OD Pine ports)." right={<><Tag kind="heuristic" /> <Fresh src="yahoo" label="Yahoo" /></>}>
        <Table columns={[
          { key: "s", label: "Symbol", render: (r: J) => <b>{r.sym}</b> },
          { key: "c", label: "Close", align: "r", render: (r: J) => <V v={num(r.close, 2)} why={r.error ?? "no bars"} /> },
          { key: "k", label: "Weekly setup", render: (r: J) => (r.stfs ? <Pill tone={KIND_TONE[String(r.stfs.k)]}>{r.stfs.kind_label}</Pill> : <Missing why={r.error ?? "no bars"} />) },
          { key: "t", label: "Trigger", align: "r", render: (r: J) => (r.stfs?.active ? <>{num(r.stfs.trigger, 2)} {r.stfs.breaking ? <Pill tone="g">breaking</Pill> : r.stfs.near ? <Pill tone="a">near</Pill> : null}</> : <span className="muted">none armed</span>) },
          { key: "b", label: "BB + RSI", render: (r: J) => (r.bb ? <Pill tone="a">{r.bb} side</Pill> : <span className="muted">—</span>) },
          { key: "r", label: "RSI 14", align: "r", render: (r: J) => <V v={num(r.rsi, 0)} why="not enough bars" /> },
          { key: "x", label: "RS vs SPY 20d", align: "r", render: (r: J) => sp(r.rs) },
        ] as Column<J>[]} rows={data?.watch ?? null} rowKey={(r: J) => r.sym} missingWhy={err ?? "not loaded"} />
      </Panel>
      <Panel title="Accounts" info="Balances and fills per account come from Positions (C1).">
        <div className="tiles">
          <Tile label="Net liquidation" value={null} why={data?.accounts_note ?? "arrives with C1"} />
          <Tile label="Open positions" value={null} why={data?.accounts_note ?? "arrives with C1"} />
        </div>
        <div className="note">{data?.accounts_note ?? "Accounts arrive with C1 (Positions)."}</div>
      </Panel>
    </Grid>
  );
}

// ------------------------------------------------------------------ E4 expected moves (own sub-tab, also under Volatility)
export function ExpectedMovesPanel() {
  const { openDrawer } = useHub();
  const [bump, setBump] = useState(0);
  const em = useGet("/api/market/expected", bump);
  const [msg, setMsg] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const per = Math.max(6, Math.min(25, Math.floor((window.innerHeight - 360) / 31)));
  const all: J[] | null = em.data ? Object.entries(em.data.symbols).flatMap(([sym, v]: [string, J]) => (v.expiries?.length ? v.expiries.map((e: J) => ({ sym, e })) : [{ sym, error: v.error }])) : null;
  const pages = Math.max(1, Math.ceil((all?.length ?? 0) / per));
  const pg = Math.min(page, pages - 1);
  const post = (url: string, what: string) => {
    setMsg(`${what}… (a few minutes with every held ticker)`);
    postJSON<J>(url).then(() => { setMsg(null); setBump((x) => x + 1); }).catch((e) => setMsg(`${what} failed: ${e.message}`));
  };
  return (
    <Panel title="Expected moves" info="ATM straddle and IV per expiry for SPX, RUT and every held underlying (E4). 1σ = spot × IV × √(days/365)."
        right={<><Fresh src="tws" label="TWS" /> <button className="btn" onClick={() => post("/api/market/expected/refresh", "Fetching from TWS")}>Refresh from TWS</button></>}>
        <Table columns={[
          { key: "u", label: "Underlying", render: (r: J) => <b>{r.sym}</b> },
          { key: "e", label: "Expiry", render: (r: J) => (r.e ? <>{day(`${r.e.expiry.slice(0, 4)}-${r.e.expiry.slice(4, 6)}-${r.e.expiry.slice(6)}`)} {r.e.held && <Pill tone="b">held</Pill>}</> : <Missing why={r.error ?? "no expiries"} />) },
          { key: "d", label: "DTE", align: "r", render: (r: J) => <span className="num">{r.e?.dte ?? "—"}</span> },
          { key: "s", label: "Straddle", align: "r", render: (r: J) => <V v={num(r.e?.straddle, 2)} why="no two-sided quote" /> },
          { key: "i", label: "IV", align: "r", render: (r: J) => <V v={pct(r.e?.iv != null ? r.e.iv * 100 : null)} why="no IV" /> },
          { key: "1", label: "±1σ", align: "r", render: (r: J) => <V v={num(r.e?.sd, 0)} why="no IV" /> },
          { key: "2", label: "±2σ", align: "r", render: (r: J) => <V v={num(r.e?.sd2, 0)} why="no IV" /> },
        ] as Column<J>[]} rows={all ? all.slice(pg * per, (pg + 1) * per) : null}
          rowKey={(r: J) => r.sym + (r.e?.expiry ?? "")} empty="Not fetched yet: needs TWS (read-only)." onRowClick={(r: J) => r.e && openDrawer({ title: `${r.sym} expected move`, body: <EmDetail sym={r.sym} v={em.data.symbols[r.sym]} e={r.e} /> })} />
        {pages > 1 && <div style={{ display: "flex", gap: 6, alignItems: "center", marginTop: 6 }}>
          <button className="chip" disabled={pg === 0} onClick={() => setPage(pg - 1)}>‹</button>
          <span className="muted" style={{ fontSize: 12 }}>page {pg + 1} of {pages} · {all?.length} expiries</span>
          <button className="chip" disabled={pg >= pages - 1} onClick={() => setPage(pg + 1)}>›</button>
        </div>}
        {msg && <div className="note">{msg}</div>}
        <div className="note">{em.data?.ts ? `Fetched ${timeET(em.data.ts, true)}` : "Positions arrive with C1; SPX and RUT always shown."}</div>
      </Panel>
  );
}

const emDay = (x: string) => day(`${x.slice(0, 4)}-${x.slice(4, 6)}-${x.slice(6)}`);

/** One expiry's expected move: the price ranges at 1σ and 2σ, and the cone over every fetched expiry. */
function EmDetail({ sym, v, e }: { sym: string; v: J; e: J }) {
  const spot: number | null = v?.spot ?? null;
  const exps: J[] = (v?.expiries ?? []).filter((x: J) => x.sd != null);
  const lvl = (k: number) => (spot != null && e.sd != null ? spot + k * e.sd : null);
  const p = (k: number) => (spot ? pct((100 * k * e.sd) / spot, true, 1) : null);
  const cone = spot != null && exps.length > 1 ? lineOption(exps.map((x: J) => `${x.dte}d`), [
    { name: "+2σ", data: exps.map((x: J) => spot + x.sd2), color: tok("--dim"), dash: true },
    { name: "+1σ", data: exps.map((x: J) => spot + x.sd), color: tok("--green") },
    { name: "spot", data: exps.map(() => spot), color: tok("--amber"), dash: true },
    { name: "−1σ", data: exps.map((x: J) => spot - x.sd), color: tok("--red") },
    { name: "−2σ", data: exps.map((x: J) => spot - x.sd2), color: tok("--dim"), dash: true },
  ], { digits: 0 }) : null;
  return (
    <div style={{ display: "grid", gap: 10 }}>
      <div className="tiles compact" style={{ gridTemplateColumns: "repeat(2, minmax(0, 1fr))" }}>
        <Tile label="Spot" value={num(spot, 2)} why="no spot" sub={`${emDay(e.expiry)} · ${e.dte} DTE`} />
        <Tile label="ATM straddle" value={num(e.straddle, 2)} why="no two-sided quote" sub={`strike ${num(e.strike, 0)} · IV ${pct(e.iv != null ? e.iv * 100 : null) ?? "—"}`} />
        <Tile label="±1σ range (68%)" value={lvl(-1) != null ? `${num(lvl(-1), 0)} – ${num(lvl(1), 0)}` : null} why="no IV" sub={`±${num(e.sd, 0)} pts · ${p(1) ?? "—"}`} />
        <Tile label="±2σ range (95%)" value={lvl(-2) != null ? `${num(lvl(-2), 0)} – ${num(lvl(2), 0)}` : null} why="no IV" sub={`±${num(e.sd2, 0)} pts · ${p(2) ?? "—"}`} />
      </div>
      {cone ? <><h3 className="muted" style={{ fontSize: 12 }}>Expected-move cone, every fetched expiry</h3><Chart option={cone} style={{ height: 220 }} /></> : null}
      <p className="muted" style={{ fontSize: 12 }}>1σ = spot × IV × √(days ÷ 365), IV from the ATM options ({e.held ? "you hold this expiry" : "not held"}). The straddle alone prices about 0.8σ. Model: assumes a normal spread of returns.</p>
      {e.legs?.length ? <div style={{ fontSize: 12.5 }}>{e.legs.map((l: J, i: number) => <div key={i}>{l.qty > 0 ? "+" : ""}{l.qty} {num(l.strike, 0)}{l.right}</div>)}</div> : null}
    </div>
  );
}

export function ExpectedMoves() {
  return <ExpectedMovesPanel />;
}
