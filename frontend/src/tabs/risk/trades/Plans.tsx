// C8: what to do with each open trade (strategy cards + your saved plan), with close prices and index levels.
import { useMemo, useState } from "react";
import { postJSON } from "../../../ui/api";
import { Banner, Column, ITabs, Panel, Pill, Table, Tile, Tone, TwsText, V } from "../../../ui/components";
import { FitTable } from "../../../ui/fit";
import { usePick } from "../../../ui/pickbar";
import { day, num, pct, pnl, signClass, timeET } from "../../../ui/fmt";
import { useHub } from "../../../shell/context";
import { livePlan } from "../../../shell/live";
import { useLive } from "../../../shell/useLive";
import { Head, State, grid } from "./common";
import { CloseTrade } from "./CloseToStage";
import { CloseAt, Level, PlanRow, PlansResp, Saved, useRisk } from "./data";

const ACT: Record<PlanRow["plan"]["act"], Tone> = { exit: "r", close: "a", decide: "a", review: "a", marks: "n", slow: "b", hold: "g" };
const lvl = (l: Level) => (!l ? null : l.past ? "already past" : [l.dn != null ? `↓ ${num(l.dn)}` : null, l.up != null ? `↑ ${num(l.up)}` : null].filter(Boolean).join(" · ") || null);
const closeText = (c: CloseAt) => `${c.side} ${c.lots ?? ""} @ ${num(c.px, 2)}  (≈ ${pnl(c.total)} total)\n${c.ratio.split(", ").join("\n")}`;

/** One trade's plan editor where only its key is at hand (Today opens it beside the trade). */
export function EditPlan({ k, onSaved }: { k: string; onSaved: () => void }) {
  const { refreshTick } = useHub();
  const { data, err } = useRisk<PlansResp>("/api/risk/plans", {}, refreshTick);
  const r = data?.plans?.find((p) => p.key === k);
  if (!r) return <span className="muted">{err ?? data?.why ?? (data ? "This trade has no plan to change." : "Loading the plan…")}</span>;
  return <Editor r={r} saved={data?.saved[r.key] ?? null} card={r.strategy ? data?.cards?.[r.strategy] ?? null : null} onSaved={onSaved} />;
}

