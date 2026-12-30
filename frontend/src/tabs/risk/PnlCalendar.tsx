// Book → P&L → Calendar: a month of days, green or red by size, and what one day was made of (B11, an idea from Optioneer).
// The sums are in ui/pnlcal.ts, shared with the phone. Read-only.
import { ReactNode, useEffect, useMemo, useState } from "react";
import { Bars } from "../../desk/bookBits";
import { monthMoved } from "../../desk/logLogic";
import { Chart } from "../../ui/Chart";
import { Banner, ITabs, SubTabs, Tile } from "../../ui/components";
import { day, money, pct, pnl, pnl0, signClass } from "../../ui/fmt";
import { Cal, Cell, cellOf, fullColour, lastDay, mixed, monthKeys, monthOf, moved, says, strength } from "../../ui/pnlcal";

const MO = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const name = (k: string) => `${MO[+k.slice(5, 7) - 1]} ${k.slice(0, 4)}`;
const DASH = "—";

export function PnlCalendar({ c, accounts, bar, nav }: { c: Cal; accounts: string[]; /** Given in the new layout: what the month came from and the account value stand beside the day. */ nav?: Record<string, { d: string; v: number }[]>; bar: (unit: ReactNode) => ReactNode }) {
  const keys = useMemo(() => monthKeys(c), [c]);
  const [key, setKey] = useState(keys[keys.length - 1]);
  const [sel, setSel] = useState<string | null>(null);
  const [unit, setUnit] = useState<"$" | "%">("$");
  const accts = accounts.join("|");
  const m = useMemo(() => monthOf(c, accounts, key), [c, accts, key]);              // eslint-disable-line react-hooks/exhaustive-deps
  const full = useMemo(() => fullColour(c, accounts), [c, accts]);                    // eslint-disable-line react-hooks/exhaustive-deps
  const year = useMemo(() => keys.slice(-12).map((k) => monthOf(c, accounts, k)), [c, accts, keys]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => setSel(null), [key]);
  const at = sel ?? lastDay(m), i = keys.indexOf(key);
  const show = (p: number | null, q: number | null) => (unit === "$" ? pnl0(p) : pct(q, true, 2)) ?? DASH;
  const [side, setSide] = useState<"day" | "month">("month"), [low, setLow] = useState<"value" | "year">("value"), from = useMemo(() => (nav ? monthMoved(c, accounts, key) : null), [nav, c, accts, key]);   // eslint-disable-line react-hooks/exhaustive-deps
  const units = <SubTabs<"$" | "%"> value={unit} onChange={setUnit} items={[{ id: "$", label: "$" }, { id: "%", label: "% of net value" }]} />;

  if (mixed(c, accounts)) return <div className="fit pcal"><div className="panel pc-m">{bar(units)}<Banner tone="n" title="These accounts are in different currencies">They can't be added up. Pick one account at the top of the page.</Banner></div></div>;
  return (
    <div className="fit pcal">
      <div className="panel pc-m">
        {bar(units)}
        <div className="pc-h">
          <button className="btn" disabled={i <= 0} onClick={() => setKey(keys[i - 1])} aria-label="Previous month">‹</button>
          <h2>{name(key)}</h2>
          <button className="btn" disabled={i >= keys.length - 1} onClick={() => setKey(keys[i + 1])} aria-label="Next month">›</button>
          {i < keys.length - 1 && <button className="btn" onClick={() => setKey(keys[keys.length - 1])}>This month</button>}
          <b className={`pc-tot num ${signClass(m.p)}`}>{pnl0(m.p) ?? DASH}</b><span className={`num ${signClass(m.p)}`}>{pct(m.pct, true, 2)}</span>
          {(m.partial || m.missing > 0) && <span className="warnc" title={m.partial ? "On days marked * an account has no reading, so it is left out of the sum" : "Its P&L is in the next captured day"}>{m.partial ? "* an account is missing on some days" : `${m.missing} day${m.missing > 1 ? "s" : ""} not captured`}</span>}
          {m.two && <span className="warnc" title="One day of it runs from IBKR's statement to the hub's own reading. The two can differ by thousands until the statement covers that day">about right: two sources</span>}
          {!!m.weekend && <span className="muted">{pnl0(m.weekend)} of it dated on a weekend</span>}
          {c.statement && <span className="muted" title="Days after it are the hub's own readings around the close. They move a little when IBKR's statement comes in.">{`${key}-31` > c.statement ? `IBKR's statement to ${day(c.statement)}` : "From IBKR's statement"}</span>}
        </div>
        <div className="pc-g" role="grid" aria-label={`Daily P&L, ${name(key)}`} style={{ gridTemplateRows: `auto repeat(${m.weeks.length}, minmax(0, 1fr))` }}>
          {["Mon", "Tue", "Wed", "Thu", "Fri", "Week"].map((x) => <span key={x} className="pc-w">{x}</span>)}
          {m.weeks.map((w, j) => [
            ...w.cells.map((x) => <DayCell key={x.d} x={x} full={full} text={show(x.p, x.pct)} on={x.d === at} today={x.d === c.today} pick={() => { setSel(x.d); setSide("day"); }} />),
            <div key={`w${j}`} className="pc-s"><b className={`num ${signClass(w.p)}`}>{w.p == null ? "" : show(w.p, w.pct)}{w.partial && w.p != null ? "*" : ""}</b></div>,
          ])}
        </div>
      </div>
      <div className="pc-r">
        <div className="tiles compact">
          <Tile label="Up / down" value={m.up + m.down ? `${m.up} / ${m.down}` : null} why="no day with a figure" sub={c.live?.slice(0, 7) === key ? "days, without today" : "days"} />
          <Tile label="S&P 500" info="The index's own change over the month's days, up to the last close the hub has. Not compared with your risk." value={pct(m.spx?.v, true, 2)} why="a close is missing" valueClass={signClass(m.spx?.v)} sub={m.spx ? `to ${day(m.spx.to)}` : undefined} />
          <Tile label="Best day" value={pnl0(m.best?.p)} why="no up day" valueClass="up" sub={m.best ? day(m.best.d) : undefined} />
          <Tile label="Worst day" value={pnl0(m.worst?.p)} why="no down day" valueClass="dn" sub={m.worst ? day(m.worst.d) : undefined} />
        </div>
        {!nav ? <><DayPanel c={c} accounts={accounts} d={at} /><Year ms={year} at={key} pick={setKey} /></> : <>
          {side === "day" ? <DayPanel c={c} accounts={accounts} d={at} back={() => setSide("month")} /> : (
            <div className="panel pc-d"><div className="ph"><h3>Where {name(key).slice(0, 3)} came from</h3>{at && <button className="link" onClick={() => setSide("day")}>One day</button>}</div>
              <Bars both rowH={25} rows={(from?.rows ?? []).map((r) => ({ id: r.s, name: r.s, v: r.p }))} empty="Which tickers moved it was not kept for this month." />
              {!!from?.of && from.days < from.of && <p className="warnc">Known for {from.days} of its {from.of} days.</p>}</div>)}
          <div className="panel pc-v"><ITabs items={[{ id: "value", label: "Account value" }, { id: "year", label: "Month by month" }]} value={low} onChange={setLow} />
            {low === "year" ? <Year ms={year} at={key} pick={setKey} bare /> : <Worth nav={nav} accounts={accounts} c={c} />}</div></>}
      </div>
    </div>
  );
}

