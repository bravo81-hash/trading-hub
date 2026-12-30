// Every limit "Keep" would change, in every account, beside the button that does it (BUG-209): what is in force, what it becomes, and from when.
// Switching one off is said in red and first, because an empty box is easy to overlook and a limit that is off warns about nothing.
import { useState } from "react";
import { Pill } from "../../../ui/components";
import { cellKey, isOff, ROWS, without, type Change, type Draft, type Num } from "./limitRules";

export function KeepList({ ch, draft, edit, move, show = 6 }: { ch: Change[]; draft: Draft; edit: (d: Draft) => void; move: number; show?: number }) {
  const [all, setAll] = useState(false), rows = [...ch].sort((a, b) => Number(isOff(b)) - Number(isOff(a))), cut = all || rows.length <= show ? rows.length : show - 1;
  const say = (c: Change, v: Num) => { const r = ROWS.find((x) => cellKey(x, c.acct ?? "") === c.key), usual = c.key.startsWith("ids:") ? "4" : c.key.startsWith("bad:") ? "28" : null; return v == null ? usual ?? "off" : `${v}${r?.unit === "ids" ? "" : "%"}`; };
  return (
    <div className="lm-ch num" role="group" aria-label="What would change">
      {rows.slice(0, cut).map((c) => <div key={c.key} className={isOff(c) ? "off" : ""}><span title={c.label}>{c.acct && <b>{c.acct}</b>} {c.key.startsWith("stress") ? `A ${move}% day` : c.label}</span><em>{say(c, c.from)} → <b>{say(c, c.to)}</b></em>{isOff(c) ? <Pill tone="r">Switches off</Pill> : <span className="muted">{c.now ? "now" : "next session"}</span>}<button className="link" onClick={() => edit(without(draft, c.key))} aria-label={`Leave ${c.label}${c.acct ? ` in ${c.acct}` : ""} as it is`} title="Leave this one as it is">✕</button></div>)}
      {cut < rows.length && <button className="link" onClick={() => setAll(true)}>And {rows.length - cut} more</button>}
    </div>
  );
}
