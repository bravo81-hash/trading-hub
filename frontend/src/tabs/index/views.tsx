// Index sub-tabs (C5): Today's pick (F8), A14 put BWB (F1 + F4 filters), F49 tent (F2), 130-day (F3), Calendars (F7 + H4).
import { useState } from "react";
import { Chart } from "../../ui/Chart";
import { Banner, Column, Missing, Panel, Pill, Table, Tag, Tile } from "../../ui/components";
import { money, num, pct, signClass } from "../../ui/fmt";
import { useHub } from "../../shell/context";
import { lineOption, ok, useGet, type J } from "../market/data";
import { Grid } from "../market/views";
import { SendToStage } from "./send";
import { Cand, type Conflict, Check, Curve, exp8, Filters, Flags, Legs, passCount } from "./common";

const acctQ = (a: string) => (a && a !== "All" ? `account=${encodeURIComponent(a)}` : "");
// No answer and no error yet = still loading (it can take a few seconds), never "no data".
const Why = ({ d, err }: { d: J | null; err: string | null }) => (
  !d && !err ? <p className="muted">Loading…</p>
    : <p className="muted"><Missing why={d?.why ?? err ?? "no data yet"} /> {d?.why ?? err ?? "No data yet."}</p>
);
const pc = (x: unknown, d = 1) => (ok(x) ? `${x.toFixed(d)}%` : null);

