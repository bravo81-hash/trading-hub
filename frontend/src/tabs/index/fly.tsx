// Index → FLY (C5b): F5 fly + call diagonal, put BWB, put/call calendars, F9 verdict + alternatives, H6 reasons.
import { useState } from "react";
import { Banner, Column, Missing, Panel, Pill, SubTabs, Table, Tag, Tile, Tone } from "../../ui/components";
import { money, num } from "../../ui/fmt";
import { postJSON } from "../../ui/api";
import { useHub } from "../../shell/context";
import { ok, useGet, type J } from "../market/data";
import { Grid } from "../market/views";
import { Check, Curve, Flags, Legs } from "./common";
import { combosFor, SendToStage } from "./send";

const STRATS = [
  { id: "fly", label: "Fly + call diagonal" },
  { id: "put_bwb", label: "Put BWB" },
  { id: "put_cal", label: "Put calendar" },
  { id: "call_cal", label: "Call calendar" },
  { id: "all", label: "Scan all" },
] as const;
type Strat = (typeof STRATS)[number]["id"];
const acctQ = (a: string) => (a && a !== "All" ? `&account=${encodeURIComponent(a)}` : "");
const tone = (d?: string): Tone => (d === "yes" ? "g" : d === "no" ? "r" : "a");
const usd = (v: unknown) => (ok(v) ? money(v) : null);

/** Live vs model badge: model prices are never shown as quotes. */
function Source({ d }: { d: J }) {
  return d.source === "live"
    ? <span title={`TWS chain fetched ${d.chain_ts ?? ""}`}><Pill tone="g">live chain {d.chain_ts ? d.chain_ts.slice(11, 16) + " ET" : ""}</Pill></span>
    : <span title="No chain fetched for this scan: Black-Scholes with a VIX-based skew"><Pill tone="a">model prices</Pill></span>;
}

export function FlyView() {
  const { account } = useHub();
  const [strat, setStrat] = useState<Strat>("fly");
  return (
    <>
      <Panel><SubTabs items={STRATS.map((s) => ({ id: s.id, label: s.label }))} value={strat} onChange={setStrat} /></Panel>
      {strat === "all" ? <Overview account={account} onPick={setStrat} /> : <Scan key={`${strat}-${account}`} strategy={strat} account={account} />}
    </>
  );
}

function Overview({ account, onPick }: { account: string; onPick: (s: Strat) => void }) {
  const r = useGet(`/api/index/fly/overview?${acctQ(account).slice(1)}`);
  const cols: Column<J>[] = [
    { key: "s", label: "Strategy", render: (x) => x.label },
    { key: "v", label: "Verdict", render: (x) => x.status === "ok" ? <Pill tone={tone(x.decision)}>{x.verdict}</Pill> : x.status === "blocked" ? <Pill tone="r">not in {account}</Pill> : <Missing why={x.why} /> },
    { key: "p", label: "Best pick", render: (x) => x.pick ? <span>{x.pick} {x.blocked && <Pill tone="r">conflict</Pill>}</span> : "—" },
    { key: "src", label: "Prices", render: (x) => x.source ? <Pill tone={x.source === "live" ? "g" : "a"}>{x.source}</Pill> : "—" },
    { key: "t", label: "θ $/day", align: "r", render: (x) => usd(x.theta_usd) ?? "—" },
    { key: "vg", label: "Vega $", align: "r", render: (x) => usd(x.vega_usd) ?? "—" },
    { key: "ml", label: "Max loss", align: "r", render: (x) => usd(x.max_loss_usd) ?? "—" },
  ];
  return (
    <Panel title="Scan all strategies" right={<Tag kind="heuristic" />} info="Each strategy's verdict and best pick on its own stored chain (or the model when none was fetched).">
      <Table columns={cols} rows={r.data?.rows ?? null} rowKey={(x) => x.strategy} onRowClick={(x) => onPick(x.strategy)} missingWhy={r.err ?? undefined} />
    </Panel>
  );
}

