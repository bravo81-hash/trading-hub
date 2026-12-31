// The bar on top of every phone screen: how old the PC's copy is, and whether what this screen shows is from today's
// session (asof.ts). Tap it for every reading's own time and the reason when one is old. Notes sit beside it.
import { asOf, freshness, Part, reading } from "./asof";
import type { J } from "./data";
import { when } from "./h";
import { Dot, Sheet } from "./ui";
import { BUILD } from "./version";

const Pill = ({ p }: { p: Part }) => <span className={`fpill ${p.tone}`}><Dot t={p.tone} />{p.text}</span>;

export function SyncBar({ d, page, from, err, now, busy, notes, onOpen, onNotes, onRefresh, onAlerts, bell, day, onDay }: { d: J; page: string; from: string; err?: string; now: number; busy: boolean; notes: number; onOpen: () => void; onNotes: () => void; onAlerts: () => void; bell: boolean; day: boolean; onDay: () => void; onRefresh: () => void }) {
  const f = freshness(d, page, from, err, now);
  return (
    <div className="psync">
      <button className="fpills" onClick={onOpen} aria-label="How fresh is this?"><Pill p={f.pc} />{f.read && <Pill p={f.read} />}</button>
      <span className="spacer" />
      <button className="syncb bell" onClick={onDay} aria-label={day ? "Night colors" : "Day colors"}><svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">{day ? <path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z" /> : <><circle cx="12" cy="12" r="4.2" /><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4" /></>}</svg></button>
      <button className={`syncb bell${bell ? " on" : ""}`} onClick={onAlerts} aria-label={bell ? "Alerts are on" : "Alerts are off"}><svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7 2.5 7h-17S6 15 6 9M10 20a2.2 2.2 0 0 0 4 0" />{!bell && <path d="M4 3l16 18" />}</svg></button>
      <button className="syncb" onClick={onNotes} aria-label="Notes for the PC">✎{notes > 0 && <b className="pbadge hot">{notes}</b>}</button>
      <button className={`syncb${busy ? " spin" : ""}`} onClick={onRefresh} aria-label="Get the newest copy">↻</button>
    </div>
  );
}

const ROWS: [string, string][] = [["pnl", "P&L and net value"], ["risk", "Greeks and margin"], ["risk/trades", "Open trades"], ["risk/plans", "Exit plans"], ["risk/book", "What-if"], ["stocks/held-plans", "Stocks held"]];

export function FreshSheet({ onNew, open, onClose, d, from, err, now, onRefresh }: { open: boolean; onClose: () => void; d: J; from: string; err?: string; now: number; onRefresh: () => void; /** to the new layout; not there when he is in it */ onNew?: () => void }) {
  const one = (v: string) => ({ at: d?.read_at?.[v] ?? ((d?.kept?.views ?? []).includes(v) ? d.kept.at : null), why: d?.missing?.[v] ?? d?.kept?.why?.[v] ?? null });
  const line = (label: string, at: string | null | undefined, why?: string | null) => {
    const p: Part = at && !Number.isNaN(Date.parse(at)) ? reading(at, d, now) : { text: "not read", tone: "warn" };
    return <li key={label}><Dot t={p.tone} /><div><b>{label}</b><span>{p.text}</span>{at && <span className="dim tiny">{when(at)}</span>}{why && <span className="am tiny">{why}</span>}</div></li>;
  };
  const c = d?.hub?.computer, pc = c?.name ? `The ${c.name}` : "The PC";
  const f = freshness(d, "today/do", from, err, now), whole = asOf(d, "today/do");
  return (
    <Sheet open={open} onClose={onClose} title="How fresh is this?">
      {from === "demo" ? <p>Made-up data: this phone is not paired. Open System → Phone on the hub and scan the QR code.</p> : <>
        <p>{f.pc.tone === "warn" ? c?.other ? `Neither the ${c.name} nor the ${c.other} has sent a new copy. Is one of them on?` : `${pc} has not sent a new copy. Is it on, with the hub running?` : whole?.kept || whole?.late ? `${pc} is up, but it could not read TWS again.` : `${pc} sends a new copy every few minutes while the hub runs.`}{err ? ` ${err}` : ""}</p>
        <ul className="freshl">
          <li><Dot t={f.pc.tone} /><div><b>Copy from the {c?.name ?? "PC"}</b><span>{f.pc.text}</span><span className="dim tiny">{when(d?.built)} · TWS was {d?.hub?.tws ?? "unknown"}</span></div></li>
          {c?.other && <li><Dot t={c.warn ? "warn" : "n"} /><div><b>Your other computer: {c.other}</b><span>{c.warn ?? (c.other_on ? (c.behind ? "on, getting the newest copy" : "on, ready to take over") : "off, it catches up when it starts")}</span></div></li>}
          {d?.hub?.prep && d.hub.prep.phase !== "off" && f.pc.tone !== "warn" && <li><Dot t={d.hub.prep.tone === "a" ? "warn" : d.hub.prep.tone === "g" ? "ok" : "n"} /><div><b>Ready for your last hour</b><span>{d.hub.prep.text}</span></div></li>}
          {ROWS.map(([v, l]) => { const x = one(v); return line(l, x.at, x.why); })}
          {line("SPX and RUT option quotes", d?.index?.chain_ts)}
          <li><Dot t="n" /><div><b>Daily closes</b><span>{d?.market?.term?.date ? freshness(d, "ideas/market", "network", undefined, now).read?.text : "not read"}</span></div></li>
        </ul></>}
      <span className="spacer" />
      {BUILD && <p className="dim tiny">This app was made {when(BUILD.at)} ({BUILD.sha}). It moves to a newer version by itself when you open it.</p>}
      <button className="pbtn primary grow0" onClick={() => { onRefresh(); onClose(); }}>Get the newest copy</button>
      {onNew && <button className="pbtn grow0" onClick={onNew}>Try the new look</button>}
    </Sheet>
  );
}
