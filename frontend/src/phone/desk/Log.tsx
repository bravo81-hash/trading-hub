// Log on the phone in the new layout (C36): the P&L calendar, the closed trades with what each kept and taught, what the tests said, and what ONE still
// has to learn from IBKR. The same rules as the PC, from the hub's copy. View only: a lesson is written at the hub.
import { useMemo, useState, type ReactNode } from "react";
import { FEW, share } from "../../tabs/story/closeSum";
import { day, money, num, pnl0, signClass, timeET } from "../../ui/fmt";
import { saying, type Lesson, type Test } from "../../desk/logLogic";
import { emptyText } from "../asof";
import { HowYouClose } from "../Closing";
import type { J } from "../data";
import { Edge, Evidence, Journal, PnL } from "../Review";
import { MISSING } from "../ui";
import { List } from "./Desk";
import type { Group } from "./logic";
import { closings, diffGroups, lessonGroups, logAddress, logOf, LOGS, phoneDiffs, phoneLessons, phoneTests, testGroups, type LogTab } from "./logs";

const UP = { up: "up", dn: "dn", wa: "am" };
const Facts = ({ xs }: { xs: [string, ReactNode, string?][] }) => <div className="pk-facts num">{xs.map(([k, v, c]) => <div key={k}><span className="dim">{k}</span><b className={c}>{v ?? MISSING}</b></div>)}</div>;

function Trade({ t, max }: { t: Lesson; max: number | null }) {
  return (
    <div className="pd-trade">
      <header><div><h2><b>{t.ticker}</b> {t.rest}</h2><span className="dim">{[t.account, `closed ${day(t.closed) ?? "on a day not known"}`].filter(Boolean).join(", ")}</span></div><div className="r"><b className={`num ${signClass(t.pnl)}`}>{pnl0(t.pnl) ?? MISSING}</b></div></header>
      {t.kept != null && <div className="pl-kept"><i style={{ width: `${Math.max(0, Math.min(100, 100 * t.kept))}%` }} /></div>}
      <Facts xs={[["Kept of the most it could make", t.kept == null ? null : `${t.approx ? "about " : ""}${share(t.kept)}`], ["The most it could make", max == null ? null : money(max)], ["Days in", num(t.days)], ["Your plan", t.followed == null ? "no rule was live yet" : t.followed ? "followed" : "a rule was broken", t.followed === false ? "am" : ""]]} />
      {t.owed.length > 0 && <p className="pf-why am">Well past the plan: {t.owed.join(", ")}. It wants a lesson, written at the hub.</p>}
      <p className="pf-why">{t.lesson ?? <span className="dim">No lesson written.</span>}</p>
    </div>);
}

function Tested({ t }: { t: Test }) {
  return (
    <div className="pd-trade"><header><div><h2><b>{t.name}</b></h2><span className={`tg ${t.tone}`}>{t.verdict}</span></div></header>
      <p className="pf-why">{t.say}</p><Facts xs={[["What the test made", t.edge || null], ["Used on", t.on]]} />{t.how && <p className="pf-why dim">{t.how}</p>}</div>);
}

/** A list, and the picked one: beside it on the open phone, over it on the closed one. */
function Two({ gs, page, wide, sel, onPick, empty, foot, pick }: { gs: Group[]; page: ReactNode; wide: boolean; sel: string | null; onPick: (id: string | null) => void; empty: string; foot?: ReactNode; pick: string }) {
  const list = <div className="pl-left"><List gs={gs} sel={wide ? sel : null} onPick={(l) => onPick(l.id)} empty={empty} />{foot}</div>;
  if (wide) return <div className="pk-two pl-two">{list}<div className="pl-left">{page ?? <div className="pempty">{pick}</div>}</div></div>;
  return sel && page ? <><button className="pd-back" onClick={() => onPick(null)}>‹ Back to the list</button>{page}</> : list;
}

