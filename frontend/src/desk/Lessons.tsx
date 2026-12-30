// Log, Lessons (C36): the closed trades with what each made, how much of the most it kept and what it taught him; the picked one's life beside it, with
// room for its lesson, and what all of them say together. Replay, why, closing, track records and the rest are one click behind. It writes only the lesson.
import { useEffect, useMemo, useState } from "react";
import { useHub } from "../shell/context";
import { postJSON } from "../ui/api";
import { Missing, Pill, Tag } from "../ui/components";
import { day, num, pnl0, signClass } from "../ui/fmt";
import { Pager, useRows } from "../ui/pagelist";
import { go, useRoute } from "../ui/route";
import { useGet, type J } from "../tabs/market/data";
import { MissingBanner, readDemo, useReview, writeDemo } from "../tabs/review/common";
import { LifeChart } from "../tabs/story/Charts";
import { share, type Closed } from "../tabs/story/closeSum";
import { plain, type StoryData } from "../tabs/story/logic";
import { useStepKeys } from "../tabs/today/keys";
import { lessons, saying, type Lesson } from "./logLogic";

const NONE: Closed[] = [];
export default function Lessons() {
  const { account, refreshTick } = useHub(), { params } = useRoute(), [demo, setDemo] = useState(readDemo), [saved, setSaved] = useState(0);
  const q = useReview<J>("journal", demo, refreshTick, [saved]), cl = useGet(`/api/story/closing${demo ? "?demo=true" : ""}`), closed: Closed[] = cl.data?.trades ?? NONE;
  const rows = useMemo(() => lessons(q.data?.status === "ok" ? q.data : null, closed, account), [q.data, closed, account]), says = useMemo(() => saying(rows, closed), [rows, closed]);
  const cur = rows.find((r) => r.key === params.key) ?? rows.find((r) => r.owed.length) ?? rows[0] ?? null, at = rows.findIndex((r) => r === cur), { ref, n, page, setPage } = useRows(rows.length, 38, at), owed = rows.filter((r) => r.owed.length).length;
  const pick = (r: Lesson | undefined) => { if (r) go(`review/journal?key=${encodeURIComponent(r.key)}`); }, step = (k: number) => { const i = (at + k + rows.length) % rows.length; pick(rows[i]); setPage(Math.floor(i / n)); };
  useStepKeys({ j: () => step(1), k: () => step(-1) }, [rows, at, n]);
  if (q.data?.status !== "ok") return <MissingBanner p={q.data} err={q.err} demo={demo} onDemo={() => { writeDemo(true); setDemo(true); }} />;
  return (
    <div className="bk lg-les fit">
      <section className="panel lg-list">
        <div className="ph"><h3>{rows.length} closed trade{rows.length === 1 ? "" : "s"}{demo && <> <Pill tone="a">Demo data</Pill> <button className="link" onClick={() => { writeDemo(false); setDemo(false); }}>use mine</button></>}</h3><span className={owed ? "wa" : "muted"}>{owed ? `${owed} lesson${owed > 1 ? "s" : ""} to write` : "no lesson owed"}</span></div>
        <div className="lg-h"><span>Trade</span><span>Closed</span><span className="r">Result</span><span title="The result over the most the trade could have made at its best price on expiry. A tent is meant to be closed far below its peak">Kept of the most</span><span>Lesson</span></div>
        <div className="lg-rows" ref={ref}>{rows.slice(page * n, (page + 1) * n).map((r) => (
          <button key={r.key} className={r === cur ? "on" : ""} aria-current={r === cur} onClick={() => pick(r)}>
            <span className="clip1" title={r.rest}><b>{r.ticker}</b> {r.rest}{account === "All" && r.account && <em className="muted"> {r.account}</em>}</span><span className="muted num">{day(r.closed)?.replace(/^\w+\s/, "") ?? <Missing why="no close date" />}</span><b className={`r num ${signClass(r.pnl)}`}>{pnl0(r.pnl) ?? <Missing why="no result in ONE's report" />}</b>
            {r.kept == null ? <span className="muted"><Missing why={cl.err ?? (cl.data ? r.keptWhy : "still measuring")} /></span> : <span className="lg-kept num"><i><i style={{ width: `${Math.max(0, Math.min(100, 100 * r.kept))}%` }} /></i>{r.kept <= 0 ? "none" : `${r.approx ? "≈" : ""}${share(r.kept)}`}</span>}
            <span className={`clip1 ${r.owed.length ? "wa" : "muted"}`} title={r.lesson ?? undefined}>{r.lesson ?? (r.owed.length ? "To write" : "")}</span></button>))}
          {!rows.length && <p className="muted">No closed trade in this account.</p>}</div>
        <Pager total={rows.length} n={n} page={page} setPage={setPage} />
      </section>
      {cur && <One key={cur.key} t={cur} demo={demo} onSaved={() => { setSaved((x) => x + 1); window.dispatchEvent(new Event("hub:badges")); }} />}
      <section className="panel lg-say"><div className="ph"><h3>What your trades say</h3><button className="btn" onClick={() => go("review/quiz")} title="A real past chart with the end hidden. You say what happens next">Quiz me</button></div>
        <div className="mk-facts num">{says.map((x) => <div key={x.k} title={x.tip}><span className="muted">{x.k}</span><b className={x.tone}>{x.v ?? <Missing why={x.why ?? "not known"} />}</b></div>)}</div></section>
    </div>
  );
}

