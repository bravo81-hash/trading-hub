// "Can I trade today?" on one page (C32): the hub's one verdict, what each account may open in each strategy, how fresh every reading is, what was
// checked, and the room left under his limits. It took the place of Fresh data and Go / no-go; the words and numbers are theirs.
import { useHub } from "../shell/context";
import { isBusy, refreshSteps, rowTone, rowWord, summary } from "../shell/line";
import { startRefresh, useRefresh } from "../shell/Refresh";
import { useLine } from "../shell/useLine";
import { Dot, Missing, Tag, type Tone } from "../ui/components";
import { pct, pnl0, signClass } from "../ui/fmt";
import { useGet, type J } from "../tabs/market/data";
import { useToday, type Q } from "../tabs/today/ctx";
import { needsOf } from "./logic";

const NEEDS = needsOf("today/check", true);      // the same readings as the bar on top
const MARK: Record<string, [string, string]> = { ok: ["✓", "up"], warn: ["!", "wa"], fail: ["✕", "dn"], missing: ["?", "muted"] };
const tone = (s: string | null | undefined): Tone => (!s || s === "Watch only" || s.startsWith("Unknown") ? "n" : s === "Full size" ? "g" : s === "Stand aside" ? "r" : "a");

/** One strategy in one account: the account's own limits first, then what the strategy's rules allow. */
function cell(f: J, v: J, lim: J, a: string): { tone: Tone; big: string; small: string; tip: string } {
  if (lim?.unsure?.includes(a)) return { tone: "n", big: "Not known", small: "limits not checked", tip: lim.sub ?? "" };
  if (lim?.blocked?.includes(a)) return { tone: "r", big: "Nothing new", small: "over a limit", tip: lim.sub ?? "" };
  const by = f.by_sym, tip = by ? ["SPX", "RUT"].map((s) => `${s}: ${by[s]?.size ?? "not known"}. ${by[s]?.why ?? ""}`).join("\n") : [f.why, f.warn, f.flips ? `Changes ${f.flips}` : null].filter(Boolean).join("\n");
  const plan = v.state === "closed" ? "market closed" : v.state === "go" ? null : "no new trades now";
  if (by && by.SPX?.size !== by.RUT?.size) return { tone: tone(by.SPX?.size) === "r" ? tone(by.RUT?.size) : tone(by.SPX?.size), big: `SPX ${(by.SPX?.size ?? "?").replace(" size", "").replace("Stand ", "")}`, small: `RUT ${(by.RUT?.size ?? "?").replace(" size", "").replace("Stand ", "")}`.toLowerCase().replace("rut", "RUT"), tip };
  return { tone: f.warn_tone === "r" ? "r" : tone(f.size), big: f.size ?? "Not known", small: plan ?? f.engine?.short ?? (f.state === "fail" ? "a rule says no" : f.warn_tone === "r" ? "a red mark today" : f.warn ? "a warning today" : "rules pass"), tip };
}

