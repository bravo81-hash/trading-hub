// Stocks tab (chunk C6): price-volume scanner, ticker detail, options structurer, roll monitor, evidence.
// Everything here is look-only research: no order code, nothing is placed from this tab.
import { useEffect, useMemo, useState } from "react";
import { postJSON } from "../../ui/api";
import { Panel, SubTabs, Tag } from "../../ui/components";
import { StrategyMapView } from "../strategy/StrategyMap";
import { go, useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import { EvidenceView } from "./Evidence";
import { HeldPlans } from "./Exits";
import { IdeasView } from "./Ideas";
import { MacroView } from "./Macro";
import { Rolls } from "./Rolls";
import { ScanParams, Scanner } from "./Scanner";
import { StructurerView } from "./Structurer";
import { TickerView } from "./Ticker";
import { Fresh, FreshCtx, LISTS, ListId, useFreshMap, useGet } from "./data";
import { Row } from "./parts";
import type { RollRow, Scan, Structurer, Universes } from "./types";

// 4 Dec: "Ideas" joins the scan and the structurer in one list; the raw scanner, ticker and structurer views stay
// one click away under "Scan detail".
const SUBS = [
  { id: "ideas", label: "Ideas" },
  { id: "held", label: "Held plans" },
  { id: "macro", label: "Macro" },
  { id: "rolls", label: "Rolls & hedges" },
  { id: "evidence", label: "Evidence" },
  { id: "map", label: "Strategy map" },
  { id: "detail", label: "Scan detail" },
] as const;
type SubId = (typeof SUBS)[number]["id"] | "scanner" | "ticker" | "structurer";
const DETAIL = [{ id: "scanner", label: "Scanner" }, { id: "ticker", label: "Ticker" }, { id: "structurer", label: "Options structurer" }] as const;

const errText = (e: unknown) => String((e as Error)?.message ?? e);

export default function StocksTab() {
  const route = useRoute();
  const raw = (route.sub ?? "ideas") as SubId;
  const sub: SubId = (["ideas", "held", "macro", "rolls", "evidence", "map", "scanner", "ticker", "structurer"].includes(raw) ? raw : raw === "detail" ? "scanner" : "ideas") as SubId;
  const top = ["scanner", "ticker", "structurer"].includes(sub) ? "detail" : sub;
  const { account: hubAccount, refreshTick, closeDrawer } = useHub();
  const fresh = useFreshMap(refreshTick);

  const [account, setAccount] = useState(hubAccount === "SMSF" ? "SMSF" : "MGN");
  const [ticker, setTicker] = useState<string | null>(null);
  const [list, setList] = useState<ListId>("all");
  const [scanPosted, setScanPosted] = useState<Scan | null>(null);
  const [stPosted, setStPosted] = useState<Structurer | null>(null);
  const [busy, setBusy] = useState<"scan" | "st" | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const uni = useGet<Universes>("/api/stocks/universes");
  const scanGet = useGet<Scan>("/api/stocks/scan");
  const stGet = useGet<Structurer>("/api/stocks/structurer");
  useEffect(() => setScanPosted(null), [scanGet.data]);   // a refetch is the server's truth again
  useEffect(() => setStPosted(null), [stGet.data]);
  const scan = scanPosted ?? (scanGet.data?.status === "ok" ? scanGet.data : null);
  const st = stPosted ?? (stGet.data?.status === "ok" ? stGet.data : null);
  const demo = !!scan?.sources_used?.includes("DEMO");
  const roll = useGet<{ status: string; rows: RollRow[] }>("/api/stocks/roll", st?.at);
  const rollNow = roll.data?.rows?.filter((r) => r.monitor?.state === "ROLL NOW").length ?? 0;
  const longs = useMemo(() => scan?.picks.filter(LISTS[0].pick).length ?? 0, [scan]);

  const runScan = async (q: ScanParams) => {
    setBusy("scan"); setErr(null); setMsg(q.demo ? "Building a demo scan from synthetic bars…" : "Scanning: this can take a minute when bars are downloaded…");
    try {
      const r = await postJSON<Scan>("/api/stocks/scan", q);
      setScanPosted(r); setMsg(`Scan finished: ${r.picks.length} tickers in ${r.secs}s.`);
      if (!ticker && r.picks[0]) setTicker((r.picks.find((x) => x.side === "LONG") ?? r.picks[0]).ticker);
    } catch (e) { setErr(errText(e)); setMsg(null); } finally { setBusy(null); }
  };
  const runStructurer = async (q: { tickers: string[]; hide_held: boolean }) => {
    setBusy("st"); setErr(null); setMsg("Reading option chains (read-only)…");
    try {
      const r = await postJSON<Structurer>("/api/stocks/structurer", { account, tickers: q.tickers, hide_held: q.hide_held, demo });
      setStPosted(r); setMsg(`Built ${r.rows.reduce((n, x) => n + x.top.length, 0)} structures for ${r.rows.length} names.`);
    } catch (e) { setErr(errText(e)); setMsg(null); } finally { setBusy(null); }
  };
  const toFull = (t: string) => { setTicker(t); closeDrawer(); go("stocks", "ticker"); };

  return (
    <FreshCtx.Provider value={fresh}>
      <div className="stocks-head" style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <SubTabs items={SUBS.map((s) => ({ id: s.id, label: s.label, badge: s.id === "detail" ? longs : s.id === "rolls" ? rollNow : undefined }))} value={top as (typeof SUBS)[number]["id"]} onChange={(id) => { closeDrawer(); go("stocks", id === "detail" ? "scanner" : id); }} />
        {top === "detail" && <span style={{ display: "flex", gap: 4 }}>{DETAIL.map((x) => <button key={x.id} className={`chip ${sub === x.id ? "on" : ""}`} style={{ borderColor: sub === x.id ? "var(--blue)" : undefined }} onClick={() => go("stocks", x.id)}>{x.label}</button>)}</span>}
        {demo && sub !== "ideas" && <><Tag kind="model" /><span className="note">demo data</span></>}
        <span style={{ marginLeft: "auto", display: "flex", gap: 6, flexWrap: "wrap" }}><Fresh src="tws" label="TWS" /><Fresh src="stocks_bars" label="Bars" /><Fresh src="yahoo_chains" label="Chains" /><Fresh src="iv_sweep" label="IV sweep" /><Fresh src="ibkr_positions" label="Positions" /></span>
      </div>

      {sub === "ideas" && <IdeasView account={account} />}
      {sub === "scanner" && <Scanner scan={scan} err={err ?? (scanGet.err && !scan ? scanGet.err : null)} universes={uni.data} busy={busy === "scan"} msg={msg} list={list} setList={setList}
        onRun={runScan} selected={ticker} onPick={setTicker} onFull={toFull} />}
      {sub === "ticker" && <TickerView scan={scan} ticker={ticker} setTicker={setTicker} st={st} account={account} setAccount={setAccount} busy={busy === "st"} demo={demo} onBuild={(t) => runStructurer({ tickers: [t], hide_held: false })} />}
      {sub === "structurer" && <StructurerView scan={scan} st={st} err={err} busy={busy === "st"} msg={msg} account={account} setAccount={setAccount} demo={demo} onRun={runStructurer} sel={ticker} setSel={setTicker} />}
      {sub === "held" && <HeldPlans />}
      {sub === "macro" && <MacroView />}
      {sub === "rolls" && <Rolls bump={st?.at} />}
      {sub === "evidence" && <EvidenceView bump={scan?.at} />}
      {sub === "map" && <StrategyMapView onOpenTicker={toFull} />}

      {sub !== "ideas" && sub !== "held" && sub !== "macro" && sub !== "map" && <footer className="note" style={{ padding: "2px 4px" }}>
        <b>Research and education only.</b> Not investment advice. This tab reads data and suggests ideas to check; it never places, changes or cancels an order.
        <details style={{ display: "inline", marginLeft: 6 }}>
          <summary style={{ display: "inline", cursor: "pointer" }}>Read more</summary>
          <div style={{ marginTop: 4, maxWidth: 900 }}>
            Evidence figures are walk-forward averages over stocks that exist today, so they are flattered by survivor bias and ignore costs. Edge numbers are labelled
            <Tag kind="validated" /> only when measured out of sample; rule-based reads are <Tag kind="heuristic" />. Option prices come from read-only chains and can be stale or one-sided;
            diagonal payoffs use a model for the later-dated legs (<Tag kind="model" />). Verify every price, Greek and position in TWS before acting. SMSF flags are a guide, not compliance advice.
          </div>
        </details>
      </footer>}
    </FreshCtx.Provider>
  );
}
