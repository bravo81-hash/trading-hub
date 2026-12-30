// Positions (chunk C1): IBKR is the truth, ONE is checked against it. Read-only.
import { useCallback, useEffect, useMemo, useState } from "react";
import { download, getJSON, postJSON, sendFile } from "../../ui/api";
import { Banner, Column, FreshChip, Info, Panel, Pill, Tag, Tile, Tone, V } from "../../ui/components";
import { FitTable } from "../../ui/fit";
import { usePick } from "../../ui/pickbar";
import { day, num, pnl, signClass, timeET } from "../../ui/fmt";
import { useRoute } from "../../ui/route";
import { useHub } from "../../shell/context";
import { NavSlot, useNavCounts } from "../../shell/navSlot";
import type { Activity, Finding, Ghost, Held, ImportFile, Leg, Naming, PositionsResponse, Result, SavedImport, SavedImports, Status, Unsettled } from "./types";

type Sub = "recon" | "held" | "changes" | "import" | "naming" | "cost" | "legs";

const STATUS: Record<Status, { tone: Tone; text: string; why: string }> = {
  QTY_MISMATCH: { tone: "r", text: "Qty differs", why: "IBKR and ONE hold different quantities of this contract." },
  ONE_ONLY: { tone: "r", text: "Only in ONE", why: "ONE shows this leg open; IBKR holds nothing. Closed or expired in the market but still open in ONE?" },
  IBKR_ONLY: { tone: "r", text: "Only in IBKR", why: "IBKR holds this leg; ONE never recorded it." },
  PRICE_DRIFT: { tone: "a", text: "Price differs", why: "Opened today and ONE's entry price differs from the real fill by more than the tolerance." },
  MATCH_FIFO_AVG: { tone: "b", text: "Matched (cost basis)", why: "Quantities match. The price differs only because ONE uses a moving average and IBKR uses FIFO. Not an error." },
  MATCH: { tone: "g", text: "Matched", why: "Same quantity, price within tolerance." },
};
const ORDER: Status[] = ["QTY_MISMATCH", "ONE_ONLY", "IBKR_ONLY", "PRICE_DRIFT", "MATCH_FIFO_AVG", "MATCH"];

const yyyymmdd = (e: string | null | undefined) => (e && e.length === 8 ? `${e.slice(0, 4)}-${e.slice(4, 6)}-${e.slice(6)}` : null);
const px = (x: number | null | undefined) => num(x, 2);
const qty = (x: number | null | undefined) => num(x, 0, true);
const inAccount = (acct: string | null | undefined, sel: string) => sel === "All" || acct === sel;