export default function PlansView() {
  const { account, refreshTick, openDrawer, closeDrawer } = useHub();
  const { data, err, reload } = useRisk<PlansResp>("/api/risk/plans", {}, refreshTick);
  const live = useLive();
  const mine = useMemo(() => data?.plans?.filter((p) => account === "All" || p.account === account).map((p) => livePlan(p, live)) ?? null, [data, account, live]);      // the P&L as it streams (C30)
  const pick = usePick(mine, (r) => ({ name: r.name, ticker: r.underlying, strategy: r.strategy, expiries: r.expiries ?? [] })), rows = pick.rows;
  const unpriced = data?.unpriced?.filter((p) => account === "All" || p.account === account) ?? [];

  const open = (r: PlanRow) => openDrawer({
    title: r.name, sub: `${r.account} · ${r.underlying} · ${r.strategy ?? "no strategy card"}`,
    body: <Editor key={r.key} r={r} saved={data?.saved[r.key] ?? null} card={r.strategy ? data?.cards?.[r.strategy] ?? null : null} onSaved={() => { reload(); closeDrawer(); }} />,
  });

  const [part, setPart] = useState<"trades" | "cards">("trades");
  const cols: Column<PlanRow>[] = [
    { key: "a", label: "Do", sort: (r) => r.plan.pri, render: (r) => <span title={r.plan.why}><Pill tone={ACT[r.plan.act]}>{r.plan.label}</Pill></span> },
    { key: "n", label: "Trade", sort: (r) => r.name, render: (r) => <><b>{r.name}</b>{r.plan.custom && <span className="tag" style={{ marginLeft: 6 }} title="your saved values override the card">custom</span>}</> },
    { key: "ac", label: "Acct", sort: (r) => r.account, render: (r) => r.account },
    { key: "en", label: "Entry", sort: (r) => r.entered, render: (r) => <V v={day(r.entered)} why="ONE has no open date for this trade" /> },
    { key: "dit", label: "DIT", align: "r", sort: (r) => r.dit, render: (r) => <V v={r.dit != null ? String(r.dit) : null} why="ONE has no open date for this trade" /> },
    { key: "p", label: "P&L % margin", align: "r", sort: (r) => r.total_pct, render: (r) => <V v={pct(r.total_pct, true)} why="no ONE margin" className={signClass(r.total_pct)} /> },
    { key: "t", label: "Target", align: "r", sort: (r) => r.plan.tp, render: (r) => <V v={pct(r.plan.tp, true)} why="this card has no target" /> },
    { key: "d", label: "Decide", align: "r", render: (r) => <V v={pct(r.plan.decide, true)} why="this card has no decide line" /> },
    { key: "s", label: "Stop", align: "r", sort: (r) => r.plan.stop, render: (r) => <V v={pct(r.plan.stop, true)} why="this card has no stop: watch the time stop" /> },
    { key: "dte", label: "DTE / time stop", align: "r", sort: (r) => r.plan.dte, render: (r) => <span className="num">{r.plan.dte} / <V v={r.plan.time_dte != null ? String(r.plan.time_dte) : null} why="no time stop on this card" />{r.plan.max_days != null && <span className="muted"> · day {r.plan.dit ?? "?"} of {r.plan.max_days}</span>}</span> },
    { key: "c", label: "Close at", align: "r", render: (r) => <V v={r.plan.close_at ? `${r.plan.close_at.side} ${num(r.plan.close_at.px, 2)}` : null} why="needs marks and a ratio" /> },
    { key: "lv", label: "Index at stop", align: "r", render: (r) => <V v={lvl(r.plan.at.stop)} why="no stop, or not reachable in ±25%" /> },
    { key: "adj", label: "Adjust?", render: (r) => <span title={r.plan.adj.why}>{r.plan.adj.ok}</span> },
  ];

  return (
    <>
      <Panel title={<ITabs items={[{ id: "trades", label: "Trade plans" }, { id: "cards", label: "Strategy cards" }]} value={part} onChange={setPart} />} right={<Head m={data} />}
        info="Each strategy card's exits (target / decide / stop / time stop) applied to every open trade; your saved values win. Click a row to edit its plan. The cards themselves are on the second tab.">
        <State m={data} err={err} />
        {part === "trades" && unpriced.length > 0 && <Banner tone="a" title={`${unpriced.length} open trade${unpriced.length > 1 ? "s" : ""} not priced: no plan shown`}>{unpriced.map((u) => `${u.name} (${u.account}): ${u.why}`).join(" · ")}</Banner>}
        {part === "trades" && rows && <div className="plans-tbl">{pick.bar}<FitTable columns={cols} rows={rows} rowKey={(r) => r.key} onRowClick={open} empty={pick.on ? "No trade matches the filter." : unpriced.length ? "No priced trades in this account." : "No open trades in this account."} /></div>}
      {part === "cards" && data?.cards && (
        <div style={grid("repeat(auto-fill, minmax(200px, 1fr))", 10)}>
          {Object.entries(data.cards).map(([k, c]) => (
            <div key={k} className="panel" style={{ padding: "7px 9px", background: "var(--panel2)" }}>
              <div className="ph" style={{ marginBottom: 4 }}><h3>{k}</h3><span className="tag">heuristic</span></div>
              <div className="num" style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "2px 10px", fontSize: 12 }}>
                <span className="muted">Target</span><span>{c.tp != null ? pct(Number(c.tp), true) : <V v={null} why="no target on this card" />}{c.tp_by ? Object.entries(c.tp_by as Record<string, number>).map(([u, v]) => ` · ${u} ${pct(Number(v), true)}`).join("") : ""}</span>
                <span className="muted">Decide</span><V v={c.decide != null ? pct(Number(c.decide), true) : null} why="no decide line" />
                <span className="muted">Stop</span><V v={c.stop != null ? pct(Number(c.stop), true) : null} why="no stop on this card" />
                <span className="muted">Time stop</span><V v={[c.time_dte != null ? `${c.time_dte} DTE` : c.time_frac != null ? `${pct(100 * Number(c.time_frac), false, 0)} of DTE` : null, c.max_days != null ? `day ${c.max_days}` : null].filter(Boolean).join(" or ") || null} why="none" />
                <span className="muted">Adjust</span><span>{String(c.adjust ?? "—")}</span>
              </div>
            </div>
          ))}
        </div>
      )}
      </Panel>
    </>
  );
}

