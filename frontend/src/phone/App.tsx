import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alerts } from "./AlertsPage";
import { cameTrue, OwnAlerts, ownOf } from "./OwnAlerts";
import { asked, can, repair, standing } from "./alerts";
import { Book, BOOK } from "./Book";
import { Book as NewBook } from "./desk/Book";
import { Find } from "./desk/Find";
import { findAddress } from "./desk/finds";
import { addressOf } from "./desk/pages";
import { enqueue, fetchSnapshot, flush, J, newNote, Note, Pair, queued, sentLocal, takePairing, unpair } from "./data";
import { demo } from "./demo";
import { withPlans } from "./demoPlan";
import { FreshSheet, SyncBar } from "./Fresh";
import { freshness, lostLine } from "./asof";
import { arr } from "./h";
import { ICON } from "../desk/icons";
import { Desk, Head, type Sub } from "./desk/Desk";
import { LAYOUT, layoutOf } from "./desk/logic";
import { Ideas, IDEAS } from "./Ideas";
import { Market as Wall } from "./desk/Market";
import { Log } from "./desk/Log";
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
// The new layout (C32): the same pages in the PC's five places. He switches between the two in the menu on top.
const PLACES = [
  { id: "today", label: "Desk", icon: ICON.desk },
  { id: "book", label: "Book", icon: ICON.book },
  { id: "ideas", label: "Find", icon: ICON.find },
  { id: "market", label: "Market", icon: ICON.market },
  { id: "review", label: "Log", icon: ICON.log },
] as const;
type Screen = (typeof PLACES)[number]["id"];
const isNew = () => layoutOf(localStorage.getItem(LAYOUT)) === "new";

/** The screen to open: the one he left, also when it was one of the six screens of before. */
function lastScreen(): Screen {
  const s = localStorage.getItem("hubPhone.screen") ?? "today";
  if (isNew()) return PLACES.some((x) => x.id === s) ? (s as Screen) : "today";
  const was: Record<string, string> = { market: "market", plan: "index", desk: "strategies" };
  if (was[s]) { localStorage.setItem("hubPhone.sub.ideas", was[s]); localStorage.setItem("hubPhone.screen", "ideas"); return "ideas"; }
  return SCREENS.some((x) => x.id === s) ? (s as Screen) : "today";
}