export default function PositionsTab() {
  const { account, openDrawer, refreshTick, shell } = useHub();
  const route = useRoute();
  const sub = (["recon", "held", "changes", "import", "naming", "cost", "legs"].includes(route.sub) ? route.sub : "recon") as Sub;
  const [data, setData] = useState<PositionsResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    getJSON<PositionsResponse>("/api/positions").then((d) => { setData(d); setErr(null); }).catch((e) => setErr(String(e.message ?? e)));
  }, []);
  useEffect(() => { load(); const id = window.setInterval(() => { if (!document.hidden) load(); }, 30_000); return () => window.clearInterval(id); }, [load, refreshTick]);

  const checkNow = () => {
    setBusy(true);
    postJSON<{ result: Result }>("/api/positions/check").then(() => { load(); setErr(null); })
      .catch((e) => setErr(String(e.message ?? e))).finally(() => setBusy(false));
  };

  const send = (f: File | undefined) => {
    if (!f) return;
    setBusy(true);
    sendFile("/api/positions/one-report", f).then(() => { load(); setErr(null); })
      .catch((e) => setErr(String(e.message ?? e))).finally(() => setBusy(false));
  };

  const r = data?.result ?? null;
  const recon = r?.recon ?? null;
  const findings = useMemo(() => {
    if (!recon) return null;
    return Object.entries(recon.accounts).filter(([a]) => inAccount(a, account))
      .flatMap(([a, fs]) => fs.map((f) => ({ ...f, account: a })))
      .sort((x, y) => ORDER.indexOf(x.status) - ORDER.indexOf(y.status) || x.label.localeCompare(y.label));
  }, [recon, account]);
  const actionable = findings?.filter((f) => f.actionable) ?? null;
  const unsettled = recon?.unsettled_trades.filter((t) => inAccount(t.ibkr_account, account)) ?? [];
  const ghosts = recon?.ghost_trades.filter((t) => inAccount(t.ibkr_account, account)) ?? [];
  const busted = r?.cancelled_fills.filter((f) => inAccount(f.account, account)) ?? [];
  const changes = recon?.activity.by_trade.filter((t) => inAccount(t.account, account)) ?? [];
  const files = r?.import_files.filter((f) => inAccount(f.account, account)) ?? [];
  const naming = r?.naming.filter((n) => inAccount(n.account, account)) ?? [];
  const badNames = naming.filter((n) => !n.conforms).length;

  const fresh = data?.freshness ?? {};
  useNavCounts({ "positions/recon": actionable?.length, "positions/changes": changes.length, "positions/import": files.filter((f) => f.status !== "COMPLETE").length, "positions/naming": badNames });

  return (
    <>
      <NavSlot>
        <FreshChip f={fresh.one_report} label="ONE report" />
        <button className="btn" style={{ padding: "2px 9px" }} onClick={checkNow} disabled={busy} title="Take a new IBKR snapshot and re-read the newest ONE report">{busy ? "Checking…" : "Check now"}</button>
        <label className="btn" style={{ padding: "2px 9px" }} title="Give the hub a Summary or Detail report from ONE. Not needed for one saved in this computer's Downloads when the hub runs here.">Send a report
          <input type="file" accept=".csv" hidden disabled={busy} onChange={(e) => { send(e.target.files?.[0]); e.target.value = ""; }} /></label>
      </NavSlot>

      {err && <Banner tone="r" title="Couldn't check positions">{err}</Banner>}
      {!r && !err && <Banner tone="n" title="No snapshot yet">Press Check now once TWS is connected. Until then nothing here is known, so nothing is shown as matched.</Banner>}
      {r && r.ibkr_errors.length > 0 && <Banner tone="a" title="IBKR answered with errors">{r.ibkr_errors.join(" · ")}. Today's fill list may be short.</Banner>}
      {r && r.unlabelled_exec_times > 0 && <Banner tone="a" title="Fill times without a time zone">TWS sent {r.unlabelled_exec_times} execution time(s) with no zone. Restart TWS before trusting today's fill times.</Banner>}

      {r && sub === "recon" && <ReconView r={r} findings={findings} actionable={actionable} unsettled={unsettled} ghosts={ghosts} busted={busted.length} openDrawer={openDrawer} />}
      {r && sub === "held" && <HeldView held={r.held} account={account} openDrawer={openDrawer} />}
      {r && sub === "changes" && <ChangesView rows={changes} openDrawer={openDrawer} />}
      {r && sub === "import" && <ImportView files={files} />}
      {sub === "import" && data?.saved_imports && <SavedView saved={data.saved_imports} account={account} />}
      {r && sub === "naming" && <NamingView rows={naming} />}
      {r && sub === "cost" && <CostView r={r} account={account} />}
      {r && sub === "legs" && <LegsView legs={r.legs.filter((l) => inAccount(l.account, account))} live={!!shell?.tws.connected} />}
    </>
  );
}

type OpenDrawer = ReturnType<typeof useHub>["openDrawer"];

function ReconView({ r, findings, actionable, unsettled, ghosts, busted, openDrawer }: { r: Result; findings: (Finding & { account: string })[] | null; actionable: Finding[] | null; unsettled: Unsettled[]; ghosts: Ghost[]; busted: number; openDrawer: OpenDrawer }) {
  const recon = r.recon;
  const unmapped = recon ? Object.entries(recon.unmapped_one_groups) : [];
  const cols: Column<Finding & { account: string }>[] = [
    { key: "s", label: "Status", render: (f) => <span title={STATUS[f.status].why}><Pill tone={f.acknowledged || f.expected ? "n" : STATUS[f.status].tone}>{f.acknowledged ? "ACK" : f.expected ? "Expected" : STATUS[f.status].text}</Pill></span> },
    { key: "a", label: "Acct", render: (f) => f.account },
    { key: "l", label: "Contract", render: (f) => <b>{f.label}</b> },
    { key: "iq", label: "IBKR qty", align: "r", render: (f) => <V v={qty(f.ibkr_qty)} why="not held at IBKR" /> },
    { key: "oq", label: "ONE qty", align: "r", render: (f) => <V v={qty(f.one_qty)} why="not in the ONE report" /> },
    { key: "ip", label: "IBKR price", align: "r", render: (f) => <V v={px(f.ibkr_px)} why="not held at IBKR" /> },
    { key: "op", label: "ONE price", align: "r", render: (f) => <V v={px(f.one_px)} why="not in the ONE report" /> },
  ];
  return (
    <>
      <div className="tiles">
        <Tile label="Needs action" info="Differences that are not explained by cost-basis convention, an expected stock holding, or an acknowledgement." value={actionable == null ? null : String(actionable.length)} why={r.one_error ?? "no ONE report"} valueClass={actionable?.length ? "dn" : "up"} />
        <Tile label="Unsettled expiries" info="Expired in the market but still open in ONE. ONE's realised P&L for these is wrong until you settle them." value={recon ? String(unsettled.length) : null} why="no ONE report" valueClass={unsettled.length ? "dn" : ""} />
        <Tile label="Ghost trades" info="Open in ONE's report but with no legs: usually a Flex import that was never linked to positions." value={recon ? String(ghosts.length) : null} why="no ONE report" valueClass={ghosts.length ? "dn" : ""} />
        <Tile label="Busted fills" info="Executions IBKR cancelled or corrected today. They are left out of the import file." value={String(busted)} valueClass={busted ? "dn" : ""} />
        <Tile label="ONE report" value={r.one ? timeET(r.one.modified_at) : null} why={r.one_error ?? "no ONE report"} sub={r.one?.file} />
      </div>

      {!recon && <Banner tone="a" title="ONE not checked">{r.one_error ?? "No ONE report."} The IBKR side is still shown under IBKR legs.</Banner>}
      {recon && actionable?.length === 0 && unsettled.length === 0 && ghosts.length === 0 && <Banner tone="g" title="All matched">Every IBKR leg is in ONE at the same quantity.</Banner>}
      {unsettled.length > 0 && <Banner tone="r" title={`${unsettled.length} unsettled expir${unsettled.length === 1 ? "y" : "ies"} in ONE`}>Settle them in ONE at the prices shown (click a row in the table below). ONE never books an expiry for you.</Banner>}
      {ghosts.length > 0 && <Banner tone="r" title={`${ghosts.length} ghost trade${ghosts.length === 1 ? "" : "s"} in ONE`}>{ghosts.map((g) => `${g.trade_name} (${g.reasons.join(", ")})`).join(" · ")}. Rebuild each as a new trade in ONE's Analysis window, then delete the ghost.</Banner>}
      {unmapped.length > 0 && <Banner tone="a" title="ONE groups with no account">{unmapped.map(([g, n]) => `${g} (${n} legs)`).join(" · ")}. Add them to positions.one_accounts in settings.local.yaml, or to ignore_one_accounts.</Banner>}

      {recon && (
        <Panel title="IBKR vs ONE" info={`Matched on class, right and strike, then the nearest expiry within ${recon.tolerances.expiry_days} day (AM monthlies: IBKR shows Thursday, ONE Friday). Price tolerance $${recon.tolerances.price_abs} or ${(recon.tolerances.price_pct * 100).toFixed(1)}%.`} right={<Tag kind="validated" />}>
          <FitTable columns={cols} rows={findings} rowKey={(f) => `${f.account}|${f.label}|${f.status}`} empty="No legs on either side."
            onRowClick={(f) => openDrawer({ title: f.label, sub: `${f.account} · ${STATUS[f.status].text}`, body: <FindingDetail f={f} /> })} />
        </Panel>
      )}

      {unsettled.length > 0 && (
        <Panel title="Unsettled expiries" info="Settle price is the leg's intrinsic value against the print that settled it. Zero only if it finished out of the money.">
          <FitTable columns={[
            { key: "a", label: "Acct", render: (t: Unsettled) => t.ibkr_account ?? <span className="dim">{t.account}</span> },
            { key: "n", label: "ONE trade", render: (t) => <b>{t.trade_name}</b> },
            { key: "e", label: "Expired", render: (t) => <V v={day(yyyymmdd(t.expiry))} why="no expiry" /> },
            { key: "w", label: "P&L if worthless", align: "r", render: (t) => <V v={pnl(t.pnl_if_worthless)} why="—" className={signClass(t.pnl_if_worthless)} /> },
            { key: "s", label: "P&L at settlement", align: "r", render: (t) => <V v={pnl(t.pnl_settled)} why="settlement print not fetched yet" className={signClass(t.pnl_settled)} /> },
          ]} rows={unsettled} rowKey={(t) => `${t.account}|${t.trade_id}`}
            onRowClick={(t) => openDrawer({ title: t.trade_name, sub: t.settlement_note ?? "Settlement print not fetched: settle prices unknown.", body: <SettleTable t={t} /> })} />
        </Panel>
      )}
    </>
  );
}

function FindingDetail({ f }: { f: Finding }) {
  return (
    <>
      <p className="muted">{STATUS[f.status].why}{f.reason ? ` ${f.reason}.` : ""}</p>
      <table><tbody>
        <tr><td>IBKR</td><td className="r num"><V v={qty(f.ibkr_qty)} why="not held" /> @ <V v={px(f.ibkr_px)} why="not held" /></td><td className="dim">{day(yyyymmdd(f.expiry_ibkr)) ?? ""}</td></tr>
        <tr><td>ONE</td><td className="r num"><V v={qty(f.one_qty)} why="not in ONE" /> @ <V v={px(f.one_px)} why="not in ONE" /></td><td className="dim">{day(yyyymmdd(f.expiry_one)) ?? ""}</td></tr>
        {f.pnl_divergence != null && <tr><td>P&L split <Info text="ONE (moving average) and IBKR (FIFO) will report this leg's open P&L this far apart. Lifetime P&L is the same in both." /></td><td className="r"><V v={pnl(f.pnl_divergence)} why="—" /></td><td /></tr>}
      </tbody></table>
      <p className="note">To mark this as reviewed, add "{`ACCOUNT|${f.label}`}" to positions.acknowledged in settings.local.yaml.</p>
    </>
  );
}

function SettleTable({ t }: { t: Unsettled }) {
  return (
    <table><thead><tr><th>Leg</th><th className="r">Qty</th><th className="r">Opened</th><th className="r">Settle at</th></tr></thead>
      <tbody>{t.legs.map((l, i) => (
        <tr key={i}><td>{l.tradingClass} {l.strike}{l.right}</td><td className="r num">{qty(l.qty)}</td><td className="r num">{px(l.open_price)}</td>
          <td className="r"><V v={px(l.settle_price)} why="settlement print not fetched" className={l.itm ? "dn" : ""} /></td></tr>
      ))}</tbody></table>
  );
}

function ChangesView({ rows, openDrawer }: { rows: Activity[]; openDrawer: OpenDrawer }) {
  return (
    <Panel title="Changes since the ONE report" info="Today's IBKR fills after the ONE report was saved, grouped by time and matched to the ONE trade they most likely belong to. Replicate these in ONE." right={<Tag kind="heuristic" />}>
      <FitTable columns={[
        { key: "t", label: "Time", render: (a: Activity) => <V v={timeET(a.timestamp.replace(" ", "T"))} why="no time" /> },
        { key: "a", label: "Acct", render: (a) => a.account },
        { key: "s", label: "What", render: (a) => <Pill tone={a.status === "NEW_TRADE" ? "b" : "a"}>{a.status_label}</Pill> },
        { key: "n", label: "ONE trade", render: (a) => <b>{a.trade_name}</b> },
        { key: "h", label: "Do in ONE", render: (a) => <span className="muted">{a.wizard_hint}</span> },
      ]} rows={rows} rowKey={(a) => `${a.timestamp}|${a.trade_id}|${a.account}`} empty="No fills since the ONE report."
        onRowClick={(a) => openDrawer({ title: a.trade_name, sub: a.status_label, body: <pre className="tws">{JSON.stringify({ rolled: a.rolled, opened: a.opened, closed: a.closed, changed: a.changed }, null, 2)}</pre> })} />
    </Panel>
  );
}

function Download({ url, name }: { url: string; name: string }) {
  const [err, setErr] = useState<string | null>(null);
  return <button className="link" title={err ?? name} onClick={() => { setErr(null); download(url, name).catch((e) => setErr(e instanceof Error ? e.message : String(e))); }}>{err ? <span className="wa">{err.slice(0, 40)}</span> : "Download"}</button>;
}

function ImportView({ files }: { files: ImportFile[] }) {
  return (
    <Panel title="ONE import file" info="Today's real IBKR option fills in the Flex format ONE imports, one file per account. You still link trades to positions in ONE's wizard after importing.">
      <FitTable columns={[
        { key: "a", label: "Acct", render: (f: ImportFile) => <>{f.account}{f.advisor_master && <span className="tag">advisor</span>}</> },
        { key: "s", label: "Status", render: (f) => f.status === "COMPLETE" ? <Pill tone="g">Complete</Pill> : <span title="Position changes that today's fills don't explain. Importing this file could put wrong fills into ONE."><Pill tone="r">Possibly incomplete</Pill></span> },
        { key: "n", label: "Fills", align: "r", render: (f) => <span className="num">{f.rows}</span> },
        { key: "c", label: "Commission", render: (f) => f.commission_pending ? <span title="IBKR hasn't reported commission for these fills yet, so their NetCash leaves it out. Usually arrives within seconds."><Pill tone="a">{f.commission_pending} pending</Pill></span> : <span className="muted">all in</span> },
        { key: "i", label: "Why", render: (f) => f.issues.length ? f.issues.map((i) => `${i.instrument}${i.unexplained_qty != null ? ` (${num(i.unexplained_qty, 0, true)} unexplained)` : ""}`).join("; ") : <span className="muted">—</span> },
        { key: "d", label: "", render: (f) => f.rows ? <Download url={`/api/positions/import/${encodeURIComponent(f.account)}.csv`} name={f.file_name} /> : <span className="dim" title="ONE rejects a file with no fills">no fills</span> },
      ]} rows={files} rowKey={(f) => f.account} empty="No accounts." />
      <p className="note" style={{ marginTop: 6 }}>Times are written in ONE's local time zone. A file is refused once the IBKR snapshot is older than the limit in settings.</p>
    </Panel>
  );
}

const SAVED: Record<SavedImport["status"], { tone: Tone; text: string; why: string }> = {
  COMPLETE: { tone: "g", text: "Complete", why: "The fills explained every position change when this file was saved." },
  POSSIBLY_INCOMPLETE: { tone: "r", text: "Possibly incomplete", why: "Some fills may be missing. Compare it with your trades in TWS before importing." },
  NOT_CHECKED: { tone: "a", text: "Not checked", why: "The hub missed part of that day, so this file was rebuilt from TWS afterwards and couldn't be checked against position changes. Compare it with your trades in TWS before importing." },
};

function SavedView({ saved, account }: { saved: SavedImports; account: string }) {
  return (
    <Panel title="Saved files" info={`Saved by the hub on every check, one per account and US trading day, and kept ${saved.keep_days} days. Accounts with no option fills get no file.`}>
      {saved.error && <Banner tone="r" title="Couldn't save the import files">{saved.error}. If a file is open in another program, close it: the hub tries again on the next check.</Banner>}
      {!saved.folder ? <p className="muted">Automatic saving is off (positions.one_import_dir in settings).</p> : <>
        <FitTable columns={[
          { key: "t", label: "Trade date (US)", render: (f: SavedImport) => day(f.trade_date) },
          { key: "a", label: "Acct", render: (f) => f.account },
          { key: "s", label: "Status", render: (f) => <span title={SAVED[f.status].why}><Pill tone={SAVED[f.status].tone}>{SAVED[f.status].text}</Pill></span> },
          { key: "n", label: "Fills", align: "r", render: (f) => <span className="num">{f.rows}</span> },
          { key: "d", label: "", render: (f) => <Download url={`/api/positions/saved/${encodeURIComponent(f.name)}`} name={f.name} /> },
        ]} rows={saved.files.filter((f) => inAccount(f.account, account))} rowKey={(f) => f.name} empty="No files saved in the last week." />
        <p className="note" style={{ marginTop: 6 }}>Folder: <span className="mono">{saved.folder}</span>{saved.on ? ` on the ${saved.on}` : ""}.{saved.also ? ` The ${saved.also} gets the same files in its own Downloads folder within a minute or two, while it is on.` : ""} A file keeps changing until an hour after the close, so import it after that, and only once.</p>
      </>}
    </Panel>
  );
}

function NamingView({ rows }: { rows: Naming[] }) {
  return (
    <Panel title="Trade names" info="Your ONE names (EXPIRY.STRATEGY.ACCOUNT.TICKER - N LOTS) checked against the legs: account, ticker, lots and expiry. The strategy is never judged: only you know it. The suggestion is your name with the wrong word replaced.">
      <FitTable columns={[
        { key: "a", label: "Acct", render: (n: Naming) => n.account },
        { key: "c", label: "Name in ONE", render: (n) => <span className="mono">{n.current}</span> },
        { key: "ok", label: "OK?", render: (n) => n.conforms ? <Pill tone="g">OK</Pill> : <Pill tone="a">Fix</Pill> },
        { key: "w", label: "What's wrong", render: (n) => n.conforms ? <span className="muted">—</span> : n.warnings.join("; ") },
        { key: "s", label: "Suggested", render: (n) => n.conforms ? <span className="muted">—</span> : <span className="mono">{n.suggested}</span> },
        { key: "g", label: "Shape", render: (n) => <span className="muted">{n.geometry}</span> },
      ]} rows={rows} rowKey={(n) => `${n.account}|${n.trade_id}`} empty="No open ONE trades." missingWhy="no ONE report" />
    </Panel>
  );
}

function CostView({ r, account }: { r: Result; account: string }) {
  const d = r.recon?.pnl_divergence;
  const tickers = d ? Object.entries(d.by_ticker).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])) : null;
  return (
    <>
      <Banner tone="b" title="Not an error">ONE carries a moving-average cost and IBKR relieves lots FIFO. On a leg scaled into and partly closed, the two report different open P&L. Lifetime P&L is identical; a big number means a long scaling history.</Banner>
      <div className="tiles">
        <Tile label="Net P&L split" value={pnl(d?.net)} why="no ONE report" />
        <Tile label="Gross P&L split" info="Sum of the absolute differences, so offsetting legs don't hide the size." value={pnl(d?.gross)} why="no ONE report" />
        {account === "All" && d && Object.entries(d.by_account).map(([a, v]) => <Tile key={a} label={a} value={pnl(v)} />)}
      </div>
      <Panel title="By ticker">
        <FitTable columns={[
          { key: "t", label: "Ticker", render: (x: [string, number]) => <b>{x[0]}</b> },
          { key: "v", label: "IBKR minus ONE", align: "r", render: (x) => <V v={pnl(x[1])} why="—" /> },
        ]} rows={tickers} rowKey={(x) => x[0]} empty="No differences." missingWhy="no ONE report" />
      </Panel>
    </>
  );
}

