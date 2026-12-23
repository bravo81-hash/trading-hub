// G5-G9 + G7a-d: options structurer. SMSF / MGN account selector, finalists table, structure cards with payoff,
// hedge window, quick check and the diagonal (LEAPS) finder. Look-only: structures are ideas to check in TWS.
import { useState } from "react";
import { getJSON } from "../../ui/api";
import { Banner, Column, Dot, Info, ITabs, Meter, Panel, Pill, Tag, Tile } from "../../ui/components";
import { FitTable } from "../../ui/fit";
import { useHub } from "../../shell/context";
import { Fresh, stateTone, useGet } from "./data";
import { Check, Err, Row, Seg, TextBox, grid } from "./parts";
import { RowsTable, StructureDetail } from "./Structure";
import type { DiagRow, Scan, StructRow, Structurer } from "./types";

export const ACCOUNTS = [{ id: "MGN", label: "MGN", title: "Margin account: any defined-risk structure" }, { id: "SMSF", label: "SMSF", title: "Self-managed super fund: no naked short options, no margin; cash indexes blocked for long-dated ITM diagonals" }];

export function StructurerView(p: {
  scan: Scan | null; st: Structurer | null; err: string | null; busy: boolean; msg: string | null; account: string; setAccount: (a: string) => void; demo: boolean;
  onRun?: (q: { tickers: string[]; hide_held: boolean }) => void; sel: string | null; setSel: (t: string) => void;
}) {
  const { openDrawer } = useHub();
  const [tick, setTick] = useState("");
  const [hideHeld, setHideHeld] = useState(false);
  const [qt, setQt] = useState("");
  const [qres, setQres] = useState<Structurer | null>(null);
  const [qerr, setQerr] = useState<string | null>(null);
  const [qbusy, setQbusy] = useState(false);
  const [only6, setOnly6] = useState(false);
  const [part, setPart] = useState<"best" | "one" | "quick" | "diag">("best");
  const pick = (t: string) => { p.setSel(t); setPart("one"); };
  const diag = useGet<{ status: string; rows: DiagRow[] }>("/api/stocks/diagonal" + (only6 ? "?only6=true" : ""), p.scan?.at ?? 0);

  const st = p.st?.status === "ok" ? p.st : null;
  const rows = st?.rows ?? null;
  const pool = [...(rows ?? []), ...(st?.hedges as unknown as StructRow[] ?? []), ...(qres?.rows ?? [])];
  const cur = pool.find((r) => r.cs.ticker === p.sel) ?? rows?.[0] ?? null;
  // which account these cards were built for: the top panel says it on the list, and the line beside the tabs inside a stock
  const built = (cur && qres?.rows?.includes(cur) ? qres.account : st?.account) ?? null;
  const tickers = tick.split(/[\s,]+/).filter(Boolean).map((x) => x.toUpperCase());

  const quick = async () => {
    setQbusy(true); setQerr(null);
    try {
      const r = await getJSON<Structurer>(`/api/stocks/quick?tickers=${encodeURIComponent(qt)}&account=${p.account}&demo=${p.demo}`);
      setQres(r); if (r.rows?.[0]) p.setSel(r.rows[0].cs.ticker);
    } catch (e) { setQerr(String((e as Error).message)); setQres(null); } finally { setQbusy(false); }
  };

  const diagCols: Column<DiagRow>[] = [
    { key: "t", label: "Ticker", render: (r) => <b>{r.ticker}</b> },
    { key: "s", label: "Chart state", render: (r) => <Pill tone={stateTone(r.state)}>{r.state}</Pill> },
    { key: "n", label: "Checks passed", render: (r) => (
      <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
        <span style={{ width: 54 }}><Meter fill={r.checklist.passed / Math.max(1, r.checklist.total)} tone={r.checklist.ready ? "g" : r.checklist.passed >= 6 ? "a" : "n"} /></span>
        <span className="num">{r.checklist.passed}/{r.checklist.total}</span>
      </span>) },
    { key: "d", label: "The 7 checks", render: (r) => <span style={{ display: "inline-flex", gap: 4 }}>{r.checklist.checks.map(([l, okk, why]) => <span key={l} title={`${l}: ${why || (okk ? "pass" : "fail")}`}><Dot tone={okk ? "g" : "r"} /></span>)}</span> },
    { key: "r", label: "Ready", render: (r) => (r.checklist.ready ? <Pill tone="g">ready</Pill> : <Pill tone="n">not yet</Pill>) },
  ];

  return (
    <>
      {part !== "one" && <Panel title="Options structurer" info="Takes the chart states from the last scan, reads option chains (read-only) and builds the defined-risk structures that fit each chart and IV regime. Ideas to check in TWS, never orders."
        right={<span style={{ display: "flex", gap: 6, alignItems: "center" }}><Fresh src="yahoo_chains" label="Chains" /><Fresh src="ibkr_positions" label="Positions" /></span>}>
        <Row gap={14}>
          <span className="muted" style={{ fontSize: 12 }}>Account <Info text="SMSF blocks naked short options and margin-only structures; MGN allows any defined-risk structure. It sets which cards are built and which account a Stage ticket is made for." /></span>
          <Seg items={ACCOUNTS} value={p.account as "MGN"} onChange={p.setAccount} />
          {p.onRun && <TextBox label="tickers" value={tick} onChange={setTick} placeholder="Only these (optional): SPY QQQ…" width={210} />}
          {p.onRun && <Check checked={hideHeld} onChange={setHideHeld} title="Leave out tickers you already hold (read-only positions)">Hide held</Check>}
          <span className="spacer" />
          {st && <span className="note">{st.data_source} · {st.secs}s · {st.at}</span>}
          {p.onRun ? <button className="btn" disabled={p.busy || !p.scan} onClick={() => p.onRun?.({ tickers, hide_held: hideHeld })} title={p.scan ? "" : "Run a scan first"}>{p.busy ? "Building…" : p.demo ? "Run structurer (demo)" : "Run structurer"}</button>
            : <span className="note">Built{st ? ` for ${st.account}` : ""} by Find ideas on Ideas{st?.account === "SMSF" && p.account !== "SMSF" ? ": what the SMSF can't hold is left out" : ""}</span>}
        </Row>
        {p.msg && <div className="note" style={{ marginTop: 6 }}>{p.msg}</div>}
      </Panel>}
      <Err e={p.err} title="Structurer not loaded" />
      {st?.demo && <Banner tone="a" title="Demo chains">Synthetic Black-Scholes prices, not quotes. Use it to try the screens only.</Banner>}
      {st?.errors?.length ? <Banner tone="a" title="Some names failed">{st.errors.join(" · ")}</Banner> : null}

      <div className="sd-head"><ITabs items={[{ id: "best", label: `Finalists${rows ? ` (${rows.length})` : ""}` }, { id: "one", label: cur ? `${cur.cs.ticker} structures` : "Structures" }, { id: "quick", label: "Quick check & hedges" }, { id: "diag", label: "Diagonal finder" }]} value={part} onChange={setPart} />
        {part === "one" && cur && <span className="sd-who"><Seg items={ACCOUNTS} value={p.account as "MGN"} onChange={p.setAccount} />
          {built && <span className={built === p.account ? "muted" : "wa"} title={built === "SMSF" ? "Find ideas ran for the SMSF: what it can't hold was left out" : `Find ideas ran for ${built}. The SMSF column says what the SMSF can hold`}>built for {built}</span>}
          <Fresh src="yahoo_chains" label="Chains" /><Fresh src="ibkr_positions" label="Positions" /></span>}</div>
      {part === "best" && <><div className="tiles">
        <Tile label="Screened" value={st ? String(st.n_screened) : null} why="run the structurer" sub={st ? `${st.universe?.n_universe ?? "—"} in the options universe` : undefined} info="Names from the scan that have a chart state." />
        <Tile label="Cards built" value={st ? String(st.rows.reduce((n, r) => n + r.top.length, 0)) : null} why="run the structurer" sub={st ? `${st.rows.length} finalists` : undefined} />
        {st && Object.entries(st.state_counts).sort((a, b) => b[1] - a[1]).slice(0, 4).map(([k, n]) => (
          <Tile key={k} label={k} value={String(n)} sub={<Pill tone={stateTone(k)}>{k.split(" ")[0]}</Pill>} />
        ))}
      </div>

      <Panel title="Finalists" info="Best name first: PASS liquidity before CHECK before FAIL. Click a row for its structures, payoff and risk." right={<Tag kind="model" />}>
        <RowsTable rows={rows} selected={cur?.cs.ticker ?? null} onSelect={(r) => pick(r.cs.ticker)} empty={st ? "No names passed the screen." : "Press Find ideas on Ideas first."} />
      </Panel></>}
      {part === "one" && !cur && <Panel title="Structures"><span className="muted">Pick a name under Finalists.</span></Panel>}
      {part === "one" && cur && <StructureDetail page row={cur} account={p.account} />}

      {part === "quick" && <div style={grid("minmax(0, 1fr) minmax(0, 1fr)")}>
        <Panel title="Quick check" info="Price 1-5 tickers on demand, chain and chart state included, without a scan. Read-only.">
          <Row>
            <TextBox label="quick tickers" value={qt} onChange={setQt} placeholder="1-5 tickers: AAPL MSFT" width={190} />
            <button className="btn" disabled={qbusy || !qt.trim()} onClick={quick}>{qbusy ? "Checking…" : "Check"}</button>
            {(() => { const rt: string[] = Array.isArray(qres?.rejected_text) ? qres!.rejected_text! : [];
              return rt.length > 0 && <span className="note wa" style={{ fontSize: 12.5 }} title={rt.join("\n")}>⚠ Skipped {rt.length === 1 ? rt[0] : `${rt.length}: ${rt.map((x) => x.split(":")[0]).join(", ")}`}</span>; })()}
          </Row>
          <Err e={qerr} title="Quick check failed" />
          {qres && <div style={{ marginTop: 8 }}><RowsTable compact rows={qres.rows} selected={cur?.cs.ticker ?? null} onSelect={(r) => pick(r.cs.ticker)} /></div>}
        </Panel>
        <Panel title="Index hedge window" info="Index and ETF names after a green day or a 3-day bounce, VIX-hot first. A place to look for a hedge, kept apart from the finalists." right={<Tag kind="heuristic" />}>
          <RowsTable compact rows={(st?.hedges as unknown as StructRow[]) ?? null} selected={cur?.cs.ticker ?? null} onSelect={(r) => pick(r.cs.ticker)} empty="No hedge window right now." />
        </Panel>
      </div>}

      {part === "diag" && <Panel title="Diagonal finder" info="Seven checks for a long-dated ITM call diagonal (PMCC): liquid, above the 200-day, weekly EMA 8 over 21, RSI 35-50 and rising, a pullback to the 20/50-day, calm volatility, no break of the 20-day low. Bars only, no chain needed."
        right={<Check checked={only6} onChange={setOnly6}>Only 6 or 7 of 7</Check>}>
        <FitTable columns={diagCols} rows={diag.data?.rows ?? null} rowKey={(r) => r.ticker} missingWhy={diag.err ?? "run a scan first"} empty="No chart passes six of the seven checks."
          onRowClick={(r) => openDrawer({
            title: <>{r.ticker} <Pill tone={r.checklist.ready ? "g" : "n"}>{r.checklist.passed}/{r.checklist.total}</Pill></>, sub: r.state,
            body: <>
              <div style={{ display: "grid", gap: 4 }}>{r.checklist.checks.map(([l, okk, why]) => <div key={l} style={{ display: "flex", gap: 6 }}><Dot tone={okk ? "g" : "r"} /><span>{l}<span className="muted"> {why}</span></span></div>)}</div>
              {r.plan ? <table><tbody>{Object.entries(r.plan).map(([k, v]) => <tr key={k}><td className="muted">{k.replace(/_/g, " ")}</td><td>{typeof v === "object" ? JSON.stringify(v) : String(v)}</td></tr>)}</tbody></table> : <div className="note">A trade plan appears once all seven checks pass.</div>}
            </>,
          })} />
      </Panel>}
    </>
  );
}