export function Ok({ q, first }: { q: Q; first: { label: string; go: () => void } | null }) {
  const { account, shell } = useHub(), { go } = useToday(), { line, now } = useLine(), { s: run } = useRefresh(), d = q.data;
  const heads = useGet("/api/desk/heads"), day = useGet("/api/pnl").data?.today as J | undefined, sum = summary(line, NEEDS, now), { steps, fixes } = refreshSteps(line, NEEDS);
  const v = d?.verdict, checks: J[] = d?.checks ?? [], lim = checks.find((c) => c.id === "limits"), all = (shell?.accounts ?? []).filter((a) => a !== "All"), accts = account === "All" ? all : [account];
  const t: Tone = v ? (v.state === "closed" ? "n" : v.tone ?? "n") : "n", head = !v ? (q.err ? "Not checked" : "Checking…") : v.state === "closed" ? "The market is closed" : v.state === "go" ? (v.tone === "a" ? "Yes, with care" : "Yes, you can trade today") : /^Manage/.test(v.label) ? "Close and roll only, nothing new" : v.label;
  const reading = new Set((run?.running ? run.steps : []).filter((x) => x.state === "running").map((x) => x.key)), rows = line?.rows.filter((r) => r.id === "tws" || NEEDS.includes(r.id)) ?? [];
  const fams = ((d?.families ?? []) as J[]).filter((f) => !f.paused), nav = day ? accts.map((a) => day.accounts?.[a]?.nav_change) : [], made = nav.length && nav.every((x) => typeof x === "number") ? (nav as number[]).reduce((a, b) => a + b, 0) : null;
  return (
    <>
      <div className="dk-stack">
        <section className="panel dk-okp">
          <div className="dk-yes"><i className={`t-${t}`}>{t === "g" ? "✓" : t === "r" ? "✕" : t === "a" ? "!" : "·"}</i><div><h2>{head}</h2><span className="muted" title={v?.why}>{v ? v.why : q.err ?? "Running the checks…"}</span></div></div>
          {fams.length > 0 ? <div className="dk-mx" style={{ gridTemplateColumns: `64px repeat(${fams.length}, minmax(0, 1fr))` }}><span />{fams.map((f) => <span key={f.family} className="muted">{f.label}</span>)}
            {accts.map((a) => [<b key={a}>{a}</b>, ...fams.map((f) => { const c = cell(f, v, lim, a); return <div key={`${a}${f.family}`} className={`t-${c.tone}`} title={c.tip}><b>{c.big}</b><span>{c.small}</span></div>; })])}</div>
            : <p className="muted">{d ? <><Missing why="readiness not computed" /> The readings behind the sizes are missing, so no size is known.</> : ""}</p>}
        </section>
        <div className="dk-pair">
          <section className="panel dk-rows"><div className="ph"><h3>Is it fresh?</h3><button className={fixes ? "btn amb" : "link"} disabled={!!run?.running || !steps.length} onClick={() => void startRefresh({ steps, account })}>{run?.running ? "Reading…" : fixes ? "Refresh what's old" : "Read again"}</button></div>
            <div className="dk-list">{rows.map((r) => { const b = isBusy(r, line!, reading), tn = b ? "b" : rowTone(r); return <div key={r.id} title={[r.why, r.steps.length ? "Click to read it again" : null].filter(Boolean).join("\n")}><span><Dot tone={tn} /> {r.steps.length ? <button className="plain" disabled={!!run?.running} onClick={() => void startRefresh({ steps: r.steps, account })}>{r.label}</button> : r.label}</span><b className={`num ${{ g: "muted", a: "wa", r: "dn", b: "bl", n: "muted" }[tn]}`}>{b ? "reading…" : rowWord(r, line!, now)}</b></div>; })}{!line && <p className="muted">Asking the hub…</p>}</div>
            {line?.prep && line.prep.phase !== "off" && <p className={`note${line.prep.tone === "a" ? " wa" : ""}`}>{line.prep.text}</p>}
            {sum.bad.some((r) => r.id !== "pnl") && <p className="note">New trades wait for these; closing one never does.</p>}</section>
          <section className="panel dk-rows"><div className="ph"><h3>What was checked</h3><Tag kind="heuristic" /></div>
            <div className="dk-list">{checks.filter((c) => c.id !== "conn").map((c) => <div key={c.id} title={[c.sub, c.asof ? `As of ${c.asof}` : null, "Click for the page behind it"].filter(Boolean).join("\n")}><span><b className={MARK[c.state]?.[1]}>{MARK[c.state]?.[0]}</b> <button className="plain" onClick={() => c.link && go(c.link)}>{c.label}</button></span><b className={`num clip1 ${c.state === "ok" ? "muted" : MARK[c.state]?.[1]}`}>{c.value ?? <Missing why={c.sub ?? "no data"} />}</b></div>)}{!d && <p className="muted">{q.err ?? "Running the checks…"}</p>}</div></section>
        </div>
      </div>
      <section className="panel dk-act">
        <Room accts={accts} />
        <h3>Next two days</h3><Events d={heads.data} err={heads.err} n={4} />
        <h3>{day?.old ? "The last session" : "Since yesterday"}</h3>
        <div className="dk-list"><div title="Account value now against the last close. Deposits are left out where IBKR reports them"><span>Your book</span><b className={`num ${signClass(made)}`}>{pnl0(made) ?? <Missing why="no account value today yet" />}</b></div>
          {!!shell?.phone_notes && <div><span>From your phone</span><button className="link" onClick={() => go("today/notes")}>{shell.phone_notes} note{shell.phone_notes > 1 ? "s" : ""}</button></div>}</div>
        <div className="dk-foot"><button className="go wide" disabled={!first} onClick={first?.go}>{first ? `Start with ${first.label}` : "Nothing needs you now"}</button></div>
      </section>
    </>
  );
}

