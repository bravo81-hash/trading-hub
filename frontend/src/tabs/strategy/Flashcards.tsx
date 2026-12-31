// Ideas › Strategies › Flashcards (G34): the trade plans as cards to learn. Turn one, say if you knew it; what you missed comes back.
import { useEffect, useState } from "react";
import { goWith } from "../../ui/route";
import { Face } from "./Face";
import type { Library } from "./logic";
import { deck, type Mode } from "./plans";
import { picsOf, Picker } from "./TradePlans";
import { useDeck } from "./useDeck";

const KEY = "hub.cards";
export function Flashcards({ lib, id }: { lib: Library; id: string | null }) {
  const { rows, groups } = lib.plans, [mode, setMode] = useState<Mode>("ask"), one = rows.find((r) => r.id === id), on = one ? one.id : groups.some((g) => g.id === id) ? id! : "all";
  const d = useDeck(rows, mode, on, KEY), p = d.cur && rows.find((r) => r.id === d.cur!.sid)!, pics = picsOf(lib), go = (x: string | null) => goWith("strategy", "cards", { id: x });
  useEffect(() => {
    const f = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || e.repeat || (e.target as HTMLElement).closest("input,select,textarea,[role=dialog]")) return;
      const act: Record<string, () => void> = { " ": d.flip, ArrowRight: d.next, ArrowLeft: d.back, "1": d.again, "2": d.got };
      if (d.cur && act[e.key] && ((e.key !== "1" && e.key !== "2") || d.flipped)) { e.preventDefault(); act[e.key](); }
    };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  });
  const knows = (sid: string) => { const xs = deck(rows, mode, sid); return [xs.filter((c) => d.known[c.id]).length, xs.length]; };
  return (
    <div className="tp fit">
      <Picker lib={lib} cur={one ?? p ?? rows[0]} on={go} sub={(r) => { const [n, all] = knows(r.id); return <span className="fc-prog" title={`${n} of ${all} known`}>{Array.from({ length: all }, (_, i) => <i key={i} className={i < n ? "on" : ""} />)}</span>; }} />
      <section className="panel fc-main">
        <header>
          <button className={`chip ${on === "all" ? "on" : ""}`} onClick={() => go(null)}>All</button>{groups.map((g) => <button key={g.id} className={`chip ${on === g.id ? "on" : ""}`} onClick={() => go(g.id)}>{g.label}</button>)}{one && <span className="chip on">{one.name}</span>}
          <span className="spacer" />
          <button className={`chip ${mode === "ask" ? "on" : ""}`} onClick={() => setMode("ask")} title="One short question a card">Questions</button><button className={`chip ${mode === "plan" ? "on" : ""}`} onClick={() => setMode("plan")} title="One card a strategy, with everything on the back">Whole plans</button>
          <button className={`chip ${d.mix ? "on" : ""}`} onClick={d.shuffle}>Shuffle</button><button className="chip" onClick={d.restart} title="Forget what you marked as known in this deck">Start again</button>
        </header>
        <div className="fc-bar"><div><i style={{ width: `${d.cards.length ? (100 * d.done) / d.cards.length : 0}%` }} /></div><span className="num">{d.done} of {d.cards.length} known</span></div>
        {d.cur && p ? <>
          <Face c={d.cur} p={p} pic={pics[p.id] ?? null} flipped={d.flipped} onFlip={d.flip} group={groups.find((g) => g.id === p.group)!.say} />
          <footer><button className="btn" onClick={d.back} aria-label="Previous card" title="←">←</button>
            {d.flipped ? <><button className="fc-no" onClick={d.again}>Again <kbd>1</kbd></button><button className="fc-yes" onClick={d.got}>I knew it <kbd>2</kbd></button></> : <button className="fc-turn" onClick={d.flip}>Turn the card <kbd>space</kbd></button>}
            <button className="btn" onClick={d.next} aria-label="Next card" title="→">→</button></footer>
        </> : <div className="fc-done"><b>✓</b><h2>You know all {d.cards.length}</h2><p className="muted">Pick another set, or start this one again.</p><button className="btn primary" onClick={d.restart}>Start again</button></div>}
      </section>
    </div>
  );
}
