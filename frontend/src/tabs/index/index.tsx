// Index tab (C5, redesigned 4-5 Dec): one board of every structure (board.tsx), one card per calendar strategy (only while they aren't paused), and each
// strategy's own rule card (pick + a few alternatives) under "Rule cards". 5 Dec: the long per-scanner lists were cut to
// a pick and alternatives, and the 130-day build moved into FLY's fly + call diagonal view (same family, longer tenor).
import { useState } from "react";
import { postJSON } from "../../ui/api";
import { useRoute } from "../../ui/route";
import { useCalendarsOn, useHub } from "../../shell/context";
import { NavSlot } from "../../shell/navSlot";
import { reloadLine } from "../../shell/useLine";
import type { J } from "../market/data";
import { BoardView } from "./board";
import { FlyView } from "./fly";
import { A14View, CalendarView, F49View, PickView } from "./views";
import { StrategyMapView } from "../strategy/StrategyMap";
import { PlaybookView } from "../strategy/Playbook";

const DETAIL = [
  { id: "pick", label: "Rule checks" }, { id: "a14", label: "A14 put BWB" }, { id: "f49", label: "F49" },
  { id: "fly", label: "FLY (fly + call diagonal, BWB)" },
  { id: "playbook", label: "Playbooks" },
] as const;
type Det = (typeof DETAIL)[number]["id"];
// 12 Dec 2026: each strategy's outside playbook next to the hub's rule (reference text, desk/playbooks.yaml)
const DETAIL_VIEWS: Record<Det, () => JSX.Element> = { pick: PickView, a14: A14View, f49: F49View, fly: FlyView, playbook: () => <PlaybookView where="index" /> };

function ScannerDetail() {
  const [d, setD] = useState<Det>(() => { const v = sessionStorage.getItem("idx.detail"); sessionStorage.removeItem("idx.detail"); return (DETAIL.some((x) => x.id === v) ? v : "pick") as Det; });   // the strategy map opens a card
  const View = DETAIL_VIEWS[d];
  return (
    <>
      <div style={{ display: "flex", gap: 4 }}>{DETAIL.map((x) => <button key={x.id} className={`chip ${d === x.id ? "on" : ""}`} style={{ borderColor: d === x.id ? "var(--blue)" : undefined }} onClick={() => setD(x.id)}>{x.label}</button>)}</div>
      <View key={d} />
    </>
  );
}

// 22 Dec 2026: one part only is quicker than every chain; what isn't fetched keeps its quotes and their own time
type Fetch = "SPX" | "RUT" | "FLY";
const ONLY: { id: Fetch; title: string }[] = [
  { id: "SPX", title: "Only the SPX quotes (A14, F49)" }, { id: "RUT", title: "Only the RUT quotes (A14, F49)" }, { id: "FLY", title: "Only FLY's quotes" }];
const VIEWS: Record<string, () => JSX.Element> = { board: BoardView, cal: CalendarView, detail: ScannerDetail, map: () => <StrategyMapView /> };

export default function IndexTab() {
  const route = useRoute();
  const { account } = useHub();
  const cals = useCalendarsOn();
  const sub = VIEWS[route.sub] && (route.sub !== "cal" || cals) ? route.sub : "board";
  const [gen, setGen] = useState(0);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const fetchOnly = async (what: Fetch) => {   // the data line's Refresh reads all of them; a FLY failure keeps its last chain
    if (busy) return;
    setBusy(true);
    const notes: string[] = [];
    if (what !== "FLY") try {
      setMsg(`Reading ${what} quotes from TWS…`);
      const r = await postJSON<J>(`/api/index/chain?symbol=${what}`);
      if (r.missing?.length) notes.push(`gaps: ${r.missing.join("; ")}`);
    } catch (e) { notes.push(`${what} quotes failed: ${(e as Error).message}`); }
    const acct = account && account !== "All" ? `&account=${encodeURIComponent(account)}` : "";
    if (what === "FLY") for (const s of ["fly", "put_bwb", ...(cals ? ["put_cal", "call_cal"] : [])]) {
      setMsg(`Reading FLY ${s.replace("_", " ")} quotes…`);
      try { await postJSON<J>(`/api/index/fly/chain?strategy=${s}${acct}`); } catch (e) { notes.push(`FLY ${s}: ${(e as Error).message}`); }
    }
    setBusy(false);
    setMsg(notes.length ? `Read, with notes: ${notes.join(" · ")}` : null);
    setGen((g) => g + 1);
    void reloadLine();
  };
  const View = VIEWS[sub];
  return (
    <>
      <NavSlot>
        {msg ? <span className="muted clip1" style={{ fontSize: 12, maxWidth: 420 }} title={msg}>{msg}</span> : <span className="muted" style={{ fontSize: 12 }}>Quotes for one only</span>}
        {ONLY.map((o) => <button key={o.id} className="btn" style={{ padding: "2px 9px" }} disabled={busy} onClick={() => fetchOnly(o.id)} title={o.title}>{o.id}</button>)}
      </NavSlot>
      <View key={`${sub}-${gen}-${account}`} />
    </>
  );
}
