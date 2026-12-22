// Index → FLY (C5b): F5 fly + call diagonal, put BWB, put/call calendars, F9 verdict + alternatives, H6 reasons.
import { useState } from "react";
import { Banner, Column, Missing, Panel, Pill, SubTabs, Table, Tag, Tile, Tone } from "../../ui/components";
import { money, num } from "../../ui/fmt";
import { postJSON } from "../../ui/api";
import { useCalendarsOn, useHub } from "../../shell/context";
import { ok, useGet, type J } from "../market/data";
import { Grid } from "../market/views";
import { Check, Curve, Flags, Legs } from "./common";
import { combosFor, SendToStage } from "./send";
import { LongCard } from "./views";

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
  const cals = useCalendarsOn();
  const strats = STRATS.filter((s) => cals || !s.id.endsWith("_cal"));   // paused calendars are left out
  const [strat, setStrat] = useState<Strat>(() => { const v = sessionStorage.getItem("idx.fly"); sessionStorage.removeItem("idx.fly"); return (STRATS.some((s) => s.id === v) ? v : "fly") as Strat; });   // preset by the strategy map
  return (
    <>
      <Panel><SubTabs items={strats.map((s) => ({ id: s.id, label: s.label }))} value={strat} onChange={setStrat} /></Panel>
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
  const open = (x: J) => openDrawer({ wide: true, title: x.id, sub: `${d.label} · ${d.source === "live" ? "TWS chain" : "model prices"}`, body: <Detail x={x} strategy={strategy} account={account} priceSource={d.source === "live" ? "LIVE" : "MODELLED"} /> });
  const altRank: Record<string, number> = Object.fromEntries((d.alternatives ?? []).map((a: J) => [a.id, a.rank]));
  const differs: Record<string, string> = Object.fromEntries((d.alternatives ?? []).map((a: J) => [a.id, `differs: ${a.differs.join(", ")}`]));
  const picked: J[] = [pick, ...(d.alternatives ?? []).slice(0, 4).map((a: J) => byId[a.id])].filter(Boolean);
  const short: J[] = picked.length ? picked : items.slice(0, 5);  // no pick (e.g. all conflict): the top five by score
  const cols: Column<J>[] = [
    { key: "rk", label: "#", render: (x) => x.id === d.pick_id ? <Pill tone="g">pick</Pill> : altRank[x.id] ? `#${altRank[x.id]}` : "" },
    { key: "id", label: "Structure", render: (x) => <span title={differs[x.id]}>{x.kind_label ? `${x.kind_label} · ` : ""}{x.row.Structure} <span className="muted">{x.row.DTE_Pair} DTE</span></span> },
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
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}
          title={[...(v.reasons ?? []), d.headline, `${v.heuristic ?? ""} · ${d.basis ?? ""}`].filter(Boolean).join("\n")}>
          <Pill tone={tone(v.decision)}>{v.label}</Pill>
          {v.session && <span className="muted" style={{ fontSize: 12 }}>{v.session.message}</span>}
          {(v.chips ?? []).filter((c: string) => c !== v.session?.message).map((c: string) => <Pill key={c} tone="n">{c}</Pill>)}
          <span className="muted" style={{ fontSize: 11.5 }}>hover for the reasons</span>
        </div>
        {(d.banners ?? []).map(([t, m]: [string, string], i: number) => <Banner key={i} tone={({ danger: "r", warn: "a", fit: "g" } as Record<string, Tone>)[t] ?? "n"} title={m} />)}
        <div className="tiles compact">
          <Tile label="SPX" value={num(d.spot, 0)} sub={d.source === "live" ? "TWS chain" : `close ${d.as_of}`} />
          <Tile label="Pick θ $/day" value={usd(pick?.greeks.theta_usd)} why="no pick" />
          <Tile label="Pick max loss" value={usd(pick?.row.Max_Loss_$)} why="no pick" />
          <Tile label="Positions" value={d.position_check?.status === "live" ? `${d.position_check.held} held` : null} why={d.position_check?.summary ?? "not checked"} sub={d.position_check?.summary && <span className="clip1" style={{ display: "block" }} title={d.position_check.summary}>{d.position_check.summary}</span>} />
        </div>
        {d.conflict_note && <Banner tone="a" title="Pick changed by the position check">{d.conflict_note}</Banner>}
      </Panel>
      <Grid cols={strategy === "fly" ? "1.4fr 1fr" : "1fr"}>
        <Panel title="Pick and alternatives" info="FLY's pick, then up to four alternatives with different short strikes or expiries (near-duplicates left out). Click a row for legs, checks and the risk graph.">
          <Table columns={cols} rows={short} rowKey={(x) => x.id} onRowClick={open} selected={d.pick_id} />
          {items.length > short.length && <p className="muted" style={{ fontSize: 12 }} title={(d.notes ?? []).join("\n")}>{items.length - short.length} lower-scored candidates left out; Trades ranks every structure on one score.{d.alt_hidden > 0 ? ` ${d.alt_hidden} conflict with a position.` : ""}</p>}
        </Panel>
        {strategy === "fly" && <LongCard />}
      </Grid>
    </>
  );
}

