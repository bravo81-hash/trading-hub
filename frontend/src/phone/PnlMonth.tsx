// Review → P&L on the phone: the PC's P&L calendar (B11), one month at a time, a tap for the day. Same sums as the PC
// (ui/pnlcal.ts) on the PC's own copy. View only.
import { useMemo, useRef, useState } from "react";
import { day, money, pct, pnl, pnl0, signClass } from "../ui/fmt";
import { Cal, accountsOf, cellOf, fullColour, mixed, monthKeys, monthOf, moved, says, strength } from "../ui/pnlcal";
import { reading } from "./asof";
import type { J } from "./data";
import { useSub, Card, MISSING, Pills, Sheet, Stat } from "./ui";

const MO = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** +$1.2k: a day has room for five characters. */
const tiny = (x: number) => { const a = Math.abs(x), s = a >= 9950 ? `${Math.round(a / 1000)}k` : a >= 1000 ? `${(a / 1000).toFixed(1)}k` : String(Math.round(a)); return `${x > 0 ? "+" : x < 0 ? "−" : ""}${s}`; };

export function PnlMonth({ c, d }: { c: Cal; d: J }) {
  const read = c.at && !Number.isNaN(Date.parse(c.at)) ? reading(c.at, d, Date.now()) : null;
  const names = useMemo(() => accountsOf(c), [c]), keys = useMemo(() => monthKeys(c), [c]);
  const [acct, setAcct] = useSub("pnlacct", ["All", ...names]);
  const [k, setK] = useState(keys.length - 1), [sel, setSel] = useState<string | null>(null), x0 = useRef<number | null>(null);
  const accts = acct === "All" ? names : [acct], id = accts.join("|"), key = keys[Math.min(k, keys.length - 1)];
  const m = useMemo(() => monthOf(c, accts, key), [c, id, key]);         // eslint-disable-line react-hooks/exhaustive-deps
  const full = useMemo(() => fullColour(c, accts), [c, id]);              // eslint-disable-line react-hooks/exhaustive-deps
  const move = (n: number) => setK(Math.min(keys.length - 1, Math.max(0, keys.indexOf(key) + n)));
  return (
    <Card className="pcalp" grow title={<span className="pm-h"><button onClick={() => move(-1)} disabled={key === keys[0]} aria-label="Previous month">‹</button><b>{MO[+key.slice(5) - 1]} {key.slice(0, 4)}</b><button onClick={() => move(1)} disabled={key === keys[keys.length - 1]} aria-label="Next month">›</button></span>}
      right={mixed(c, accts) ? null : <span className={`num pm-t ${signClass(m.p)}`}>{pnl0(m.p) ?? MISSING} <small>{pct(m.pct, true, 2)}</small></span>}>
      {names.length > 1 && <Pills small value={acct} on={setAcct} options={["All", ...names].map((a) => ({ id: a, label: a }))} />}
      {mixed(c, accts) ? <div className="pempty">These accounts are in different currencies. Pick one.</div> : (
        <div className="pm" style={{ gridTemplateRows: `auto repeat(${m.weeks.length}, minmax(0, 1fr))` }}
          onTouchStart={(e) => { x0.current = e.touches[0].clientX; }}
          onTouchEnd={(e) => { const dx = x0.current == null ? 0 : e.changedTouches[0].clientX - x0.current; x0.current = null; if (Math.abs(dx) > 50) { e.preventDefault(); move(dx < 0 ? 1 : -1); } }}>
          {["Mon", "Tue", "Wed", "Thu", "Fri", "Week"].map((x) => <span key={x} className="dim tiny">{x}</span>)}
          {m.weeks.map((w, j) => [
            ...w.cells.map((x) => x.state === "out" ? <i key={x.d} /> : (
              <button key={x.d} className={`${x.state}${x.d === c.today ? " today" : ""}`} onClick={() => setSel(x.d)} disabled={x.state === "future"}
                style={x.p && x.state !== "closed" ? { background: `color-mix(in srgb, var(${x.p > 0 ? "--green" : "--red"}) ${Math.round(8 + 42 * strength(x.pct, full))}%, var(--panel))` } : undefined}>
                <i>{+x.d.slice(8)}</i><b className="num">{x.state === "closed" ? "shut" : x.p != null ? `${tiny(x.p)}${x.partial.length ? "*" : ""}` : x.state === "missing" ? "?" : ""}</b></button>)),
            <span key={`w${j}`} className={`num wk ${signClass(w.p)}`}>{w.p == null ? "" : `${tiny(w.p)}${w.partial ? "*" : ""}`}</span>,
          ])}
        </div>)}
      {!mixed(c, accts) && <div className="dim tiny pm-f"><span className="up">{m.up} up</span> · <span className="dn">{m.down} down</span>{m.best && <> · best {pnl0(m.best.p)}</>}{m.worst && <> · worst {pnl0(m.worst.p)}</>}{m.spx && <> · S&P {pct(m.spx.v, true, 1)}</>}{m.partial && <> · * an account is missing</>}{m.two && <> · about right: two sources</>}{!!m.weekend && <> · {pnl0(m.weekend)} dated on a weekend</>}<br />{read ? <span className={read.tone === "warn" ? "am" : ""}>{read.text}</span> : "Time of reading not known"}{c.statement && <> · IBKR's statement to {day(c.statement)}</>}</div>}
      <Sheet open={!!sel} onClose={() => setSel(null)} title={day(sel, true) ?? ""}>{sel && <DaySheet c={c} accts={accts} d={sel} />}</Sheet>
    </Card>
  );
}

function DaySheet({ c, accts, d }: { c: Cal; accts: string[]; d: string }) {
  const byDay = new Map(c.days.map((x) => [x.d, x])), rec = byDay.get(d), x = cellOf(c, accts, d, byDay);
  const mv = moved(rec, accts, x.p, 7), top = Math.max(1, ...(mv?.rows ?? []).map((r) => Math.abs(r.p ?? 0)), Math.abs(mv?.rest ?? 0));
  const bars = [...(mv?.rows ?? []), ...(mv?.rest != null ? [{ s: "Everything else", p: mv.rest }] : [])];
  return (
    <div className="col pm-d">
      <Card><div className="stats4 two">
        <Stat k={d === c.live ? "P&L so far" : "P&L"} v={pnl(x.p)} cls={signClass(x.p)} sub={x.pct != null ? `${pct(x.pct, true, 2)} of net value` : undefined} />
        <Stat k="S&P 500" v={pct(x.spx, true, 2)} cls={signClass(x.spx)} />
      </div></Card>
      {x.state !== "day" && <div className="pempty">{says(x)}.</div>}
      {x.since && <div className="am tiny">Covers every session after {day(x.since)}: the ones in between were not captured.</div>}
      {x.two && <div className="am tiny">From IBKR's statement to the hub's own reading: only about right until the statement covers it.</div>}
      {x.partial.length > 0 && <div className="am tiny">No figure for {x.partial.join(", ")}: left out of the sum.</div>}
      {accts.some((a) => rec?.a[a]) && <Card title="Accounts">{accts.filter((a) => rec?.a[a]).map((a) => { const r = rec!.a[a]; return (
        <div key={a} className="kv"><span>{a} <span className="dim tiny">closed at {money(r.n) ?? MISSING}{r.f ? `, deposits ${pnl0(r.f)}` : ""}</span></span><b className={`num ${signClass(r.p)}`}>{pnl0(r.p) ?? MISSING}</b></div>); })}</Card>}
      {mv && <Card title="What moved it">{bars.map((r) => (
        <div key={r.s} className="pm-b"><span>{r.s}</span><i>{r.p != null && <u className={r.p >= 0 ? "g" : "r"} style={{ width: `${(50 * Math.abs(r.p)) / top}%`, [r.p >= 0 ? "left" : "right"]: "50%" }} />}</i><b className={`num ${signClass(r.p)}`}>{pnl0(r.p) ?? MISSING}</b></div>))}</Card>}
      {!mv && x.state === "day" && <div className="dim tiny">Which tickers moved it was not kept for this day.</div>}
    </div>
  );
}