function Scan({ strategy, account }: { strategy: Exclude<Strat, "all">; account: string }) {
  const { openDrawer } = useHub();
  const [gen, setGen] = useState(0);
  const [msg, setMsg] = useState<string | null>(null);
  const r = useGet(`/api/index/fly?strategy=${strategy}${acctQ(account)}`, gen);
  const d = r.data;
  const fetchChain = () => {
    setMsg("Fetching the SPX chain this scan needs from TWS…");
    postJSON<J>(`/api/index/fly/chain?strategy=${strategy}${acctQ(account)}`)
      .then((x) => { setMsg(`Fetched ${x.quotes} quotes${x.notes?.length ? `; ${x.notes.join("; ")}` : ""}`); setGen((g) => g + 1); })
      .catch((e) => setMsg(`Chain fetch failed: ${e.message}`));
  };
  const fetchBtn = <button className="btn" onClick={fetchChain}>Fetch chain</button>;
  if (!d) return <Panel title="FLY scan"><p className="muted">{r.err ?? "Loading…"}</p></Panel>;
  if (d.status === "missing") return <Panel title="FLY scan" right={fetchBtn}><p className="muted"><Missing why={d.why} /> {d.why}</p></Panel>;
  const v: J = d.verdict ?? {};
  if (d.status === "blocked") return <Banner tone="r" title={v.label ?? "Not available"}>{d.why}</Banner>;
  const items: J[] = d.items ?? [];
  const byId = Object.fromEntries(items.map((x) => [x.id, x]));
  const pick: J | undefined = byId[d.pick_id];
  const open = (x: J) => openDrawer({ title: x.id, sub: `${d.label} · ${d.source === "live" ? "TWS chain" : "model prices"}`, body: <Detail x={x} strategy={strategy} account={account} /> });
  const altRank: Record<string, number> = Object.fromEntries((d.alternatives ?? []).map((a: J) => [a.id, a.rank]));
  const cols: Column<J>[] = [
    { key: "rk", label: "#", render: (x) => x.id === d.pick_id ? <Pill tone="g">pick</Pill> : altRank[x.id] ? `#${altRank[x.id]}` : "" },
    { key: "id", label: "Structure", render: (x) => <span>{x.kind_label ? `${x.kind_label} · ` : ""}{x.row.Structure} <span className="muted">{x.row.DTE_Pair} DTE</span></span> },
    { key: "f", label: "Flags", render: (x) => <Flags c={x} /> },
    { key: "deb", label: "Debit", align: "r", render: (x) => num(x.row.Total_Debit_Pts, 2) },
    { key: "th", label: "θ $/day", align: "r", render: (x) => usd(x.greeks.theta_usd) },
    { key: "vg", label: "Vega $", align: "r", render: (x) => usd(x.greeks.vega_usd) },
    { key: "dl", label: "Δ $/pt", align: "r", render: (x) => num(x.greeks.delta_usd, 1) },
    { key: "ml", label: "Max loss", align: "r", render: (x) => usd(x.row.Max_Loss_$) },
    { key: "dq", label: "Quotes", render: (x) => <Pill tone={x.data_quality === "Live" ? "g" : "a"}>{x.data_quality}</Pill> },
    { key: "sc", label: "Score", align: "r", render: (x) => num(x.score, 0) },
  ];
  return (
    <>
      <Panel title={<>{d.label} · {account}</>} right={<span style={{ display: "flex", gap: 8, alignItems: "center" }}><Source d={d} /><Tag kind="heuristic" />{fetchBtn}</span>}>
        {msg && <p className="muted" style={{ fontSize: 12 }}>{msg}</p>}
        <Banner tone={tone(v.decision)} title={<>{v.label}{v.session && <span className="muted"> · {v.session.message}</span>}</>}>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", margin: "4px 0" }}>{(v.chips ?? []).map((c: string) => <Pill key={c} tone="n">{c}</Pill>)}</div>
          {d.headline && <p style={{ margin: "4px 0" }}>{d.headline}</p>}
          <ul style={{ margin: "4px 0 0 16px", fontSize: 12.5 }}>{(v.reasons ?? []).map((x: string, i: number) => <li key={i}>{x}</li>)}</ul>
          <p className="muted" style={{ fontSize: 11.5 }}>{v.heuristic} · {d.basis}</p>
        </Banner>
        {(d.banners ?? []).map(([t, m]: [string, string], i: number) => <Banner key={i} tone={({ danger: "r", warn: "a", fit: "g" } as Record<string, Tone>)[t] ?? "n"} title={m} />)}
        <div className="tiles">
          <Tile label="SPX" value={num(d.spot, 0)} sub={d.source === "live" ? "TWS chain" : `close ${d.as_of}`} />
          <Tile label="Pick θ $/day" value={usd(pick?.greeks.theta_usd)} why="no pick" />
          <Tile label="Pick max loss" value={usd(pick?.row.Max_Loss_$)} why="no pick" />
          <Tile label="Positions" value={d.position_check?.status === "live" ? `${d.position_check.held} held` : null} why={d.position_check?.summary ?? "not checked"} sub={d.position_check?.summary} />
        </div>
        {d.conflict_note && <Banner tone="a" title="Pick changed by the position check">{d.conflict_note}</Banner>}
      </Panel>
      <Grid cols="1.6fr 1fr">
        <Panel title="Candidates" info="The pick first, then by score. Click a row for legs, checks and the risk graph.">
          <Table columns={cols} rows={items} rowKey={(x) => x.id} onRowClick={open} selected={d.pick_id} />
          {d.alt_hidden > 0 && <p className="muted" style={{ fontSize: 12 }}>{d.alt_hidden} candidate(s) left out of the alternatives because they conflict with a position.</p>}
        </Panel>
        <Panel title="Alternatives" info="Different short strikes or expiries from the pick, best first. Near-duplicates are left out.">
          {(d.alternatives ?? []).length === 0 ? <p className="muted">No distinct alternative on this chain.</p> :
            (d.alternatives as J[]).map((a) => (
              <div key={a.id} style={{ cursor: "pointer", margin: "6px 0" }} onClick={() => byId[a.id] && open(byId[a.id])}>
                <b>#{a.rank}</b> {a.id}
                <div className="muted" style={{ fontSize: 12 }}>differs: {a.differs.join(", ")}{a.shared_legs ? ` · ${a.shared_legs} leg(s) shared with the pick` : ""}</div>
              </div>
            ))}
          {(d.notes ?? []).length > 0 && <><h3 style={{ marginTop: 10 }}>Notes</h3>{(d.notes as string[]).map((n, i) => <p key={i} className="muted" style={{ fontSize: 12 }}>{n}</p>)}</>}
          <p className="muted" style={{ fontSize: 11.5 }}>{(d.clock ?? []).join(" · ")}</p>
        </Panel>
      </Grid>
    </>
  );
}

