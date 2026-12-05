// Index tab (C5, redesigned 4 Dec): one board of every structure (board.tsx), the calendar pair scanner, and the original
// per-scanner views kept one click away under "Scanner detail".
import { useState } from "react";
import { FreshChip, SubTabs } from "../../ui/components";
import { postJSON } from "../../ui/api";
import { go, useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useGet, type J } from "../market/data";
import { BoardView } from "./board";
import { FlyView } from "./fly";
import { A14View, CalendarView, F49View, LongView, PickView } from "./views";

const DETAIL = [
  { id: "pick", label: "Today's pick" }, { id: "a14", label: "A14 put BWB" }, { id: "f49", label: "F49" },
  { id: "long", label: "130-day" }, { id: "fly", label: "FLY scanner" },
] as const;
type Det = (typeof DETAIL)[number]["id"];
const DETAIL_VIEWS: Record<Det, () => JSX.Element> = { pick: PickView, a14: A14View, f49: F49View, long: LongView, fly: FlyView };

function ScannerDetail() {
  const [d, setD] = useState<Det>("pick");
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
  { id: "cal", label: "Calendar pairs" },
  { id: "detail", label: "Scanner detail" },
] as const;
type Sub = (typeof SUBS)[number]["id"];
const VIEWS: Record<Sub, () => JSX.Element> = { board: BoardView, cal: CalendarView, detail: ScannerDetail };

export default function IndexTab() {
  const route = useRoute();
  const { account } = useHub();
  const sub: Sub = (SUBS.find((s) => s.id === route.sub)?.id ?? "board") as Sub;
  const [gen, setGen] = useState(0);
  const [msg, setMsg] = useState<string | null>(null);
  const meta = useGet("/api/index/a14/next", gen);
  const m: J = meta.data ?? {};
  const fetchChain = async () => {
    // the A14/F49 chain first, then FLY's four chains (each its own expiries and strike windows); a FLY failure keeps its model chain
    const notes: string[] = [];
    try {
      setMsg("Fetching the SPX and RUT chain from TWS…");
      const r = await postJSON<J>("/api/index/chain");
      if (r.missing?.length) notes.push(`gaps: ${r.missing.join("; ")}`);
    } catch (e) { notes.push(`A14 chain failed: ${(e as Error).message}`); }
    const acct = account && account !== "All" ? `&account=${encodeURIComponent(account)}` : "";
    for (const s of ["fly", "put_bwb", "put_cal", "call_cal"]) {
      setMsg(`Fetching the FLY ${s.replace("_", " ")} chain…`);
      try { await postJSON<J>(`/api/index/fly/chain?strategy=${s}${acct}`); } catch (e) { notes.push(`FLY ${s}: ${(e as Error).message}`); }
    }
    setMsg(notes.length ? `Fetched, with notes: ${notes.join(" · ")}` : null);
    setGen((g) => g + 1);
  };
  const View = VIEWS[sub];
  return (
    <>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <SubTabs items={SUBS.map((s) => ({ id: s.id, label: s.label }))} value={sub} onChange={(id) => go("index", id)} />
        <span style={{ marginLeft: "auto", display: "flex", gap: 8, alignItems: "center" }}>
          {msg && <span className="muted" style={{ fontSize: 12 }}>{msg}</span>}
          <FreshChip f={m.freshness} label="Chain" />
          <span className="muted" style={{ fontSize: 12 }}>{m.chain_ts ? `fetched ${m.chain_ts.slice(11, 16)} ET` : "no chain yet"} · account {account}</span>
          <button className="btn" onClick={fetchChain}>Fetch chains</button></span>
      </div>
      <View key={`${sub}-${gen}-${account}`} />
    </>
  );
}
