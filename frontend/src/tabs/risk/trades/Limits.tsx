// C10: worst cases, the A14 rules, strategy caps and the stress check per account, plus the limits form.
import { Fragment, useState } from "react";
import { postJSON } from "../../../ui/api";
import { Banner, Column, Panel, Pill, RuleId, Table, Tile, V } from "../../../ui/components";
import { day, money, num, pct, pnl, signClass, timeET } from "../../../ui/fmt";
import { useHub } from "../../../shell/context";
import { Head, ITabs, State, grid, usePaged } from "./common";
import { Cap, LimitAcct, LimitChange, LimitsConfig, LimitsResp, useRisk } from "./data";

const shown = (v: LimitsConfig["values"][string]) => (v == null ? null : typeof v === "number" ? String(v) : Object.entries(v).map(([k, x]) => `${k} ${x}`).join(" · "));

export default function LimitsView() {
  const { account, refreshTick } = useHub();
  const { data, err, reload } = useRisk<LimitsResp>("/api/risk/limits", {}, refreshTick);
  const accts = data?.accounts?.filter((a) => account === "All" || a.label === account) ?? null;
  const alerts = accts?.flatMap((a) => a.alerts.map((t) => `${a.label}: ${t}`)) ?? [];
  const unchecked = accts?.filter((a) => !a.checked) ?? [];
  const short = accts?.filter((a) => a.left_out) ?? [];
  const [view, setView] = useState<"check" | "change">("check");
  const pend = data?.config?.pending.length ?? 0;

  return (
    <>
      <Panel title="Limits" info="Worst cases are intrinsic (at expiry, any price). Information only: nothing here closes, blocks or sizes a trade."
        right={<><ITabs items={[{ id: "check", label: "By account" }, { id: "change", label: <>Change limits{pend > 0 && <> <Pill tone="a">{pend} pending</Pill></>}</> }]} value={view} onChange={setView} /><span style={{ marginLeft: "auto" }}><Head m={data} /></span></>}>
        <State m={data} err={err} />
        {alerts.length > 0 && <Banner tone="r" title={`${alerts.length} limit alert${alerts.length > 1 ? "s" : ""}`}>{alerts.join(" · ")}</Banner>}
        {data?.status === "ok" && accts && accts.length === 0 && <Banner tone="n" title="No account was checked">{account === "All" ? "No account has a priced trade in the inputs." : `No priced trade for ${account} in the inputs.`} Nothing is shown as inside its limits.</Banner>}
        {unchecked.length > 0 && <Banner tone="a" title={`Can't check ${unchecked.map((a) => a.label).join(", ")}`}>{unchecked.map((a) => `${a.label}: ${a.reason}`).join(" · ")}. Missing is not a pass.</Banner>}
        {short.length > 0 && <Banner tone="a" title="These limits leave out something you hold">{short.map((a) => `${a.label}: ${a.left_out}`).join(" · ")}.</Banner>}
        {accts && accts.length > 0 && alerts.length === 0 && unchecked.length === 0 && short.length === 0 && <Banner tone="g" title="Every account is inside its limits" />}
      </Panel>
      {view === "check" && accts && <div style={grid(`repeat(${Math.max(1, accts.length)}, minmax(0, 1fr))`)}>{accts.map((a) => <Account key={a.label} a={a} narrow={accts.length > 1} />)}</div>}
      {view === "change" && data?.config && <Form cfg={data.config} onSaved={reload} />}
    </>
  );
}