function Detail({ x, strategy, account }: { x: J; strategy: string; account: string }) {
  const [shock, setShock] = useState(0);
  const g = useGet(`/api/index/fly/risk?strategy=${strategy}&id=${encodeURIComponent(x.id)}&iv_shock=${shock}${acctQ(account)}`);
  const G = g.data;
  const names: Record<string, string> = { pnl_t0: "today", pnl_front_expiry: "front expiry", pnl_puts_only_expiry: "puts only (expiry)" };
  return (
    <div style={{ fontSize: 12.5 }}>
      <Flags c={x} />
      {(x.conflicts ?? []).map((c: J, i: number) => <p key={i} className={c.blocking ? "dn" : "muted"}>{c.text}</p>)}
      {x.smsf && <p className="muted">SMSF {x.smsf.status}: {x.smsf.note}</p>}
      <Legs legs={x.legs} />
      <h3 style={{ marginTop: 10 }}>Risk graph <Tag kind="model" /></h3>
      <label className="muted" style={{ display: "flex", gap: 8, alignItems: "center" }}>IV shock
        <input type="range" min={-10} max={15} value={shock} onChange={(e) => setShock(+e.target.value)} /> <b className="num">{shock > 0 ? "+" : ""}{shock} pts</b></label>
      {G?.status === "ok" ? <Curve x={G.x} spot={G.spot} strikes={G.strikes} height={200}
        series={G.series.map((s: J) => ({ name: names[s.name] ?? s.name.replace("pnl_", "").replace("_", " "), data: s.data.map((v: number) => v * 100), dash: s.name.includes("expiry") }))} />
        : <p className="muted"><Missing why={G?.why ?? g.err ?? "loading"} /> {G?.why ?? g.err ?? "Loading…"}</p>}
      {x.conditions && <><h3 style={{ marginTop: 10 }}>Conditions <Tag kind="heuristic" /></h3>{x.conditions.map((c: J, i: number) => <Check key={i} ok={c.ok} value={c.value}>{c.label}</Check>)}</>}
      {x.filters && Object.keys(x.filters).length > 0 && <><h3 style={{ marginTop: 10 }}>Filters <Tag kind="heuristic" /></h3>
        {Object.entries(x.filters as Record<string, J>).map(([k, f]) => <Check key={k} ok={typeof f === "object" ? f.ok : null} value={typeof f === "object" ? num(f.value, 1) : String(f)}>{k}</Check>)}</>}
      {(x.reasons ?? []).length > 0 && <><h3 style={{ marginTop: 10 }}>Why</h3>{x.reasons.map((r: string, i: number) => <p key={i}>{r}</p>)}</>}
      {(x.quality_notes ?? []).map((n: string, i: number) => <p key={i} className="muted">{n}</p>)}
      {!x.blocked && x.smsf?.status !== "Blocked" && <SendToStage combos={combosFor(strategy, x.kind_label ?? x.row.Structure, x.legs)} symbol="SPX" account={account} strategy={strategy} name={x.id} />}
    </div>
  );
}
