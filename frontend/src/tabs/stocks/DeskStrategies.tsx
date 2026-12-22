// One ticker's ten Desk strategies side by side, with the risk picture and Stage (22 Dec 2026, from the old separate Stocks
// page). Priced from that ticker's own TWS chain, or modelled and then never sendable. Study rules: most are reference.
import { useEffect, useMemo, useState } from "react";
import { Banner, Column, ITabs, Table, Tag, V } from "../../ui/components";
import { FillLine, type Fill } from "../../ui/fill";
import { num } from "../../ui/fmt";
import { combosFor, SendToStage } from "../index/send";
import { ok, useGet } from "./data";
import { PayoffChart, grid } from "./parts";

type Leg = { qty: number; right: "C" | "P"; strike: number; expiry: string; dte: number; iv: number | null; mid: number | null; delta: number | null; bid?: number | null; ask?: number | null; src: string; stale?: boolean };
type Strat = {
  key: string; name: string; note: string; legs: Leg[]; shares: number; basis: "hub rule" | "reference"; net_usd: number; nat: Fill | null;
  profile: { status: string; why?: string; x: number[]; t0: number[]; expiry: number[]; breakevens: number[]; max_profit: number | null; max_loss: number | null; unbounded_loss?: boolean; unbounded_up?: boolean };
  smsf: { status: string; note: string } | null; conflicts: string[]; gate: { status: string; text: string } | null; problem: string | null; stop: string | null; price_source: string;
};
type Resp = { status: string; why?: string; ticker: string; spot: number; spot_src: string; chart_state: string; iv_regime: string; badge: { kind: "live" | "model"; text: string }; lead: string[]; selected: string; strategies: Strat[]; basis: string };

const exp = (e: string) => e.replace(/(\d{4})(\d\d)(\d\d)/, "$1-$2-$3");
const legText = (s: Strat) => s.legs.map((l) => `${l.qty > 0 ? "+" : "−"}${Math.abs(l.qty)} ${num(l.strike, l.strike % 1 ? 1 : 0)}${l.right}`).join(" ") + (s.shares ? ` + ${s.shares} shares` : "");
const usd = (x: number) => `${x < 0 ? "−" : ""}$${num(Math.abs(x), 0)}`;

