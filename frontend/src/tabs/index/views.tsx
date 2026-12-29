// Index views (C5): Today's pick (F8), A14 put BWB (F1 + F4 filters), F49 tent (F2), the 130-day card (F3, shown in FLY's
// fly + call diagonal view), Calendars (F7 + H4).
import { useState } from "react";
import { Chart } from "../../ui/Chart";
import { Banner, Column, Dot, Missing, Panel, Pill, Table, Tag, Tile } from "../../ui/components";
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
  if (!d || d.status !== "ok") return <Panel title="Rule checks"><Why d={d} err={r.err} /></Panel>;
  const cell = (sym: string, s: string) => d.cells.find((c: J) => c.sym === sym && c.structure === s);
  // 11 Dec 2026 (Bhavik chose "fold into the one verdict"): this view's own pick is gone. The verdict is the shared one
  // (Session, Index Trades, the header); the rule model's #1 is a labelled detail, never a second pick.
  const mp = d.model_pick;
  const modelTop = (c: J) => mp && c && mp.sym === c.sym && mp.structure === c.structure;
  const cardOf = (sym: string, s: string) => (d.cards ?? []).find((k: J) => k.id === (s === "bwb" ? `a14-${sym}` : "cal"));
  const V = d.vol ?? {};
  return (
    <>
      <div className="tiles compact">
        <Tile label="Today (shared verdict)" value={d.verdict?.label ?? null} why="decision not built yet"
          valueClass={({ g: "up", r: "dn", a: "wa" } as Record<string, string>)[d.verdict?.tone ?? ""]}
          sub={<span title={d.verdict?.why}>same as Today and All trades</span>} />
        <Tile label="VIX / VIX3M" value={num(V.term ?? d.ivts, 3)} why="no VIX3M" sub={`A14 needs < 0.90 · ${V.src === "live" ? V.said ?? "live" : V.asof ? `close ${V.asof}` : "last close"}`} />
        <Tile label="VIX9D / VIX" value={num(V.front ?? d.front, 3)} why="no VIX9D" />
        <Tile label="Exit horizon" value={`${exitDays} days`} sub={<select value={exitDays} onChange={(e) => setExit(+e.target.value)}>{[7, 10, 14, 21].map((x) => <option key={x}>{x}</option>)}</select>} />
      </div>
      {d.journal?.status !== "ok" && <Banner tone="a" title="Your own record is not loaded">{d.journal?.why ?? "No ONE report: the A14 and calendar record checks read as unknown."}</Banner>}
      <Grid cols="1fr 1fr">
        {["SPX", "RUT"].flatMap((sym) => ["bwb", "calendar"].filter((s) => cell(sym, s)).map((s) => {
          const c = cell(sym, s);
          const b = c?.best;
          return (
            <Panel key={sym + s} title={<>{sym} · {s === "bwb" ? "A14 put BWB" : "Put calendar"} {c?.rank && <span className="muted">#{c.rank}</span>} {modelTop(c) && <Pill tone="n">model #1 (detail)</Pill>}
              {(() => { const k = cardOf(sym, s); return k ? <Pill tone={k.state === "pass" ? "g" : k.state === "fail" ? "r" : k.state === "watch" ? "n" : "a"}>{`verdict: ${k.state}${k.size ? ` · ${String(k.size).toLowerCase()}` : ""}`}</Pill> : null; })()}</>}
              right={<Tag kind="model" />}>
              {(() => { const k = cardOf(sym, s); return k?.what ? <div className="muted" style={{ fontSize: 11.5, marginBottom: 4 }}
                title="The day's verdict uses the Index board's card for this strategy (same as Today and All trades). This rule model ranks shapes its own way; its best is shown below as detail.">
                Verdict trade: <b>{k.what}</b> · below: this rule model's own ranking (detail)</div> : null; })()}
              {b ? <>
                <div style={{ display: "flex", justifyContent: "space-between", cursor: "pointer" }} onClick={() => openDrawer({ wide: true, title: b.label, sub: "model at the exit horizon", body: <CandDetail c={b} /> })}>
                  <b>{b.label}</b><span><Flags c={b} /></span>
                </div>
                <div className="muted" style={{ fontSize: 12, margin: "4px 0 6px" }}>
                  edge {pc(b.exp_day, 2) ?? "—"}/day held · P(profit) {pct(b.pop_h * 100, false, 0)} · risk {money(b.risk)} · θ {num(b.theta, 1)}
                </div>
              </> : <p className="muted"><Missing why="nothing on the chain" /> No candidate on the fetched chain.</p>}
              {c?.checks.map((x: J, i: number) => <Check key={i} ok={x.ok}>{x.text}</Check>)}
              {c?.alts?.length > 0 && (() => { const x = c.alts.map((a: J) => `${a.label} (${pc(a.exp_day, 2) ?? "—"}/day)`).join(" · "); return <div className="muted clip1" title={x} style={{ fontSize: 11.5, marginTop: 6 }}>Next: {x}</div>; })()}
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
  const open = (c: Cand) => openDrawer({ wide: true, title: `${c.sym} ${c.upper}/${c.short}/${c.lower} ${exp8(c.expiry)}`, sub: `${c.dte} DTE · exit in ${c.h} days (model)`, body: <A14Detail c={c} /> });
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
      <Panel title="A14: best five" info="The best five put BWBs on the fetched chain in the rule's DTE window, priced on each expiry's own smile (model). FLY's filters and skew test on each row (heuristic)."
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
          <Table columns={cols} rows={d.candidates.slice(0, 5)} rowKey={(c) => `${c.expiry}-${c.upper}-${c.short}-${c.lower}`} onRowClick={open} />
          {d.candidates.length > 5 && <p className="muted" style={{ fontSize: 12 }}>Best 5 of {d.candidates.length} by the sort above; Trades ranks them all on one score.</p>}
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
      {!c.blocked && c.smsf?.status !== "Blocked" && <SendToStage combos={[{ name: `${c.sym} put BWB`, legs: c.legs ?? [] }]} symbol={c.sym} account={account} strategy="a14" name={`A14 ${c.sym} ${c.upper}/${c.short}/${c.lower} ${exp8(c.expiry)}`} maxLoss={c.risk ?? null} />}
    </>
  );
}

// ------------------------------------------------------------------ F2 F49 tent
// 5 Dec: per ticker a verdict (open the rule's tent and how many lots, or stand aside and why), the rule's strikes and
// the two other straddle multiples as alternatives. Click any of them for the risk graph.
export function F49View() {
  const { account, openDrawer } = useHub();
  const r = useGet(`/api/index/f49?${acctQ(account)}`);
  const d = r.data;
  if (!d || d.status !== "ok") return <Panel title="F49 tent"><Why d={d} err={r.err} /></Panel>;
  const open = (s: string, c: Cand) => openDrawer({ wide: true, title: `${s} F49 ${c.upper}/${c.short}/${c.lower}`, sub: `${exp8(c.expiry)} · ${c.x} straddle`, body: <>
    <Curve x={c.curve.xs} strikes={[c.upper, c.short, c.lower]} series={[{ name: "today", data: c.curve.now }, { name: `${d.card.time_dte} DTE`, data: c.curve.d14 }, { name: "expiry", data: c.curve.exp, dash: true }]} />
    <p className="muted" style={{ fontSize: 12 }}>At the shorts: now {money(c.at_shorts.now)} · in 2 weeks {money(c.at_shorts.wk2)} (IV +5: {money(c.at_shorts.wk2_iv5)}) · at {d.card.time_dte} DTE {money(c.at_shorts.d14)} · target {money(c.target_usd)}</p>
    <CandDetail c={c} /></> });
  const row = (s: string, c: Cand, main: boolean) => (
    <button key={c.x} className="chip" onClick={() => open(s, c)} title={`credit mid ${num(c.credit, 2, true)} / natural ${num(c.credit_nat, 2, true) ?? "—"}${c.quoted ? "" : " (model)"} · shorts ${pc(c.below_pct, 2)} from spot`}
      style={{ justifyContent: "flex-start", borderRadius: 8, padding: main ? "6px 8px" : "3px 8px", fontSize: main ? 13 : 12 }}>
      <b style={{ fontWeight: main ? 700 : 500 }}>{c.upper}/{c.short}/{c.lower}</b><span className="muted">{c.x} straddle</span>
      <span className="muted" style={{ marginLeft: "auto" }}>credit {num(c.credit, 2, true)} · risk {money(c.risk)} <Flags c={c} /></span>
    </button>
  );
  return (
    <Grid cols="1fr 1fr">
      {["SPX", "RUT"].map((s) => {
        const v = d.scan[s] ?? {};
        const cands: Cand[] = v.cands ?? [];
        const rule = cands.find((c) => c.rule) ?? cands[0];
        const lots = rule?.lots;
        const go = rule && !rule.blocked && typeof lots === "number" && lots > 0;
        return (
          <Panel key={s} title={`${s} F49`} right={<span title={`Target +${d.card.target}%, out on a close below the shorts or at ${d.card.time_dte} DTE, never adjusted, Friday entries, cap ${d.card.cap} ids a ticker. ${d.card.basis}.`}><Tag kind="heuristic" /></span>}>
            {!rule ? <p className="muted"><Missing why={v.note ?? "no chain"} /> {v.note ?? "Nothing on the chain."}</p> : <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <div style={{ fontSize: 15, fontWeight: 600 }} className={go ? "up" : lots == null && !rule.blocked ? "muted" : "dn"}>
                {go ? `Open ${lots} lot${lots > 1 ? "s" : ""}` : rule.blocked ? "Blocked by an open position"
                  : lots == null ? "Size unknown: no readiness size or NAV" : "Stand aside today"}</div>
              <div className="muted" style={{ fontSize: 12 }}>{exp8(v.expiry)} · {v.dte} DTE · straddle {num(v.straddle, 2)} ({pc(v.em_pct, 2)}) · readiness size {v.size ?? "unknown"} · full size {rule.lots_full ?? "—"} lots</div>
              {row(s, rule, true)}
              <div className="muted" style={{ fontSize: 11 }}>Alternatives</div>
              {cands.filter((c) => c !== rule).map((c) => row(s, c, false))}
            </div>}
          </Panel>
        );
      })}
    </Grid>
  );
}

// ------------------------------------------------------------------ F3 130-day
// 5 Dec: the 130-day build is the long-tenor member of the fly + call diagonal family, so it sits inside FLY's
// "Fly + call diagonal" view as one card; its graph and history open in the drawer.
export function LongCard() {
  const { openDrawer } = useHub();
  const r = useGet("/api/index/longdated");
  const d = r.data;
  if (!d || d.status !== "ok") return <Panel title="130-day version"><Why d={d} err={r.err} /></Panel>;
  const B = d.build;
  const open = () => openDrawer({ wide: true, title: `130-day fly + call diagonal · front ${exp8(d.front)} · back ${exp8(d.back)}`, sub: "recorded surface (model prices, not quotes)", body: <LongDetail d={d} /> });
  return (
    <Panel title="130-day version" right={<Tag kind="model" />} info="Put fly 40Δ/30Δ×2/equal width + short 30Δ call, long call next monthly at the zero-delta strike, ~130 DTE. Same family as the fly + call diagonal above, at the long tenor. Priced on the recorded surface (model prices, not quotes).">
      <div className="chip" role="button" onClick={open} style={{ cursor: "pointer", justifyContent: "flex-start", borderRadius: 8, padding: "2px 8px" }}>
        <b>{exp8(d.front)} ({B.front_dte}d) / {exp8(d.back)}</b><span className="muted" style={{ marginLeft: "auto" }}>open risk graph ›</span></div>
      <div className="tiles compact" style={{ gridTemplateColumns: "repeat(3, minmax(0, 1fr))", marginTop: 5 }}>
        <Tile label="Cost" value={money(B.cost)} sub={`fly ${money(B.cost_fly)} · cal ${money(B.cost_cal)}`} />
        <Tile label="θ / day" value={money(B.theta)} sub={pc(B.theta_pct, 3) ?? undefined} />
        <Tile label="Δ" value={num(B.delta, 2)} sub="back call sets this near 0" />
        <Tile label="Expiry gap" value={B.gap == null ? null : `${num(B.gap, 2)} pts`} why="back month estimated from the front" sub={d.own?.gap?.pct != null ? `${d.own.gap.pct} pct of ${d.own.gap.n} days` : undefined} />
        <Tile label="Put skew" value={`${num(B.skew, 2)} pts`} sub={d.own?.skew?.pct != null ? `${d.own.skew.pct} pct of ${d.own.skew.n} days` : undefined} />
        <Tile label="Down 5%, IV +5" value={money(B.scen.down5)} sub={`flat 30d ${money(B.scen.flat30)}`} />
      </div>
    </Panel>
  );
}

function LongDetail({ d }: { d: J }) {
  const B = d.build;
  const H: J[] = d.history ?? [];
  return (
    <>
      <Curve x={B.curve.xs} spot={B.spot_ref} series={[{ name: "today", data: B.curve.now }, { name: "+30d", data: B.curve.d30 }, { name: "+60d", data: B.curve.d60 }, { name: "front expiry", data: B.curve.exp, dash: true }]} />
      <Legs legs={B.legs.map((l: J) => ({ qty: l.q, strike: l.strike, right: l.right, note: l.back ? "back" : "front", iv: l.iv, delta: l.delta }))} />
      <p className="muted" style={{ fontSize: 12 }}>Up 5% in 30 days, IV −3: {money(B.scen.up5_30)} · skew +1 pt: {money(B.skew_tilt1)}</p>
      <h3>Cost on recorded surfaces <Tag kind="model" /></h3>
      {H.length > 1 ? <Chart style={{ height: 180 }} option={lineOption(H.map((h: J) => h.date), [{ name: "cost", data: H.map((h: J) => h.cost) }])} />
        : <p className="muted">One recorded day so far: the history builds as the surface is recorded each session.</p>}
      {Object.entries(d.standins ?? {}).map(([k, x]: [string, J]) => <p key={k} className="muted" style={{ fontSize: 12 }}>
        {k === "slope" ? "VIX6M − VIX3M" : "SKEW index"}: {num(x.now, 2)} ({x.pct} pct since {x.since}); after low-third days it changed {num(x.after.low.chg, 2, true)} over {d.defs.ahead} sessions</p>)}
    </>
  );
}

// ------------------------------------------------------------------ F7 + H4 calendars
// 5 Dec: one card per calendar strategy (its pair + three alternatives) instead of every pair on the surface, with the
// chosen pair's risk graph large on the right. The long rule text sits in tooltips.
export function CalendarView() {
  const { account } = useHub();
  const spx = useGet(`/api/index/calendars?symbol=SPX&${acctQ(account)}`);
  const rut = useGet(`/api/index/calendars?symbol=RUT&${acctQ(account)}`);
  const cards: J[] = [spx, rut].flatMap((q, k) => (q.data?.status === "ok" ? q.data.gates.map((g: J) => ({ ...g, sym: k ? "RUT" : "SPX" })) : []));
  const [sel, setSel] = useState<{ sym: string; p: J } | null>(null);
  const cur = sel ?? (cards[0] ? { sym: cards[0].sym, p: cards[0].pair } : null);
  const d = spx.data?.status === "ok" ? spx.data : rut.data;
  if (!cards.length) return <Panel title="Calendars">{[spx, rut].map((q, k) => <Why key={k} d={q.data} err={q.err} />)}</Panel>;
  const same = (sym: string, p: J) => cur?.sym === sym && cur.p.front === p.front && cur.p.back === p.back;
  const line = (sym: string, p: J, main: boolean) => (
    <button key={p.front + p.back} className="chip" onClick={() => setSel({ sym, p })}
      title={`contango ${num(p.contango, 2, true)} pts · z ${p.z == null ? "—" : num(p.z, 2, true)} · fwd vol ${num(p.fwd_vol, 2)} · fwd − RV20 ${num(p.fwd_vs_rv, 2, true)}
releases before the front: ${p.events == null ? "unknown" : p.events.map((e: J) => e.kind).join(", ") || "none"}`}
      style={{ justifyContent: "flex-start", borderRadius: 8, padding: main ? "6px 8px" : "3px 8px", fontSize: main ? 13 : 12, borderColor: same(sym, p) ? "var(--blue)" : undefined, background: same(sym, p) ? "var(--sel-bg)" : undefined }}>
      <b style={{ fontWeight: main ? 700 : 500 }}>{exp8(p.front)} → {exp8(p.back)}</b>
      <span className="muted">{p.fdte} / {p.bdte} DTE</span>
      <span style={{ marginLeft: "auto" }} className="muted">{p.debit == null ? "model" : `debit ${num(p.debit, 2)}`}{p.events?.length ? " · release" : ""}</span>
    </button>
  );
  return (
    <div className="fit" style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1.3fr)", gap: 10 }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 10, minHeight: 0, overflow: "hidden" }}>
        {cards.map((g) => (
          <div key={g.sym + g.name} className="panel" style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <div style={{ display: "flex", gap: 8, alignItems: "baseline" }} title={g.rule}>
              <b>{g.name}</b><span className="muted">{g.sym}</span>
              <Pill tone={g.pass === true ? "g" : g.pass === false ? "r" : "n"}>{g.pass === true ? "enter" : g.pass === false ? "stand aside" : "not all known"}</Pill>
              <span style={{ marginLeft: "auto", display: "flex", gap: 3 }}>{g.checks.map((c: J, i: number) => (
                <span key={i} title={`${c.label} · ${c.value ?? "—"}`}><Dot tone={c.ok === true ? "g" : c.ok === false ? "r" : "n"} /></span>))}</span>
            </div>
            {g.pass === false && <div className="dn" style={{ fontSize: 12 }}>{g.checks.filter((c: J) => c.ok === false).map((c: J) => c.label.split(" (")[0]).join(" · ")}</div>}
            {line(g.sym, g.pair, true)}
            <div className="muted" style={{ fontSize: 11 }}>Alternatives</div>
            {(g.alts ?? []).map((p: J) => line(g.sym, p, false))}
          </div>
        ))}
        {d?.smsf_note && <p className="muted" style={{ fontSize: 12 }}>{d.smsf_note}</p>}
      </div>
      <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 6, minHeight: 0, overflow: "hidden" }}>
        {cur ? <CalDetail key={cur.sym + cur.p.front + cur.p.back} sym={cur.sym} p={cur.p} /> : <p className="muted">Pick a pair.</p>}
      </div>
    </div>
  );
}

function CalDetail({ sym, p }: { sym: string; p: J }) {
  const r = useGet(`/api/index/calendars/curve?symbol=${sym}&front=${p.front}&back=${p.back}`);
  const v = r.data;
  const head = <div style={{ display: "flex", gap: 8, alignItems: "baseline" }}><h2 style={{ fontSize: 16, margin: 0 }}>{sym} {exp8(p.front)} → {exp8(p.back)}</h2>
    <span className="muted" style={{ fontSize: 12 }}>ATM put calendar · recorded surface (model)</span><span style={{ marginLeft: "auto" }}><Tag kind="model" /></span></div>;
  if (!v || v.error) return <>{head}<p className="muted"><Missing why={v?.error ?? r.err ?? "loading"} /> {v?.error ?? "Loading…"}</p></>;
  return (
    <>
      {head}
      <div style={{ flex: 1, minHeight: 220 }}>
        <Curve x={v.S} spot={v.spot} strikes={[v.strike]} height="100%" series={[{ name: "tomorrow", data: v.tomorrow }, { name: `+${v.half}d`, data: v.mid }, { name: "front expiry", data: v.front_exp, dash: true }, { name: "tomorrow, IV −2", data: v.tomorrow_ivdown, dash: true }]} />
      </div>
      <div className="tiles compact" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
        <Tile label="Strike · debit" value={`${v.strike}P · ${num(v.debit, 2)}`} sub={v.modelled ? "modelled: no shared strike recorded" : "per share"} />
        <Tile label="IV front / back" value={`${num(v.iv_front * 100, 1)} / ${num(v.iv_back * 100, 1)}`} sub={`contango ${num(p.contango, 2, true)} pts`} />
        {v.stops.map((s: J) => <Tile key={s.pct} label={`Stop ${pct(s.pct * 100, false, 0)}`} value={money(s.level)} sub={`overnight at ${s.down == null ? "—" : `${s.down}%`} / ${s.up == null ? "—" : `+${s.up}%`}`} />)}
      </div>
    </>
  );
}
