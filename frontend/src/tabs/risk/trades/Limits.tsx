// C10: the Limits page. Try values: type your own, see at once what each would do, keep them when happy (24 Dec 2026).
// By account: every account against the limits in force. History: what was changed, when.
import { useEffect, useRef, useState } from "react";
import { postJSON } from "../../../ui/api";
import { Banner, Column, Info, Panel, Pill, RuleId, Table, Tile, Tone, V } from "../../../ui/components";
import { day, money, num, pct, pnl, signClass, timeET } from "../../../ui/fmt";
import { withWaiting, type BRow, type LeftOut, type Waiting } from "./budgetSum";
import { useHub } from "../../../shell/context";
import { Head, ITabs, State, grid, usePaged } from "./common";
import { Cap, LimitAcct, LimitChange, LimitsConfig, LimitsResp, useRisk } from "./data";
import { MAIN, OLD, PRESETS, ROWS, cellKey, changes, moreLike, oldOff, oldOn, preset, readCell, sayKey, stands, trying, typed, using, valueOf, type Draft, type Each, type Row, type State as Stand, type Use } from "./limitRules";

const SAVE_MS = 700;
const TONE: Record<Stand, Tone> = { off: "n", ok: "g", near: "a", over: "r", unknown: "a" };

export default function LimitsView() {
  const { account, refreshTick } = useHub();
  const { data, err, reload } = useRisk<LimitsResp>("/api/risk/limits", {}, refreshTick);
  const all = data?.accounts ?? null, accts = all?.filter((a) => account === "All" || a.label === account) ?? null;
  const alerts = accts?.flatMap((a) => a.alerts.map((t) => `${a.label}: ${t}`)) ?? [];
  const unchecked = accts?.filter((a) => !a.checked) ?? [];
  const short = accts?.filter((a) => a.left_out) ?? [];
  const [view, setView] = useState<"try" | "check" | "log">("try");
  const pend = data?.config?.pending.length ?? 0;

  return (
    <>
      <Panel title="Limits" info="Being over the day or crash limit, or a worst-case cap, makes Today read Manage only for that account. Send to Stage warns you and still lets you send."
        right={<><ITabs items={[{ id: "try", label: "Try values" }, { id: "check", label: <>By account{alerts.length > 0 && <> <Pill tone="r">{alerts.length}</Pill></>}</> }, { id: "log", label: <>History{pend > 0 && <> <Pill tone="a">{pend} waiting</Pill></>}</> }]} value={view} onChange={setView} /><span style={{ marginLeft: "auto" }}><Head m={data} /></span></>}>
        <State m={data} err={err} />
        {view === "check" && <>
          {alerts.length > 0 && <Banner tone="r" title={`${alerts.length} limit alert${alerts.length > 1 ? "s" : ""}`}>{alerts.join(" · ")}</Banner>}
          {data?.status === "ok" && accts && accts.length === 0 && <Banner tone="n" title="No account was checked">{account === "All" ? "No account has a priced trade in the inputs." : `No priced trade for ${account} in the inputs.`} Nothing is shown as inside its limits.</Banner>}
          {short.length > 0 && <Banner tone="a" title="These limits leave out something you hold">{short.map((a) => `${a.label}: ${a.left_out}`).join(" · ")}.</Banner>}
          {accts && accts.length > 0 && alerts.length === 0 && unchecked.length === 0 && short.length === 0 && <Banner tone="g" title="Every account is inside its limits" />}
        </>}
        {view !== "log" && unchecked.length > 0 && <Banner tone="a" title={`Can't check ${unchecked.map((a) => a.label).join(", ")}`}>{unchecked.map((a) => `${a.label}: ${a.reason}`).join(" · ")}. Missing is not a pass.</Banner>}
      </Panel>
      {view === "try" && data?.config && all && all.length > 0 && <Try cfg={data.config} accts={all} each={data.each ?? []} held={data.budget ?? []} waiting={data.waiting ?? []} out={data.left_out ?? []} move={data.config.move} onKept={reload} />}
      {view === "check" && accts && <div style={grid(`repeat(${Math.max(1, accts.length)}, minmax(0, 1fr))`)}>{accts.map((a) => <Account key={a.label} a={a} narrow={accts.length > 1} />)}</div>}
      {view === "log" && data?.config && <Log cfg={data.config} />}
    </>
  );
}

