// How a price says it is live (C30): a green dot that beats, or how old it is.
import { liveTone, liveWord, type Live, type LiveRow } from "../shell/live";
import { useLive } from "../shell/useLive";
import { num, pct, signClass } from "./fmt";

/** "● live" or "40 s" beside a trade's figures. Nothing while the market is closed: the page's own times say it then. */
export function LiveMark({ r, d, dot }: { r: LiveRow | undefined; d: Live | null; /** Only the dot when it is live, for a table. */ dot?: boolean }) {
  const word = d?.on && r ? liveWord(r, d.now) : null;
  if (!word || !r) return null;
  const tip = r.live ? "Live: every option in it streams from TWS now" : `The oldest option price in it was read ${word} ago. The rest of the book is read in rounds; open the trade and it goes live`;
  return <span className={`lv ${liveTone(r, d!.now)}`} title={tip}>{r.live && <i />}{!(dot && r.live) && <span>{word}</span>}</span>;
}

const ALWAYS = ["SPX", "RUT", "VIX"];
/** SPX, RUT and VIX as they move, on every screen; a word on why not when the market is open and they don't. */
export function LiveQuotes({ open }: { open: boolean }) {
  const d = useLive();
  if (!d) return null;
  if (!d.on) return open && d.why ? <span className="lq-no" title={`Prices are read every few minutes instead.\n${d.why}`}>Not live: {d.why}</span> : null;
  return (
    <span className={`lq num ${d.limited ? "few" : ""}`} title={`${d.lines} prices stream from TWS now.${d.on_screen && d.on_screen[0] < d.on_screen[1] ? `\n${d.on_screen[0]} of the ${d.on_screen[1]} trades on this screen stream; the others are read in turns, each with its age.` : ""}${d.limited ? `\n${d.limited}` : ""}`}>
      {ALWAYS.map((s) => { const q = d.quotes[s]; return q ? <span key={s} className={q.live ? "" : "off"} title={q.live ? undefined : `Read ${liveWord(q, d.now)} ago`}><i>{s}</i> <b>{num(q.px, 2)}</b>{q.chg_pct != null && <em className={s === "VIX" ? "" : signClass(q.chg_pct)}>{pct(q.chg_pct, true, 2)}</em>}</span> : null; })}
      {d.limited && <span className="wa">fewer live</span>}
    </span>
  );
}
