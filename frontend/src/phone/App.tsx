import { useCallback, useEffect, useState } from "react";
import { Book } from "./Book";
import { Desk } from "./Desk";
import { enqueue, fetchSnapshot, flush, J, newNote, Note, Pair, queued, sentLocal, takePairing, unpair } from "./data";
import { demo } from "./demo";
import { Market } from "./Market";
import { Compose, Draft, NoteList } from "./Notes";
import { Plan } from "./Plan";
import { Review } from "./Review";
import { AsOfStrip, SyncBar, Today } from "./Today";
import { Sheet } from "./ui";

const SCREENS = [
  { id: "today", label: "Today", icon: "◉" },
  { id: "book", label: "Book", icon: "▤" },
  { id: "market", label: "Market", icon: "∿" },
  { id: "plan", label: "Plan", icon: "◎" },
  { id: "review", label: "Review", icon: "▦" },
  { id: "desk", label: "Desk", icon: "◈" },
] as const;
type Screen = (typeof SCREENS)[number]["id"];

function useWide(): boolean {
  const q = "(min-width: 600px)";
  const [w, setW] = useState(() => matchMedia(q).matches);
  useEffect(() => {
    const m = matchMedia(q), on = () => setW(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return w;
}

export function App() {
  const [pair, setPair] = useState<Pair | null>(() => takePairing());
  const [data, setData] = useState<J>(null);
  const [from, setFrom] = useState<"network" | "cache" | "demo">("demo");
  const [err, setErr] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const [screen, setScreen] = useState<Screen>(() => (localStorage.getItem("hubPhone.screen") as Screen) || "today");
  const [nonce, setNonce] = useState(0);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [notes, setNotes] = useState(false);
  const [q, setQ] = useState<Note[]>(queued);
  const wide = useWide();

  const load = useCallback(async () => {
    if (!pair) { setData(demo()); setFrom("demo"); return; }
    setBusy(true);
    try {
      await flush(pair);
      setQ(queued());
      const r = await fetchSnapshot(pair);
      setData(r.data); setFrom(r.from); setErr(r.error);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      // Keep what is already on screen; only an empty app falls back to the demo.
      setData((cur: J) => { if (cur) return cur; setFrom("demo"); return demo(); });
    } finally { setBusy(false); }
  }, [pair]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const vis = () => { if (document.visibilityState === "visible") load(); };
    document.addEventListener("visibilitychange", vis);
    const t = setInterval(() => { if (document.visibilityState === "visible") load(); }, 5 * 60e3);
    return () => { document.removeEventListener("visibilitychange", vis); clearInterval(t); };
  }, [load]);

  const go = (s: string, sub?: string) => {
    if (sub) localStorage.setItem(`hubPhone.sub.${s}`, sub);
    localStorage.setItem("hubPhone.screen", s);
    setScreen(s as Screen); setNonce((n) => n + 1);
  };
  const onNote = (ref: string, kind: Note["kind"] = "note") => setDraft({ kind, ref });
  const send = async (n: { kind: Note["kind"]; text: string; ref?: string; tag?: string }) => {
    setDraft(null);
    if (from === "demo" && !pair) return;
    enqueue(newNote(n.kind, n.text, n.ref, n.tag));
    setQ(queued());
    await flush(pair);
    setQ(queued());
  };

  if (!data) return <div className="pboot">Opening…</div>;
  const props = { d: data, wide, onNote };
  const body = (
    <main key={`${screen}-${nonce}`} className="pmain">
      {screen === "today" && <Today d={data} wide={wide} go={go} pending={q.length} />}
      {screen === "book" && <Book {...props} />}
      {screen === "market" && <Market d={data} wide={wide} />}
      {screen === "plan" && <Plan {...props} />}
      {screen === "review" && <Review d={data} wide={wide} />}
      {screen === "desk" && <Desk d={data} />}
    </main>
  );
  const nav = (
    <nav className={wide ? "prail" : "pnav"}>
      {SCREENS.map((s) => (
        <button key={s.id} className={s.id === screen ? "on" : ""} onClick={() => go(s.id)}><i>{s.icon}</i><span>{s.label}</span></button>
      ))}
      <button className={notes ? "on" : ""} onClick={() => setNotes(true)}><i>✎</i><span>Notes{q.length ? ` ·${q.length}` : ""}</span></button>
    </nav>
  );
  return (
    <div className={`papp ${wide ? "wide" : "narrow"}`}>
      {wide && nav}
      <div className="pcol">
        <SyncBar d={data} from={from} err={err} onRefresh={load} busy={busy} />
        <AsOfStrip d={data} screen={screen} />
        {body}
      </div>
      {!wide && nav}
      <Sheet open={!!draft} onClose={() => setDraft(null)} title="New note for the PC">{draft && <Compose draft={draft} onSend={send} demo={!pair} />}</Sheet>
      <Sheet open={notes} onClose={() => setNotes(false)} title="Notes for the PC">
        <button className="pbtn primary grow0" onClick={() => setDraft({ kind: "note" })}>+ New note</button>
        <NoteList d={data} queued={q} sent={sentLocal()} />
        <div className="rowx">
          {pair ? <button className="pbtn" onClick={() => { if (confirm("Forget this phone's pairing? You'll need the QR code from the hub again.")) { unpair(); setPair(null); setNotes(false); } }}>Unpair this phone</button>
            : <span className="dim tiny">Not paired: open System → Phone on the hub and scan the QR code.</span>}
        </div>
      </Sheet>
    </div>
  );
}