function Account({ a, narrow }: { a: LimitAcct; narrow: boolean }) {
  const s = a.stress;
  const r = a.a14;
  const capCols: Column<Cap>[] = [
    { key: "k", label: "Strategy", render: (c) => <b>{c.key}</b> },
    { key: "n", label: "Trades", align: "r", render: (c) => c.n },
    { key: "p", label: "Worst % NAV", align: "r", render: (c) => <V v={pct(c.pct)} why="no NAV for this account" className={c.over ? "dn" : ""} /> },
    { key: "c", label: "Cap", align: "r", render: (c) => <V v={pct(c.cap)} why="no cap set: add one below" /> },
    { key: "o", label: "", render: (c) => <>{c.over && <Pill tone="r">over</Pill>} {c.open_ended > 0 && <Pill tone="a">{c.open_ended} open-ended</Pill>} {c.unpriced > 0 && <Pill tone="n">{c.unpriced} unpriced</Pill>}</> },
  ];
  const stressFill = s.pct != null && s.limit ? s.pct / s.limit : 0;
  const [caps, capPager] = usePaged(a.caps, narrow ? 5 : 8);
  return (
    <Panel title={a.label} right={<>{a.over ? <Pill tone="r">over a limit</Pill> : a.alerts.length ? <Pill tone="a">{a.alerts.length} alert{a.alerts.length > 1 ? "s" : ""}</Pill> : !a.checked ? <span title={a.unchecked_reasons.join("; ")}><Pill tone="a">can't check: {a.reason}</Pill></span> : a.left_out ? <span title={a.left_out}><Pill tone="a">ONE report behind</Pill></span> : <Pill tone="g">inside</Pill>}<span className="muted num" style={{ marginLeft: 8 }}>NAV {money(a.nav_usd) ?? "—"}</span></>}>
      <div className={`tiles${narrow ? " compact" : ""}`}>
        <Tile label={`Stress: ±${num(s.move, 0)}% day`} info={`The worse side of an SPX ±${s.move}% day (RUT ${num(1.2 * s.move, 1)}%), ${s.mode}, as % of NAV. Sticky strike beside it.`}
          value={pct(s.pct)} why="needs NAV" valueClass={s.guessed ? "wa" : s.limit != null && s.pct != null && s.pct > s.limit ? "dn" : ""}
          sub={<>{s.guessed ? <b className="wa">estimate · </b> : null}limit <V v={pct(s.limit)} why="no stress limit set" /> · strike {pct(s.strike_pct) ?? "—"}</>} meter={s.limit ? { fill: stressFill, tone: s.guessed ? "a" : stressFill > 1 ? "r" : stressFill > 0.8 ? "a" : "g", limit: 1 } : undefined} />
        <Tile label={`SPX −${num(s.move, 0)}% / +${num(s.move, 0)}%`} value={pnl(s.down)} why="not priced" valueClass={signClass(s.down)} sub={<>up side <span className={signClass(s.up)}>{pnl(s.up) ?? "—"}</span></>} />
        <Tile label="±10% day" value={pnl(Math.min(...s.ten.filter((x): x is number => x != null)))} why="not priced" valueClass="dn" sub={`down ${pnl(s.ten[0]) ?? "—"} · up ${pnl(s.ten[1]) ?? "—"}`} />
        <Tile label="All-strategy cap" value={pct(a.cap)} why="no total cap set" />
      </div>
      <div className="ph" style={{ marginTop: 10 }}><h3><RuleId id="A14" /> rules</h3>{r && <span className="note">from {day("2026-11-02", true)}</span>}</div>
      {!r ? <span className="muted">No A14 trades in this account.</span> : (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "auto 1fr auto 1fr", gap: "4px 10px" }} className="num">
            <span className="muted">Ids per ticker</span><span>{Object.entries(r.ids).map(([k, n]) => `${k} ${n}`).join(" · ") || "—"} <span className="dim">(cap {r.cap})</span></span>
            <span className="muted">Worst id</span><span className={r.largest != null && r.largest > r.lim ? "dn" : ""}><V v={pct(r.largest)} why="needs NAV" /> <span className="dim">(≤ {pct(r.lim)} NAV)</span></span>
            <span className="muted">All A14 worst</span><span><V v={money(r.worst_usd)} why="unpriced" /> · <V v={pct(r.worst_pct)} why="needs NAV" /></span>
            <span className="muted">Unpriced ids</span><span>{r.unpriced}</span>
          </div>
          {r.over.length > 0 && <Banner tone="r" title="Ids over the 7.5% worst case">{r.over.map((o) => `${o.name} ${pct(o.pct) ?? "—"}${o.before ? " (opened before the rule)" : ""}`).join(" · ")}</Banner>}
        </>
      )}
      <div className="ph" style={{ marginTop: 10 }}><h3>Worst-case caps</h3>{capPager}</div>
      <Table columns={capCols} rows={caps} rowKey={(c) => c.key} empty="No capped strategies open." />
    </Panel>
  );
}

