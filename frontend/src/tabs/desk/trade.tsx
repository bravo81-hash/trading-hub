// Desk "Do today" drawer: one trade's plan, entry/DIT, risk graph (C5) and legs, from /api/risk/trades/{id}.
import { useState } from "react";
import { Missing, Tile, TwsText } from "../../ui/components";
import { day, num, pct, pnl, signClass } from "../../ui/fmt";
import { useHub } from "../../shell/context";
import { go } from "../../ui/route";
import { Knob, State } from "../risk/trades/common";
import { Meta, TradeGraph, useRisk } from "../risk/trades/data";
import { Graph, Legs } from "../risk/trades/TradeGraph";
import type { J } from "../market/data";

export function DeskTrade({ r, text }: { r: J; text: J | undefined }) {
  const { refreshTick } = useHub();
  const [days, setDays] = useState(7);
  const p = r.plan;
  return (
    <div style={{ display: "grid", gap: 10 }}>
      <p>{p.why}</p>
      <p className="note">{p.how}</p>
      <div className="tiles">
        <Tile label="Entry (ET)" value={day(r.entered, true)} why="ONE has no open date for this trade" sub={r.dit != null ? `${r.dit} days in trade` : undefined} />
        <Tile label="P&L now" value={pnl(r.pnl_now)} valueClass={`num ${signClass(r.pnl_now)}`} sub={`${pct(r.total_pct, true) ?? "—"} of margin`} />
        <Tile label="DTE / time stop" value={`${num(p.dte) ?? "—"} / ${p.time_dte ?? "none"}`} />
        <Tile label="Target / decide / stop" value={[pct(p.tp, true), pct(p.decide, true) ?? "—", pct(p.stop, true) ?? "—"].join(" / ")} sub="% of margin" />
      </div>
      {r.id == null ? <Missing why="this trade has no id, so its risk graph can't be loaded" /> : <Risk id={String(r.id)} days={days} setDays={setDays} tick={refreshTick} />}
      {text?.order ? <TwsText text={[text.order, ...text.alerts].join("\n")} /> : <Missing why="no target price: a leg has no open price or the trade no margin" />}
      <div className="note">Read-only. <a onClick={() => go("risk", "plans")}>Open the plan in Risk →</a></div>
    </div>
  );
}

function Risk({ id, days, setDays, tick }: { id: string; days: number; setDays: (n: number) => void; tick: number }) {
  const { data, err } = useRisk<TradeGraph & Meta>(`/api/risk/trades/${encodeURIComponent(id)}`, { days, range: 10 }, tick);
  if (err || !data) return <State m={null} err={err} />;
  return (
    <>
      <Knob label="Graph date" v={days} set={setDays} min={0} max={60} fmt={(v) => (v === 0 ? "today" : `+${v}d`)} />
      <Graph t={data} days={days} />
      {data.status === "ok" && <Legs t={data} />}
    </>
  );
}