/** The trade an alert was about, when a tap on it opened the app. */
function takeTrade(): string | null {
  const m = location.hash.match(/trade=([^&]+)/);
  if (!m) return null;
  history.replaceState(null, "", location.pathname + location.search);
  localStorage.setItem("hubPhone.sub.book", "trades"); localStorage.setItem("hubPhone.screen", isNew() ? "today" : "book");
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
  const [nonce, setNonce] = useState(0), [neu, setNeu] = useState(isNew), [sub, setSub] = useState<Sub | null>(null), [more, setMore] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [notes, setNotes] = useState(false);
  const [q, setQ] = useState<Note[]>(queued);
  const [fresh, setFresh] = useState(false);
  const [bell, setBell] = useState(false), [bellTab, setBellTab] = useState<"own" | "set">("set");
  const wide = useWide();
  const [day, setDay] = useState(look);
  useEffect(() => onPhoneLook(() => setDay(paint())), []);
  const busyHere = useRef(false);
  busyHere.current = !!draft || notes || bell || fresh || more;   // something is open that a new version must not close
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 30_000); return () => clearInterval(t); }, []);
  const [, setTurn] = useState(0);
  useEffect(() => { const f = () => setTurn((n) => n + 1); window.addEventListener("hubphone:sub", f); return () => window.removeEventListener("hubphone:sub", f); }, []);
  const page = neu && screen === "today" ? `today/${sub === "check" || sub === "events" ? sub : "do"}` : neu && screen === "market" ? "ideas/market" : `${screen}/${screen === "today" ? subOf("today", TODAY) : screen === "book" ? (neu ? addressOf(localStorage.getItem("hubPhone.sub.book"), localStorage.getItem("hubPhone.sub.whatif")).split("/")[0] : subOf("book", BOOK)) : screen === "ideas" ? (neu ? findAddress(localStorage.getItem("hubPhone.sub.ideas")) : subOf("ideas", IDEAS)) : ""}`;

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
    setTrade(null); setSub(null);
    if (neu && s === "ideas" && sub === "market") { s = "market"; sub = undefined; }
    if (neu && s === "today") { if (sub === "check" || sub === "events") setSub(sub); sub = undefined; }
    if (sub) localStorage.setItem(`hubPhone.sub.${s}`, sub);
    localStorage.setItem("hubPhone.screen", s);
    setScreen(s as Screen); setNonce((n) => n + 1);
  };
  const openTrade = (id: string) => { setBell(false); setNotes(false); setFresh(false); setDraft(null); if (neu) go("today"); else go("book", "trades"); setTrade(id); };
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

  /** The other layout, on the page he is on: Market is a page of Ideas in the first one. */
  const flipLayout = () => {
    localStorage.setItem(LAYOUT, neu ? "old" : "new");
    let s: Screen = screen;
    if (neu && s === "market") { s = "ideas"; localStorage.setItem("hubPhone.sub.ideas", "market"); }
    else if (!neu && s === "ideas" && subOf("ideas", IDEAS) === "market") s = "market";
    localStorage.setItem("hubPhone.screen", s);
    setScreen(s); setSub(null); setTrade(null); setMore(false); setNotes(false); setFresh(false); setNeu(!neu); setNonce((n) => n + 1);
  };

  const [tried, setTried] = useState<Set<string>>(new Set());   // flags tried on the demo data: they go nowhere
  const flagged = useMemo(() => new Set([...flags(data, q, sentLocal()), ...tried]), [data, q, tried]);
  const waiting = q.filter((n) => n.kind !== "alerts").length + arr(data?.inbox).filter((n) => !n.done_at).length;

  const alertsOn = !!standing(data?.push, pair ? asked() : null).cfg?.on && (!pair || can() === "yes");

  if (!data) return <div className="pboot">Opening…</div>;
  const props = { d: data, wide, onNote, flagged }, lost = from === "demo" ? null : lostLine(data, page);
  const onOwn = () => { setBellTab("own"); setBell(true); }, onAlerts = () => { setBellTab(ownOf(data).length ? "own" : "set"); setBell(true); };
  const body = neu ? (
    <main key={`${screen}-${nonce}-${day}`} className={`pmain${screen === "today" ? " pd-main" : screen === "book" || screen === "ideas" || screen === "market" || screen === "review" ? " pb-main" : ""}`}>
      {screen === "today" && <Desk {...props} go={go} onOwn={onOwn} trade={trade} sub={sub} onSub={setSub} onBack={() => setTrade(null)} />}
      {screen === "book" && <NewBook {...props} onTrade={openTrade} />}
      {screen === "ideas" && <Find {...props} now={now} old={freshness(data, page, from, err, now).pc.tone === "warn"} />}
      {screen === "market" && <Wall {...props} now={now} go={go} />}
      {screen === "review" && <Log d={data} wide={wide} />}
    </main>
  ) : (
    <main key={`${screen}-${nonce}-${day}`} className="pmain">
      {screen === "today" && <Today {...props} go={go} onOwn={onOwn} />}
      {screen === "book" && <Book {...props} open={trade} />}
      {screen === "ideas" && <Ideas {...props} />}
      {screen === "review" && <Review d={data} wide={wide} />}
    </main>
  );
  const nav = neu ? (
    <nav className="pnav pd-nav">{PLACES.map((s) => (
      <button key={s.id} className={s.id === screen ? "on" : ""} onClick={() => go(s.id)}><svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={s.icon} /></svg><span>{s.label}</span></button>))}</nav>
  ) : (
    <nav className={wide ? "prail" : "pnav"}>
      {SCREENS.map((s) => (
        <button key={s.id} className={s.id === screen ? "on" : ""} onClick={() => go(s.id)}><i>{s.icon}</i><span>{s.label}</span></button>
      ))}
    </nav>
  );
  return (
    <div className={`papp ${wide ? "wide" : "narrow"}${neu ? " neu" : ""}`}>
      {wide && !neu && nav}
      <div className="pcol">
        {neu ? <Head d={data} page={page} from={from} err={err} now={now} busy={busy} notes={waiting} onCheck={() => go("today", "check")} onFresh={() => setFresh(true)} onMore={() => setMore(true)} />
          : <SyncBar d={data} page={page} from={from} err={err} now={now} busy={busy} notes={waiting} onOpen={() => setFresh(true)} onNotes={() => setNotes(true)} onRefresh={load} day={day === "light"} onDay={() => setDay(flip())} onAlerts={onAlerts} bell={alertsOn} />}
        {lost && <button className="plost" onClick={() => setFresh(true)}>{lost}</button>}
        {body}
      </div>
      {(neu || !wide) && nav}
      <Sheet open={more} onClose={() => setMore(false)} title="Menu">
        <div className="pd-more">
          <button onClick={() => { setMore(false); setNotes(true); }}><b>Notes for the hub</b><span>{waiting ? `${waiting} waiting` : "Leave one, or see what became of them"}</span></button>
          <button onClick={() => { setMore(false); onAlerts(); }}><b>Alerts</b><span>{alertsOn ? "On, on this phone" : "Off on this phone"}</span></button>
          <button onClick={() => { setMore(false); load(); }}><b>Get the newest copy</b><span>The hub sends one every few minutes</span></button>
          <button onClick={() => setDay(flip())}><b>{day === "light" ? "Night colours" : "Day colours"}</b><span>Now {day === "light" ? "day" : "night"}</span></button>
          <button onClick={flipLayout}><b>Back to the old look</b><span>Same page, nothing is lost</span></button>
        </div>
      </Sheet>
      <Sheet open={!!draft} onClose={() => setDraft(null)} title={draft?.kind === "flag" ? "Flag for the last hour" : "New note for the PC"}>{draft && <Compose draft={draft} onSend={send} demo={!pair} />}</Sheet>
      <FreshSheet onNew={neu ? undefined : flipLayout} open={fresh} onClose={() => setFresh(false)} d={data} from={from} err={err} now={now} onRefresh={load} />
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
