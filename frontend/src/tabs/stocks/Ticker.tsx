// One ticker, full width: chart with replay, the call, levels and invalidation, then its option structures.
import { useMemo, useState } from "react";
import { Banner, Panel, Pill } from "../../ui/components";
import { PickTiles, ReplayChart, TV_URL, Why } from "./Detail";
import { Fresh, signal } from "./data";
import { Row, Seg, TextBox, grid } from "./parts";
import { ACCOUNTS } from "./Structurer";
import { StructureDetail } from "./Structure";
import type { Scan, Structurer } from "./types";

export function TickerView(p: {
  scan: Scan | null; ticker: string | null; setTicker: (t: string) => void; st: Structurer | null; account: string; setAccount: (a: string) => void;
  busy: boolean; demo: boolean; onBuild: (t: string) => void;
}) {
  const [back, setBack] = useState(0);
  const [typed, setTyped] = useState("");
  const picks = p.scan?.picks ?? [];
  const pick = picks.find((x) => x.ticker === p.ticker) ?? null;
  const row = p.st?.rows?.find((r) => r.cs.ticker === p.ticker) ?? null;
  const quick = useMemo(() => picks.filter((x) => x.side === "LONG" || x.dont_chase || x.washout_watch || x.side === "BEAR").slice(0, 10), [picks]);

  if (!p.scan) return <Banner tone="b" title="No scan yet">Run a scan (or a demo scan) on the Scanner tab, then pick a ticker here.</Banner>;
  return (
    <>
      <Panel title={p.ticker ? <>{p.ticker}{pick && <> · <Pill tone={signal(pick).tone}>{signal(pick).label}</Pill></>}</> : "Pick a ticker"}
        info="Chart, the call as it stood N bars ago (replay), levels and invalidation, then the option structures for this chart."
        right={<span style={{ display: "flex", gap: 6, alignItems: "center" }}><Fresh src="stocks_bars" label="Bars" />{pick && <a className="link" href={TV_URL(pick)} target="_blank" rel="noreferrer">TradingView ↗</a>}</span>}>
        <Row gap={12}>
          <TextBox label="ticker" value={typed} onChange={setTyped} placeholder="Type a ticker, Enter" width={140} />
          <button className="btn" onClick={() => { const t = typed.trim().toUpperCase(); if (t) { p.setTicker(t); setTyped(""); setBack(0); } }}>Open</button>
          <Seg items={quick.map((x) => ({ id: x.ticker, label: x.ticker }))} value={p.ticker ?? ""} onChange={(t) => { p.setTicker(t); setBack(0); }} />
        </Row>
      </Panel>
      {p.ticker && (
        <>
          <div style={grid("minmax(0, 1.6fr) minmax(0, 1fr)")}>
            <Panel title="Price and volume"><ReplayChart ticker={p.ticker} back={back} onBack={setBack} height={330} /></Panel>
            <Panel title="Levels and call">
              {pick ? <div style={{ display: "grid", gap: 8 }}><PickTiles p={pick} compact /><Why p={pick} /></div> : <div className="muted">{p.ticker} is not in the last scan.</div>}
            </Panel>
          </div>
          <Panel title="Option structures" info="Defined-risk ideas for this chart, priced from read-only chains. Choose the account first: SMSF flags what it can't hold."
            right={<Seg items={ACCOUNTS} value={p.account as "MGN"} onChange={p.setAccount} />}>
            {row ? <StructureDetail row={row} account={p.account} /> : (
              <Row>
                <span className="muted">No structures built for {p.ticker} yet.</span>
                <button className="btn" disabled={p.busy} onClick={() => p.onBuild(p.ticker!)}>{p.busy ? "Building…" : p.demo ? "Build structures (demo)" : "Build structures"}</button>
              </Row>
            )}
          </Panel>
        </>
      )}
    </>
  );
}