function LegsView({ legs: all, live }: { legs: Leg[]; live: boolean }) {
  // a leg closed today comes back from TWS at quantity 0: it is not a position. Order: account, ticker, expiry, strike.
  const legs = all.filter((l) => l.qty !== 0).sort((a, b) => a.account.localeCompare(b.account) || a.underlying.localeCompare(b.underlying)
    || (a.expiry ?? "").localeCompare(b.expiry ?? "") || (a.strike ?? 0) - (b.strike ?? 0));
  const closed = all.length - legs.length;
  const pick = usePick(legs, (l) => ({ ticker: l.underlying, name: l.label, expiries: l.expiry ? [l.expiry] : [] }), true);
  return (
    <Panel title="IBKR legs" info="The canonical snapshot: every position in every account, per-share average price (IBKR includes commission)."
      right={<>{closed > 0 && <span className="muted" title="TWS still lists them today, at quantity 0">{closed} closed today, not shown</span>} {live ? <Tag kind="live" /> : <span className="tag" title="TWS is not connected: this is the last snapshot the hub took">last snapshot</span>}</>}>
      {pick.bar}
      <FitTable columns={[
        { key: "a", label: "Acct", sort: (l: Leg) => l.account, render: (l: Leg) => l.account },
        { key: "l", label: "Contract", sort: (l) => l.label, render: (l) => <b>{l.label}</b> },
        { key: "e", label: "Expiry", sort: (l) => l.expiry, render: (l) => (l.expiry ? day(l.expiry, true) : <span className="muted">—</span>) },
        { key: "q", label: "Qty", align: "r", sort: (l) => l.qty, render: (l) => <V v={qty(l.qty)} why="—" className={signClass(l.qty)} /> },
        { key: "p", label: "Avg price", align: "r", render: (l) => <V v={px(l.avg_price)} why="—" /> },
      ]} rows={pick.rows} rowKey={(l) => `${l.account}|${l.label}`} empty={pick.on ? "No leg matches the filter." : "No positions."} />
    </Panel>
  );
}

