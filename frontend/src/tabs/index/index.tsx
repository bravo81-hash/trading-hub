// Index tab (C5): fetch the SPX/RUT chain, then Today's pick · A14 put BWB · F49 · 130-day · Calendars · FLY scanner (C5b).
import { useState } from "react";
import { FreshChip, Panel, SubTabs } from "../../ui/components";
import { postJSON } from "../../ui/api";
import { go, useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import { useGet, type J } from "../market/data";
import { FlyView } from "./fly";
import { A14View, CalendarView, F49View, LongView, PickView } from "./views";

const SUBS = [
  { id: "pick", label: "Today's pick" },
  { id: "a14", label: "A14 put BWB" },
  { id: "f49", label: "F49" },
  { id: "long", label: "130-day" },
  { id: "cal", label: "Calendars" },
  { id: "fly", label: "FLY scanner" },
] as const;
type Sub = (typeof SUBS)[number]["id"];
const VIEWS: Record<Sub, () => JSX.Element> = { pick: PickView, a14: A14View, f49: F49View, long: LongView, cal: CalendarView, fly: FlyView };

export default function IndexTab() {
  const route = useRoute();
  const { account } = useHub();
  const sub: Sub = (SUBS.find((s) => s.id === route.sub)?.id ?? "pick") as Sub;
  const [gen, setGen] = useState(0);
  const [msg, setMsg] = useState<string | null>(null);
  const meta = useGet("/api/index/a14/next", gen);
  const m: J = meta.data ?? {};
  const fetchChain = () => {
    setMsg("Fetching the SPX and RUT chain from TWS…");
    postJSON<J>("/api/index/chain")
      .then((r) => { setMsg(r.missing?.length ? `Fetched, with gaps: ${r.missing.join("; ")}` : null); setGen((g) => g + 1); })
      .catch((e) => setMsg(`Chain fetch failed: ${e.message}`));
  };
  const View = VIEWS[sub];
  return (
    <>
      <Panel right={<span style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <FreshChip f={m.freshness} label="Chain" />
        <span className="muted" style={{ fontSize: 12 }}>{m.chain_ts ? `fetched ${m.chain_ts.slice(11, 16)} ET` : "no chain yet"} · account {account}</span>
        <button onClick={fetchChain}>Fetch chain</button></span>}>
        <SubTabs items={SUBS.map((s) => ({ id: s.id, label: s.label }))} value={sub} onChange={(id) => go("index", id)} />
        {msg && <p className="muted" style={{ fontSize: 12, marginTop: 6 }}>{msg}</p>}
      </Panel>
      <View key={`${sub}-${gen}-${account}`} />
    </>
  );
}