function Editor({ r, saved, card, onSaved }: { r: PlanRow; saved: Saved | null; card: Record<string, unknown> | null; onSaved: () => void }) {
  const p = r.plan;
  const init = (k: keyof Saved) => (saved?.[k] != null ? String(saved[k]) : "");
  const [f, setF] = useState({ target_pct: init("target_pct"), decide_pct: init("decide_pct"), stop_pct: init("stop_pct"), time_dte: init("time_dte"), adjust: init("adjust"), notes: init("notes") });
  const [msg, setMsg] = useState<{ tone: Tone; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [part, setPart] = useState<"now" | "orders" | "edit">("now");   // three short parts, so the drawer never scrolls
  const n = (s: string) => (s.trim() === "" ? null : Number(s));
  const enc = encodeURIComponent(r.key);

  const save = () => {
    setBusy(true);
    const body = { target_pct: n(f.target_pct), decide_pct: n(f.decide_pct), stop_pct: n(f.stop_pct), time_dte: f.time_dte.trim() === "" ? null : parseInt(f.time_dte, 10), adjust: f.adjust || null, notes: f.notes.trim() || null };
    postJSON(`/api/risk/plans/${enc}`, body).then(onSaved).catch((e) => setMsg({ tone: "r", text: String(e.message ?? e) })).finally(() => setBusy(false));
  };
  const reset = () => { setBusy(true); postJSON(`/api/risk/plans/${enc}/delete`).then(onSaved).catch((e) => setMsg({ tone: "r", text: String(e.message ?? e) })).finally(() => setBusy(false)); };
  const field = (k: keyof typeof f, label: string, ph: unknown) => (
    <label style={{ display: "grid", gap: 3 }} className="muted">{label}
      <input className="chip num" style={{ borderRadius: 6, color: "var(--text)" }} value={f[k]} placeholder={ph != null ? `card: ${ph}` : "none"} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
    </label>
  );

  return (
    <>
      <Banner tone={ACT[p.act]} title={p.label}>{p.why}</Banner>
      <CloseTrade id={r.id} />
      <ITabs items={[{ id: "now", label: "Levels" }, { id: "orders", label: "Closing orders" }, { id: "edit", label: saved ? "Your plan ●" : "Your plan" }]} value={part} onChange={setPart} />
      {part === "now" && <>
      <div className="tiles">
        <Tile label="P&L now" value={pnl(r.pnl_now)} valueClass={`num ${signClass(r.pnl_now)}`} sub={`${pct(r.total_pct, true) ?? "—"} of margin${p.unverified ? " · not verified: a leg has no bid/ask quote" : ""}`} />
        <Tile label="Spot" value={num(r.spot, 2)} valueClass="num" sub={p.band ? `band ${num(p.band[0])}–${num(p.band[1])}` : "no delta band"} />
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "4px 10px" }} className="num">
        <span className="muted">Target at</span><V v={pnl(p.lv.tp)} why="no target" />
        <span className="muted">Decide at</span><V v={p.lv.decide != null ? `${pnl(p.lv.decide)} · index ${lvl(p.at.decide) ?? "—"}` : null} why="no decide line" />
        <span className="muted">Stop at</span><V v={p.lv.stop != null ? `${pnl(p.lv.stop)} · index ${lvl(p.at.stop) ?? "—"}` : null} why="no stop" />
        <span className="muted">Stop with IV</span><V v={lvl(p.at.stop_iv)} why="no stop, or the joint IV move never reaches it" />
        <span className="muted">Expected move</span><V v={pct(p.move)} why="no IV" />
        <span className="muted">Adjust</span><span title={p.adj.why}>{p.adj.ok} · {p.adj.why}</span>
      </div>
      {p.how && <p className="note">{p.how}</p>}
      </>}
      {part === "orders" && <>
      {p.close_at ? <><div className="muted">Close order (copy into TWS)</div><TwsText text={closeText(p.close_at)} /></> : <p className="muted">No close order to show: the plan has no target, or the trade has no ONE margin or an open price is missing.</p>}
      {p.stop_close_at && <><div className="muted">At the stop it would be</div><TwsText text={closeText(p.stop_close_at)} /></>}
      </>}
      {part === "edit" && <>
      <div className="ph" style={{ marginTop: 6 }}><h3>Your plan for this trade</h3>{saved && <span className="note">saved {day(saved.updated_at)} {timeET(saved.updated_at)}</span>}</div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
        {field("target_pct", "Target % of margin", card?.tp)}
        {field("decide_pct", "Decide %", card?.decide)}
        {field("stop_pct", "Stop % (below 0)", card?.stop)}
        {field("time_dte", "Time stop (DTE)", card?.time_dte)}
        <label style={{ display: "grid", gap: 3 }} className="muted">Adjust
          <select className="chip" value={f.adjust} onChange={(e) => setF({ ...f, adjust: e.target.value })}>
            <option value="">card: {String(card?.adjust ?? "none")}</option><option value="gated">gated</option><option value="one">one</option><option value="never">never</option>
          </select>
        </label>
      </div>
      <label style={{ display: "grid", gap: 3 }} className="muted">Notes
        <textarea className="chip" rows={3} style={{ borderRadius: 6, color: "var(--text)", font: "inherit" }} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />
      </label>
      {msg && <Banner tone={msg.tone} title={msg.text} />}
      <div style={{ display: "flex", gap: 8 }}>
        <button className="btn amb" onClick={save} disabled={busy}>{busy ? "Saving…" : "Save plan"}</button>
        {saved && <button className="btn" onClick={reset} disabled={busy} title="Forget your values and use the card again">Back to the card</button>}
      </div>
      <p className="note">Saving stores your values only; nothing is sent to TWS. Empty fields use the card.</p>
      </>}
    </>
  );
}