function Form({ cfg, onSaved }: { cfg: LimitsConfig; onSaved: () => void }) {
  const keys = Object.keys(cfg.names);
  const [key, setKey] = useState(keys[0] ?? "stress");
  const [val, setVal] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const cur = cfg.values[key];
  const curN = typeof cur === "number" ? cur : cur ? Math.max(...Object.values(cur)) : null;
  const n = val.trim() === "" ? null : Number(val);
  const looser = n == null ? curN != null : curN == null ? false : n > curN;

  const save = () => {
    setBusy(true);
    postJSON<{ config: LimitsConfig }>("/api/risk/limits", { key, value: n }).then((r) => {
      const pend = r.config.pending.find((p) => p.key === key);
      setMsg({ ok: true, text: pend ? `Saved. Looser, so it applies from ${day(pend.effective)} (next US session).` : "Saved. Tighter, so it applies now." });
      setVal(""); onSaved();
    }).catch((e) => setMsg({ ok: false, text: String(e.message ?? e) })).finally(() => setBusy(false));
  };
  const [log, logPager] = usePaged([...cfg.pending, ...cfg.log.filter((l) => !cfg.pending.some((p) => p.id === l.id))], 12);
  const logCols: Column<LimitChange>[] = [
    { key: "m", label: "Made", render: (c) => `${day(c.made)} ${timeET(c.made) ?? ""}` },
    { key: "k", label: "Limit", render: (c) => cfg.names[c.key] ?? c.key },
    { key: "c", label: "Change", align: "r", render: (c) => <span className="num">{c.old ?? "none"} → {c.new ?? "none"}</span> },
    { key: "e", label: "From", render: (c) => (c.effective > cfg.today ? <Pill tone="a">{day(c.effective)}</Pill> : day(c.effective)) },
  ];

  return (
    <div style={grid("minmax(0, 1fr) minmax(0, 1fr)")}>
      <Panel title="Change a limit" info="Values are % of NAV (the id cap is a count).">
        <Banner tone="b" title="Tighter applies immediately; looser from the next session">A raised or removed limit waits for the next US session, so a cap loosened in the minute you want to open a trade stops nothing.</Banner>
        <div style={{ display: "grid", gridTemplateColumns: "1.4fr 1fr auto", gap: 8, alignItems: "end", marginTop: 10 }}>
          <label style={{ display: "grid", gap: 3 }} className="muted">Limit
            <select className="chip" value={key} onChange={(e) => { setKey(e.target.value); setMsg(null); }}>{keys.map((k) => <option key={k} value={k}>{cfg.names[k]}</option>)}</select>
          </label>
          <label style={{ display: "grid", gap: 3 }} className="muted">New value
            <input className="chip num" style={{ borderRadius: 6, color: "var(--text)" }} value={val} onChange={(e) => setVal(e.target.value)} placeholder={key === "ids:A14" ? "e.g. 4" : "e.g. 12.5"} />
          </label>
          <button className="btn amb" onClick={save} disabled={busy || (n != null && !Number.isFinite(n))}>{busy ? "Saving…" : "Save"}</button>
        </div>
        <p className="note" style={{ marginTop: 6 }}>Now {shown(cur) ?? "not set"}; leave empty to remove. {n == null && curN == null ? "Nothing to change." : looser ? "This is looser: it will apply from the next session." : "This is tighter: it applies now."}</p>
        {msg && <Banner tone={msg.ok ? "g" : "r"} title={msg.text} />}
        <div className="ph" style={{ marginTop: 10 }}><h3>In force</h3></div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr auto", gap: "3px 10px" }} className="num">
          {keys.map((k) => <Fragment key={k}><span className="muted">{cfg.names[k]}</span><V v={shown(cfg.values[k])} why="not set" /></Fragment>)}
        </div>
      </Panel>
      <Panel title="Pending and recent changes" right={logPager}>
        <Table columns={logCols} rows={log} rowKey={(c) => String(c.id)} empty="No changes yet." />
      </Panel>
    </div>
  );
}
