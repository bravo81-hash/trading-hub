// Today › Stage (C10, J1): tickets sent from a new trade, Index or Stocks, the tick-and-type confirm, and what the staging process did.
// Nothing here places an order: a confirmed ticket is staged by the separate staging process (client 77),
// always with transmit off.
import { useEffect, useState } from "react";
import { SavedPlan } from "../plan/Draft";
import { postJSON } from "../../ui/api";
import { Banner, Column, Panel, Pill, Tile, Tone } from "../../ui/components";
import { FitTable } from "../../ui/fit";
import { useGet, type J } from "../market/data";
import { Legs } from "../index/common";
import { EntryWarning, WeakLegs } from "../index/send";
import { Foot, useToday } from "../today/ctx";
import { inTws, partOff, ticketAt, ticketKey, ticketLogged, unseen } from "../today/list";

const TONE: Record<string, Tone> = { new: "b", confirmed: "a", staging: "a", staged: "g", failed: "r", cancelled: "n", expired: "n" };
const POLL_MS = 5000;
const etToday = () => new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" });
/** The status word: for a staged ticket what TWS says became of its orders, when it has said it. */
const word = (t: J): { tone: Tone; text: string } => inTws(t) ?? { tone: t.status === "staged" && t.result?.unconfirmed ? "a" : TONE[t.status] ?? "n", text: t.status };
const sizeOf = (t: J) => { const sec = t.combos?.[0]?.legs?.[0]?.sec, one = sec === "FUT" ? "contract" : sec === "STK" ? "share" : "lot"; return `${t.quantity} ${one}${t.quantity > 1 ? "s" : ""}`; };
const old = (t: J) => !t.standing && t.status === "staged" && String(t.created).slice(0, 10) < etToday();

export default function StageTab() {
  const { go } = useToday();
  const [gen, setGen] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const r = useGet("/api/stage/tickets", gen);
  const d = r.data;
  const refresh = () => setGen((g) => g + 1);
  useEffect(() => { const id = window.setInterval(() => { if (!document.hidden) refresh(); }, POLL_MS); return () => window.clearInterval(id); }, []);
  const cols: Column<J>[] = [
    { key: "id", label: "#", align: "r", render: (t) => t.id },
    { key: "st", label: "Status", render: (t) => <>{old(t) && inTws(t)?.id !== "filled" ? <span title="Staged on an earlier day. TWS drops orders that were not transmitted, so look in TWS for what became of it."><Pill tone="n">staged earlier</Pill></span>
      : <Pill tone={word(t).tone}>{word(t).text}</Pill>}{t.closing || t.rolling ? <span className="muted" title={t.standing ? "Stands in TWS until it fills or you cancel it" : undefined}> {t.standing ? "target" : t.closing ? "close" : "roll"}</span> : null}</> },
    { key: "n", label: "Ticket", render: (t) => <span><b>{t.name}</b> <span className="muted">{t.symbol}{t.source === "stocks" ? " · Stocks" : ""} · {t.combos.length} combo{t.combos.length > 1 ? "s" : ""}</span>{t.checks?.warning?.level === "stand_aside" && <span title={t.checks.warning.text} style={{ marginLeft: 6 }}><Pill tone="r">stand aside</Pill></span>}</span> },
    { key: "a", label: "Account", render: (t) => t.account },
    { key: "q", label: "Lots", align: "r", render: (t) => t.quantity },
    { key: "c", label: "Created", render: (t) => <span className="muted">{t.created.slice(5, 16).replace("T", " ")} ET</span> },
  ];
  const mode = <Mode d={d} />;
  const proc = d?.process;
  return (
    <div className="td-body stage-page" style={{ gridTemplateRows: "minmax(0, 1fr) auto" }}><div className="td-in">
      <p><b style={{ color: "var(--amber)" }}>ORDER STAGING: nothing transmits.</b> Orders are created in TWS with transmit off; you send them from TWS.</p>
      {!d?.enabled && <Banner tone="n" title="Staging is switched off (staging.enabled: false)">Tickets can still be made; nothing is staged until it is switched on.</Banner>}
      {d?.port_mismatch && d.place && <Banner tone="a" title={`Staging is moving from TWS on ${d.place} to the one the hub uses now`}>It takes a few seconds. Wait for it before you send an order.</Banner>}
      {d?.port_mismatch && !d.place && <Banner tone="a" title={`The staging process is still on port ${d.port}, not the port in settings`}>Restart it to use the new one. The live/paper label here is the port it is really on.</Banner>}
      {d?.waits_for_github && <Banner tone="a" title="New orders wait: GitHub can't be asked whether this computer still has the hub">
        The other computer may have started its hub meanwhile, and an order must never go out from both. It goes on by itself once GitHub answers. Orders already in TWS stay there.
        <button className="btn" style={{ display: "block", marginTop: 6 }} onClick={() => { if (confirm("Send orders from this computer for the next two hours without asking GitHub? Only do this when the hub isn't running on the other computer.")) postJSON("/api/twin/send-here").then(() => { setErr(null); refresh(); }).catch((e) => setErr(e.message)); }}>The other one is off: send from here</button>{err}</Banner>}
      {d?.settings_problem && <Banner tone="a" title={d.settings_problem} />}
      <div className="tiles">
        <Tile label="TWS" value={d?.mode ?? null} why="not loaded" sub={<>{d?.place && <>{d.place} · </>}{mode} · client {d?.client_id ?? 77}</>} />
        <Tile label="Staging process" value={proc ? (proc.alive ? (proc.connected ? "connected" : "not connected") : "not running") : null} why="not loaded"
          sub={proc?.alive ? proc.detail : "the Trading Hub button on your desktop starts it (keep it running: TWS drops untransmitted orders when it disconnects)"} />
      </div>
      <Panel title="Tickets" info="Made only by Send to Stage on a new trade, or Roll or Close on Stage on an open one. Click a ticket to confirm, cancel or read it." right={<button className="btn" onClick={refresh}>Refresh</button>}>
        <FitTable columns={cols} rows={d?.tickets ?? null} rowKey={(t) => String(t.id)} missingWhy={r.err ?? undefined} empty="No tickets. Send one from a new trade, from Ideas, or close an open trade."
          onRowClick={(t) => go(ticketAt(t.id))} />
      </Panel>
    </div><Foot /></div>
  );
}