const said = (r: Row, v: number | null | undefined) => (v == null ? null : r.unit === "ids" ? String(v) : `${num(v, Number.isInteger(v) ? 0 : 1)}%`);
const name = (r: Row, move: number) => (r.key === "stress" ? `A bad day: ${num(move, 0)}% either way` : r.label);

/** The table he types in, and what the picked limit is made of. Values being tried are saved as he goes and judge nothing. */
function Try({ cfg, accts, each, held, waiting, out, move, onKept }: { cfg: LimitsConfig; accts: LimitAcct[]; each: Each[]; held: BRow[]; waiting: Waiting[]; out: LeftOut[]; move: number; onKept: () => void }) {
  const labels = accts.map((a) => a.label), nav = Object.fromEntries(accts.map((a) => [a.label, a.nav_usd]));
  const [draft, setDraft] = useState<Draft>(cfg.trial?.values ?? {});
  const [at, setAt] = useState<{ row: Row; acct: string }>({ row: MAIN[0], acct: labels[0] });
  const [msg, setMsg] = useState<{ tone: Tone; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const timer = useRef<number>();
  const edit = (d: Draft) => {
    setDraft(d); setMsg(null);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => { postJSON("/api/risk/limits/trial", { values: d }).catch((e) => setMsg({ tone: "r", text: `Not saved for later: ${e.message}` })); }, SAVE_MS);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const share = trying(cfg.values, draft, ROWS.find((r) => r.key === "bad:A14")!, "") ?? 28;
  const use = (r: Row, a: string) => using(r.key, each, a, nav[a], share, held);
  const ch = changes(cfg.values, draft, labels), later = ch.filter((c) => !c.now);
  const keep = () => {
    window.clearTimeout(timer.current); setBusy(true);
    postJSON<{ config: LimitsConfig }>("/api/risk/limits/keep", { values: draft }).then((r) => {
      const w = r.config.pending;
      setDraft({}); onKept();
      setMsg({ tone: "g", text: w.length ? `Kept. ${w.length} looser value${w.length > 1 ? "s apply" : " applies"} from ${day(w[0].effective)}, the next US session; the rest now.` : "Kept, and in force now." });
    }).catch((e) => setMsg({ tone: "r", text: `Not kept: ${e.message}` })).finally(() => setBusy(false));
  };
  const row = (r: Row) => (
    <tr key={r.key} className={at.row.key === r.key ? "on" : ""}>
      <th onClick={() => setAt({ row: r, acct: at.acct })}><span title={r.tip}>{name(r, move)}</span></th>
      {r.per ? labels.map((a) => <Cell key={a} r={r} acct={a} cfg={cfg} draft={draft} use={use(r, a)} on={at.row.key === r.key && at.acct === a} pick={() => setAt({ row: r, acct: a })} set={(v) => edit(typed(cfg.values, draft, r, a, v))} />)
        : <Cell r={r} acct="" cfg={cfg} draft={draft} span={labels.length} use={r.key === "ids:A14" ? labels.map((a) => use(r, a)).reduce((x, y) => ((y.pct ?? 0) > (x.pct ?? 0) ? y : x)) : null} on={at.row.key === r.key} pick={() => setAt({ row: r, acct: at.acct })} set={(v) => edit(typed(cfg.values, draft, r, "", v))} />}
    </tr>);
  return (
    <div className="lm fit">
      <Panel className="lm-form">
        <div className="lm-bar">
          <span className="muted">Start from</span>
          {PRESETS.map((p) => <button key={p.label} className="chip clickable" title={`One bad trade ${p.v[0]}%, a bad day ${p.v[1]}%, a crash ${p.v[2]}%, every bad result at once ${p.v[3]}%, in every account`} onClick={() => edit(preset(cfg.values, draft, labels, p.v))}>{p.label} {p.v.join(" · ")}</button>)}
          {oldOn(cfg.values, draft, labels) && <button className="chip clickable" title="Empties the four limits that add up worst cases at expiry. The number of A14 trades per ticker stays." onClick={() => edit(oldOff(cfg.values, draft, labels))}>Switch the old ones off</button>}
        </div>
        <table className="lm-t">
          <thead><tr><th>% of account value<Info text="Type a number, or empty the box to switch a limit off. The bar is what your open trades use now." /></th>{labels.map((a) => <th key={a}>{a}</th>)}</tr></thead>
          <tbody>{MAIN.map(row)}<tr className="sep"><th colSpan={labels.length + 1}>Older limits <Info text="The first four add up worst cases at expiry. They read high because every trade can't hit its worst price at once." /></th></tr>{OLD.map(row)}</tbody>
        </table>
        <div className="lm-keep">
          {ch.length ? <>
            <button className="btn primary" disabled={busy} onClick={keep}>{busy ? "Keeping…" : `Keep ${ch.length === 1 ? "this value" : `these ${ch.length} values`}`}</button>
            <button className="btn" disabled={busy} onClick={() => edit({})}>Back to what is in force</button>
            <span className="muted" title={ch.map((c) => `${c.label}${c.acct ? ` · ${c.acct}` : ""}: ${c.from ?? "off"} → ${c.to ?? "off"}, ${c.now ? "now" : "next US session"}`).join("\n")}>Only a trial until you keep {ch.length === 1 ? "it" : "them"}.{later.length > 0 && ` ${later.length === ch.length ? (ch.length === 1 ? "It is" : "All are") : `${later.length} ${later.length > 1 ? "are" : "is"}`} looser, so from the next US session.`}</span>
          </> : <span className="muted">{msg ? "" : "These are the limits in force. Type over any of them to try another value."}</span>}
          {msg && <span className={msg.tone === "r" ? "dn" : "up"} role="status">{msg.text}</span>}
        </div>
      </Panel>
      <Made r={at.row} acct={at.acct} accts={labels} pickAcct={(a) => setAt({ row: at.row, acct: a })} u={use(at.row, at.acct)} limit={trying(cfg.values, draft, at.row, at.acct)} kept={valueOf(cfg.values, at.row.key, at.acct)} nav={nav[at.acct]} waiting={waiting} out={out.filter((x) => x.account === at.acct)} move={move} share={share} />
    </div>
  );
}

/** One box: the limit, and under it what is used now against it. */
function Cell({ r, acct, cfg, draft, use, on, span, pick, set }: { r: Row; acct: string; cfg: LimitsConfig; draft: Draft; use: Use | null; on: boolean; span?: number; pick: () => void; set: (v: number | null) => void }) {
  const v = trying(cfg.values, draft, r, acct), trial = cellKey(r, acct) in draft, kept = valueOf(cfg.values, r.key, acct);
  const [text, setText] = useState(v == null ? "" : String(v));
  useEffect(() => setText((t) => (readCell(t, r) === v ? t : v == null ? "" : String(v))), [v]);
  const bad = readCell(text, r) === undefined, s = use ? stands(use, v ?? (r.key === "ids:A14" ? 4 : null)) : "off", cap = v ?? (r.key === "ids:A14" ? 4 : null);
  const wait = cfg.pending.find((p) => p.key === cellKey(r, acct)) ?? cfg.pending.find((p) => p.key === r.key);
  const now = !use ? r.unit : use.pct == null ? "not known" : `${(use.guessed ?? 0) > 0 ? "about " : ""}${said(r, use.pct)} now`;
  return (
    <td colSpan={span} className={`${on ? "pick" : ""}${trial ? " trial" : ""}`} onClick={pick}>
      <div>
        <input className={`num${bad ? " bad" : ""}`} inputMode="decimal" aria-label={`${r.label}${acct ? ` ${acct}` : ""}`} aria-invalid={bad} value={text} placeholder={r.key === "ids:A14" ? "4" : "off"} title={trial ? `In force: ${said(r, kept) ?? "off"}` : undefined}
          onFocus={pick} onChange={(e) => { setText(e.target.value); const n = readCell(e.target.value, r); if (n !== undefined) set(n); }} onBlur={() => { if (bad) setText(v == null ? "" : String(v)); }} />
        <span className={s === "over" ? "dn" : "muted"}>{s === "over" && use?.none ? "no ceiling" : now}{s === "over" ? " · over" : ""}</span>
        {wait && !trial && <span className="wa" title={`Kept, and looser, so it applies from ${day(wait.effective)}, the next US session.`}>{said(r, wait.new) ?? "off"} from {(day(wait.effective) ?? "").slice(0, 3)}</span>}
      </div>
      {use && <i className={`bar t-${TONE[s]}`}><b style={{ width: `${cap && use.pct != null ? Math.min(100, (100 * use.pct) / cap) : 0}%` }} /></i>}
    </td>
  );
}

/** What the picked limit is made of: one bar per open trade, and the limit as a line. */
function Made({ r, acct, accts, pickAcct, u, limit, kept, nav, waiting, out, move, share }: { waiting: Waiting[]; out: LeftOut[]; r: Row; acct: string; accts: string[]; pickAcct: (a: string) => void; u: Use; limit: number | null; kept: number | null; nav: number | null; move: number; share: number }) {
  const lim = limit ?? (r.key === "ids:A14" ? 4 : null), s = stands(u, lim), sums = r.key === "stress" || r.key === "crash" || r.key === "budget" || r.key.startsWith("cap:"), ids = r.unit === "ids";
  const top = u.parts[0], more = top ? moreLike(r.key, u, top, lim) : null;
  const max = Math.max(...u.parts.map((p) => Math.abs(p.pct)), sums ? 0 : lim ?? 0, 0.01), neg = u.parts.some((p) => p.pct < 0);
  const [rows, pager] = usePaged(u.parts, 11);
  const usd = (p: number) => (nav ? `$${Math.round((p * nav) / 100).toLocaleString("en-US")}` : null);
  const head = r.key === "stress" ? `A ${num(move, 0)}% ${u.side ?? "move"} in a day` : r.key === "crash" ? `A 10% ${u.side === "rise" ? "jump" : "crash"}` : r.key === "budget" ? "Every bad result at once" : r.key === "trade" ? "Your largest trade, if it goes badly," : r.key === "id:A14" ? "Your largest A14, at its worst," : r.key === "cap:total" ? "Every trade at its own worst price" : "Every one at its own worst price";
  const next = r.key === "budget" ? withWaiting(waiting, acct, u.pct, nav, lim) : null;
  const verdict = u.none ? "One of them has no ceiling, so it is over any limit." : u.pct == null ? "Not known: an open trade or the account's value has no figure."
    : lim == null ? "This limit is off." : s === "over" ? `Over your ${said(r, lim)} by ${said(r, Math.round((u.pct - lim) * 10) / 10)}.` : s === "unknown" ? (u.guessed ? `An estimate: ${u.guessed} leg${u.guessed > 1 ? "s have" : " has"} no volatility to go by, live or recorded, so it is called neither inside nor over ${said(r, lim)}.` : "Can't be called inside: a trade has no price.") : `Inside your ${said(r, lim)}, with ${said(r, Math.round((lim - u.pct) * 10) / 10)} left.`;
  if (r.key === "bad:A14") return <Panel title={r.label} className="lm-made"><p>When an A14 goes badly it loses about <b className="num">{num(share, 0)}%</b> of its margin. The first limit uses that share for every A14.</p><p className="muted">Your stop is 20%, but a bad one ends past it. 28% is how a bad one of your closed A14s ended. Type more to be stricter.</p></Panel>;
  return (
    <Panel title={name(r, move)} info={r.tip} className="lm-made" right={accts.length > 1 ? <ITabs items={accts.map((a) => ({ id: a, label: a }))} value={acct} onChange={pickAcct} /> : <span className="note">{acct}</span>}>
      <div className="lm-say"><span className={`num big ${s === "over" ? "dn" : s === "near" || s === "unknown" ? "wa" : ""}`}>{u.pct == null ? "—" : ids ? num(u.pct, 0) : `${num(u.pct, 1)}%`}</span>
        <span>{ids ? "A14 trades on your fullest ticker." : <>{head} costs {u.pct == null ? "an unknown amount" : <b className="num">{usd(u.pct) ?? "—"}</b>}{r.key === "trade" && top ? `: ${top.name}` : ""}.</>} <b className={s === "over" ? "dn" : ""}>{verdict}</b></span></div>
      {!ids && lim != null && u.pct != null && sums && <Fill u={u} lim={lim} r={r} />}
      <div className="lm-parts" style={{ gridTemplateRows: `repeat(${Math.max(rows?.length ?? 0, 1)}, 26px)` }}>
        {rows?.map((p) => (
          <div key={p.id} title={p.how ? `Counted as ${p.how}` : undefined}>
            <span className="nm">{p.name}</span>
            <span className="track">{!sums && lim != null && <u style={{ left: `${(100 * lim) / max}%` }} />}<i className={p.pct < 0 ? "off" : !sums && lim != null && p.pct > lim ? "over" : ""} style={{ width: `${(100 * Math.abs(p.pct)) / max}%` }} /></span>
            <span className="num">{ids ? num(p.pct, 0) : `${p.pct < 0 ? "−" : ""}${num(Math.abs(p.pct), 1)}%`}</span><span className="num muted">{ids ? "" : usd(Math.abs(p.pct))}</span>
          </div>))}
        {u.parts.length === 0 && <span className="muted">No open trade counts towards this one.</span>}
      </div>
      <div className="lm-foot muted">
        {pager}
        {neg && <span>{r.key === "budget" ? "Green ones offset the others." : "Green trades gain on that day and offset the others."}</span>}
        {next && <span className={next.over ? "wa" : ""}>Held only; {next.text}.</span>}
        {r.key === "budget" && out.length > 0 && <span className="wa" title={out.map((x) => `${x.name}: ${x.why}`).join("\n")}>{out.length} not counted.</span>}
        {u.short > 0 && <span className="wa">{u.short} trade{u.short > 1 ? "s" : ""} left out: no figure.</span>}
        {more != null && <span>{more > 0 ? <>Room for <b>{more}</b> more like {top.name}.</> : <>No room for another like {top.name}.</>}</span>}
        {limit !== kept && <span>In force: {said(r, kept) ?? "off"}.</span>}
      </div>
    </Panel>
  );
}

/** All of it against the limit on one line. */
function Fill({ u, lim, r }: { u: Use; lim: number; r: Row }) {
  const max = Math.max(u.pct ?? 0, lim) * 1.12, x = (v: number) => `${(100 * v) / max}%`;
  return <div className="lm-fill"><i className={(u.pct ?? 0) > lim ? "over" : ""} style={{ width: x(u.pct ?? 0) }} /><u style={{ left: x(lim) }}><span className="num">{said(r, lim)}</span></u></div>;
}

function Account({ a, narrow }: { a: LimitAcct; narrow: boolean }) {
  const s = a.stress;
  const r = a.a14;
  const capCols: Column<Cap>[] = [
    { key: "k", label: "Strategy", render: (c) => <b>{c.key}</b> },
    { key: "n", label: "Trades", align: "r", render: (c) => c.n },
    { key: "p", label: "Worst % NAV", align: "r", render: (c) => <V v={pct(c.pct)} why="no NAV for this account" className={c.over ? "dn" : ""} /> },
    { key: "c", label: "Cap", align: "r", render: (c) => <V v={pct(c.cap)} why="no cap set" /> },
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
        <Tile label="±10% day" value={pnl(Math.min(...s.ten.filter((x): x is number => x != null)))} why="not priced" valueClass="dn" sub={<>{pct(a.crash.pct) ?? "—"} · limit <V v={pct(a.crash.limit)} why="no crash limit set" /></>} />
        <Tile label="Largest bad trade" info="What the largest open trade costs if it goes badly, as % of NAV, against your limit for one trade." value={pct(a.one.largest)} why="no trade with a figure" valueClass={a.one.over.length ? "dn" : ""} sub={<>limit <V v={pct(a.one.limit)} why="no limit set for one trade" /></>} />
      </div>
      <div className="ph" style={{ marginTop: 10 }}><h3><RuleId id="A14" /> rules</h3>{r && <span className="note">from {day("2026-11-02", true)}</span>}</div>
      {!r ? <span className="muted">No A14 trades in this account.</span> : (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "auto 1fr auto 1fr", gap: "4px 10px" }} className="num">
            <span className="muted">Ids per ticker</span><span>{Object.entries(r.ids).map(([k, n]) => `${k} ${n}`).join(" · ") || "—"} <span className="dim">(cap {r.cap})</span></span>
            <span className="muted">Worst id</span><span className={r.largest != null && r.lim != null && r.largest > r.lim ? "dn" : ""}><V v={pct(r.largest)} why="needs NAV" /> <span className="dim">{r.lim == null ? "(no limit)" : `(≤ ${pct(r.lim)} NAV)`}</span></span>
            <span className="muted">All A14 worst</span><span><V v={money(r.worst_usd)} why="unpriced" /> · <V v={pct(r.worst_pct)} why="needs NAV" /></span>
            <span className="muted">Unpriced ids</span><span>{r.unpriced}</span>
          </div>
          {r.over.length > 0 && <Banner tone="r" title={`Ids over the ${pct(r.lim)} worst case`}>{r.over.map((o) => `${o.name} ${pct(o.pct) ?? "—"}${o.before ? " (opened before the rule)" : ""}`).join(" · ")}</Banner>}
        </>
      )}
      <div className="ph" style={{ marginTop: 10 }}><h3>Worst-case caps</h3>{capPager}</div>
      <Table columns={capCols} rows={caps} rowKey={(c) => c.key} empty="No capped strategies open." />
    </Panel>
  );
}

function Log({ cfg }: { cfg: LimitsConfig }) {
  const [log, pager] = usePaged([...cfg.pending, ...cfg.log.filter((l) => !cfg.pending.some((p) => p.id === l.id))], 14);
  const cols: Column<LimitChange>[] = [
    { key: "m", label: "Made", render: (c) => `${day(c.made)} ${timeET(c.made) ?? ""}` },
    { key: "k", label: "Limit", render: (c) => sayKey(c.key) },
    { key: "c", label: "Change", align: "r", render: (c) => <span className="num">{c.old ?? "off"} → {c.new ?? "off"}</span> },
    { key: "e", label: "From", render: (c) => (c.effective > cfg.today ? <Pill tone="a">{day(c.effective)}</Pill> : day(c.effective)) },
  ];
  return (
    <Panel title="Waiting and recent changes" info="A tighter value applies at once. A looser one, or switching a limit off, waits for the next US session, so a limit can't be loosened in the minute you want to open a trade." right={pager}>
      <Table columns={cols} rows={log} rowKey={(c) => String(c.id)} empty="No changes yet." />
    </Panel>
  );
}
