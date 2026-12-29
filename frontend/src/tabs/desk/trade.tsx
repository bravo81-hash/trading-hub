// Desk "Do today" drawer: one trade's plan, entry/DIT, risk graph (C5) and legs, from /api/risk/trades/{id}.
import { Missing, Tile, TwsText } from "../../ui/components";
import { day, num, pct, pnl, signClass } from "../../ui/fmt";
import { useHub } from "../../shell/context";
import { go } from "../../ui/route";
import { State } from "../risk/trades/common";
import { moving } from "../../shell/live";
import { useLive } from "../../shell/useLive";
import { LiveMark } from "../../ui/LiveBits";
import { LIVE_MS, Meta, TradeGraph, useRisk } from "../risk/trades/data";
import { Graph, Legs } from "../risk/trades/TradeGraph";
import type { J } from "../market/data";

export function DeskTrade({ r, text }: { r: J; text: J | undefined }) {
  const { refreshTick } = useHub(), ids = r.id == null ? [] : [String(r.id)], live = useLive(ids), row = live?.on ? live.trades[ids[0]] : undefined;
  const p = r.plan, usd = row?.pnl ?? r.pnl_now, share = row?.pnl != null ? row.pct : r.total_pct;
  return (
    <div style={{ display: "grid", gap: 10 }}>
      <p>{p.why}</p>
      <p className="note">{p.how}</p>
      <div className="tiles">
        <Tile label="Entry (ET)" value={day(r.entered, true)} why="ONE has no open date for this trade" sub={r.dit != null ? `${r.dit} days in trade` : undefined} />
        <Tile label="P&L now" value={pnl(usd)} valueClass={`num ${signClass(usd)}`} sub={<>{pct(share, true) ?? "—"} of margin <LiveMark r={row} d={live} /></>} />
        <Tile label="DTE / time stop" value={`${num(p.dte) ?? "—"} / ${p.time_dte ?? "none"}`} />
        <Exits p={p} />
      </div>
      {r.id == null ? <Missing why="this trade has no id, so its risk graph can't be loaded" /> : <Risk id={String(r.id)} tick={refreshTick} live={moving(live, ids)} />}
      {text?.order ? <TwsText text={[text.order, ...text.alerts].join("\n")} /> : <Missing why="no target price: a leg has no open price or the trade no margin" />}
      <div className="note">Read-only. <a onClick={() => go("risk", "plans")}>Open the plan in Risk →</a></div>
    </div>
  );
}

function Risk({ id, tick, live }: { id: string; tick: number; live: boolean }) {
  const { data, err } = useRisk<TradeGraph & Meta>(`/api/risk/trades/${encodeURIComponent(id)}`, { live: "true" }, tick, live ? LIVE_MS : undefined);
  if (err || !data) return <State m={null} err={err} />;
  return (
    <>
      <Graph t={data} size0="L" />
      {data.status === "ok" && <Legs t={data} />}
    </>
  );
}

/** Target plus the exits this strategy actually has: F49 has no decide or stop line (it exits on a close below the
 * shorts), so the tile names its own exits instead of showing blanks. */
function Exits({ p }: { p: J }) {
  const lines: string[] = p.exits ?? [
    ...(p.decide != null ? [`decide ${pct(p.decide, true)}`] : []), ...(p.stop != null ? [`stop ${pct(p.stop, true)}`] : [])];
  return <Tile label="Target · exits" info={(p.exits_why ?? lines).join("\n")} value={pct(p.tp, true) ?? "no target"} sub={lines.join(" · ") || "no other exit"} />;
}