// ------------------------------------------------------------------ F8 today's pick
export function PickView() {
  const { account, openDrawer } = useHub();
  const [exitDays, setExit] = useState(14);
  const r = useGet(`/api/index/pick?exit_days=${exitDays}&${acctQ(account)}`);
  const d = r.data;
  if (!d || d.status !== "ok") return <Panel title="Today's pick"><Why d={d} err={r.err} /></Panel>;
  const cell = (sym: string, s: string) => d.cells.find((c: J) => c.sym === sym && c.structure === s);
  const picked = (c: J) => d.pick && d.pick.sym === c.sym && d.pick.structure === c.structure;
  return (
    <>
      <div className="tiles">
        <Tile label="Pick" value={d.pick ? `${d.pick.sym} ${d.pick.structure === "bwb" ? "put BWB" : "put calendar"}` : null} why="no candidate on the chain"
          sub={d.pick && !d.pick.checks_ok ? "best partial: not every rule check passes" : "every rule check passes"} />
        <Tile label="VIX / VIX3M" value={num(d.ivts, 3)} why="no VIX3M" sub="calendars need < 0.90" />
        <Tile label="VIX9D / VIX" value={num(d.front, 3)} why="no VIX9D" />
        <Tile label="Exit horizon" value={`${exitDays} days`} sub={<select value={exitDays} onChange={(e) => setExit(+e.target.value)}>{[7, 10, 14, 21].map((x) => <option key={x}>{x}</option>)}</select>} />
      </div>
      {d.journal?.status !== "ok" && <Banner tone="a" title="Your own record is not loaded">{d.journal?.why ?? "No ONE report: the A14 and calendar record checks read as unknown."}</Banner>}
      <Grid cols="1fr 1fr">
        {["SPX", "RUT"].flatMap((sym) => ["bwb", "calendar"].map((s) => {
          const c = cell(sym, s);
          const b = c?.best;
          return (
            <Panel key={sym + s} title={<>{sym} · {s === "bwb" ? "A14 put BWB" : "Put calendar"} {c?.rank && <span className="muted">#{c.rank}</span>} {picked(c) && <Pill tone="g">pick</Pill>}</>}
              right={<Tag kind="model" />}>
              {b ? <>
                <div style={{ display: "flex", justifyContent: "space-between", cursor: "pointer" }} onClick={() => openDrawer({ title: b.label, sub: "model at the exit horizon", body: <CandDetail c={b} /> })}>
                  <b>{b.label}</b><span><Flags c={b} /></span>
                </div>
                <div className="muted" style={{ fontSize: 12, margin: "4px 0 6px" }}>
                  edge {pc(b.exp_day, 2) ?? "—"}/day held · P(profit) {pct(b.pop_h * 100, false, 0)} · risk {money(b.risk)} · θ {num(b.theta, 1)}
                </div>
              </> : <p className="muted"><Missing why="nothing on the chain" /> No candidate on the fetched chain.</p>}
              {c?.checks.map((x: J, i: number) => <Check key={i} ok={x.ok}>{x.text}</Check>)}
              {c?.alts?.length > 0 && <div className="muted" style={{ fontSize: 11.5, marginTop: 6 }}>Next: {c.alts.map((a: J) => `${a.label} (${pc(a.exp_day, 2) ?? "—"}/day)`).join(" · ")}</div>}
            </Panel>
          );
        }))}
      </Grid>
    </>
  );
}

function CandDetail({ c }: { c: Cand }) {
  return (
    <div style={{ fontSize: 12.5 }}>
      <Flags c={c} />
      {(c.conflicts ?? []).map((x: Conflict, i: number) => <p key={i} className={x.blocking ? "dn" : "muted"}>{x.text}</p>)}
      {c.smsf && <p className="muted">{c.smsf.note}</p>}
      <Legs legs={c.legs ?? []} />
      {c.filters && <><h3 style={{ marginTop: 10 }}>FLY filters <Tag kind="heuristic" /></h3><Filters f={c.filters} /></>}
    </div>
  );
}

// ------------------------------------------------------------------ F1 + F4 A14 scanner
export function A14View() {
  const { account, openDrawer } = useHub();
  const [sym, setSym] = useState<"SPX" | "RUT">("SPX");
  const [sort, setSort] = useState("hist_day");
  const [exitDays, setExit] = useState<string>("auto");
  const q = `symbol=${sym}&sort=${sort}${exitDays === "auto" ? "" : `&exit_days=${exitDays}`}&${acctQ(account)}`;
  const r = useGet(`/api/index/a14?${q}`);
  const nx = useGet(`/api/index/a14/next?${acctQ(account)}`);
  const d = r.data;
  const open = (c: Cand) => openDrawer({ title: `${c.sym} ${c.upper}/${c.short}/${c.lower} ${exp8(c.expiry)}`, sub: `${c.dte} DTE · exit in ${c.h} days (model)`, body: <A14Detail c={c} /> });
  const cols: Column<Cand>[] = [
    { key: "k", label: "Upper / short / lower", render: (c) => <b>{c.upper}/{c.short}/{c.lower}</b> },
    { key: "e", label: "Expiry", render: (c) => <>{exp8(c.expiry)} <span className="muted">{c.dte}d</span>{c.rule && <> <Pill tone="b">rule</Pill></>}</> },
    { key: "cr", label: "Credit", align: "r", render: (c) => <span className={signClass(c.credit)}>{num(c.credit, 2, true)}</span> },
    { key: "rk", label: "Risk", align: "r", render: (c) => money(c.risk) },
    { key: "hd", label: "Since 2009 /day", align: "r", title: "Replay of this shape since 2009 in today's VIX/VIX3M band (model), % of risk per day held", render: (c) => pc(c.hist_day, 2) ?? <Missing why="backtest data not loaded" /> },
    { key: "ed", label: "Model /day", align: "r", render: (c) => pc(c.exp_day, 2) },
    { key: "pp", label: "P(profit)", align: "r", render: (c) => pct(c.pop_h * 100, false, 0) },
    { key: "th", label: "θ / risk", align: "r", render: (c) => pc(c.theta_risk, 2) },
    { key: "st", label: "Stress", align: "r", title: "index −5% and IV +5 pts at the exit", render: (c) => <span className={signClass(c.stress_h)}>{money(c.stress_h)}</span> },
    { key: "fl", label: "FLY filters", align: "r", render: (c) => { const p = passCount(c.filters); return <span title="FLY's filters (heuristic)">{p.pass}/{p.n}{p.unknown ? "?" : ""}</span>; } },
    { key: "fg", label: "", render: (c) => <Flags c={c} /> },
  ];
  return (
    <>
      <Panel title="The rule's next id" info="What the A14 rule page opens today per ticker: the Friday nearest 49 DTE, the desk's shape in model sd units, tilted with the 20-day trend." right={<Tag kind="model" />}>
        {nx.data?.status === "ok" ? <Grid cols="1fr 1fr">{["SPX", "RUT"].map((s) => {
          const n = nx.data.next[s];
          return <div key={s}>{n ? <>
            <b>{s} {n.upper}/{n.short}/{n.lower} {exp8(n.expiry)}</b> <span className="muted">{n.dte}d · credit {num(n.credit, 2, true)} · risk {money(n.risk)} · tilt {num(n.tilt, 1, true)} sd</span> <Flags c={n} />
            <div className="muted" style={{ fontSize: 12 }}>Lots: {nx.data.nav_missing ? <><Missing why="no USD NAV from the risk cycle" /> NAV missing</> : Object.entries(n.lots).map(([k, v]) => `${k} ${v}`).join(" · ")}</div>
          </> : <span className="muted"><Missing why="no chain or no Friday in 42-56 DTE" /> {s}: nothing to open on this chain.</span>}</div>;
        })}</Grid> : <Why d={nx.data} err={nx.err} />}
        {nx.data && <p className="muted" style={{ fontSize: 12 }}>Entry day today: {nx.data.entry_day ? "yes" : "no"} · next {nx.data.entry_next}</p>}
      </Panel>
      <Panel title="A14 scanner" info="Every put BWB on the fetched chain in the rule's DTE window, priced on each expiry's own smile (model). FLY's filters and skew test on each row (heuristic)."
        right={<span style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <select value={sym} onChange={(e) => setSym(e.target.value as "SPX" | "RUT")}><option>SPX</option><option>RUT</option></select>
          <select value={exitDays} onChange={(e) => setExit(e.target.value)} title="days to the modelled exit">{["auto", "7", "10", "14", "21"].map((x) => <option key={x}>{x}</option>)}</select>
          <select value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="hist_day">since 2009 /day</option><option value="exp_day">model /day</option><option value="theta_risk">θ / risk</option><option value="pop_h">P(profit)</option>
          </select><Tag kind="model" /></span>}>
        {d?.status === "ok" ? <>
          {d.hist?.error && <Banner tone="a" title="No replay since 2009">{d.hist.error}</Banner>}
          {d.hist?.band && <p className="muted" style={{ fontSize: 12 }}>Replay band today: {d.hist.label} · {d.hist.rule}</p>}
          <p className="muted" style={{ fontSize: 12 }}>{d.positions?.summary}</p>
          <Table columns={cols} rows={d.candidates} rowKey={(c) => `${c.expiry}-${c.upper}-${c.short}-${c.lower}`} onRowClick={open} />
        </> : <Why d={d} err={r.err} />}
      </Panel>
    </>
  );
}

function A14Detail({ c }: { c: Cand }) {
  const { account } = useHub();
  const cv = useGet(`/api/index/a14/curve?symbol=${c.sym}&expiry=${c.expiry}&upper=${c.upper}&short=${c.short}&lower=${c.lower}&exit_days=${c.h}`);
  const v = cv.data;
  return (
    <>
      {v && !v.error ? <Curve x={v.S} spot={v.spot} strikes={v.strikes} series={[
        { name: "today", data: v.now }, { name: `exit (+${v.h}d)`, data: v.exit }, { name: "exit, IV +5", data: v.stress, dash: true }, { name: "expiry", data: v.expiry, dash: true },
      ]} /> : <p className="muted"><Missing why={v?.error ?? cv.err ?? "loading"} /> {v?.error ?? "Loading…"}</p>}
      <div className="muted" style={{ fontSize: 12 }}>
        Max profit {money(c.max_profit)} · risk {money(c.risk)} · Δ {num(c.delta, 2)} · θ {num(c.theta, 2)} · ν {num(c.vega, 2)} · tent {pc(c.tent_lo)} to {c.tent_hi == null ? "no upside loss" : pc(c.tent_hi)}
      </div>
      {ok(c.hist_day) && <div className="muted" style={{ fontSize: 12 }}>Since 2009 ({c.hist_basis === "band" ? "today's band" : "all entries"}): {pc(c.hist_avg)} avg, {pct(c.hist_win * 100, false, 0)} winners, {num(c.hist_days, 0)} days held, 5th pct {pc(c.hist_p5)}</div>}
      <CandDetail c={c} />
      {!c.blocked && c.smsf?.status !== "Blocked" && <SendToStage combos={[{ name: `${c.sym} put BWB`, legs: c.legs ?? [] }]} symbol={c.sym} account={account} strategy="a14" name={`A14 ${c.sym} ${c.upper}/${c.short}/${c.lower} ${exp8(c.expiry)}`} />}
    </>
  );
}

// ------------------------------------------------------------------ F2 F49 tent
export function F49View() {
  const { account, openDrawer } = useHub();
  const r = useGet(`/api/index/f49?${acctQ(account)}`);
  const d = r.data;
  if (!d || d.status !== "ok") return <Panel title="F49 tent"><Why d={d} err={r.err} /></Panel>;
  const cols: Column<Cand>[] = [
    { key: "x", label: "Shorts", render: (c) => <>{c.x} straddle{c.rule && <> <Pill tone="b">rule</Pill></>}</> },
    { key: "k", label: "Upper / short / lower", render: (c) => <b>{c.upper}/{c.short}/{c.lower}</b> },
    { key: "b", label: "Below spot", align: "r", render: (c) => pc(c.below_pct, 2) },
    { key: "cr", label: "Credit (mid / natural)", align: "r", render: (c) => <>{num(c.credit, 2, true)} / {num(c.credit_nat, 2, true) ?? "—"}{!c.quoted && <> <Pill tone="a">model</Pill></>}</> },
    { key: "rk", label: "Risk", align: "r", render: (c) => money(c.risk) },
    { key: "l", label: "Lots (size / full)", align: "r", render: (c) => <>{c.lots ?? <Missing why="no readiness size or NAV" />} / {c.lots_full ?? "—"}</> },
    { key: "f", label: "", render: (c) => <Flags c={c} /> },
  ];
  return (
    <>
      <Banner tone="n" title="F49 card (heuristic)">Target +{d.card.target}%, out on a close below the shorts or at {d.card.time_dte} DTE, never adjusted, Friday entries, cap {d.card.cap} ids a ticker. {d.card.basis}.</Banner>
      <Grid cols="1fr 1fr">
        {["SPX", "RUT"].map((s) => {
          const v = d.scan[s] ?? {};
          return (
            <Panel key={s} title={`${s} F49`} right={<Tag kind="heuristic" />}>
              {v.note && <p className="muted">{v.note}</p>}
              {v.cands && <>
                <p className="muted" style={{ fontSize: 12 }}>{exp8(v.expiry)} · {v.dte}d · straddle {num(v.straddle, 2)} ({pc(v.em_pct, 2)}) · size {v.size ?? "unknown"}</p>
                <Table columns={cols} rows={v.cands} rowKey={(c) => String(c.x)} onRowClick={(c) => openDrawer({ title: `${s} F49 ${c.upper}/${c.short}/${c.lower}`, body: <>
                  <Curve x={c.curve.xs} strikes={[c.upper, c.short, c.lower]} series={[{ name: "today", data: c.curve.now }, { name: `${d.card.time_dte} DTE`, data: c.curve.d14 }, { name: "expiry", data: c.curve.exp, dash: true }]} />
                  <p className="muted" style={{ fontSize: 12 }}>At the shorts: now {money(c.at_shorts.now)} · in 2 weeks {money(c.at_shorts.wk2)} (IV +5: {money(c.at_shorts.wk2_iv5)}) · at {d.card.time_dte} DTE {money(c.at_shorts.d14)} · target {money(c.target_usd)}</p>
                  <CandDetail c={c} /></> })} />
              </>}
            </Panel>
          );
        })}
      </Grid>
    </>
  );
}

// ------------------------------------------------------------------ F3 130-day
export function LongView() {
  const r = useGet("/api/index/longdated");
  const d = r.data;
  if (!d || d.status !== "ok") return <Panel title="130-day structure"><Why d={d} err={r.err} /></Panel>;
  const B = d.build;
  const H = d.history ?? [];
  return (
    <>
      <div className="tiles">
        <Tile label="Cost" value={money(B.cost)} sub={`fly ${money(B.cost_fly)} · calendar ${money(B.cost_cal)}`} />
        <Tile label="θ / day" value={money(B.theta)} sub={pc(B.theta_pct, 3) ?? undefined} />
        <Tile label="Expiry gap (back − front IV)" value={B.gap == null ? null : `${num(B.gap, 2)} pts`} why="back month estimated from the front" sub={d.own?.gap?.pct != null ? `${d.own.gap.pct} pct of ${d.own.gap.n} days` : undefined} />
        <Tile label="Put skew" value={`${num(B.skew, 2)} pts`} sub={d.own?.skew?.pct != null ? `${d.own.skew.pct} pct of ${d.own.skew.n} days` : undefined} />
        <Tile label="Δ" value={num(B.delta, 2)} sub="the back call sets this near 0" />
      </div>
      <Grid cols="1.3fr 1fr">
        <Panel title={`Today's structure · front ${exp8(d.front)} (${B.front_dte}d) · back ${exp8(d.back)}`} right={<Tag kind="model" />}
          info="Put fly 40Δ/30Δ×2/equal width + short 30Δ call, long call next monthly at the zero-delta strike. Priced on the recorded surface (model prices, not quotes).">
          <Curve x={B.curve.xs} spot={B.spot_ref} series={[{ name: "today", data: B.curve.now }, { name: "+30d", data: B.curve.d30 }, { name: "+60d", data: B.curve.d60 }, { name: "front expiry", data: B.curve.exp, dash: true }]} />
          <Legs legs={B.legs.map((l: J) => ({ qty: l.q, strike: l.strike, right: l.right, note: l.back ? "back" : "front", iv: l.iv, delta: l.delta }))} />
          <p className="muted" style={{ fontSize: 12 }}>Down 5% with IV +5: {money(B.scen.down5)} · up 5% in 30 days, IV −3: {money(B.scen.up5_30)} · flat 30 days: {money(B.scen.flat30)} · skew +1 pt: {money(B.skew_tilt1)}</p>
        </Panel>
        <Panel title="History on recorded surfaces" right={<Tag kind="model" />}>
          {H.length > 1 ? <Chart style={{ height: 200 }} option={lineOption(H.map((h: J) => h.date), [{ name: "cost", data: H.map((h: J) => h.cost) }])} />
            : <p className="muted">One recorded day so far: the history builds as the surface is recorded each session.</p>}
          {Object.entries(d.standins ?? {}).map(([k, s]: [string, J]) => <p key={k} className="muted" style={{ fontSize: 12 }}>
            {k === "slope" ? "VIX6M − VIX3M" : "SKEW index"}: {num(s.now, 2)} ({s.pct} pct since {s.since}); after low-third days it changed {num(s.after.low.chg, 2, true)} over {d.defs.ahead} sessions</p>)}
        </Panel>
      </Grid>
    </>
  );
}

// ------------------------------------------------------------------ F7 + H4 calendars
export function CalendarView() {
  const { account, openDrawer } = useHub();
  const [sym, setSym] = useState<"SPX" | "RUT">("SPX");
  const r = useGet(`/api/index/calendars?symbol=${sym}&${acctQ(account)}`);
  const d = r.data;
  const cols: Column<J>[] = [
    { key: "p", label: "Front / back", render: (p) => <b>{exp8(p.front)} → {exp8(p.back)}</b> },
    { key: "d", label: "DTE", render: (p) => `${p.fdte} / ${p.bdte}` },
    { key: "c", label: "Contango", align: "r", render: (p) => <span className={signClass(p.contango)}>{num(p.contango, 2, true)}</span> },
    { key: "z", label: "z", align: "r", title: "vs CBOE matched history (SPX) or your recorded days", render: (p) => p.z == null ? <Missing why="too little history" /> : <>{num(p.z, 2, true)}{p.z_prov && <span className="muted"> ᶜ</span>}</> },
    { key: "f", label: "Fwd vol", align: "r", render: (p) => num(p.fwd_vol, 2) },
    { key: "fr", label: "Fwd − RV20", align: "r", render: (p) => num(p.fwd_vs_rv, 2, true) },
    { key: "db", label: "Debit", align: "r", render: (p) => p.debit == null ? <span className="muted">model</span> : num(p.debit, 2) },
    { key: "ev", label: "Releases before front", render: (p) => p.events == null ? <Missing why="release calendar unavailable" /> : p.events.map((e: J) => e.kind).join(", ") || (p.beyond ? "past known dates" : "none") },
  ];
  return (
    <>
      <Panel title="Strategy gates" info="TimeEdge / Triple Calendar (SPX) and TimeZone (RUT) card rules plus the backtest filters. A grey dot is an input that can't be read: never a pass."
        right={<span style={{ display: "flex", gap: 6 }}><select value={sym} onChange={(e) => setSym(e.target.value as "SPX" | "RUT")}><option>SPX</option><option>RUT</option></select><Tag kind="validated" /><Tag kind="heuristic" /></span>}>
        {d?.status === "ok" ? <Grid cols="1fr 1fr">{d.gates.map((g: J) => (
          <div key={g.name}><b>{g.name}</b> <Pill tone={g.pass === true ? "g" : g.pass === false ? "r" : "n"}>{g.pass === true ? "pass" : g.pass === false ? "fail" : "unknown"}</Pill>
            <div className="muted" style={{ fontSize: 11.5 }}>{g.rule}</div>
            {g.checks.map((c: J, i: number) => <Check key={i} ok={c.ok} value={c.value}>{c.label}</Check>)}</div>
        ))}</Grid> : <Why d={d} err={r.err} />}
        {d?.smsf_note && <p className="muted" style={{ fontSize: 12 }}>{d.smsf_note}</p>}
      </Panel>
      {d?.status === "ok" && <Panel title={`${sym} calendar pairs · ${d.date}`} info="Every front/back pair on the latest recorded surface (15:40 ET). Click a pair for its risk graph." right={<Tag kind="model" />}>
        <Table columns={cols} rows={d.pairs} rowKey={(p) => p.front + p.back} onRowClick={(p) => openDrawer({ title: `${sym} ${exp8(p.front)} → ${exp8(p.back)}`, sub: "ATM put calendar (model)", body: <CalDetail sym={sym} p={p} /> })} />
      </Panel>}
    </>
  );
}

function CalDetail({ sym, p }: { sym: string; p: J }) {
  const r = useGet(`/api/index/calendars/curve?symbol=${sym}&front=${p.front}&back=${p.back}`);
  const v = r.data;
  if (!v || v.error) return <p className="muted"><Missing why={v?.error ?? r.err ?? "loading"} /> {v?.error ?? "Loading…"}</p>;
  return (
    <>
      <Curve x={v.S} spot={v.spot} strikes={[v.strike]} series={[{ name: "tomorrow", data: v.tomorrow }, { name: `+${v.half}d`, data: v.mid }, { name: "front expiry", data: v.front_exp, dash: true }, { name: "tomorrow, IV −2", data: v.tomorrow_ivdown, dash: true }]} />
      <p className="muted" style={{ fontSize: 12 }}>{v.strike}P · debit {num(v.debit, 2)}{v.modelled && " (modelled: no shared strike recorded)"} · IV {num(v.iv_front * 100, 1)} / {num(v.iv_back * 100, 1)}</p>
      {v.stops.map((s: J) => <p key={s.pct} className="muted" style={{ fontSize: 12 }}>Stop {pct(s.pct * 100, false, 0)} ({money(s.level)}) overnight at {s.down == null ? "—" : `${s.down}%`} / {s.up == null ? "—" : `+${s.up}%`}</p>)}
    </>
  );
}
