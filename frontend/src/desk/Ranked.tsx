// Find, Ranked (C32 step 3): every new trade of the day in one list, index trades, stock ideas and dips together. What passes stands first, what
// fails stays with its reason. The picture and the order are beside it, as on the Desk. It took the place of Index, Ideas and Bounce as three pages.
import { useEffect, useMemo, useRef, useState } from "react";
import { useHub } from "../shell/context";
import { Pill, Tag } from "../ui/components";
import { useRoute } from "../ui/route";
import { useGet, type J } from "../tabs/market/data";
import { FindProgress } from "../tabs/stocks/Ideas";
import { builtWords, chartsOld } from "../tabs/stocks/built";
import { mmss, useFind } from "../tabs/stocks/useFind";
import { TodayCtx, type Today } from "../tabs/today/ctx";
import { acctQ, useStepKeys } from "../tabs/today/keys";
import { go } from "./bookBits";
import { DipIdea } from "./DipIdea";
import { Seg } from "./bits";
import { dipIdeas, indexIdeas, pagesOf, shelves, stockIdeas, type Idea, type Src } from "./findLogic";
import { NewTrade } from "./NewTrade";
import { StockIdea } from "./StockIdea";

const SRC: (Src | "All")[] = ["All", "Index", "Stocks", "Dips"];
const FILTER = "hub.find.src";
const kept = (): Src | "All" => { try { const x = localStorage.getItem(FILTER) as Src; return SRC.includes(x) ? x : "All"; } catch { return "All"; } };
export const ideaAt = (id: string) => `stocks/ideas?one=${encodeURIComponent(id)}`;