/** The room under each limit, for the account that has the least of it left. */
export function Room({ accts }: { accts: string[] }) {
  const l = useGet("/api/risk/limits"), f = useGet("/api/review/fall").data?.accounts as Record<string, J> | undefined, rows = ((l.data?.accounts ?? []) as J[]).filter((a) => accts.includes(a.label));
  type R = { label: string; tip: string; pct: number | null; limit: number | null; acct: string; why?: string };
  const worst = (label: string, tip: string, of: (a: J) => { pct: number | null; limit: number | null; why?: string }): R => {
    const xs = rows.map((a) => ({ label, tip, acct: a.label as string, ...of(a) })), known = xs.filter((x) => x.pct != null);
    return [...known].sort((a, b) => (b.limit ? b.pct! / b.limit : b.pct! / 1000) - (a.limit ? a.pct! / a.limit : a.pct! / 1000))[0] ?? xs[0];
  };
  const why = l.err ?? l.data?.why ?? "limits not checked yet";
  if (!rows.length) return <><h3>Room under your limits</h3><p className="muted"><Missing why={why} /> {why}</p></>;
  const move = rows[0].stress?.move, list: R[] = [
    worst("One trade going badly", "The largest loss one trade could make when it goes badly", (a) => ({ pct: a.one?.largest ?? null, limit: a.one?.limit ?? null, why: a.reason })),
    worst("One A14 at its worst", "The largest A14, at its worst at expiry", (a) => ({ pct: a.a14?.largest ?? null, limit: a.a14?.lim ?? null, why: a.reason ?? "no open A14" })),
    worst(`A ${move ?? 5}% day`, "Your trades after a day like that, volatility moving with it", (a) => ({ pct: a.stress?.pct ?? null, limit: a.stress?.limit ?? null, why: a.reason })),
    worst("A 10% crash", "Every trade at once after a 10% gap", (a) => ({ pct: a.crash?.pct ?? null, limit: a.crash?.limit ?? null, why: a.reason })),
    ...(f ? [worst("Fall from the peak", "Account value against its highest close", (a) => ({ pct: f[a.label]?.now == null ? null : Math.abs(f[a.label].now), limit: f[a.label]?.level ?? null, why: "no value history" }))] : [])].filter((r) => r && (r.pct != null || r.limit != null));
  return (
    <><h3>Room under your limits <span className="muted">of net value</span></h3>
      <div className="dk-room">{list.map((r) => { const top = r.limit ? Math.max(2 * r.limit, (r.pct ?? 0) * 1.1) : null, over = r.limit != null && r.pct != null && r.pct > r.limit; return (
        <div key={r.label} title={r.tip}><span>{r.label}{accts.length > 1 && <em className="muted"> {r.acct}</em>}</span><span className="num"><b className={over ? "dn" : ""}>{pct(r.pct) ?? <Missing why={r.why ?? "not known"} />}</b> <em className="muted">{r.limit == null ? "no limit set" : r.pct == null ? "" : over ? `${(r.pct - r.limit).toFixed(1)} over` : `${(r.limit - r.pct).toFixed(1)} left`}</em></span>
          {top && <i><i style={{ width: `${(100 * (r.pct ?? 0)) / top}%`, background: over ? "var(--red)" : (r.pct ?? 0) > 0.8 * r.limit! ? "var(--amber)" : "var(--green)" }} /><u style={{ left: `${(100 * r.limit!) / top}%` }} /></i>}</div>); })}</div>
      {rows.some((a) => a.stress?.guessed) && <p className="note wa">Some volatilities are stand-ins, so these are estimates.</p>}</>
  );
}

const TOP = ["CPI", "FOMC", "Payrolls", "Election"];
/** Releases and reports that matter, nearest first. */
export function Events({ d, err, n }: { d: J | null; err: string | null; n: number }) {
  if (!d) return <p className="muted">{err ?? "Reading the calendar…"}</p>;
  const until = Date.parse(d.score?.w48 ?? "") || Date.parse(d.now) + 2 * 86_400_000;
  const all = [...(d.macro as J[]).filter((e) => (e.importance ?? 0) >= 1 || TOP.includes(e.kind)).map((e) => ({ date: e.date, zones: e.zones, title: e.title, hot: TOP.includes(e.kind) })), ...(d.feeds.scan.ok ? (d.earnings as J[]).filter((e) => e.top || (e.weight ?? 0) >= 0.5).map((e) => ({ date: e.when ?? e.date, zones: e.zones, title: `${e.sym} reports`, hot: !!e.top })) : [])].sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const soon = all.filter((e) => Date.parse(e.date) <= until), show = (soon.length ? soon : all.slice(0, 1)).slice(0, n);
  return <div className="dk-list">{show.map((e) => <div key={`${e.date}${e.title}`} title={e.zones}><span>{String(e.zones ?? e.date).split("·")[0].replace(" ET", " NY")}</span><b className={`clip1 ${e.hot && soon.length ? "wa" : ""}`}>{e.title}</b></div>)}{!soon.length && <p className="muted">{d.feeds.calendar.ok ? "Nothing big in the next two sessions." : "The calendar did not answer: only the known dates."}</p>}{soon.length > n && <p className="muted">And {soon.length - n} more</p>}{!d.feeds.scan.ok && <p className="muted">Earnings dates could not be read.</p>}</div>;
}
