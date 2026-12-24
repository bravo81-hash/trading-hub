import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alerts } from "./AlertsPage";
import { cameTrue, OwnAlerts, ownOf } from "./OwnAlerts";
import { asked, can, repair, standing } from "./alerts";
import { Book, BOOK } from "./Book";
import { enqueue, fetchSnapshot, flush, J, newNote, Note, Pair, queued, sentLocal, takePairing, unpair } from "./data";
import { demo } from "./demo";
import { withPlans } from "./demoPlan";
import { FreshSheet, SyncBar } from "./Fresh";
import { lostLine } from "./asof";
import { arr } from "./h";
import { Ideas, IDEAS } from "./Ideas";
import { flip, look, onPhoneLook, paint } from "./look";
import { Compose, Draft, NoteList } from "./Notes";
import { Review } from "./Review";
import { Today, TODAY } from "./Today";
import { flags } from "./todo";
import { Sheet, sheetOpen, subOf, Pills } from "./ui";
import { moveOn } from "./version";

// The same four areas as on the PC (shell/nav.ts), 23 Dec 2026.
const SCREENS = [
  { id: "today", label: "Today", icon: "◉" },
  { id: "book", label: "Book", icon: "▤" },
  { id: "ideas", label: "Ideas", icon: "◎" },
  { id: "review", label: "Review", icon: "▦" },
] as const;
type Screen = (typeof SCREENS)[number]["id"];

/** The screen to open: the one he left, also when it was one of the six screens of before. */
function lastScreen(): Screen {
  const s = localStorage.getItem("hubPhone.screen") ?? "today", was: Record<string, string> = { market: "market", plan: "index", desk: "strategies" };
  if (was[s]) { localStorage.setItem("hubPhone.sub.ideas", was[s]); localStorage.setItem("hubPhone.screen", "ideas"); return "ideas"; }
  return SCREENS.some((x) => x.id === s) ? (s as Screen) : "today";
}

