// Book, Limits (C32 step 2): the room under each limit of one account, a box to try another number in, and what every strategy would lose at once.
// The same rules and the same saving as the first Limits page (limitRules.ts, useTry.ts). A limit warns, it never stops him.
import { useEffect, useMemo, useState } from "react";
import { useHub } from "../shell/context";
import { Missing, Tag } from "../ui/components";
import { day, num, pct } from "../ui/fmt";
import { useGet, type J } from "../tabs/market/data";
import { slices, type Budget } from "../tabs/risk/trades/budgetSum";
import { State } from "../tabs/risk/trades/common";
import { acctParam, useRisk, type CapitalResp, type LimitsResp, type Meta } from "../tabs/risk/trades/data";
import { cellKey, MAIN, moreLike, OLD, preset, PRESETS, readCell, ROWS, stands, trying, typed, using, valueOf, type Row, type Use } from "../tabs/risk/trades/limitRules";
import { useTry } from "../tabs/risk/trades/useTry";
import { Seg } from "./bits";
import { Bars, go, openTrade } from "./bookBits";
import { earns, roomWords, tightest } from "./bookLogic";

const SAY: Record<string, string> = { trade: "the largest loss one trade could make", stress: "every trade repriced, either way", crash: "the market opens past your stops", budget: "every strategy goes wrong together" };
const COLOUR = { over: "--red", near: "--amber", unknown: "--amber", ok: "--green", off: "--blue" } as const;

export default function LimitRoom() {
  const { refreshTick } = useHub(), { data, err, reload } = useRisk<LimitsResp>("/api/risk/limits", {}, refreshTick);
  if (!data?.config || !data.accounts?.length) return <><State m={data} err={err} />{data?.status === "ok" && <p className="muted">No account has a priced trade, so nothing can be measured against a limit.</p>}</>;
  return <Limits d={data} reload={reload} />;
}