export function DeskStrategies({ ticker, account, prefer }: { ticker: string; account: string; prefer?: string | null }) {
  const g = useGet<Resp>(`/api/stocks/desk/${encodeURIComponent(ticker)}?account=${account}`);
  const d = g.data;
  const [sel, setSel] = useState<string | null>(prefer ?? null);
  const [pane, setPane] = useState<"risk" | "legs" | "stage">("risk");
  useEffect(() => setSel(prefer ?? null), [ticker, prefer]);
  const s = d?.strategies?.find((x) => x.key === sel) ?? d?.strategies?.find((x) => x.key === d.selected) ?? null;
  const cols: Column<Strat>[] = useMemo(() => [
    { key: "n", label: "Strategy", render: (x) => <span title={`${legText(x)}\n${x.note}`}><b>{x.name}</b>
      {d?.lead.includes(x.key) && <span className="up" title="The hub's own pick for this chart and IV"> ● fits</span>}
      {x.gate?.status === "block" && <span className="dn" title={x.gate.text}> VIX gate</span>}
      {x.stop && <span className="dn" title={x.stop}> {x.problem ? "can't build" : "blocked"}</span>}</span> },
    { key: "c", label: "Cost", align: "r", title: "At the mids: cr = you are paid, db = you pay", render: (x) => x.problem ? <V v={null} why={x.problem} /> : <>{usd(Math.abs(x.net_usd))} <span className="muted">{x.net_usd < 0 ? "cr" : "db"}</span></> },
    { key: "ml", label: "Max loss", align: "r", render: (x) => x.problem ? <V v={null} why={x.problem} /> : x.profile.unbounded_loss ? <span className="dn">unlimited</span> : <V v={ok(x.profile.max_loss) ? usd(x.profile.max_loss) : null} why="no fixed maximum" className="dn" /> },
    { key: "mp", label: "Max profit", align: "r", render: (x) => x.problem ? <V v={null} why={x.problem} /> : x.profile.unbounded_up ? <span className="up">unlimited</span> : <V v={ok(x.profile.max_profit) ? usd(x.profile.max_profit) : null} why="no fixed cap" className="up" /> },
  ], [d]);
  if (g.err) return <Banner tone="r" title="Desk strategies not loaded">{g.err}</Banner>;
  if (!d) return <p className="muted">Reading {ticker}'s chain…</p>;
  if (d.status !== "ok" || !s) return <p className="muted">{d.why ?? "Nothing could be built."}</p>;
  return (
    <div style={{ display: "grid", gap: 8 }}>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", fontSize: 12.5 }}>
        {d.badge.kind === "live" ? <Tag kind="live" /> : <Tag kind="model" />}
        <span className={d.badge.kind === "live" ? "muted" : "wa"}>{d.badge.text}</span>
        <span className="spacer" /><span className="muted">spot {num(d.spot, 2)} ({d.spot_src}) · {d.chart_state} · IV {d.iv_regime}</span>
      </div>
      <div className="desk-strats" style={grid("max-content minmax(0, 1fr)", 10)}>
        <Table columns={cols} rows={d.strategies} rowKey={(x) => x.key} selected={s.key} onRowClick={(x) => setSel(x.key)} />
        <div className="panel" style={{ minWidth: 0 }}>
          <h3>{s.name}</h3>
          <div style={{ display: "flex", alignItems: "center" }}>
            <ITabs items={[{ id: "risk", label: "Risk" }, { id: "legs", label: "Legs" }, { id: "stage", label: "Stage" }]} value={pane} onChange={setPane} />
            <span className="spacer" /><span className="tag" title={s.basis === "hub rule" ? "The hub has its own rule for this structure" : "An outside playbook: not tested by the hub"}>{s.basis}</span>
          </div>
          {s.problem ? <Banner tone="r" title={`Can't be built on this chain: ${s.problem}`} /> : <>
            {pane === "risk" && <>
              {s.profile.status === "ok" ? <PayoffChart x={s.profile.x} y={s.profile.expiry} now={s.profile.t0} spot={d.spot} breakevens={s.profile.breakevens} height={210} /> : <p className="muted">No risk picture: {s.profile.why}</p>}
              <FillLine f={s.nat} midMaxLoss={ok(s.profile.max_loss) ? -s.profile.max_loss : null} />
              <div className="note">{s.note}</div>
            </>}
            {pane === "legs" && <LegTable legs={s.legs} shares={s.shares} />}
            {pane === "stage" && (s.stop ? <Banner tone="r" title={s.stop} />
              : <SendToStage bare source="stocks" combos={combosFor(s.key, s.name, s.legs)} symbol={d.ticker} account={account} strategy={s.key} priceSource={s.price_source} name={`${s.name} ${d.ticker} ${legText(s)}`} />)}
            {pane !== "stage" && s.gate && s.gate.status !== "pass" && <Banner tone={s.gate.status === "block" ? "r" : "a"} title={s.gate.text} />}
            {pane !== "stage" && s.conflicts.length > 0 && <div className="note wa">{s.conflicts.join("; ")}</div>}
          </>}
        </div>
      </div>
      <div className="note">{d.basis}</div>
    </div>
  );
}

function LegTable({ legs, shares }: { legs: Leg[]; shares: number }) {
  const cols: Column<Leg>[] = [
    { key: "l", label: "Leg", render: (l) => <>{l.qty > 0 ? "+" : "−"}{Math.abs(l.qty)} {num(l.strike, l.strike % 1 ? 1 : 0)}{l.right} <span className="muted">{exp(l.expiry)} · {l.dte}d</span>{l.stale && <span className="tag" title="One-sided or zero-bid quote">stale</span>}</> },
    { key: "m", label: "Mid", align: "r", render: (l) => <V v={num(l.mid, 2)} why="no price" /> },
    { key: "b", label: "Bid / ask", align: "r", render: (l) => <V v={ok(l.bid) && ok(l.ask) ? `${l.bid.toFixed(2)} / ${l.ask.toFixed(2)}` : null} why={l.src === "model" ? "model price, no quote" : "no two-sided quote"} /> },
    { key: "d", label: "Δ", align: "r", render: (l) => <V v={num(l.delta, 2)} why="no delta" /> },
    { key: "i", label: "IV", align: "r", render: (l) => <V v={ok(l.iv) ? `${(l.iv * 100).toFixed(0)}%` : null} why="no implied volatility" /> },
  ];
  return <><Table columns={cols} rows={legs} rowKey={(l) => `${l.expiry}${l.strike}${l.right}${l.qty}`} />{shares > 0 && <div className="note">plus {shares} shares at the current price</div>}</>;
}