export default function Ranked() {
  const { account } = useHub(), { params } = useRoute(), [bump, setBump] = useState(0), [err, setErr] = useState<string | null>(null);
  const ent = useGet(`/api/session/enter${acctQ(account)}`), ideas = useGet("/api/stocks/ideas", bump), dips = useGet("/api/stocks/bounce"), wrap = useGet(`/api/session/wrap${acctQ(account)}`);
  const [tick, setTick] = useState(0), tix = useGet("/api/stage/tickets", tick), tickets: J[] = tix.data?.tickets ?? [], moving = tickets.some((t) => t.status === "confirmed" || t.status === "staging");
  useEffect(() => { const f = () => { if (!document.hidden) setTick((x) => x + 1); }, id = window.setInterval(f, moving ? 5000 : 30_000); window.addEventListener("hub:badges", f); return () => { window.clearInterval(id); window.removeEventListener("hub:badges", f); }; }, [moving]);
  const scanFor = account === "SMSF" ? "SMSF" : "MGN", { job, busy, find } = useFind(scanFor, false, () => setBump((b) => b + 1), setErr);

  const [src, setSrc] = useState(kept), [more, setMore] = useState(false), choose = (x: Src | "All") => { setSrc(x); setMore(false); try { localStorage.setItem(FILTER, x); } catch { /* private window */ } };
  const minute = Math.floor(Date.now() / 60_000), d = ideas.data;
  const all = useMemo<Idea[]>(() => [...indexIdeas(ent.data?.cards ?? []), ...dipIdeas(dips.data, minute * 60_000), ...(d?.status === "ok" ? stockIdeas(d.rows ?? [], builtWords(d).why) : [])], [ent.data, d, dips.data, minute]);
  const full = shelves(all, src), no = full.find((s) => s.id === "no"), others = full.filter((s) => s.id !== "no");
  const on = all.find((x) => x.id === params.one) ?? others[0]?.rows[0] ?? full[0]?.rows[0] ?? null, shut = !!no && others.length > 0 && !more && on?.stand !== "no", list = shut ? others : full;
  const rows = list.flatMap((s) => s.rows), idx = rows.findIndex((x) => x.id === on?.id);

  const box = useRef<HTMLDivElement>(null), [h, setH] = useState(480);
  useEffect(() => { if (!box.current) return; const ob = new ResizeObserver(([e]) => setH(e.contentRect.height)); ob.observe(box.current); return () => ob.disconnect(); }, []);
  const pages = useMemo(() => pagesOf(list, h), [list.map((s) => s.rows.map((r) => r.id).join()).join("|"), h]);      // eslint-disable-line react-hooks/exhaustive-deps
  const [turn, setTurn] = useState<number | null>(null), home = Math.max(0, pages.findIndex((p) => p.some((s) => s.rows.some((r) => r.id === on?.id)))), page = Math.min(turn ?? home, pages.length - 1);
  useEffect(() => setTurn(null), [on?.id, src, more]);

  const next = rows.slice(idx + 1).find((x) => x.stand === "ok") ?? null, goNext = () => { if (next) go(ideaAt(next.id)); };
  const move = (k: number) => { if (rows.length) go(ideaAt(rows[(idx < 0 ? 0 : idx + k + rows.length) % rows.length].id)); };
  useStepKeys({ j: () => move(1), k: () => move(-1), Enter: () => { if (document.querySelector(".dk-send .input")) window.dispatchEvent(new Event("desk:act")); else goNext(); } }, [rows, idx, next?.id]);
  const ctx: Today = { next: next && { at: ideaAt(next.id), label: `${next.name} ${next.rest}`.trim(), why: next.why, state: "todo" }, goNext, go, changed: () => { wrap.reload(); setTick((x) => x + 1); }, notes: [], clearFlags: () => undefined, tickets, log: wrap.data?.entries ?? [] };
  const entries: J[] = ((wrap.data?.entries ?? []) as J[]).filter((e) => e.kind === "entry"), what = on?.id.slice(2) ?? "";
  const built = d?.status === "ok" ? builtWords(d) : null, part = built && !built.why ? chartsOld(d) : null, bad = [ent.err && `Index trades: ${ent.err}`, (ideas.err || (d && d.status !== "ok")) && `Stocks: ${ideas.err ?? d?.why ?? d?.note}`, dips.err && `Dips: ${dips.err}`, err].filter(Boolean) as string[], reading = (!ent.data && !ent.err) || (!d && !ideas.err);
  const n = (x: Src | "All") => shelves(all, x).find((s) => s.id === "ok")?.rows.length ?? 0;
  return (
    <TodayCtx.Provider value={ctx}>
      <div className="dk fit">
        <aside className="panel dk-side" aria-label="New trades, the best first">
          <Seg label="Which trades" value={src} onChange={choose} items={SRC.map((x) => ({ id: x, label: n(x) ? `${x} ${n(x)}` : x }))} />
          <div className="dk-needs" ref={box}>
            {pages[page]?.map((s) => <div key={s.id}><h4>{s.title}</h4>{s.rows.map((r) => <Line key={r.id} r={r} on={r.id === on?.id} />)}</div>)}
            {!rows.length && <p className="muted dk-none">{reading ? "Scoring every trade…" : "Nothing to rank here yet."}</p>}
          </div>
          {pages.length > 1 && <div className="fd-page num"><button className="btn" disabled={!page} onClick={() => setTurn(page - 1)} aria-label="Better trades">‹</button><span>{page + 1} of {pages.length}</span><button className="btn" disabled={page >= pages.length - 1} onClick={() => setTurn(page + 1)} aria-label="More trades">›</button></div>}
          {no && others.length > 0 && on?.stand !== "no" && <button className="link" onClick={() => setMore(!more)}>{more ? "Hide what doesn't pass" : `${no.rows.length} more not today, and why`}</button>}
          {bad.map((x) => <p key={x} className="wa fd-note" title={x}>{x}</p>)}
          <div className="fd-scan">
            {busy ? <FindProgress job={job} /> : <span className={built?.why ? "wa" : "muted"} title={built?.why ?? "When the stocks were last scanned"}>{built ? <>Stocks scanned {built.when ?? "at an unknown time"}{built.why ? ", too old" : ""}{part && <span className="wa" title={`${d?.charts_old?.why ?? ""}\nThose names can't pass. Scan again reads them again.`}>, {part}</span>}</> : d ? "Stocks not scanned yet" : ""}{d?.demo && <> <Tag kind="model" /> demo</>}</span>}
            <button className="btn" disabled={!!busy} onClick={find} title={`Reads about 500 stocks and builds the option trades, about ${mmss(job?.typical_s ?? 1050)}. It runs on the hub, so you can leave this page.`}>{busy ? "Working…" : "Scan again"}</button>
          </div>
        </aside>
        {!on ? <section className="panel dk-pic wide"><p className="muted">{reading ? "Reading today's trades…" : "No trade to show."}</p></section>
          : on.src === "Index" ? <NewTrade q={ent} id={what} entries={entries} />
            : on.src === "Stocks" ? <StockIdea key={what} r={(d?.rows ?? []).find((x: J) => x.ticker === what)} demo={!!d?.demo} old={built?.why ?? null} />
              : <DipIdea key={what} t={what} b={dips.data} />}
      </div>
    </TodayCtx.Provider>
  );
}

function Line({ r, on }: { r: Idea; on: boolean }) {
  return (
    <button className={`dk-row ${on ? "on" : ""}`} aria-current={on ? "step" : undefined} title={`${r.name} ${r.rest}\n${r.why}`} onClick={(e) => { if (e.detail) e.currentTarget.blur(); go(ideaAt(r.id)); }}>
      <span className="clip1"><b>{r.name}</b> {r.rest}</span><Pill tone={r.tag.tone}>{r.tag.text}</Pill>
      <span className="muted clip1">{r.why}</span><em className="num muted">{r.side ?? ""}</em>
    </button>
  );
}