/** One closed trade: its life in one picture, why it ended where it did, and its lesson. */
function One({ t, demo, onSaved }: { t: Lesson; demo: boolean; onSaved: () => void }) {
  const g = useGet(`/api/story/one?${new URLSearchParams({ key: t.key, ...(demo && { demo: "true" }) })}`), s = g.data as StoryData | null, days = s?.replay?.days ?? [], [at, setAt] = useState<number | null>(null);
  const [text, setText] = useState(t.review?.lesson ?? ""), [note, setNote] = useState<string | null>(null), [busy, setBusy] = useState(false);
  useEffect(() => setText(t.review?.lesson ?? ""), [t.review?.lesson]);
  const save = () => { setBusy(true); postJSON("/api/review/journal/review", { cause: "", emotion: "", rule_broken: "", ...Object.fromEntries(["cause", "emotion", "rule_broken"].map((k) => [k, t.review?.[k] ?? ""])), decision: t.decision, lesson: text.trim(), demo }).then(() => { setNote("Saved."); onSaved(); }).catch((e) => setNote(String(e.message ?? e))).finally(() => setBusy(false)); };
  return (
    <section className="panel lg-one" aria-label={`${t.ticker} ${t.rest}`}>
      <div className="dk-head"><div><h2 className="clip1" title={t.rest}><b>{t.ticker}</b> {t.rest}</h2><span className="muted">{[t.account, t.closed && `closed ${day(t.closed)}`, t.days != null && `${num(t.days)} days in`, t.followed === true ? "plan followed" : t.followed === false ? "a rule was broken" : null].filter(Boolean).join(" · ")}</span></div><b className={`num ${signClass(t.pnl)}`}>{pnl0(t.pnl) ?? <Missing why="no result in ONE's report" />}</b></div>
      <div className="lg-life">{days.length > 1 ? <LifeChart s={s!} at={at ?? days.length - 1} go={setAt} /> : <p className="muted">{g.err ?? (!s ? "Reading its fills…" : s.why_none ?? s.split?.why ?? "No daily prices for the days it was on.")}</p>}</div>
      {s?.split?.ok && <p className="lg-why">{plain(s.split)} <Tag kind="model" /></p>}
      {!!t.owed.length && <p className="wa note">Well past the plan: {t.owed.join(", ")}. It wants a lesson.</p>}
      <form className="lg-write" onSubmit={(e) => { e.preventDefault(); if (text.trim() && !busy) save(); }}><input className="input" value={text} maxLength={2000} disabled={!t.decision} placeholder={t.decision ? "What will you do the same, or not again?" : "ONE's report has no fills for it, so no lesson can be kept"} aria-label="The lesson of this trade" onChange={(e) => { setText(e.target.value); setNote(null); }} />
        <button className="btn go" disabled={!t.decision || !text.trim() || busy || text.trim() === (t.review?.lesson ?? "")}>Keep it</button><button type="button" className="btn" onClick={() => go(`review/replay?key=${encodeURIComponent(t.key)}`)}>Replay it day by day</button></form>
      {note && <p className={note === "Saved." ? "up note" : "dn note"}>{note}</p>}
    </section>
  );
}