function DayCell({ x, full, text, on, today, pick }: { x: Cell; full: number; text: string; on: boolean; today: boolean; pick: () => void }) {
  if (x.state === "out") return <span className="pc-c out" />;
  const s = Math.round(8 + 42 * strength(x.pct, full));
  return (
    <button className={`pc-c ${x.state}${on ? " on" : ""}${today ? " today" : ""}`} onClick={pick} aria-pressed={on} title={says(x) || undefined}
      style={x.p && x.state !== "closed" ? { background: `color-mix(in srgb, var(${x.p > 0 ? "--green" : "--red"}) ${s}%, var(--panel))` } : undefined}>
      <i>{+x.d.slice(8)}{x.flow ? <u title="Deposit or withdrawal, not counted as P&L"> $</u> : null}</i>
      <b className="num">{x.state === "closed" ? "Closed" : x.p != null ? `${text}${x.partial.length ? "*" : ""}` : x.state === "missing" ? "Missing" : x.state === "first" ? "Start" : ""}</b>
      {x.state === "closed" && !!x.p && <em className={`num ${signClass(x.p)}`}>{text}{x.partial.length ? "*" : ""}</em>}
      {x.since && <em>since {day(x.since)?.slice(4)}</em>}
    </button>
  );
}

/** Each account's net value over a year, one line each in its own money, and how far it is under its high. Deposits move it. */
function Worth({ nav, accounts, c }: { nav: Record<string, { d: string; v: number }[]>; accounts: string[]; c: Cal }) {
  const lines = accounts.map((a) => ({ a, p: (nav[a] ?? []).slice(-252) })).filter((x) => x.p.length > 1);
  if (!lines.length) return <p className="muted">No net value history yet.</p>;
  const k = (v: number) => (Math.abs(v) >= 1000 ? `${Math.round(v / 1000)}k` : String(v));
  return <><Chart style={{ flex: "1 1 0", height: "auto", minHeight: 0 }} option={{ animation: false, grid: { left: 42, right: 10, top: lines.length > 1 ? 20 : 8, bottom: 20 }, legend: { show: lines.length > 1, top: 0, right: 0, itemWidth: 14, itemHeight: 6 }, tooltip: { trigger: "axis", valueFormatter: (v) => money(Number(v)) ?? "" }, xAxis: { type: "time", axisLabel: { hideOverlap: true } }, yAxis: { type: "value", scale: true, splitNumber: 3, axisLabel: { formatter: k } },
    series: lines.map((x) => ({ name: x.a, type: "line" as const, showSymbol: false, data: x.p.map((p) => [p.d, p.v]) })) }} />
    <p className="muted">{lines.map((x) => { const top = Math.max(...x.p.map((p) => p.v)), now = x.p[x.p.length - 1].v; return `${lines.length > 1 ? `${x.a} ` : ""}${now >= 0.9995 * top ? "at its high" : `${pct(100 * (1 - now / top), false, 1)} under its high`}${c.currency[x.a] ? `, ${c.currency[x.a]}` : ""}`; }).join(" · ")}. Deposits move it too.</p></>;
}

