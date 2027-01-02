// What Today is made of: every answer of the last hour, the one list built from them, and what each task needs to say it is
// done. Moved out of index.tsx on 30 Dec 2026 so the new layout (desk/) reads the same list and not a second one.
import { useCallback, useEffect, useMemo, useState } from "react";
import { useHub } from "../../shell/context";
import { setBackTo } from "../../shell/backTo";
import { summary } from "../../shell/line";
import { VIEWS, viewOf } from "../../shell/nav";
import { livePlan } from "../../shell/live";
import { useLive } from "../../shell/useLive";
import { useLine } from "../../shell/useLine";
import { postJSON } from "../../ui/api";
import { useRoute } from "../../ui/route";
import { useGet, type J } from "../market/data";
import { useOwnAlerts } from "../alerts";
import type { Today } from "./ctx";
import { acctQ } from "./keys";
import { alertAt, allItems, buildList, leftOf, newAt, nextOf, rowOf, stockAt, ticketAt, tradeAt } from "./list";

/** The readings the whole last hour stands on: "Fresh data" is done when every one of them is current. */
const NEEDS = VIEWS.find((v) => v.at === "today/data")!.needs;
const SEEN = "hub.today.seen";
export const go = (at: string, quiet = false) => { if (quiet) window.location.replace(`#${at}`); else window.location.hash = at; };

/** The pages he opened today (US day): "Go / no-go" and "Book and events" are done once read. */
function useSeen(day: string | null, at: string): ReadonlySet<string> {
  const read = (): { day: string | null; ats: string[] } => { try { return JSON.parse(localStorage.getItem(SEEN) ?? "null") ?? { day: null, ats: [] }; } catch { return { day: null, ats: [] }; } };
  const [seen, setSeen] = useState(read);
  useEffect(() => {
    if (!day) return;
    setSeen((s) => {
      const ats = s.day === day ? s.ats : [];
      if (s.day === day && ats.includes(at)) return s;
      const nx = { day, ats: [...ats, at] };
      try { localStorage.setItem(SEEN, JSON.stringify(nx)); } catch { /* private window */ }
      return nx;
    });
  }, [day, at]);
  return useMemo(() => new Set(seen.day === day ? seen.ats : []), [seen, day]);
}

/** Today's one list and everything it is made of, for the address he is on. Both layouts read it (C32), so a trade is due, done or on Stage in both at once. */
export function useTodayList() {
  const { sub, params } = useRoute();
  const { account, shell } = useHub();
  const { line, now } = useLine();
  const page = sub || "";
  const at = page === "trade" && params.k ? tradeAt(params.k) : page === "stock" && params.t ? stockAt(params.t) : page === "new" && params.c ? newAt(params.c)
    : page === "ticket" && params.id ? ticketAt(params.id) : page === "alert" && params.id ? alertAt(params.id) : page ? `today/${page}` : "today";
  // the plans follow the option prices: a new read of either brings new P&L and new reasons
  const marksAt = Date.parse(line?.rows.find((r) => r.id === "marks")?.at ?? "") || 0;
  const chk = useGet(`/api/session/check${acctQ(account)}`), man = useGet("/api/session/manage", marksAt);   // every account: a trade due in another one is named
  const ent = useGet(`/api/session/enter${acctQ(account)}`), wrap = useGet(`/api/session/wrap${acctQ(account)}`);
  const held = useGet("/api/stocks/held-plans"), bounce = useGet("/api/stocks/bounce"), inbox = useGet("/api/phone/inbox?open_only=true");
  const own = useOwnAlerts(0), turn = useGet("/api/risk/switch", marksAt);
  const [tick, setTick] = useState(0);
  const tix = useGet("/api/stage/tickets", tick);
  const tickets: J[] = tix.data?.tickets ?? [];
  const moving = page === "stage" || page === "ticket" || tickets.some((t) => t.status === "confirmed" || t.status === "staging");
  useEffect(() => { const id = window.setInterval(() => { if (!document.hidden) setTick((x) => x + 1); }, moving ? 5000 : 30_000); return () => window.clearInterval(id); }, [moving]);
  useEffect(() => { const f = () => setTick((x) => x + 1); window.addEventListener("hub:badges", f); return () => window.removeEventListener("hub:badges", f); }, []);

  const day: string | null = wrap.data?.today ?? null, seen = useSeen(day, at);
  const notes: J[] = inbox.data?.notes ?? [];
  const sum = line ? summary(line, NEEDS, now) : null;
  const minute = Math.floor(Date.now() / 60_000);      // the page renders at least every 30 s: an order leaves the list at its open
  const live = useLive(), plans = useMemo(() => man.data && { ...man.data, due: man.data.due?.map((r: J) => livePlan(r, live)), hold: man.data.hold?.map((r: J) => livePlan(r, live)) }, [man.data, live]);      // the P&L as it streams (C30)
  const sections = useMemo(() => buildList({
    account, seen, staging: !!shell?.staging_enabled, notes: inbox.data ? notes : null,
    fresh: sum ? { tone: sum.tone, text: sum.text, bad: sum.bad.length } : null,
    check: chk.data, manage: plans, enter: ent.data, wrap: wrap.data, tickets: tix.data, held: held.data, bounce: bounce.data, turn: turn.data, alerts: own.d?.alerts ?? null, now: minute * 60_000,
    errs: { check: chk.err, manage: man.err, enter: ent.err },
  }), [account, seen, shell?.staging_enabled, inbox.data, sum?.tone, sum?.text, chk.data, plans, ent.data, wrap.data, tix.data, held.data, bounce.data, turn.data, minute, own.d, chk.err, man.err, ent.err]);
  const items = allItems(sections), next = nextOf(sections, at), left = leftOf(sections);
  const ready = (chk.data || chk.err) && (man.data || man.err) && line;

  const firstTrade = sections[1].items.find((i) => i.state === "todo" && i.at.startsWith("today/trade?")) ?? sections[1].items.find((i) => i.at.startsWith("today/trade?"));
  const here = items[rowOf(items, at)];
  const label = (here && here.state !== "info" ? here.label : viewOf(at)?.label) ?? "Today";
  useEffect(() => { if (page) setBackTo({ at, label }); }, [page, at, label]);

  const goNext = useCallback(() => { if (next) go(next.at); }, [next?.at]);
  const changed = useCallback(() => { man.reload(); wrap.reload(); inbox.reload(); }, [man.reload, wrap.reload, inbox.reload]);
  const clearFlags = useCallback((ref: string) => {
    void Promise.all(notes.filter((n) => n.kind === "flag" && n.ref === ref).map((n) => postJSON(`/api/phone/inbox/${encodeURIComponent(n.id)}`, { done: true }))).catch(() => undefined).finally(inbox.reload);
  }, [inbox.data]);
  const ctx: Today = { next, goNext, go, changed, notes, clearFlags, tickets, log: wrap.data?.entries ?? [] };
  return { page, params, at, account, day, line, now, chk, man, plans, ent, wrap, held, bounce, inbox, own, turn, tix, tickets, sections, items, next, left, ready: !!ready, firstTrade, label, ctx, changed, goNext };
}