/** The trade an alert was about, when a tap on it opened the app. */
function takeTrade(): string | null {
  const m = location.hash.match(/trade=([^&]+)/);
  if (!m) return null;
  history.replaceState(null, "", location.pathname + location.search);
  localStorage.setItem("hubPhone.sub.book", "trades"); localStorage.setItem("hubPhone.screen", "book");
  try { return decodeURIComponent(m[1]); } catch { return null; }
}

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
  const [trade, setTrade] = useState<string | null>(takeTrade);
  const [screen, setScreen] = useState<Screen>(lastScreen);
  const [nonce, setNonce] = useState(0);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [notes, setNotes] = useState(false);
  const [q, setQ] = useState<Note[]>(queued);
  const [fresh, setFresh] = useState(false);
  const [bell, setBell] = useState(false), [bellTab, setBellTab] = useState<"own" | "set">("set");
  const wide = useWide();
  const [day, setDay] = useState(look);
  useEffect(() => onPhoneLook(() => setDay(paint())), []);
  const busyHere = useRef(false);
  busyHere.current = !!draft || notes || bell || fresh;   // something is open that a new version must not close
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 30_000); return () => clearInterval(t); }, []);
  const [, setTurn] = useState(0);
  useEffect(() => { const f = () => setTurn((n) => n + 1); window.addEventListener("hubphone:sub", f); return () => window.removeEventListener("hubphone:sub", f); }, []);
  const page = `${screen}/${screen === "today" ? subOf("today", TODAY) : screen === "book" ? subOf("book", BOOK) : screen === "ideas" ? subOf("ideas", IDEAS) : ""}`;

  const load = useCallback(async () => {
    if (!pair) { setData(withPlans(demo())); setFrom("demo"); return; }
    setBusy(true);
    try {
      await flush(pair);
      setQ(queued());
      const r = await fetchSnapshot(pair);
      if (r.from === "network") repair(r.data?.push).then((again) => { if (again) flush(pair); }).catch(() => undefined);
      setData(r.data); setFrom(r.from); setErr(r.error); setNow(Date.now());
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      // Keep what is already on screen; only an empty app falls back to the demo.
      setData((cur: J) => { if (cur) return cur; setFrom("demo"); return withPlans(demo()); });
    } finally { setBusy(false); }
  }, [pair]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const vis = () => { if (document.visibilityState === "visible") { load(); moveOn(() => !busyHere.current && !sheetOpen()); } };
    moveOn(() => !busyHere.current && !sheetOpen());
    document.addEventListener("visibilitychange", vis);
    const t = setInterval(() => { if (document.visibilityState === "visible") load(); }, 5 * 60e3);
    return () => { document.removeEventListener("visibilitychange", vis); clearInterval(t); };
  }, [load]);

  const go = (s: string, sub?: string) => {
    setTrade(null);
    if (sub) localStorage.setItem(`hubPhone.sub.${s}`, sub);
    localStorage.setItem("hubPhone.screen", s);
    setScreen(s as Screen); setNonce((n) => n + 1);
  };
  const openTrade = (id: string) => { setBell(false); setNotes(false); setFresh(false); setDraft(null); go("book", "trades"); setTrade(id); };
  useEffect(() => {
    const on = (e: MessageEvent) => { if (e.data?.trade) { openTrade(String(e.data.trade)); load(); } };
    navigator.serviceWorker?.addEventListener("message", on);
    return () => navigator.serviceWorker?.removeEventListener("message", on);
  }, [load]); // eslint-disable-line react-hooks/exhaustive-deps
  const onNote = (ref: string, kind: Note["kind"] = "note") => setDraft({ kind, ref });
  const send = async (n: { kind: Note["kind"]; text: string; ref?: string; tag?: string }) => {
    setDraft(null);
    if (from === "demo" && !pair) { if (n.kind === "flag" && n.ref) setTried((x) => new Set(x).add(n.ref!)); return; }
    enqueue(newNote(n.kind, n.text, n.ref, n.tag));
    setQ(queued());
    await flush(pair);
    setQ(queued());
  };

  const [tried, setTried] = useState<Set<string>>(new Set());   // flags tried on the demo data: they go nowhere
  const flagged = useMemo(() => new Set([...flags(data, q, sentLocal()), ...tried]), [data, q, tried]);
  const waiting = q.filter((n) => n.kind !== "alerts").length + arr(data?.inbox).filter((n) => !n.done_at).length;

  const alertsOn = !!standing(data?.push, pair ? asked() : null).cfg?.on && (!pair || can() === "yes");

  if (!data) return <div className="pboot">Opening…</div>;
  const props = { d: data, wide, onNote, flagged }, lost = from === "demo" ? null : lostLine(data, page);
  const body = (
    <main key={`${screen}-${nonce}-${day}`} className="pmain">
      {screen === "today" && <Today {...props} go={go} onOwn={() => { setBellTab("own"); setBell(true); }} />}
      {screen === "book" && <Book {...props} open={trade} />}
      {screen === "ideas" && <Ideas {...props} />}
      {screen === "review" && <Review d={data} wide={wide} />}
    </main>
  );
  const nav = (
    <nav className={wide ? "prail" : "pnav"}>
      {SCREENS.map((s) => (
        <button key={s.id} className={s.id === screen ? "on" : ""} onClick={() => go(s.id)}><i>{s.icon}</i><span>{s.label}</span></button>
      ))}
    </nav>
  );
  return (
    <div className={`papp ${wide ? "wide" : "narrow"}`}>
      {wide && nav}
      <div className="pcol">
        <SyncBar d={data} page={page} from={from} err={err} now={now} busy={busy} notes={waiting} onOpen={() => setFresh(true)} onNotes={() => setNotes(true)} onRefresh={load} day={day === "light"} onDay={() => setDay(flip())} onAlerts={() => { setBellTab(ownOf(data).length ? "own" : "set"); setBell(true); }} bell={alertsOn} />
        {lost && <button className="plost" onClick={() => setFresh(true)}>{lost}</button>}
        {body}
      </div>
      {!wide && nav}
      <Sheet open={!!draft} onClose={() => setDraft(null)} title={draft?.kind === "flag" ? "Flag for the last hour" : "New note for the PC"}>{draft && <Compose draft={draft} onSend={send} demo={!pair} />}</Sheet>
      <FreshSheet open={fresh} onClose={() => setFresh(false)} d={data} from={from} err={err} now={now} onRefresh={load} />
      <Sheet open={bell} onClose={() => setBell(false)} title="Alerts">
        <Pills small value={bellTab} on={setBellTab} options={[{ id: "own", label: "Your own", n: cameTrue(data) }, { id: "set", label: "On this phone" }]} />
        {bellTab === "own" ? <OwnAlerts d={data} onTrade={openTrade} /> : <Alerts d={data} paired={!!pair} onTrade={openTrade} onSent={async () => { await flush(pair); setQ(queued()); }} />}</Sheet>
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
