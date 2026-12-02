import { useEffect, useMemo, useRef, useState } from "react";
import { ALL } from "./tabs";

// Ctrl+K. Pages today; tickers, trades and rules register here as their chunks land.
export type Command = { id: string; label: string; hint?: string; run: () => void };

const registry: (() => Command[])[] = [];
/** Chunks call this to add searchable items (tickers, trades, rules). */
export function registerCommands(fn: () => Command[]) { registry.push(fn); }

export function CommandPalette({ onClose, onTab }: { onClose: () => void; onTab: (id: string) => void }) {
  const [q, setQ] = useState("");
  const [i, setI] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => input.current?.focus(), []);

  const all = useMemo<Command[]>(() => [
    ...ALL.map((t) => ({ id: `tab:${t.id}`, label: t.label, hint: `page · g ${t.key}`, run: () => onTab(t.id) })),
    ...registry.flatMap((f) => f()),
  ], [onTab]);
  const hits = all.filter((c) => c.label.toLowerCase().includes(q.toLowerCase())).slice(0, 30);

  const pick = (c?: Command) => { if (c) { c.run(); onClose(); } };
  return (
    <div className="overlay" onClick={onClose}>
      <div className="palette" onClick={(e) => e.stopPropagation()}>
        <input ref={input} value={q} placeholder="Ticker, trade, rule or page…" onChange={(e) => { setQ(e.target.value); setI(0); }}
          onKeyDown={(e) => {
            if (e.key === "Escape") onClose();
            else if (e.key === "ArrowDown") { e.preventDefault(); setI((x) => Math.min(x + 1, hits.length - 1)); }
            else if (e.key === "ArrowUp") { e.preventDefault(); setI((x) => Math.max(x - 1, 0)); }
            else if (e.key === "Enter") pick(hits[i]);
          }} />
        <ul>
          {hits.length === 0 && <li className="muted">No match</li>}
          {hits.map((c, n) => (
            <li key={c.id} className={n === i ? "on" : ""} onMouseEnter={() => setI(n)} onClick={() => pick(c)}>
              <span>{c.label}</span><span className="dim">{c.hint}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

export const KEY_HELP = [
  ["Ctrl K", "Find a ticker, trade, rule or page"],
  ["g then letter", ALL.map((t) => `${t.key} ${t.label}`).join(" · ")],
  ["a", "Next account"],
  ["r", "Refresh"],
  ["Esc", "Close drawer or dialog"],
  ["?", "This help"],
];