function Detail({ x, strategy, account, priceSource }: { x: J; strategy: string; account: string; priceSource: string }) {
  const [shock, setShock] = useState(0);
  const g = useGet(`/api/index/fly/risk?strategy=${strategy}&id=${encodeURIComponent(x.id)}&iv_shock=${shock}${acctQ(account)}`);
  const G = g.data;
  const names: Record<string, string> = { pnl_t0: "today", pnl_front_expiry: "front expiry", pnl_puts_only_expiry: "puts only (expiry)" };
  return (
    <div style={{ fontSize: 12.5 }}>
      <Flags c={x} />
      {(x.conflicts ?? []).map((c: J, i: number) => <p key={i} className={c.blocking ? "dn" : "muted"}>{c.text}</p>)}
      {x.smsf && <p className="muted">SMSF {x.smsf.status}: {x.smsf.note}</p>}
      <h3 style={{ marginTop: 10 }}>Risk graph <Tag kind="model" /></h3>
      <label className="muted" style={{ display: "flex", gap: 8, alignItems: "center" }}>IV shock
        <input type="range" min={-10} max={15} value={shock} onChange={(e) => setShock(+e.target.value)} /> <b className="num">{shock > 0 ? "+" : ""}{shock} pts</b></label>
      {G?.status === "ok" ? <Curve x={G.x} spot={G.spot} strikes={G.strikes}
        series={G.series.map((s: J) => ({ name: names[s.name] ?? s.name.replace("pnl_", "").replace("_", " "), data: s.data.map((v: number) => v * 100), dash: s.name.includes("expiry") }))} />
        : <p className="muted"><Missing why={G?.why ?? g.err ?? "loading"} /> {G?.why ?? g.err ?? "Loading…"}</p>}
      <Legs legs={x.legs} />
      {x.conditions && <><h3 style={{ marginTop: 10 }}>Conditions <Tag kind="heuristic" /></h3>{x.conditions.map((c: J, i: number) => <Check key={i} ok={c.ok} value={c.value}>{c.label}</Check>)}</>}
      {x.filters && Object.keys(x.filters).length > 0 && <><h3 style={{ marginTop: 10 }}>Filters <Tag kind="heuristic" /></h3>
        {Object.entries(x.filters as Record<string, J>).map(([k, f]) => <Check key={k} ok={typeof f === "object" ? f.ok : null} value={typeof f === "object" ? num(f.value, 1) : String(f)}>{k}</Check>)}</>}
      {(x.reasons ?? []).length > 0 && <><h3 style={{ marginTop: 10 }}>Why</h3>{x.reasons.map((r: string, i: number) => <p key={i}>{r}</p>)}</>}
      {(x.quality_notes ?? []).map((n: string, i: number) => <p key={i} className="muted">{n}</p>)}
      {!x.blocked && x.smsf?.status !== "Blocked" && <SendToStage combos={combosFor(strategy, x.kind_label ?? x.row.Structure, x.legs)} symbol="SPX" account={account} strategy={strategy} name={x.id} priceSource={priceSource} />}
    </div>
  );
}