function DayPanel({ c, accounts, d, back }: { c: Cal; accounts: string[]; d: string | null; back?: () => void }) {
  if (!d) return <div className="panel pc-d"><span className="muted">No day with a figure this month.</span></div>;
  const byDay = new Map(c.days.map((x) => [x.d, x])), rec = byDay.get(d), x = cellOf(c, accounts, d, byDay);
  const mv = moved(rec, accounts, x.p, 6), top = Math.max(1, ...(mv?.rows ?? []).map((r) => Math.abs(r.p ?? 0)), Math.abs(mv?.rest ?? 0));
  const rows = accounts.map((a) => ({ a, r: rec?.a[a] })).filter((y) => y.r);
  const line = (k: string, p: number | null, dim = false) => (
    <div key={k} className={`pc-b${dim ? " rest" : ""}`} title={dim ? "What the tickers above don't explain: smaller tickers, interest, fees, currency, and closing marks that differ" : undefined}><span>{k}</span>
      <i>{p != null && <u className={p >= 0 ? "g" : "r"} style={{ width: `${(50 * Math.abs(p)) / top}%`, [p >= 0 ? "left" : "right"]: "50%" }} />}</i>
      <b className={`num ${signClass(p)}`} title={p == null ? "A contract had no value" : undefined}>{pnl0(p) ?? DASH}</b></div>
  );
  return (
    <div className="panel pc-d">
      <div className="ph"><h3>{day(d, true)}{d === c.live ? " · so far" : ""}{back && <button className="link" style={{ fontWeight: 400, marginLeft: 10 }} onClick={back}>Whole month</button>}</h3><b className={`num pc-tot ${signClass(x.p)}`}>{pnl(x.p) ?? DASH}{x.pct != null && <small> {pct(x.pct, true, 2)}</small>}</b></div>
      {x.state !== "day" && <p className="muted">{x.state === "future" ? "Still to come." : `${says(x)}.`}</p>}
      {x.since && <p className="warnc">Covers every session after {day(x.since)}: the ones in between were not captured.</p>}
      {x.two && <p className="warnc">From IBKR's statement to the hub's own reading: the two can differ, so this day is only about right until the statement covers it.</p>}
      {x.partial.length > 0 && <p className="warnc">No figure for {x.partial.join(", ")}: left out of the sum.</p>}
      {rows.length > 0 && <table><thead><tr><th>Account</th><th className="r">P&L</th><th className="r" title="Net value the day started from, after deposits">Start</th><th className="r">Close</th><th className="r">Deposits</th></tr></thead>
        <tbody>{rows.map(({ a, r }) => <tr key={a}><td><b>{a}</b></td><td className={`r num ${signClass(r!.p)}`}>{pnl0(r!.p) ?? DASH}</td><td className="r num">{money(r!.b) ?? DASH}</td><td className="r num">{money(r!.n) ?? DASH}</td><td className="r num">{r!.f ? pnl0(r!.f) : ""}</td></tr>)}</tbody></table>}
      {x.spx != null && <p className="muted">S&P 500 {x.since ? "over the same days" : "that day"} <b className={`num ${signClass(x.spx)}`}>{pct(x.spx, true, 2)}</b></p>}
      {mv && <div className="pc-bs"><h4>What moved it</h4>{mv.rows.map((r) => line(r.s, r.p))}{mv.rest != null && line("Everything else", mv.rest, true)}</div>}
      {!mv && x.state === "day" && <p className="muted">Which tickers moved it was not kept for this day. The hub keeps it from now on.</p>}
    </div>
  );
}

function Year({ ms, at, pick, bare }: { bare?: boolean; ms: ReturnType<typeof monthOf>[]; at: string; pick: (k: string) => void }) {
  const top = Math.max(1, ...ms.map((m) => Math.abs(m.p ?? 0)));
  return (
    <div className={bare ? "pc-y" : "panel pc-y"}>{!bare && <h4>Month by month</h4>}<div>
      {ms.map((m) => (
        <button key={m.key} className={m.key === at ? "on" : ""} onClick={() => pick(m.key)} title={`${name(m.key)}: ${pnl0(m.p) ?? "no figure"}${m.pct != null ? ` (${pct(m.pct, true, 2)})` : ""}`}>
          <i>{m.p != null && <u className={m.p >= 0 ? "g" : "r"} style={{ height: `${(50 * Math.abs(m.p)) / top}%`, [m.p >= 0 ? "bottom" : "top"]: "50%" }} />}</i><span>{MO[+m.key.slice(5, 7) - 1]}</span>
        </button>))}
    </div></div>
  );
}