function Limits({ d, reload }: { d: LimitsResp; reload: () => void }) {
  const { account, refreshTick } = useHub(), cfg = d.config, accts = d.accounts!, labels = accts.map((a) => a.label), t = useTry(cfg, labels, reload), [old, setOld] = useState(false), [pick, setPick] = useState<string | null>(null);
  const share = trying(cfg.values, t.draft, ROWS.find((r) => r.key === "bad:A14")!, "") ?? 28, navs = Object.fromEntries(accts.map((a) => [a.label, a.nav_usd]));
  const use = (r: Row, a: string): Use => using(r.key, d.each ?? [], a, navs[a], share, d.budget ?? []);
  const first = useMemo(() => tightest(accts, (a) => MAIN.map((r) => ({ pct: use(r, a).pct, limit: valueOf(cfg.values, r.key, a) }))), [d]);   // eslint-disable-line react-hooks/exhaustive-deps
  const [mine, setMine] = useState<string | null>(null), a = account !== "All" ? account : mine ?? first ?? labels[0], acct = accts.find((x) => x.label === a);
  const bud = useRisk<Budget & Meta>("/api/risk/budget", {}, refreshTick).data, cap = useRisk<CapitalResp>("/api/risk/capital", { account: acctParam(a) }, refreshTick).data, fall = useGet("/api/review/fall").data?.accounts?.[a] as J | undefined;
  const rows = old ? OLD : MAIN, row = ROWS.find((r) => r.key === pick) ?? null, u = row ? use(row, row.per ? a : a) : null, lim = row ? trying(cfg.values, t.draft, row, a) : null;
  const ba = bud?.status === "ok" ? bud.accounts.find((x) => x.id === a) : undefined, parts = bud && ba ? slices(bud, ba) : null, earned = cap?.status === "ok" ? earns(cap.by_strategy) : null, later = t.ch.filter((c) => !c.now).length;
  const more = row && u?.parts[0] ? moreLike(row.key, u, u.parts[0], lim) : null;
  if (!acct) return <p className="muted"><Missing why="no priced trade" /> No priced trade in {a}, so nothing can be measured against its limits.</p>;
  return (
    <div className="bk bk-lim fit">
      <section className="panel bk-room">
        <div className="ph"><h3>How much room is left{account !== "All" && ` in ${a}`}</h3>{account === "All" && labels.length > 1 && <Seg label="Account" items={labels.map((x) => ({ id: x, label: x }))} value={a} onChange={setMine} />}
          <span className="muted">% of net value. The line is your limit: going over warns, it never stops you</span></div>
        {!acct.checked && <p className="wa note" title={acct.unchecked_reasons.join("\n")}>Can't fully check {a}: {acct.reason}. Missing is not a pass.</p>}
        {acct.left_out && <p className="wa note">These leave out something you hold: {acct.left_out}.</p>}
        <div className="bk-rows">
          {rows.map((r) => <Line key={r.key} r={r} a={r.per ? a : ""} u={r.key === "bad:A14" ? null : use(r, a)} kept={valueOf(cfg.values, r.key, r.per ? a : "")} v={trying(cfg.values, t.draft, r, r.per ? a : "")} trial={cellKey(r, r.per ? a : "") in t.draft} move={cfg.move} on={pick === r.key}
            wait={cfg.pending.find((p) => p.key === cellKey(r, a)) ?? cfg.pending.find((p) => p.key === r.key)} pick={() => setPick(pick === r.key ? null : r.key)} set={(v) => { t.edit(typed(cfg.values, t.draft, r, r.per ? a : "", v)); }} />)}
          {!old && <Fall f={fall} />}
        </div>
        <div className="bk-older"><button className="link" onClick={() => { setOld(!old); setPick(null); }}>{old ? "Back to the main limits" : "The older limits, worst case at expiry"}</button><Tag kind="heuristic" /></div>
      </section>
      <section className="panel bk-try">
        <h3>Try a number, then keep it</h3>
        <p className="muted">Type in a box and the line moves at once. Nothing changes until you keep it. A looser limit starts the next session.</p>
        <div className="row">{PRESETS.map((p) => <button key={p.label} className="btn" title={`One bad trade ${p.v[0]}%, a bad day ${p.v[1]}%, a crash ${p.v[2]}%, every bad result at once ${p.v[3]}%, in ${a}`} onClick={() => t.edit(preset(cfg.values, t.draft, [a], p.v))}>{p.label}</button>)}</div>
        <button className="go wide" disabled={!t.ch.length || t.busy} onClick={t.keep} title={t.ch.map((c) => `${c.label}${c.acct ? ` · ${c.acct}` : ""}: ${c.from ?? "off"} → ${c.to ?? "off"}, ${c.now ? "now" : "next US session"}`).join("\n")}>{t.busy ? "Keeping…" : t.ch.length ? `Keep ${t.ch.length === 1 ? "this limit" : `these ${t.ch.length} limits`}` : "Nothing to keep yet"}</button>
        {t.ch.length > 0 && <p className="note muted">{later ? `${later} looser, from the next session. ` : ""}<button className="link" onClick={() => t.edit({})}>Back to what is in force</button></p>}
        {t.msg && <p className={`note ${t.msg.tone === "r" ? "dn" : "up"}`} role="status">{t.msg.text}</p>}
        {row && u ? <>
          <div className="bk-sub"><h3>What makes it: {row.label.toLowerCase()}</h3><button className="link" onClick={() => setPick(null)}>Close</button></div>
          <Bars plain rows={u.parts.map((p) => ({ id: p.id, name: p.name, v: p.pct, tip: p.how ? `Counted as ${p.how}` : p.name }))} show={(v) => (row.unit === "ids" ? num(v, 0) : pct(v))} pick={row.unit === "ids" ? undefined : (r) => openTrade(r.id)} empty="No open trade counts towards this one." />
          <p className="note muted">{u.none ? "One of them has no ceiling, so it is over any limit. " : ""}{u.short > 0 ? `${u.short} left out: no figure. ` : ""}{(u.guessed ?? 0) > 0 ? "Some volatilities are stand-ins, so this is an estimate. " : ""}{more != null ? (more > 0 ? `Room for ${more} more like ${u.parts[0].name}.` : `No room for another like ${u.parts[0].name}.`) : ""}</p>
        </> : <>
          <div className="bk-sub"><h3>If every strategy went bad at once</h3><button className="link" onClick={() => go("risk/budget")}>Each trade</button></div>
          {parts ? <div className="dk-list">{parts.map((s) => <div key={s.key} title={s.unknown ? `${s.unknown} without a figure` : undefined}><span>{s.label}{s.unknown > 0 && <em className="wa">{s.unknown} unknown</em>}</span><b className="num">{s.usd > 0 ? "−" : s.usd < 0 ? "+" : ""}${num(Math.abs(s.usd))}</b></div>)}
            <div><span>Together</span><b className={`num ${ba!.limit != null && ba!.nav && (100 * ba!.usd) / ba!.nav > ba!.limit ? "dn" : ""}`}>{ba!.nav ? `${ba!.unknown ? "at least " : ""}${pct((100 * ba!.usd) / ba!.nav)} of net value` : <Missing why="net value not known" />}</b></div></div> : <p className="muted"><Missing why="not worked out" /> {bud?.why ?? "Adding it up…"}</p>}
          <div className="bk-sub"><h3>Earned on money tied up</h3><button className="link" onClick={() => go("risk/capital")}>More</button></div>
          {earned?.length ? <div className="dk-list" title="What time pays at today's pace, for 30 days, against the margin. Not what a trade will end with.">{earned.slice(0, 4).map((e) => <div key={e.key}><span>{e.key}</span><b className={`num ${e.pct >= 0 ? "up" : "dn"}`}>{pct(e.pct, true)} a month</b></div>)}</div> : <p className="muted"><Missing why="no margin or no price" /> {cap?.why ?? "Not known yet."}</p>}
        </>}
      </section>
    </div>
  );
}

/** One limit: what it uses, the line, what is left, and the box. */
function Line({ r, a, u, v, kept, trial, move, on, wait, pick, set }: { r: Row; a: string; u: Use | null; v: number | null; kept: number | null; trial: boolean; move: number; on: boolean; wait?: { new: number | null; effective: string }; pick: () => void; set: (v: number | null) => void }) {
  const [text, setText] = useState(v == null ? "" : String(v)), ids = r.unit === "ids", lim = v ?? (r.key === "ids:A14" ? 4 : null), s = u ? stands(u, lim) : "off", top = Math.max(lim ? 2 * lim : 0, (u?.pct ?? 0) * (lim ? 1.08 : 1.6), 1);
  useEffect(() => setText((x) => (readCell(x, r) === v ? x : v == null ? "" : String(v))), [v, a]);   // eslint-disable-line react-hooks/exhaustive-deps
  const bad = readCell(text, r) === undefined;
  return (
    <div className={`${on ? "on" : ""} ${trial ? "trial" : ""}`}>
      <button className="plain" onClick={pick} title={`${r.tip}\nClick to see which trades make it.`} disabled={!u}><b>{r.key === "stress" ? `A ${num(move, 0)}% day` : r.label}</b><span className="muted">{SAY[r.key] ?? (u ? "each at its own worst price" : "used by the first limit")}</span></button>
      {u ? <i className={lim == null ? "none" : ""}>{lim != null && <i style={{ width: `${Math.min(100, (100 * (u.pct ?? 0)) / top)}%`, background: `var(${COLOUR[s]})` }} />}{lim != null && <u style={{ left: `${(100 * lim) / top}%` }} />}</i> : <span />}
      {u ? <span className="num v"><b className={s === "over" ? "dn" : ""}>{u.pct == null ? <Missing why="an open trade or the account's value has no figure" /> : `${(u.guessed ?? 0) > 0 ? "about " : ""}${ids ? num(u.pct, 0) : pct(u.pct)}`}</b><em className={s === "over" ? "dn" : "muted"}>{u.none ? "no ceiling" : ids && lim != null && u.pct != null ? `${lim - u.pct} left` : roomWords(u.pct, lim)}</em></span> : <span />}
      <label className="muted"><input className={`input num${bad ? " bad" : ""}`} inputMode="decimal" aria-label={`${r.label} limit${a ? ` for ${a}` : ""}`} aria-invalid={bad} value={text} placeholder={r.key === "ids:A14" ? "4" : "off"} onChange={(e) => { setText(e.target.value); const n = readCell(e.target.value, r); if (n !== undefined) set(n); }} onBlur={() => { if (bad) setText(v == null ? "" : String(v)); }} />
        <span className={trial ? "wa" : ""}>{trial ? `trying, was ${kept ?? "off"}` : wait ? <em className="wa" title={`Looser, so it applies from ${day(wait.effective)}`}>{wait.new ?? "off"} from {(day(wait.effective) ?? "").slice(0, 3)}</em> : kept == null ? "no limit" : "in force"}</span></label>
    </div>
  );
}

/** How far the account is under its highest value. Its level is typed on the Scoreboard, where its history is. */
function Fall({ f }: { f: J | undefined }) {
  const now = f?.now == null ? null : Math.abs(f.now), lim = f?.level ?? null, top = Math.max(lim ? 2 * lim : 0, (now ?? 0) * 1.6, 1);
  return (
    <div><button className="plain" onClick={() => go("review/scoreboard")} title="The value at the end of each week against its highest. Opens the Scoreboard"><b>Fall from the peak</b><span className="muted">account value against its highest</span></button>
      <i className={lim == null ? "none" : ""}><i style={{ width: `${lim == null ? 0 : (100 * (now ?? 0)) / top}%`, background: lim != null && now != null && now > lim ? "var(--red)" : "var(--green)" }} />{lim != null && <u style={{ left: `${(100 * lim) / top}%` }} />}</i>
      <span className="num v"><b>{pct(now) ?? <Missing why="no history of the account's value yet" />}</b><em className="muted">{roomWords(now, lim)}</em></span>
      <label className="muted"><b className="num">{lim ?? "off"}</b><button className="link" onClick={() => go("review/scoreboard")}>set it in Log</button></label></div>
  );
}