function HeldView({ held, account, openDrawer }: { held: Record<string, Held>; account: string; openDrawer: OpenDrawer }) {
  const rows = Object.values(held).filter((h) => account === "All" || h.accounts.includes(account));
  const pick = usePick(rows, (h) => ({ ticker: h.ticker, name: h.structures.join(" "), expiries: h.legs.flatMap((x) => x.match(/\b20\d{2}-?\d{2}-?\d{2}\b/g) ?? []) }), true);
  const tone = (b: string): Tone => (b.startsWith("Long") ? "g" : b.startsWith("Short") ? "r" : "n");
  return (
    <Panel title="Held by ticker" info="Every position grouped by underlying, with rough structure names per account. The Stocks tab uses this for its Already held badge." right={<Tag kind="heuristic" />}>
      {pick.bar}
      <FitTable columns={[
        { key: "t", label: "Ticker", sort: (h: Held) => h.ticker, render: (h: Held) => <b>{h.ticker}</b> },
        { key: "a", label: "Accounts", render: (h) => h.accounts.join(", ") },
        { key: "s", label: "Structures", render: (h) => <>{h.structures.join(" · ")}{h.multi && <span className="tag" title="More than one structure on this ticker">multiple</span>}</> },
        { key: "b", label: "Direction", sort: (h) => h.bias, render: (h) => <Pill tone={tone(h.bias)}>{h.bias}</Pill> },
        { key: "sh", label: "Shares", align: "r", sort: (h) => h.shares, render: (h) => h.shares ? <span className="num">{num(h.shares)}</span> : <span className="muted">—</span> },
      ]} rows={pick.rows} rowKey={(h) => h.ticker} empty={pick.on ? "No ticker matches the filter." : "No positions."}
        onRowClick={(h) => openDrawer({ title: h.ticker, sub: `${h.bias} · ${h.accounts.join(", ")}`, body: <ul style={{ paddingLeft: 16 }}>{h.legs.map((x) => <li key={x} className="num">{x}</li>)}</ul> })} />
    </Panel>
  );
}
