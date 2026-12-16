// Stage tab (C10, J1): tickets sent from Index or Stocks, the tick-and-type confirm, and what the staging process did.
// Nothing here places an order: a confirmed ticket is staged by the separate staging process (client 77),
// always with transmit off.
import { useState } from "react";
import { postJSON } from "../../ui/api";
import { Banner, Column, Panel, Pill, Table, Tile, Tone } from "../../ui/components";
import { useHub } from "../../shell/context";
import { useGet, type J } from "../market/data";
import { Legs } from "../index/common";

const TONE: Record<string, Tone> = { new: "b", confirmed: "a", staging: "a", staged: "g", failed: "r", cancelled: "n" };

export default function StageTab() {
  const { openDrawer, closeDrawer } = useHub();
  const [gen, setGen] = useState(0);
  const r = useGet("/api/stage/tickets", gen);
  const d = r.data;
  const refresh = () => setGen((g) => g + 1);
  const cols: Column<J>[] = [
    { key: "id", label: "#", align: "r", render: (t) => t.id },
    { key: "st", label: "Status", render: (t) => <Pill tone={TONE[t.status] ?? "n"}>{t.status}</Pill> },
    { key: "n", label: "Ticket", render: (t) => <span><b>{t.name}</b> <span className="muted">{t.symbol}{t.source === "stocks" ? " · Stocks" : ""} · {t.combos.length} combo{t.combos.length > 1 ? "s" : ""}</span></span> },
    { key: "a", label: "Account", render: (t) => t.account },
    { key: "q", label: "Lots", align: "r", render: (t) => t.quantity },
    { key: "c", label: "Created", render: (t) => <span className="muted">{t.created.slice(5, 16).replace("T", " ")} ET</span> },
  ];
  // 8 Dec: same colours as the status bar: live = green, paper = teal (Pill has no teal tone, so a styled span).
  const mode = d?.mode === "live" ? <Pill tone="g">LIVE TWS</Pill> : d?.mode === "paper" ? <span className="pill p-teal">PAPER TWS</span> : <Pill tone="n">port {d?.port ?? "?"}</Pill>;
  const proc = d?.process;
  return (
    <div className="stage-page">
      <p><b style={{ color: "var(--amber)" }}>ORDER STAGING: nothing transmits.</b> Orders are created in TWS with transmit off; you send them from TWS.</p>
      {!d?.enabled && <Banner tone="n" title="Staging is switched off (staging.enabled: false)">Tickets can still be made from Index or Stocks; nothing is staged until it is switched on.</Banner>}
      <div className="tiles">
        <Tile label="TWS" value={d?.mode ?? null} why="not loaded" sub={<>{mode} · client {d?.client_id ?? 77}</>} />
        <Tile label="Staging process" value={proc ? (proc.alive ? (proc.connected ? "connected" : "not connected") : "not running") : null} why="not loaded"
          sub={proc?.alive ? proc.detail : "start it with: python -m trading_hub.staging (keep it running: TWS drops untransmitted orders when it disconnects)"} />
      </div>
      <Panel title="Tickets" info="Made only by Send to Stage on Index, or the Stage tab of a Stocks idea or structure card. Click a new ticket to confirm or cancel it." right={<button className="btn" onClick={refresh}>Refresh</button>}>
        <Table columns={cols} rows={d?.tickets ?? null} rowKey={(t) => String(t.id)} missingWhy={r.err ?? undefined} empty="No tickets yet: send a candidate from Index or Stocks."
          onRowClick={(t) => openDrawer({ title: `Ticket #${t.id}`, sub: `${t.name} · ${t.account}`, body: <Ticket t={t} enabled={!!d?.enabled} mode={mode} done={() => { closeDrawer(); refresh(); }} /> })} />
      </Panel>
    </div>
  );
}

function Ticket({ t, enabled, mode, done }: { t: J; enabled: boolean; mode: JSX.Element; done: () => void }) {
  const [ticked, setTicked] = useState(false);
  const [typed, setTyped] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const act = (path: string, body?: unknown) => postJSON<J>(`/api/stage/tickets/${t.id}/${path}`, body).then(done).catch((e) => setErr(e.message));
  return (
    <div style={{ fontSize: 12.5 }}>
      <p>{mode} · account {t.account} · {t.quantity} lot{t.quantity > 1 ? "s" : ""}</p>
      {t.combos.map((c: J, i: number) => (
        <div key={i} style={{ marginBottom: 8 }}>
          <b>{c.name}</b> <span className="muted">limit {c.limit > 0 ? `${c.limit.toFixed(2)} debit` : `${Math.abs(c.limit).toFixed(2)} credit`}</span>
          <Legs legs={c.legs} />
        </div>
      ))}
      {t.result?.messages?.map((m: string, i: number) => <p key={i} className={t.status === "failed" ? "dn" : "muted"}>{m}</p>)}
      {t.status === "new" && (
        <div style={{ border: "1px solid var(--amber)", borderRadius: 6, padding: 8 }}>
          <label style={{ display: "flex", gap: 6 }}><input type="checkbox" checked={ticked} onChange={(e) => setTicked(e.target.checked)} />I have checked the legs, lots and limits. Create these orders in TWS with transmit off.</label>
          <label className="muted" style={{ display: "block", marginTop: 6 }}>Type {t.symbol} to confirm <input value={typed} onChange={(e) => setTyped(e.target.value)} style={{ width: 70 }} /></label>
          <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
            <button className="btn primary" disabled={!enabled || !ticked || typed.trim().toUpperCase() !== t.symbol} onClick={() => act("confirm", { ticked, symbol: typed })}>Confirm</button>
            <button className="btn" onClick={() => act("cancel")}>Cancel ticket</button>
          </div>
          {!enabled && <p className="muted">Staging is switched off: confirm is disabled.</p>}
        </div>
      )}
      {t.status === "staging" && <p className="muted">Being placed in TWS now (not transmitted).</p>}
      {t.status === "confirmed" && <><p className="muted">Waiting for the staging process to pick it up.</p><button className="btn" onClick={() => act("cancel")}>Cancel ticket</button></>}
      {err && <Banner tone="r" title={err} />}
    </div>
  );
}
