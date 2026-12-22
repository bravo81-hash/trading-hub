import { useEffect, useMemo, useRef, useState } from "react";
import { AREAS, find, KEYS, resolve } from "./nav";

// Ctrl+K: every screen, found by its name, its area or what it is for ("gap", "how much room", "statement").
export type Command = { id: string; label: string; hint?: string; say?: string; run: () => void };

const registry: (() => Command[])[] = [];
/** Chunks call this to add searchable items (tickers, trades, rules). */
export function registerCommands(fn: () => Command[]) { registry.push(fn); }

export function CommandPalette({ onClose, onGo, hide }: { onClose: () => void; onGo: (at: string) => void; hide?: ReadonlySet<string> }) {
  const [q, setQ] = useState("");
  const [i, setI] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => input.current?.focus(), []);

  const hits = useMemo<Command[]>(() => {
    const key = Object.fromEntries(KEYS.map((k) => [resolve(k.at) ?? k.at, k.key]));
    const extra = registry.flatMap((f) => f()).filter((c) => c.label.toLowerCase().includes(q.toLowerCase()));
    const desk: Command = { id: "desk", label: "Desk page", hint: "Ideas", say: "The standalone planner, playbooks and Visual Lab.", run: () => { location.href = "/desk"; } };
    return [...find(q).filter((x) => !hide?.has(x.at)).map((x) => ({ id: x.at, label: x.label, say: x.say, hint: `${x.area.label}${x.area.groups.length > 1 && x.group.label !== x.label ? ` › ${x.group.label}` : ""}${key[x.at] ? ` · g ${key[x.at]}` : ""}`, run: () => onGo(x.at) })),
      ...("desk page planner playbooks visual lab".includes(q.toLowerCase().trim()) ? [desk] : []), ...extra];
  }, [q, onGo, hide]);
  const shown = hits.slice(0, 11);

  const pick = (c?: Command) => { if (c) { c.run(); onClose(); } };
  return (
    <div className="overlay" onClick={onClose}>
      <div className="palette find" onClick={(e) => e.stopPropagation()}>
        <input ref={input} value={q} placeholder="Find a screen: limits, gap, journal, VIX…" onChange={(e) => { setQ(e.target.value); setI(0); }}
          onKeyDown={(e) => {
            if (e.key === "Escape") onClose();
            else if (e.key === "ArrowDown") { e.preventDefault(); setI((x) => Math.min(x + 1, shown.length - 1)); }
            else if (e.key === "ArrowUp") { e.preventDefault(); setI((x) => Math.max(x - 1, 0)); }
            else if (e.key === "Enter") pick(shown[i]);
          }} />
        <ul>
          {shown.length === 0 && <li className="muted">Nothing by that name</li>}
          {shown.map((c, n) => (
            <li key={c.id} className={n === i ? "on" : ""} onMouseEnter={() => setI(n)} onClick={() => pick(c)}>
              <span className="clip1"><b>{c.label}</b>{c.say && <span className="muted"> {c.say}</span>}</span><span className="dim" style={{ whiteSpace: "nowrap" }}>{c.hint}</span>
            </li>
          ))}
        </ul>
        {hits.length > shown.length && <div className="note" style={{ padding: "4px 10px" }}>{hits.length - shown.length} more: keep typing</div>}
      </div>
    </div>
  );
}

export const KEY_HELP = [
  ["Ctrl K", "Find any screen by name or by what it is for"],
  ["g then letter", [...AREAS.map((a) => `${a.key} ${a.label}`), ...KEYS.slice(AREAS.length + 1).map((k) => `${k.key} ${k.label}`)].join(" · ")],
  ["1 to 4", "On Today: Ready?, Open trades, New trades, Stage and finish"],
  ["j / k", "On Today: next or previous item in the list"],
  ["a", "Next account"],
  ["r", "Refresh what is not current on this screen"],
  ["Esc", "Close drawer or dialog"],
  ["?", "This help"],
];