/** Which TWS the staging process is on. 8 Dec: same colours as the status bar: live = green, paper = teal. */
function Mode({ d }: { d: J | null }) {
  return d?.mode === "live" ? <Pill tone="g">LIVE TWS</Pill> : d?.mode === "paper" ? <span className="pill p-teal">PAPER TWS</span> : <Pill tone="n">port {d?.port ?? "?"}</Pill>;
}

/** Re-reads its ticket while open, so one that expired or changed can't be confirmed from an old copy. */
export function Ticket({ first, done }: { first: J; done: () => void }) {
  const { log, changed } = useToday();
  const [gen, setGen] = useState(0);
  const [busy, setBusy] = useState(false);
  useEffect(() => { const id = window.setInterval(() => { if (!document.hidden) setGen((g) => g + 1); }, POLL_MS); return () => window.clearInterval(id); }, []);
  const live = useGet("/api/stage/tickets", gen).data;
  const t: J = live?.tickets?.find((x: J) => x.id === first.id) ?? first;
  const enabled = !!live?.enabled;
  const proc = live?.process;
  const notUp = !proc ? "Loading…" : !proc.alive ? "The staging process isn't running. The launcher should bring it back within 2 minutes; if not, click the Trading Hub button on your desktop." : !proc.connected ? "The staging process isn't connected to TWS." : null;
  const canRetry = t.status === "failed" && t.result?.staged != null && t.result.staged < t.combos.length && !t.result.retried_as;
  const [ticked, setTicked] = useState(false);
  const [typed, setTyped] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const act = (path: string, body?: unknown) => {
    if (busy) return;
    setBusy(true); setErr(null);
    postJSON<J>(`/api/stage/tickets/${t.id}/${path}`, body).then(done).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const dealt = () => postJSON("/api/session/log", { kind: "manage", key: ticketKey(t), label: `Ticket #${t.id} ${t.name}`, status: "done", account: t.account }).then(changed).catch((e) => setErr(e.message));
  return (
    <div style={{ fontSize: 12.5 }}>
      <p><Mode d={live} /> · account {t.account} · {sizeOf(t)}{t.standing ? " · target order, stands until it fills or you cancel it" : t.closing ? " · closing" : t.rolling ? " · rolling" : ""} · <Pill tone={word(t).tone}>{word(t).text}</Pill></p>
      {!t.closing && !t.rolling && !t.hedge && (t.status === "new" ? <EntryWarning source={t.source} symbol={t.symbol} strategy={t.strategy} account={t.account} saved={t.checks?.warning} />
        : t.checks?.warning && <Banner tone={t.checks.warning.level === "stand_aside" ? "r" : "a"} title={t.checks.warning.text} />)}
      {t.combos.map((c: J, i: number) => (
        <div key={i} style={{ marginBottom: 8 }}>
          <b>{c.name}</b> <span className="muted">limit {c.limit == null ? "missing" : c.legs?.[0]?.sec ? `${c.limit > 0 ? "buy" : "sell"} at ${Math.abs(c.limit).toFixed(2)}` : c.limit === 0 ? "0.00 even" : c.limit > 0 ? `${c.limit.toFixed(2)} debit` : `${Math.abs(c.limit).toFixed(2)} credit`}</span>
          <Legs legs={c.legs} />
        </div>
      ))}
      {!t.closing && !t.rolling && !t.hedge && <SavedPlan id={t.id} />}
      {t.prices && <p className="muted" title="The quotes the limits came from. A new trade can't be confirmed on old ones.">Prices: {t.prices.text}</p>}
      {t.prices?.weak?.length > 0 && <WeakLegs weak={t.prices.weak} />}
      {t.checks && <p className={t.checks.status === "live" ? "muted" : "dn"}>{t.closing || t.rolling ? "Holdings" : "Leg clash"} {t.checks.status === "live" ? "checked against IBKR" : "not checked against live IBKR positions"}: {t.checks.summary}{t.checks.flags?.length ? ` · ${t.checks.flags.join("; ")}` : ""}</p>}
      {t.result?.unconfirmed ? <Banner tone="a" title="TWS did not confirm every order">Look for them in TWS before you send anything again.</Banner>
        : unseen(t) && !old(t) ? <Banner tone="a" title="Sent to TWS: press Transmit there">TWS doesn't report an order it holds with transmit off, so the hub can't see whether it is there. If it isn't listed, don't send it again: check TWS first.</Banner> : null}
      {t.result?.lots && <Banner tone="a" title={`Not the ${sizeOf(t)} on this ticket`}>The size was changed in TWS: {t.combos.slice(0, t.result.lots.length).map((c: J, i: number) => `${c.name} ${t.result.lots[i]}`).join(" · ")}. The hub counts what is in TWS.</Banner>}
      {partOff(t) && <Banner tone="r" title="Part of it filled, and the rest was cancelled">Check what you hold now in TWS and in Book, then send what is left.</Banner>}
      {t.result?.messages?.map((m: string, i: number) => <p key={i} className={t.status === "failed" ? "dn" : "muted"}>{m}</p>)}
      {t.status === "new" && (
        <div style={{ border: "1px solid var(--amber)", borderRadius: 6, padding: 8 }}>
          <label style={{ display: "flex", gap: 6 }}><input type="checkbox" checked={ticked} onChange={(e) => setTicked(e.target.checked)} />I have checked the legs, lots and limits. Create these orders in TWS with transmit off.</label>
          <label className="muted" style={{ display: "block", marginTop: 6 }}>Type {t.symbol} to confirm <input value={typed} onChange={(e) => setTyped(e.target.value)} style={{ width: 70 }} /></label>
          <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
            <button className="btn primary" disabled={busy || !enabled || !!notUp || !ticked || typed.trim().toUpperCase() !== t.symbol} onClick={() => act("confirm", { ticked, symbol: typed })}>Confirm</button>
            <button className="btn" disabled={busy} onClick={() => act("cancel")}>Cancel ticket</button>
          </div>
          {!enabled && <p className="muted">Staging is switched off: confirm is disabled.</p>}
          {enabled && notUp && <p className="muted">{notUp}</p>}
        </div>
      )}
      {t.status === "staging" && <p className="muted">Being placed in TWS now (not transmitted).</p>}
      {t.status === "confirmed" && <><p className="muted">{live?.waits_for_github ? "It waits: GitHub can't be asked whether this computer still has the hub. Close this to see what you can do." : "Waiting for the staging process to pick it up."}</p><button className="btn" onClick={() => act("cancel")}>Cancel ticket</button></>}
      {canRetry && <button className="btn" disabled={busy} onClick={() => act("retry")} title="A new ticket with only the combos that never reached TWS. It needs its own confirm.">Send the rest again ({t.combos.length - t.result.staged} of {t.combos.length})</button>}
      {!old(t) && (t.result?.orders ?? []).some((o: string | null) => o == null || o === "sent_unseen") && <button className="btn" disabled={busy} onClick={() => act("not-in-tws")}
        title="Press this after you looked and the order isn't there, for example because you deleted it. The hub then stops counting it, so you can send the trade again. It changes nothing in TWS.">It isn't in TWS</button>}
      {!old(t) && (t.status === "failed" || partOff(t) || t.result?.unconfirmed) && (ticketLogged(t, log) ? <p className="muted">In the day's log: dealt with.</p>
        : <button className="btn" disabled={busy} onClick={dealt} title="Writes a line in the day's log and takes this ticket off what is left to do.">I've dealt with it</button>)}
      {t.result?.retried_as && <p className="muted">Sent again as ticket #{t.result.retried_as}.</p>}
      {err && <Banner tone="r" title={err} />}
    </div>
  );
}
