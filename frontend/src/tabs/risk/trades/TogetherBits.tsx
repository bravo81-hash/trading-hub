// Several open trades on one ticker as one risk graph (C29): the graph, and what each trade adds to it.
import { useMemo, useState } from "react";
import { Panel } from "../../../ui/components";
import { day } from "../../../ui/fmt";
import { Adds } from "./Adds";
import { State, tok } from "./common";
import { LIVE_MS, useRisk, type TradeGraph } from "./data";
import { Graph } from "./TradeGraph";
import { colourOf, type Together } from "./together";

/** What stops the graph, and who isn't on it. */
function Notes({ t, each, setEach }: { t: Together; each: boolean; setEach: (on: boolean) => void }) {
  const first = t.parts.filter((p) => p.first_exp === t.trade.first_exp), later = t.parts.length - first.length;
  return (
    <div className="muted tog-note"><button className={`chip ${each ? "on" : ""}`} aria-pressed={each} onClick={() => setEach(!each)} title="Each trade as a dashed line of its own, in the colour of its tick: at expiry, or today when you hide the Expiry line">Each trade</button><p className="clip1">
      {t.left_out.length > 0 && <b className="wa" title={t.left_out.map((x) => `${x.name ?? x.id}: ${x.why}`).join("\n")}>{t.left_out.length} left out, no price. </b>}
      {(t.trade.unquoted?.length ?? 0) > 0 && <b className="wa" title={`Options without a bid/ask quote now:\n${t.trade.unquoted!.join("\n")}`}>P&L not verified. </b>}
      {later > 0 && <span title={`The first to expire: ${first.map((p) => p.name).join(", ")}.\nThe graph ends there. After it ${later} trade${later > 1 ? "s go" : " goes"} on, and what the expired options turned into would be a guess.`}>The graph ends {day(t.trade.first_exp)}, at the first expiry. {later} trade{later > 1 ? "s go" : " goes"} on after it.</span>}
    </p></div>
  );
}

export function TogetherGraph({ ids, days, dv, follow, tick, rows, live = false }: { ids: string[]; /** Its options stream: drawn again every few seconds. */ live?: boolean; days: number; dv: number; follow: boolean; tick: number; rows: TradeGraph[] }) {
  const { data, err } = useRisk<Together>("/api/risk/together", { ids: ids.join(","), days, dv, follow: String(follow), live: "true" }, tick, live ? LIVE_MS : undefined);
  const colour = (id: string) => colourOf(id, rows), [each, setEach] = useState(false);
  const lines = useMemo(() => (data?.parts ?? []).map((p) => ({ name: p.name, today: p.today, expiry: p.expiry, colour: tok(colour(p.id)) })), [data]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (err || !data) return <Panel title={`${ids.length} trades together`}>{err ? <State m={null} err={err} /> : <p className="muted">Adding them up…</p>}</Panel>;
  return <Graph t={data} days={days} parts={each ? lines : undefined} foot={data.status === "ok" ? <><Adds parts={data.parts} colour={colour} /><Notes t={data} each={each} setEach={setEach} /></> : null} />;
}
