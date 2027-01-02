// "Market turned" (C37): which step the market is in, what to close in which order, the hedge for the rest, and what could be new. One screen, both
// layouts. It lists and sizes; a hedge becomes a ticket through the same Stage as every other, and nothing is ever refused.
import { useEffect, useRef, useState } from "react";
import { useHub } from "../../shell/context";
import { Banner } from "../../ui/components";
import { day } from "../../ui/fmt";
import { HedgeButton } from "../risk/trades/HedgeToStage";
import type { J } from "../market/data";
import { useToday } from "./ctx";
import { stockAt, tradeAt } from "./list";
import { hedgeAsk, mine, type TurnData, type TurnRow } from "./turned";
import { Choices, Order, Signals, Strip } from "./TurnBits";

const LINE = 30, HEAD = 36;      // one trade, one title
export function Turn({ q }: { q: { data: J | null; err: string | null } }) {
  const { account } = useHub(), { go } = useToday(), box = useRef<HTMLDivElement>(null), [{ h }, setH] = useState({ h: 420, w: 0 }), d = q.data as TurnData | null;
  useEffect(() => { if (!box.current) return; const ob = new ResizeObserver(([e]) => setH({ h: e.contentRect.height, w: e.contentRect.width })); ob.observe(box.current); return () => ob.disconnect(); }, [!!d]);
  if (!d) return <section className="panel tn"><p className="muted">{q.err ?? "Reading the market and your trades…"}</p></section>;
  const s = d.switch, b = d.book, m = mine(d, account), names = (xs: TurnRow[]) => xs.map((r) => r.name).join(", "), open = (r: TurnRow) => go(r.kind === "shares" ? stockAt(r.underlying) : tradeAt(r.key ?? r.id ?? ""));
  const rows = Math.floor((h - 4 * HEAD - 34 * Math.max(1, m.hedge.length) - 22) / LINE);
  return (
    <section className="panel tn" aria-label="Did the market turn?">
      <header><div><h2><b>{s.label}</b>{s.since && <span className="muted"> since the close of {day(s.since)}</span>}</h2><p>{s.do}</p></div>
        {s.soon && s.soon.step !== s.step && <em className="wa" title="From prices of now. Only a close counts.">If the day closed now: {s.soon.label.toLowerCase()}</em>}</header>
      <Strip step={s.step} />
      {s.signals ? <Signals xs={s.signals} /> : <Banner tone="a" title="The step isn't known">{s.why}</Banner>}
      <div className="tn-two">
        <div className="tn-do" ref={box}><h3>Close in this order {m.n > 0 && <span className="muted">{m.n} past their own line</span>}{b.demo && <span className="wa"> example trades</span>}</h3>
          {b.status === "ok" ? <Order groups={m.groups} rows={rows} step={s.step} open={open} hedge={{ rows: m.hedge, why: b.hedge?.status === "ok" ? null : b.hedge?.why ?? "The exposure can't be worked out" }}
            more={(n) => <button className="link" onClick={() => go("risk/book")}>And {n} more to close: see the whole book</button>} act={(r) => <HedgeButton ask={hedgeAsk(r)} account={r.account} label="Make the ticket" />} /> : <p className="wa">{b.why}</p>}
        </div>
        <div className="tn-side"><h3>New trades</h3><Choices xs={d.choices} open={go} />
          {b.status === "ok" && m.unread.length > 0 && <><h3>Not checked <span className="muted">{m.unread.length}</span></h3><p className="two wa" title={m.unread.map((r) => `${r.name}: ${r.why}`).join("\n")}>{names(m.unread)}</p></>}
          {b.status === "ok" && <><h3>Leave alone <span className="muted">{m.leave.length}</span></h3><p className="two" title={names(m.leave)}>{m.leave.length ? names(m.leave) : "Nothing else is open."}</p>
            {m.look.length > 0 && <><h3>Decide on these <span className="muted">{m.look.length}</span></h3><p className="two" title={names(m.look)}>{names(m.look)}</p></>}</>}
          <p className="note">The 0.95 line and the 200-day light are tested. The 50-day line is a rule of thumb. Only a finished close changes the step.</p></div>
      </div>
    </section>
  );
}
