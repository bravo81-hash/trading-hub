import { useState } from "react";
import type { J, Note } from "./data";
import { ago, arr } from "./h";
import { Chip, Paged, Pills } from "./ui";

export type Draft = { kind: Note["kind"]; ref?: string };
const TAGS = ["Last hour", "Idea", "Review", "Risk"];

export function Compose({ draft, onSend, demo }: { draft: Draft; onSend: (n: { kind: Note["kind"]; text: string; ref?: string; tag?: string }) => void; demo: boolean }) {
  const [kind, setKind] = useState<Note["kind"]>(draft.kind);
  const [ref, setRef] = useState(draft.ref ?? "");
  const [text, setText] = useState("");
  const [tag, setTag] = useState(TAGS[0]);
  const ok = kind === "watch" ? /^[A-Za-z.^]{1,8}$/.test(ref.trim()) : kind === "flag" ? !!ref.trim() : text.trim().length > 0;
  return (
    <div className="compose">
      <Pills value={kind} on={setKind} options={[{ id: "note", label: "Note" }, { id: "flag", label: "Flag a trade" }, { id: "watch", label: "Watch a ticker" }]} />
      <input className="pin" value={ref} onChange={(e) => setRef(kind === "watch" ? e.target.value.toUpperCase() : e.target.value)}
        placeholder={kind === "watch" ? "Ticker, e.g. NVDA" : kind === "flag" ? "Trade, e.g. MGN#221" : "About (optional): trade or ticker"} />
      <textarea className="pin" rows={4} value={text} onChange={(e) => setText(e.target.value)} maxLength={2000}
        placeholder={kind === "watch" ? "Why (optional)" : kind === "flag" ? "What to look at (optional)" : "Your note for the PC"} />
      <div className="rowx">{TAGS.map((t) => <span key={t} className={`pchip ${t === tag ? "g" : "n"}`} onClick={() => setTag(t)}>{t}</span>)}</div>
      <button className="pbtn primary" disabled={!ok} onClick={() => onSend({ kind, text, ref: ref.trim() || undefined, tag })}>
        {demo ? "Save (demo: nothing is sent)" : "Send to the PC"}
      </button>
      <p className="dim tiny">Notes are encrypted on this phone and wait in your private sync repository. The hub picks them up on its next sync and puts them on Today: a flagged trade joins its list for the last hour. Nothing here can place or change an order.</p>
    </div>
  );
}

export function NoteList({ d, queued, sent }: { d: J; queued: Note[]; sent: Note[] }) {
  const onPc = new Map(arr(d?.inbox).map((n) => [n.id, n]));
  const real = (n: Note) => n.kind !== "alerts";      // his alert switches travel like a note but are none
  const rows = [
    ...queued.filter(real).map((n) => ({ ...n, st: "Waiting to send", t: "warn" })),
    ...sent.filter((n) => real(n) && !onPc.has(n.id)).map((n) => ({ ...n, st: "Sent · PC hasn't read it yet", t: "n" })),
    ...arr(d?.inbox).map((n) => ({ ...n, st: n.done_at ? "Done on the PC" : "On the PC", t: n.done_at ? "ok" : "review" })),
  ].sort((a, b) => String(b.created).localeCompare(String(a.created)));
  const [f, setF] = useState<"open" | "all">("open");
  const shown = rows.filter((r) => f === "all" || r.t !== "ok");
  return (
    <div className="col fill">
      <Pills value={f} on={setF} options={[{ id: "open", label: "Open" }, { id: "all", label: "All" }]} />
      {d?.missing?.inbox && <div className="tiny am">What the PC has done with your notes is not known: {d.missing.inbox}.</div>}
      <Paged items={shown} rowH={66} render={(n) => (
        <div key={n.id} className="jrow"><div className="tr-top"><b>{n.kind === "watch" ? `Watch ${n.ref}` : n.kind === "flag" ? `Flag ${n.ref}` : n.ref || "Note"}</b><Chip t={n.t}>{n.st}</Chip></div>
          <div className="tiny clamp2">{n.text || "—"}</div><div className="dim tiny">{n.tag ? `${n.tag} · ` : ""}{ago(n.created)}</div></div>
      )} empty="No notes yet. Tap + to write one." />
    </div>
  );
}