export function Log({ d, wide }: { d: J; wide: boolean }) {
  const [at, setAt] = useState(() => logAddress(localStorage.getItem("hubPhone.sub.review"))), [sel, setSel] = useState<string | null>(null), [all, setAll] = useState(false);
  const p = logOf(at), rows = useMemo(() => phoneLessons(d), [d]), tests = useMemo(() => phoneTests(d), [d]), diffs = useMemo(() => phoneDiffs(d), [d]), closed = closings(d);
  const to = (x: string) => { localStorage.setItem("hubPhone.sub.review", x); setAt(x); setSel(null); setAll(false); };
  const more = p.more.length > 0 && <div className="pk-more">{p.more.map((m) => <button key={m.at} onClick={() => to(m.at)}>{m.label}</button>)}</div>;
  if (at !== p.at) return <div className="pd pb"><button className="pd-back" onClick={() => to(p.at)}>‹ Back to {p.label}</button>{at === "edge" ? <Edge d={d} wide={wide} /> : at === "closing" ? <HowYouClose d={d} wide={wide} /> : at === "journal" ? <Journal d={d} wide={wide} /> : <Evidence d={d} wide={wide} />}</div>;
  const t = rows.find((r) => r.key === sel) ?? (wide ? rows[0] : undefined), x = tests.find((r) => r.id === sel) ?? (wide ? tests[0] : undefined), says = saying(rows, closed);
  const show: Record<LogTab, () => ReactNode> = {
    pnl: () => <PnL d={d} wide={wide} />,
    lessons: () => (all && !wide ? <><button className="pd-back" onClick={() => setAll(false)}>‹ Back to the list</button><div className="pd-trade"><header><div><h2><b>What your trades say</b></h2><span className="dim">{rows.length} closed trades</span></div></header><Facts xs={says.map((s) => [s.k, s.v, s.tone && UP[s.tone]])} /><p className="dim tiny">A tent is meant to be closed far below its peak. No comparison is made under {FEW} trades.</p></div></>
      : <Two gs={lessonGroups(rows)} sel={t?.key ?? null} onPick={setSel} wide={wide} pick="Pick a trade on the left." empty={emptyText(d, "review/journal", d.log ? "No closed trades in the hub's copy." : "Not in the hub's copy yet: it comes with the next one.")}
        page={t && <><Trade key={t.key} t={t} max={closed.find((c) => c.key === t.key)?.max ?? null} />{wide && <h4 className="dim tiny">What your trades say</h4>}{wide && <Facts xs={says.map((s) => [s.k, s.v, s.tone && UP[s.tone]])} />}</>}
        foot={<>{!wide && rows.length > 0 && <button className="pl-say" onClick={() => setAll(true)}><span className="dim">Won {says[1].v ?? MISSING}</span><b className={`num ${says[0].tone ?? ""}`}>{says[0].v ?? MISSING}</b><span className="bl">What they say ›</span></button>}{more}</>} />),
    tests: () => <Two gs={testGroups(tests)} sel={x?.id ?? null} onPick={setSel} wide={wide} pick="Pick a trade on the left." empty={emptyText(d, "strategies", "No tests in the hub's copy yet.")} page={x && <Tested key={x.id} t={x} />} foot={more} />,
    one: () => (diffs == null ? <div className="pempty">{emptyText(d, "positions", d.log?.one_error ?? "Not checked: the hub has no ONE report to compare yet.")}</div> : <div className="pl-left">
      {diffs.length ? <List gs={diffGroups(diffs)} sel={null} onPick={() => undefined} empty="" /> : <div className="pempty"><b className="up">All matched</b><br />Every leg IBKR holds is in ONE at the same quantity.</div>}
      <p className="dim tiny">IBKR is right. {diffs.length > 0 && "Put these right in ONE after the close. "}ONE's report of {timeET(d.log?.one_at, true) ?? "an unknown time"}, IBKR read {timeET(d.log?.read, true) ?? "at an unknown time"}.</p></div>),
  };
  return (
    <div className="pd pb">
      {(!(sel || all) || wide) && <div className="pd-switch four">{LOGS.map((l) => <button key={l.at} className={l === p ? "on" : ""} onClick={() => to(l.at)}>{l.label}{l.at === "one" && diffs?.length ? ` ${diffs.length}` : ""}</button>)}</div>}
      {show[p.at]()}
    </div>);
}
