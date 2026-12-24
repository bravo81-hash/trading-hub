// The parts of the Alerts page that the PC and the phone share: the day as a bar, the hours, what to hear about, and what was sent (N16).
import { DAY, hhmm, meaning, mins, session, spans, TIMES, type AlertCfg, type Sent } from "./hours";

export const WHAT: { k: "target" | "stop" | "date" | "own" | "dip"; icon: string; tone: string; label: string; say: string }[] = [
  { k: "target", icon: "◎", tone: "--green", label: "Target", say: "The trade has made what its plan asks for" },
  { k: "stop", icon: "■", tone: "--red", label: "Stop or exit line", say: "A stop, a price line or a market rule" },
  { k: "date", icon: "◷", tone: "--amber", label: "Exit date or roll", say: "Days left, a short leg to roll, an event, or too slow" },
  { k: "own", icon: "✎", tone: "--violet", label: "Your own alerts", say: "The conditions you set on Book › My alerts" },
  { k: "dip", icon: "↘", tone: "--blue", label: "Index dips", say: "Buy or sell SPY, QQQ or IWM at the next US open" },
];

export function HoursBar({ c, now }: { c: AlertCfg; now: Date }) {
  const pc = (m: number) => `${(100 * m) / DAY}%`, [a, b] = session(now);
  const w = new Intl.DateTimeFormat("en-GB", { timeZone: "Australia/Melbourne", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(now);
  return (
    <div className="hb" role="img" aria-label={`Alerts from ${c.from} to ${c.to}. US session ${hhmm(a)} to ${hhmm(b)}.`}>
      <div className="hb-l num">{[0, 6, 12, 18, 24].map((h) => <span key={h} style={{ left: pc(h * 60) }}>{String(h).padStart(2, "0")}</span>)}</div>
      <div className="hb-t us">{spans(a, b).map(([x, y]) => <i key={x} style={{ left: pc(x), width: pc(y - x) }} />)}</div>
      <div className={`hb-t on ${c.on ? "" : "off"}`}>{spans(mins(c.from), mins(c.to)).map(([x, y]) => <i key={x} style={{ left: pc(x), width: pc(y - x) }} />)}<b style={{ left: pc(mins(w)) }} title={`Now ${w} in Melbourne`} /></div>
      <div className="hb-k"><span><i className="us" />US session {hhmm(a)}–{hhmm(b)}</span><span><i className="on" />Alerts {c.from === c.to ? "all day" : `${c.from}–${c.to}`}</span><span><i className="now" />Now</span></div>
    </div>
  );
}

/** Hours and switches. `set` gets the changed settings; nothing is sent from here. */
export function AlertForm({ c, now, set }: { c: AlertCfg; now: Date; set: (c: AlertCfg) => void }) {
  const pick = (k: "from" | "to") => <select className="input num" value={c[k]} onChange={(e) => set({ ...c, [k]: e.target.value })} aria-label={k === "from" ? "Alerts from" : "Alerts until"}>
    {[...new Set([...TIMES, c[k]])].sort().map((t) => <option key={t}>{t}</option>)}</select>;
  return (
    <>
      <HoursBar c={c} now={now} />
      <div className="al-h"><span>From</span>{pick("from")}<span>until</span>{pick("to")}<span className="muted">Melbourne</span></div>
      <p className="al-m">{meaning(c, now)}</p>
      <div className="al-w">{WHAT.filter((w) => c[w.k] !== undefined).map((w) => (
        <button key={w.k} type="button" role="switch" aria-checked={c[w.k]} className={c[w.k] ? "on" : ""} style={{ "--t": `var(${w.tone})` } as React.CSSProperties} onClick={() => set({ ...c, [w.k]: !c[w.k] })}>
          <i className="ic">{w.icon}</i><span><b>{w.label}</b><em>{w.say}</em></span><i className="sw" /></button>))}</div>
    </>
  );
}

const at = (iso: string) => new Date(iso).toLocaleString("en-AU", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "Australia/Melbourne" }).replace(",", "");
export function SentRow({ a, onOpen }: { a: Sent; onOpen?: () => void }) {
  const w = WHAT.find((x) => x.k === a.grp) ?? WHAT[0];
  return (
    <div className={`al-r${onOpen ? " tap" : ""}`} style={{ "--t": `var(${w.tone})` } as React.CSSProperties} onClick={onOpen} role={onOpen ? "button" : undefined}>
      <i className="ic">{w.icon}</i><div><b>{a.title}</b><span>{a.text}</span></div>
      <em className="num">{a.sent ? at(a.sent) : a.cleared ? "Not sent: no longer true" : "Waits for your hours"}</em>
    </div>
  );
}
