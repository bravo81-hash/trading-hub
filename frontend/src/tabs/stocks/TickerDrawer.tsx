// 8 Dec 2026 (Bhavik via Grok's PR 75 spec): one ticker in a wide side drawer: chart with replay, the call, and its option
// structures. Opened from an Ideas row or from the strategy map (#stocks/ticker?t=..&s=..), so it reads the last Find
// ideas build itself. It never runs the pipeline: a name that wasn't a finalist gets a read-only quick check, which
// doesn't replace the Ideas build (the old Build button overwrote it with one ticker).
import { useState } from "react";
import { getJSON } from "../../ui/api";
import { Banner, ITabs, Panel, Pill } from "../../ui/components";
import { PickTiles, ReplayChart, TV_URL, Why } from "./Detail";
import { DeskStrategies } from "./DeskStrategies";
import { signal, useGet } from "./data";
import { Row, Seg } from "./parts";
import { ACCOUNTS } from "./Structurer";
import { StructureDetail } from "./Structure";
import type { Scan, StructRow, Structurer } from "./types";

export function TickerDrawer({ ticker, prefer, account: acct0, desk = false }: { ticker: string; prefer?: string | null; account: string; desk?: boolean }) {
  // Three parts, so the drawer fits one screen (22 Dec 2026). It opens on the structures when this name has some.
  const [chosen, setPart] = useState<"chart" | "hub" | "desk" | null>(desk ? "desk" : null);
  const [account, setAccount] = useState(acct0 === "SMSF" ? "SMSF" : "MGN");
  const [back, setBack] = useState(0);
  const [quick, setQuick] = useState<Structurer | null>(null);
  const [qbusy, setQbusy] = useState(false);
  const [qerr, setQerr] = useState<string | null>(null);
  const scanG = useGet<Scan>("/api/stocks/scan");
  const stG = useGet<Structurer>("/api/stocks/structurer");
  const scan = scanG.data?.status === "ok" ? scanG.data : null;
  const st = stG.data?.status === "ok" ? stG.data : null;
  const pick = scan?.picks?.find((x) => x.ticker === ticker) ?? null;
  const row = st?.rows?.find((r) => r.cs.ticker === ticker) ?? (st?.hedges as unknown as StructRow[] | undefined)?.find((r) => r.cs?.ticker === ticker) ?? quick?.rows?.find((r) => r.cs.ticker === ticker) ?? null;
  const part = chosen ?? (row ? "hub" : stG.data || stG.err ? "chart" : null);
  const check = async () => {
    setQbusy(true); setQerr(null);
    try { setQuick(await getJSON<Structurer>(`/api/stocks/quick?tickers=${encodeURIComponent(ticker)}&account=${account}`)); }
    catch (e) { setQerr(String((e as Error).message ?? e)); } finally { setQbusy(false); }
  };
  return (
    <div className="tdrawer">
      <div className="tdrawer-h">
        <ITabs items={[{ id: "chart", label: "Chart" }, { id: "hub", label: "Option structures" }, { id: "desk", label: "Desk strategies" }]} value={part ?? "chart"} onChange={setPart} />
        {pick && <Pill tone={signal(pick).tone}>{signal(pick).label}</Pill>}
        {pick && <a className="link" href={TV_URL(pick)} target="_blank" rel="noreferrer">TradingView ↗</a>}
        <span className="spacer" />
        <Seg items={ACCOUNTS} value={account as "MGN"} onChange={setAccount} />
      </div>
      {part === null && <p className="muted">Loading {ticker}…</p>}
      {part === "desk" && <DeskStrategies ticker={ticker} account={account} prefer={desk ? prefer : null} />}
      {part === "chart" && (
        <div className="tdrawer-top">
          <Panel title="Price and volume"><ReplayChart ticker={ticker} back={back} onBack={setBack} height={300} /></Panel>
          <Panel title="Levels and call">
            {pick ? <div style={{ display: "grid", gap: 8 }}><PickTiles p={pick} compact /><Why p={pick} /></div>
              : <div className="muted">{ticker} is not in the last scan{scan ? "" : " (no scan yet: Find ideas)"}.</div>}
          </Panel>
        </div>
      )}
      {part === "hub" && (row ? <StructureDetail row={row} account={account} prefer={prefer ?? undefined} /> : (
        <Row>
          <span className="muted">{ticker} wasn't a finalist in the last Find ideas build.</span>
          <button className="btn" disabled={qbusy} onClick={check} title="Read-only chains for this one name; the Ideas build is left as it is">{qbusy ? "Checking…" : "Quick check structures"}</button>
        </Row>
      ))}
      {part === "hub" && qerr && <Banner tone="r" title="Quick check failed">{qerr}</Banner>}
    </div>
  );
}
