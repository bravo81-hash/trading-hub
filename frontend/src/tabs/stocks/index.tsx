// Stocks tab (chunk C6): price-volume scanner, ticker detail, options structurer, roll monitor, evidence.
// Everything here is look-only research: no order code, nothing is placed from this tab.
import { useEffect, useMemo, useState } from "react";
import { postJSON } from "../../ui/api";
import { Panel, SubTabs, Tag } from "../../ui/components";
import { go, useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import { EvidenceView } from "./Evidence";
import { Rolls } from "./Rolls";
import { ScanParams, Scanner } from "./Scanner";
import { StructurerView } from "./Structurer";
import { TickerView } from "./Ticker";
import { Fresh, FreshCtx, LISTS, ListId, useFreshMap, useGet } from "./data";
import { Row } from "./parts";
import type { RollRow, Scan, Structurer, Universes } from "./types";

const SUBS = [
  { id: "scanner", label: "Scanner" },
  { id: "ticker", label: "Ticker" },
  { id: "structurer", label: "Options structurer" },
  { id: "rolls", label: "Rolls & hedges" },
  { id: "evidence", label: "Evidence" },
] as const;
type SubId = (typeof SUBS)[number]["id"];

const errText = (e: unknown) => String((e as Error)?.message ?? e);

export default function StocksTab() {
  const route = useRoute();
  const sub: SubId = (SUBS.find((s) => s.id === route.sub)?.id ?? "scanner") as SubId;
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
      <Panel className="stocks-head" right={<span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}><Fresh src="tws" label="TWS" /><Fresh src="stocks_bars" label="Bars" /><Fresh src="yahoo_chains" label="Chains" /><Fresh src="iv_sweep" label="IV sweep" /><Fresh src="ibkr_positions" label="Positions" /></span>}>
        <Row gap={12}>
          <SubTabs items={SUBS.map((s) => ({ id: s.id, label: s.label, badge: s.id === "scanner" ? longs : s.id === "rolls" ? rollNow : undefined }))} value={sub} onChange={(id) => { closeDrawer(); go("stocks", id); }} />
          {demo && <Tag kind="model" />}
          {demo && <span className="note">demo data</span>}
        </Row>
      </Panel>

      {sub === "scanner" && <Scanner scan={scan} err={err ?? (scanGet.err && !scan ? scanGet.err : null)} universes={uni.data} busy={busy === "scan"} msg={msg} list={list} setList={setList}
        onRun={runScan} selected={ticker} onPick={setTicker} onFull={toFull} />}
      {sub === "ticker" && <TickerView scan={scan} ticker={ticker} setTicker={setTicker} st={st} account={account} setAccount={setAccount} busy={busy === "st"} demo={demo} onBuild={(t) => runStructurer({ tickers: [t], hide_held: false })} />}
      {sub === "structurer" && <StructurerView scan={scan} st={st} err={err} busy={busy === "st"} msg={msg} account={account} setAccount={setAccount} demo={demo} onRun={runStructurer} sel={ticker} setSel={setTicker} />}
      {sub === "rolls" && <Rolls bump={st?.at} />}
      {sub === "evidence" && <EvidenceView bump={scan?.at} />}

      <footer className="note" style={{ padding: "2px 4px" }}>
        <b>Research and education only.</b> Not investment advice. This tab reads data and suggests ideas to check; it never places, changes or cancels an order.
        <details style={{ display: "inline", marginLeft: 6 }}>
          <summary style={{ display: "inline", cursor: "pointer" }}>Read more</summary>
          <div style={{ marginTop: 4, maxWidth: 900 }}>
            Evidence figures are walk-forward averages over stocks that exist today, so they are flattered by survivor bias and ignore costs. Edge numbers are labelled
            <Tag kind="validated" /> only when measured out of sample; rule-based reads are <Tag kind="heuristic" />. Option prices come from read-only chains and can be stale or one-sided;
            diagonal payoffs use a model for the later-dated legs (<Tag kind="model" />). Verify every price, Greek and position in TWS before acting. SMSF flags are a guide, not compliance advice.
          </div>
        </details>
      </footer>
    </FreshCtx.Provider>
  );
}
