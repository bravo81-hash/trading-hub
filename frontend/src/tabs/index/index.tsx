// Index tab (C5, redesigned 4-5 Dec): one board of every structure (board.tsx), one card per calendar strategy (only while they aren't paused), and each
// strategy's own rule card (pick + a few alternatives) under "Rule cards". 5 Dec: the long per-scanner lists were cut to
// a pick and alternatives, and the 130-day build moved into FLY's fly + call diagonal view (same family, longer tenor).
import { useState } from "react";
import { FreshChip, SubTabs } from "../../ui/components";
import { postJSON } from "../../ui/api";
import { go, useRoute } from "../../ui/route";
import { useCalendarsOn, useHub } from "../../shell/context";
import { useGet, type J } from "../market/data";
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

const SUBS = [
  { id: "board", label: "Trades" },
  { id: "cal", label: "Calendars" },
  { id: "detail", label: "Rule cards" },
  { id: "map", label: "Strategy map" },
] as const;
type Sub = (typeof SUBS)[number]["id"];
// 22 Dec 2026: one part only is quicker than every chain; what isn't fetched keeps its quotes and their own time
type Fetch = "all" | "SPX" | "RUT" | "FLY";
const ONLY: { id: Exclude<Fetch, "all">; title: string }[] = [
  { id: "SPX", title: "Only the SPX chain (A14, F49)" }, { id: "RUT", title: "Only the RUT chain (A14, F49)" }, { id: "FLY", title: "Only FLY's chains" }];
const VIEWS: Record<Sub, () => JSX.Element> = { board: BoardView, cal: CalendarView, detail: ScannerDetail, map: () => <StrategyMapView /> };

export default function IndexTab() {
  const route = useRoute();
  const { account } = useHub();
  const cals = useCalendarsOn();
  const subs = SUBS.filter((s) => s.id !== "cal" || cals);
  const sub: Sub = (subs.find((s) => s.id === route.sub)?.id ?? "board") as Sub;
  const [gen, setGen] = useState(0);
  const [msg, setMsg] = useState<string | null>(null);
  const meta = useGet("/api/index/a14/next", gen);
  const m: J = meta.data ?? {};
  const [busy, setBusy] = useState(false);
  const fetchChain = async (what: Fetch) => {
    // the A14/F49 chain first, then FLY's chains (each its own expiries and strike windows); a FLY failure keeps its model chain
    if (busy) return;
    setBusy(true);
    const notes: string[] = [];
    if (what !== "FLY") try {
      setMsg(`Fetching the ${what === "all" ? "SPX and RUT" : what} chain from TWS…`);
      const r = await postJSON<J>(`/api/index/chain${what === "all" ? "" : `?symbol=${what}`}`);
      if (r.missing?.length) notes.push(`gaps: ${r.missing.join("; ")}`);
    } catch (e) { notes.push(`${what === "all" ? "A14" : what} chain failed: ${(e as Error).message}`); }
    const acct = account && account !== "All" ? `&account=${encodeURIComponent(account)}` : "";
    if (what === "all" || what === "FLY") for (const s of ["fly", "put_bwb", ...(cals ? ["put_cal", "call_cal"] : [])]) {
      setMsg(`Fetching the FLY ${s.replace("_", " ")} chain…`);
      try { await postJSON<J>(`/api/index/fly/chain?strategy=${s}${acct}`); } catch (e) { notes.push(`FLY ${s}: ${(e as Error).message}`); }
    }
    setBusy(false);
    setMsg(notes.length ? `Fetched, with notes: ${notes.join(" · ")}` : null);
    setGen((g) => g + 1);
  };
  const View = VIEWS[sub];
  return (
    <>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <SubTabs items={subs.map((s) => ({ id: s.id, label: s.label }))} value={sub} onChange={(id) => go("index", id)} />
        <span style={{ marginLeft: "auto", display: "flex", gap: 8, alignItems: "center" }}>
          {msg && <span className="muted" style={{ fontSize: 12 }}>{msg}</span>}
          <FreshChip f={m.freshness} label="Chain" />
          <span className="muted" style={{ fontSize: 12 }}>{m.chain_ts ? `fetched ${m.chain_ts.slice(11, 16)} ET` : "no chain yet"} · account {account}</span>
          <button className="btn" disabled={busy} onClick={() => fetchChain("all")} title="SPX, RUT and FLY's chains from TWS">Fetch chains</button>
          {ONLY.map((o) => <button key={o.id} className="btn" style={{ padding: "7px 8px" }} disabled={busy} onClick={() => fetchChain(o.id)} title={o.title}>{o.id}</button>)}</span>
      </div>
      <View key={`${sub}-${gen}-${account}`} />
    </>
  );
}
