"""Signal and fill log (I6, 22 Dec 2026): what the hub suggested, what you were filled at, and what became of both.

Forward evidence only. Three things are written, to two append-only tables:
- `signal_log`: an idea at the moment the hub showed it on live quotes: legs with bid/ask, the gates and their values,
  the verdict, and the exit rule it will be judged by. Ideas the gates refused are logged too.
- `signal_events`: a daily mark at real quotes, the paper result at the exit, and your own fills (open and close).

Nothing is ever updated or deleted: each row carries the hash of the row before it, so a changed row is detected
(`verify`). Nothing is backfilled: the log starts the day it is switched on. A failure here is logged and shown on the
"Signal log" freshness chip; it never stops a scan, a board or a positions cycle. Nothing here can reach an order path.

How a paper trade is scored: one structure, bought at the ask and sold at the bid when the idea appeared, closed the same
way on the first daily mark where its exit rule fires, less commissions both ways. The exit rule reads the mid, like the
hub's own trade plans; the money is counted at the bid/ask. A stock card's rule reads the mid before commissions, as its
replay does (version 5), and the diagonal's stop is a share of the debit (version 6).
The fly + call diagonal is judged by the Allantis card, not the Flyagonal one (version 7). Version 9 (2 Jan 2027): A14 and the fly leave at
VIX/VIX3M 0.95, and a stock idea with a red mark (stocks/ideas.marks) is Watch, so it is logged but not followed. The one difference left: a mark is made in the last 15 minutes, so "a close below support" means
the live price then, and the replay reads the close itself. A trade still open when its one expiry comes, with a leg nobody
quotes any more, is settled at what the legs are worth at that day's close, so a worthless wing doesn't drop a loss from the
average. Only a live quote decides anything: a frozen or delayed one, or yesterday's close, leaves the trade open (23 Dec 2026).

Which ideas are followed depends on where they come from (`SAMPLE`); the others are logged with their quotes, and the screen
says so beside every average.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from datetime import date, datetime

from trading_hub import hedge_ticket
from trading_hub.core import calendar, clock, db, freshness, quotes
from trading_hub.index import conflicts
from trading_hub.risk import plans

VERSION = "9"          # of the logging and exit rules below: raise it when either changes, old rows keep theirs
SOURCE = "signal_log"  # freshness source
MULT = quotes.MULT
COMM = plans.COMM_SIDE  # US$ per contract and side
MIN_N = 30             # finished paper trades before a rule's average is worth reading (same as the other track records)
MIN_EPISODES = 10      # and over at least this many separate market periods (judgement, 23 Dec 2026)
MAX_QUOTE_MIN = 30     # an idea on older quotes isn't an idea you could have bought: Index not logged, Stocks not followed
EPISODE_DAYS = 5       # entries within this many sessions of each other are one market bet, not separate evidence
STOCK_REPEAT_DAYS = 10  # the same ticker and structure is followed once per this many sessions (options_journal.DEDUPE_DAYS)
FILL_LOOKBACK = 5      # a fill is matched to an idea at most this many sessions old, and read back this many sessions
SETTLE_WAIT = 5        # sessions an expired paper trade waits for its last day's close before it ends unscored
FROZEN = quotes.NOT_LIVE
# Which ideas become paper trades, per source. The later ones of an index day are the same bet a few strikes apart.
SAMPLE = {"index": "First accepted and first refused idea of each day; never the same strikes twice at once",
          "stocks": f"Take ideas only, once per stock and structure in {STOCK_REPEAT_DAYS} sessions; Watch ideas aren't followed",
          "bounce": "Every signal, at the live quotes of the last 15 minutes"}

freshness.register(SOURCE, "Signal log", 24 * 60, market_hours_only=False, optional=True)

db.migration("signals:1", """
CREATE TABLE IF NOT EXISTS signal_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, day TEXT NOT NULL, source TEXT NOT NULL, rule TEXT NOT NULL,
    sym TEXT NOT NULL, name TEXT NOT NULL, legkey TEXT NOT NULL, state TEXT NOT NULL, take INTEGER NOT NULL,
    track INTEGER NOT NULL, data TEXT NOT NULL, prev TEXT NOT NULL, hash TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_signal_day ON signal_log (day, source, rule, sym);
CREATE INDEX IF NOT EXISTS ix_signal_legs ON signal_log (legkey);
CREATE TABLE IF NOT EXISTS signal_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, day TEXT NOT NULL, signal_id INTEGER NOT NULL, kind TEXT NOT NULL,
    data TEXT NOT NULL, prev TEXT NOT NULL, hash TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_signal_events ON signal_events (signal_id, kind)
""")

LOG_COLS = ("ts", "day", "source", "rule", "sym", "name", "legkey", "state", "take", "track", "data")
EVENT_COLS = ("ts", "day", "signal_id", "kind", "data")


# ------------------------------------------------------------------ the append-only tables
def _hash(prev: str, values) -> str:
    return hashlib.sha256((prev + json.dumps(list(values), separators=(",", ":"))).encode()).hexdigest()


def _append(d, table: str, cols: tuple, row: dict) -> int:
    values = [row[c] for c in cols]
    with d.lock, d.con:
        last = d.con.execute(f"SELECT hash FROM {table} ORDER BY id DESC LIMIT 1").fetchone()
        prev = last[0] if last else ""
        cur = d.con.execute(f"INSERT INTO {table} ({', '.join(cols)}, prev, hash) VALUES ({', '.join('?' * (len(cols) + 2))})",
                            (*values, prev, _hash(prev, values)))
        return cur.lastrowid


def verify(d) -> dict:
    """Re-reads both chains. `ok` False names the first row that no longer matches what was written. SQLite's own counter
    remembers the last row ever written, so rows cut off the end are seen too. It catches accidents and edits, not someone
    who rewrites the whole file."""
    for table, cols in (("signal_log", LOG_COLS), ("signal_events", EVENT_COLS)):
        prev, want = "", 1
        for r in d.query(f"SELECT id, {', '.join(cols)}, prev, hash FROM {table} ORDER BY id"):
            if r["id"] != want or r["prev"] != prev or r["hash"] != _hash(prev, [r[c] for c in cols]):
                return {"ok": False, "why": f"{table} row {want} was changed or removed after it was written"}
            prev, want = r["hash"], want + 1
        last = d.query("SELECT seq FROM sqlite_sequence WHERE name=?", (table,))
        if last and last[0]["seq"] != want - 1:
            return {"ok": False, "why": f"the last {last[0]['seq'] - want + 1} rows of {table} were removed after they were written"}
    return {"ok": True, "why": None}


def _event(d, sid: int, kind: str, data: dict, now: datetime, day: date | None = None) -> None:
    """`day` when it happened, `ts` when it was written down."""
    _append(d, "signal_events", EVENT_COLS, {"ts": now.isoformat(timespec="seconds"), "day": (day or clock.us_date(now)).isoformat(),
                                             "signal_id": sid, "kind": kind, "data": json.dumps(data, sort_keys=True)})


# ------------------------------------------------------------------ legs
def norm_leg(lg: dict, sym: str) -> dict:
    """One leg in the log's shape. An AM-settled monthly keeps its settlement Friday, whichever way TWS lists it."""
    cls = str(lg.get("tradingClass") or lg.get("trading_class") or sym).upper()
    return {"qty": int(lg["qty"]), "right": str(lg["right"])[:1].upper(), "strike": float(lg["strike"]),
            "expiry": conflicts.settle_expiry(cls, str(lg["expiry"])), "cls": cls, "bid": _n(lg.get("bid")), "ask": _n(lg.get("ask")),
            **({"unusable": True} if lg.get("stale") or lg.get("source") in quotes.MODEL_SOURCES or lg.get("mdt") in FROZEN else {})}


def _n(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def leg_key(legs: list[dict], sym: str) -> str:
    """The same structure whatever its size or leg order: ratios reduced to their smallest whole numbers."""
    net: dict = {}
    for lg in legs:
        k = (lg["expiry"], lg["right"], lg["strike"], lg["cls"])
        net[k] = net.get(k, 0) + lg["qty"]
    net = {k: q for k, q in net.items() if q}
    g = math.gcd(*(abs(q) for q in net.values())) if net else 1
    return sym + "|" + "|".join(f"{q // g:+d} {e} {k:g}{r} {c}" for (e, r, k, c), q in sorted(net.items()))


def value(legs: list[dict], side: str) -> float | None:
    """US$ for one structure. "open" buys at the ask and sells at the bid, "close" the other way, "mid" in between.
    None when any leg has no usable quote: never a partial sum."""
    total = 0.0
    for lg in legs:
        if lg.get("unusable") or not quotes.two_sided(lg.get("bid"), lg.get("ask")):
            return None
        buy = (lg["qty"] > 0) == (side == "open")
        px = (lg["bid"] + lg["ask"]) / 2 if side == "mid" else lg["ask"] if buy else lg["bid"]
        total += lg["qty"] * px * MULT
    return round(total, 2)


def commissions(legs: list[dict]) -> float:
    """Both ways, for one structure."""
    return round(2 * COMM * sum(abs(lg["qty"]) for lg in legs), 2)


# ------------------------------------------------------------------ exit rules, fixed on the row when the idea is logged
INDEX_CARDS = {"a14": "A14", "f49": "F49", "put_bwb": "Put BWB", "fly": "Allantis", "put_cal": "TimeEdge", "call_cal": "TimeEdge"}
CARD_KEYS = ("tp", "stop", "time_dte", "time_frac", "max_days", "below_shorts")


def index_exits(family: str, sym: str, dte: int) -> dict:
    """The hub's own trade card for the family (risk/plans.py), read at entry. FLY's calendars have no card of their own:
    they borrow TimeEdge's."""
    c = plans.card_for({"strategy": INDEX_CARDS[family], "underlying": sym, "entry_dte": dte}) or {}
    out = {k: c[k] for k in CARD_KEYS if c.get(k) is not None}
    for src, dst in (("stop_ivts", "stop_term"), ("regime_exit", "exit_term")):
        line = (c.get(src) or {}).get(sym, (c.get(src) or {}).get("*"))
        if line is not None:
            out[dst] = line
    return {"card": INDEX_CARDS[family], **out}


def stock_exits(key: str, line) -> dict:
    """The card's one exit definition (stocks/exits.CARD_EXITS, shared with the card replay). `line`: the price a daily close
    must stay above, support or the short put's own strike; None = the chart gave none."""
    from trading_hub.stocks.exits import CARD_EXITS
    x = CARD_EXITS[key]
    return {"card": "Stocks", "before_costs": True, **({"stop_of": "debit"} if "stop" in x else {}), **{k: v for k, v in x.items() if k != "below"}, **({"below": float(line)} if "below" in x and _n(line) else {})}


def unread(x: dict, spot, term, rsi2) -> list[str]:
    """The exit lines nobody could check on this mark."""
    return [what for what, need, v in (("the live price", x.get("below") or x.get("below_shorts"), spot),
                                       ("a live VIX/VIX3M", x.get("exit_term") or x.get("stop_term"), term),
                                       ("today's RSI(2)", x.get("max_hold"), rsi2)) if need and v is None]


def exit_reason(sig: dict, *, pnl_mid: float, day: date, spot=None, term=None, rsi2=None) -> str | None:
    """Why the paper trade closes on this mark, or None. A line that can't be read (no VIX/VIX3M, no spot) never fires."""
    x, e = sig["exits"], sig["entry"]
    pct = 100 * pnl_mid / e["max_loss"] if e.get("max_loss") else None
    # the card's stop is a share of the debit, which is not always the most it can lose (a diagonal on a crossed width)
    of_stop = 100 * pnl_mid / e["mid"] if x.get("stop_of") == "debit" and (e.get("mid") or 0) > 0 else pct
    held = calendar.trading_days_between(date.fromisoformat(sig["day"]), day)
    dte = (_d(sig["first_exp"]) - day).days
    if x.get("max_hold"):
        if rsi2 is not None and rsi2 > x["rsi_out"]:
            return f"RSI(2) above {x['rsi_out']:g}"
        return f"held {held} sessions" if held >= x["max_hold"] else None
    if pct is not None and x.get("tp") and pct >= x["tp"]:
        return f"target +{x['tp']:g}%"
    if x.get("tp_of_max_profit") and e.get("max_profit") and pnl_mid >= e["max_profit"] * x["tp_of_max_profit"] / 100:
        return f"{x['tp_of_max_profit']}% of max profit"
    if x.get("exit_term") and term is not None and term >= x["exit_term"]:
        return f"VIX/VIX3M at {x['exit_term']:.2f} or higher"
    if of_stop is not None and x.get("stop") and of_stop <= x["stop"] and (x.get("stop_term") is None or (term is not None and term >= x["stop_term"])):
        return f"stop {x['stop']:g}%"
    if x.get("below_shorts") and spot is not None:
        shorts = [lg["strike"] for lg in sig["legs"] if lg["qty"] < 0 and lg["right"] == "P"]
        if shorts and spot < max(shorts):
            return f"below the {max(shorts):g} shorts"
    if x.get("below") and spot is not None and spot < x["below"]:
        return f"below support {x['below']:g}"
    if x.get("time_dte") is not None and dte <= x["time_dte"]:
        return f"{x['time_dte']} days to expiry"
    if x.get("time_frac") and (day - date.fromisoformat(sig["day"])).days >= x["time_frac"] * e["dte"]:
        return "2/3 of the time gone"
    if x.get("max_days") and (day - date.fromisoformat(sig["day"])).days >= x["max_days"]:
        return f"day {x['max_days']} in the trade"
    return None


def _d(yyyymmdd: str) -> date:
    return datetime.strptime(yyyymmdd, "%Y%m%d").date()


# ------------------------------------------------------------------ writing ideas
def quote_age(ts: str | None, now: datetime) -> float | None:
    """Minutes since these quotes were read, or None when nobody knows (also for a time in the future)."""
    try:
        t = datetime.fromisoformat(str(ts))
    except ValueError:
        return None
    age = (now - (t if t.tzinfo else t.replace(tzinfo=clock.ET))).total_seconds() / 60
    return round(max(age, 0.0), 1) if age >= -1 else None


def in_session(now: datetime) -> bool:
    return clock.session_phase(now) in ("open", "last_hour")


def add(d, *, source: str, rule: str, sym: str, name: str, legs: list[dict], state: str, take: bool, track: bool, entry: dict,
        exits: dict, inputs: dict, now: datetime) -> int | None:
    """Log one idea. The same structure with the same verdict is written once a day; None when it already is."""
    legs = [norm_leg(lg, sym) for lg in legs]
    if not legs:
        return None
    day = clock.us_date(now).isoformat()
    key = leg_key(legs, sym)
    with d.lock:   # one writer at a time from the look-up to the write
        if d.query("SELECT 1 FROM signal_log WHERE day=? AND source=? AND rule=? AND legkey=? AND state=?", (day, source, rule, key, state)):
            return None
        first = min(lg["expiry"] for lg in legs)
        e = {"mid": value(legs, "mid"), "nat": value(legs, "open"), "dte": (_d(first) - _d(day.replace("-", ""))).days, **entry}
        if track and e["nat"] is None:     # nothing to buy it at: logged, never scored
            track = False
        if track and e.get("max_loss") is not None and e.get("max_loss_nat") is None:
            e["max_loss_nat"] = round(e["max_loss"] + e["nat"] - e["mid"], 2)
        data = {"legs": legs, "entry": e, "exits": exits, "inputs": inputs, "first_exp": first, "version": VERSION}
        return _append(d, "signal_log", LOG_COLS, {
            "ts": clock.now_et(now).isoformat(timespec="seconds"), "day": day, "source": source, "rule": rule, "sym": sym, "name": name,
            "legkey": key, "state": state, "take": int(take), "track": int(track), "data": json.dumps(data, sort_keys=True)})


def _follow(d, day: str, rule: str, sym: str, key: str, take: bool) -> bool:
    """Follow at most one accepted and one refused idea per rule, index and day, and never the same structure twice at once
    (that would count it twice). Accepted and refused are separate groups: an idea refused at noon that passes at three is
    followed as accepted too."""
    return not d.query("SELECT 1 FROM signal_log WHERE day=? AND rule=? AND sym=? AND track=1 AND take=?", (day, rule, sym, int(take))) and not d.query(
        "SELECT 1 FROM signal_log s WHERE s.legkey=? AND s.track=1 AND s.take=? AND NOT EXISTS "
        "(SELECT 1 FROM signal_events e WHERE e.signal_id=s.id AND e.kind='result')", (key, int(take)))


def row_state(r: dict) -> str:
    """The board row's gates in one word, read the way index.board.picks reads them."""
    gates = r.get("gates") or []
    if r.get("blocked"):
        return "blocked"
    if any(g.get("ok") is False for g in gates):
        return "fails"
    if any(g.get("ok") is None and not g.get("warn") and g["name"] != "SKEW index" for g in gates) or not any(g.get("ok") is not None for g in gates):
        return "unknown"
    return "smaller" if any(g.get("step") for g in gates) else "passes"


def log_index(d, board: dict, families: list[dict] | None, now: datetime) -> int:
    """The Index board's best row for each structure and index. Rows on an old chain or on model prices are not ideas."""
    if not in_session(now):
        return 0
    size = {f.get("family"): f for f in families or []}
    spots = (board.get("context") or {}).get("symbols") or {}
    v = board.get("vol") or {}
    n, seen, day = 0, set(), clock.us_date(now).isoformat()
    for r in board.get("rows") or []:           # best score first
        age = quote_age(r.get("chain_ts"), now)
        if r.get("stale") or r.get("price_source") != "LIVE" or (r["family"], r["sym"]) in seen or age is None or age > MAX_QUOTE_MIN:
            continue
        seen.add((r["family"], r["sym"]))
        fam = size.get(r["group"]) or {}
        fam = {**fam, **((fam.get("by_sym") or {}).get(r["sym"]) or {})}
        state = row_state(r)
        size_now = fam.get("would") if fam.get("watch") else fam.get("size")      # one on watch only is followed as before: that is what watching is for
        aside = size_now in (None, "Stand aside")
        if state in ("passes", "smaller") and aside:
            state = "paused" if fam.get("paused") else "stand aside"
        rule, take = f"{r['family']}:{r['sym']}", state in ("passes", "smaller")
        legs = [norm_leg(lg, r["sym"]) for lg in r["legs"]]
        n += add(d, source="index", rule=rule, sym=r["sym"], name=f"{r['kind']} · {r['sym']} {r['strikes']} · {r['expiry']}", legs=r["legs"],
                 state=state, take=take, track=_follow(d, day, rule, r["sym"], leg_key(legs, r["sym"]), take),
                 entry={"max_loss": round(r["max_loss"], 2), "exp_pnl": round(r["exp_pnl"], 2)},
                 exits=index_exits(r["family"], r["sym"], r["dte"]),
                 inputs={"label": r["kind"], "score": r["score"], "spot": (spots.get(r["sym"]) or {}).get("spot"), "size": size_now, "chain_ts": r["chain_ts"], "quote_min": age,
                         "vix": v.get("vix"), "vix3m": v.get("vix3m"), "vix9d": v.get("vix9d"), "term": v.get("term"),
                         "vol_src": v.get("src"), "gates": [{k: g.get(k) for k in ("name", "ok", "value")} for g in r["gates"]]},
                 now=now) is not None
    return n


SHORT_PUTS = {"bull_put", "csp"}     # they close under their own short strike, the others under the chart's support


def log_stocks(d, out: dict, now: datetime, market: dict | None = None) -> int:
    """The suggested structure of every Take and Watch in a live Find ideas run (stocks/ideas.py verdicts), and the
    cash-secured put beside it, which has its own rule: it is never the suggested trade."""
    from trading_hub.stocks import ideas
    if not out or out.get("demo"):
        return 0
    live, n = in_session(now), 0
    since = _sessions_back(clock.us_date(now), STOCK_REPEAT_DAYS)
    for r in out.get("rows") or []:
        cards = [c for c in r.get("top") or [] if c]
        for c in cards[:1] + [x for x in cards[1:] if x.get("key") in ideas.EXTRA_ONLY]:
            n += _log_card(d, r, c, live, since, out.get("account"), now, market)
    return n


def _log_card(d, r: dict, c: dict, live: bool, since: str, account: str | None, now: datetime, market: dict | None = None) -> int:
    from trading_hub.stocks import ideas
    cs, chain = r.get("cs") or {}, r.get("chain") or {}
    verdict, why = ideas.verdict(r, c, market=market)
    if verdict not in ("Take", "Watch") or not c.get("legs"):
        return 0
    age = quote_age(chain.get("fetched_at"), now)
    fresh = live and age is not None and age <= MAX_QUOTE_MIN
    sym, rule = str(cs["ticker"]).upper(), f"stock:{c['key']}"
    nat, mp = c.get("nat") or {}, c.get("max_profit")
    short_put = c["key"] in SHORT_PUTS
    support, at = _n(cs.get("support")), _n(c.get("spot"))
    if support is not None and at is not None and support >= at:
        support = None       # already under it: a line that would close the trade on its first day is no exit line
    stop = next(lg["strike"] for lg in c["legs"] if lg["qty"] < 0) if short_put else support
    repeat = d.query("SELECT 1 FROM signal_log WHERE rule=? AND sym=? AND track=1 AND day>?", (rule, sym, since))
    return int(add(d, source="stocks", rule=rule, sym=sym, name=f"{c['name']} · {sym}", legs=c["legs"],
                   state="take" if verdict == "Take" else "watch", take=verdict == "Take", track=fresh and verdict == "Take" and not repeat,
                   entry={"max_loss": round(c["max_loss"] * MULT, 2), "max_loss_nat": nat.get("max_loss"),
                          "max_profit": None if mp is None else round(mp * MULT, 2)},
                   exits=stock_exits(c["key"], stop),
                   inputs={"label": c["name"], "spot": c.get("spot"), "chart": cs.get("state"), "chart_score": cs.get("score"), "why": why,
                           "liquidity": c.get("liquidity"), "iv_pctile": (r.get("iv") or {}).get("pctile"), "chain": chain.get("source"),
                           "chain_ts": chain.get("fetched_at"), "quote_min": age, "after_hours": not live, "account": account},
                   now=now) is not None)


def _sessions_back(day: date, n: int) -> str:
    for _ in range(n):
        day = calendar.previous_trading_day(day)
    return day.isoformat()


def log_tickets(d, tickets: list[dict], now: datetime) -> int:
    """A ticket whose strikes match no logged idea is yours, not the hub's: kept so its fill can be compared with its limit. A hedge is no idea."""
    day, n = clock.us_date(now).isoformat(), 0
    for t in tickets:
        if t.get("closing") or t.get("rolling") or hedge_ticket.is_hedge(t) or t.get("status") not in ("confirmed", "staging", "staged") or str(t["created"])[:10] != day:
            continue
        legs = [norm_leg(lg, t["symbol"]) for c in t["combos"] for lg in c["legs"]]
        if d.query("SELECT 1 FROM signal_log WHERE legkey=? AND day>=?", (leg_key(legs, t["symbol"]), _sessions_back(clock.us_date(now), FILL_LOOKBACK))):
            continue
        n += add(d, source="ticket", rule="own", sym=t["symbol"], name=f"{t['name']} (your strikes)", legs=legs, state="your ticket", take=True, track=False,
                 entry={"limit": round(sum(c["limit"] for c in t["combos"]) * MULT / _units(legs), 2)}, exits={},
                 inputs={"label": "Your own strikes", "ticket": t["id"]}, now=datetime.fromisoformat(t["created"])) is not None
    return n


def _units(legs: list[dict]) -> int:
    return math.gcd(*(abs(lg["qty"]) for lg in legs)) or 1


# ------------------------------------------------------------------ your fills
def match_fills(d, positions: dict | None, now: datetime) -> int:
    """Fills (positions cycle, account aliases) against logged structures, day by day: today's, and the last FILL_LOOKBACK
    sessions' from positions/fill_history.py, so a trade made while the hub was off is still found. A fill belongs to the
    newest idea with exactly those legs that was already on screen; every leg must be filled in the idea's ratio. Later fills
    or commissions of the same day add a new row, and the newest row counts."""
    from trading_hub.positions.flex_export import _parse_fill_time
    today, days = clock.us_date(now), {}
    first = _sessions_back(today, FILL_LOOKBACK)
    for f in [*((positions or {}).get("_fills_earlier") or []), *((positions or {}).get("fills_today") or [])]:
        t = _parse_fill_time(f.get("time"))
        if f.get("secType") not in (None, "OPT") or not f.get("strike") or t is None or not first <= clock.us_date(t).isoformat() <= today.isoformat():
            continue
        legs = days.setdefault(clock.us_date(t), {})
        cls = str(f.get("tradingClass") or f.get("underlying")).upper()
        k = (conflicts.settle_expiry(cls, str(f["expiry"])), str(f["right"])[:1], float(f["strike"]), cls)
        legs.setdefault((f.get("account"), f.get("side")), {}).setdefault(k, []).append((t, float(f["shares"]), float(f["price"]), f.get("commission")))
    return sum(_match_day(d, day, days[day], now) for day in sorted(days))


def _match_day(d, day: date, legs: dict, now: datetime) -> int:
    n, accounts = 0, sorted({a for a, _ in legs if a})
    recent = [_row(r) for r in d.query("SELECT * FROM signal_log WHERE day>=? AND day<=? ORDER BY id DESC",
                                       (_sessions_back(day, FILL_LOOKBACK), day.isoformat()))]
    opened = {(e["signal_id"], e["data"]["account"]) for e in _events(d, "fill") if e["day"] <= day.isoformat()}
    for acct in accounts:
        used: set = set()
        for s in recent:
            if s["legkey"] in used:
                continue
            got = _match(s, legs, acct, +1, datetime.fromisoformat(s["ts"]))
            if got:
                used.add(s["legkey"])
                n += _put_fill(d, s["id"], "fill", acct, got, now, day)
                opened.add((s["id"], acct))
        held = [sid for sid, a in opened if a == acct]
        for s in ([_row(r) for r in d.query(f"SELECT * FROM signal_log WHERE id IN ({','.join('?' * len(held))})", held)] if held else []):
            got = _match(s, legs, acct, -1, None)
            if got:
                n += _put_fill(d, s["id"], "close", acct, got, now, day)
    return n


def _match(s: dict, legs: dict, acct: str, sign: int, after: datetime | None) -> dict | None:
    unit, lots, cost, comm = _units(s["legs"]), set(), 0.0, 0.0
    for lg in s["legs"]:
        q = lg["qty"] // unit * sign
        rows = [x for x in legs.get((acct, "BOT" if q > 0 else "SLD"), {}).get((lg["expiry"], lg["right"], lg["strike"], lg["cls"]), [])
                if after is None or x[0] >= after]
        shares = sum(x[1] for x in rows)
        if not shares:
            return None
        lots.add(shares / abs(q))
        cost += (1 if q > 0 else -1) * sum(x[1] * x[2] for x in rows) * MULT
        comm = None if comm is None or any(x[3] is None for x in rows) else comm + sum(x[3] for x in rows)
    k = next(iter(lots))
    if len(lots) != 1 or k != int(k):
        return None
    return {"lots": int(k), "cost": round(cost, 2), "per_lot": round(cost / k, 2), "commission": None if comm is None else round(comm, 2)}


def _put_fill(d, sid: int, kind: str, acct: str, got: dict, now: datetime, day: date) -> int:
    data = {"account": acct, **got}
    last = [e for e in _events(d, kind, sid) if e["day"] == day.isoformat() and e["data"]["account"] == acct]
    if last and last[-1]["data"] == data:
        return 0
    _event(d, sid, kind, data, now, day)
    return 1


# ------------------------------------------------------------------ the daily mark
def open_tracked(d) -> list[dict]:
    return [_row(r) for r in d.query("SELECT * FROM signal_log s WHERE s.track=1 AND NOT EXISTS "
                                     "(SELECT 1 FROM signal_events e WHERE e.signal_id=s.id AND e.kind='result') ORDER BY id")]


def tws_leg(lg: dict) -> tuple:
    """(expiry, strike, right, class) as TWS lists it: an AM-settled index monthly sits under the day before it settles."""
    e = lg["expiry"]
    if lg["cls"] in conflicts.INDEX_CLASSES:
        e = calendar.previous_trading_day(_d(e)).strftime("%Y%m%d")
    return e, lg["strike"], lg["right"], lg["cls"]


def settles(s: dict) -> bool:
    """Can a closing price say what it was worth at the end? Not with legs that expire later, nor for an AM-settled monthly
    (it settles on the opening print, which the hub doesn't record)."""
    return all(lg["expiry"] == s["first_exp"] and lg["cls"] not in conflicts.INDEX_CLASSES for lg in s["legs"])


def intrinsic(s: dict, px: float | None) -> float | None:
    """US$ for one structure at its one expiry with the stock or index at `px`. None when it can't be known."""
    if px is None or not settles(s):
        return None
    return round(sum(lg["qty"] * max(px - lg["strike"] if lg["right"] == "C" else lg["strike"] - px, 0.0) for lg in s["legs"]) * MULT, 2)


def mark(d, s: dict, rows: dict, now: datetime, spot=None, term=None, rsi2=None, settled=None) -> str:
    """One paper trade against today's quotes: `rows` {tws_leg: {bid, ask, mdt}}. Writes a mark, and the result when its exit
    fires. A leg with no quote, or one that isn't live, writes why instead of a price. After expiry that settles it at
    `settled` (its last day's finished close, which it waits for) when every leg expires together, else ends it unscored:
    never at zero, never at an old price. `spot`, `term` and `rsi2` must be live readings; None is said on the mark."""
    day, last = clock.us_date(now), _d(s["first_exp"])
    legs = []
    for lg in s["legs"]:
        q = rows.get(tws_leg(lg)) or {}
        legs.append({**lg, "bid": _n(q.get("bid")), "ask": _n(q.get("ask")), "unusable": q.get("mdt") in FROZEN, "mdt": q.get("mdt")})
    mid, nat = value(legs, "mid"), value(legs, "close")
    if nat is None:
        bad = next(lg for lg in legs if lg["unusable"] or not quotes.two_sided(lg["bid"], lg["ask"]))
        name = f"the {bad['strike']:g}{bad['right']} {bad['expiry']} leg"
        why = f"TWS sent a {FROZEN[bad['mdt']]} quote for {name}, not a live one" if bad["unusable"] else f"no bid and ask for {name}"
        if day >= last:
            end = intrinsic(s, settled) if day > last else None
            if end is None and settles(s) and calendar.trading_days_between(last, day) <= SETTLE_WAIT:
                _event(d, s["id"], "mark", {"why": f"{why}; waits for the close of {last.day} {last:%b}"}, now)
                return "missing"
            if end is not None:
                e, comm = s["entry"], commissions(s["legs"]) / 2       # nothing is sold at the end, so one way only
                pnl_mid, pnl = round(end - e["mid"] - comm, 2), round(end - e["nat"] - comm, 2)
                _result(d, s, {"mid": end, "nat": end, "pnl_mid": pnl_mid, "pnl": pnl, "spot": settled, "term": None}, "settled at expiry", comm, last, now)
                return "done"
            _event(d, s["id"], "result", {"unscored": f"{why} by expiry"}, now)
            return "unscored"
        _event(d, s["id"], "mark", {"why": why}, now)
        return "missing"
    e, comm = s["entry"], commissions(legs)
    pnl_mid, pnl = round(mid - e["mid"] - comm, 2), round(nat - e["nat"] - comm, 2)
    m = {"mid": mid, "nat": nat, "pnl_mid": pnl_mid, "pnl": pnl, "spot": spot, "term": term}
    judged = round(mid - e["mid"], 2) if s["exits"].get("before_costs") else pnl_mid      # rows logged before version 5 keep their rule
    blind = unread(s["exits"], spot, term, rsi2)
    if blind:
        m["unread"] = blind
    _event(d, s["id"], "mark", m, now)
    why = exit_reason(s, pnl_mid=judged, day=day, spot=spot, term=term, rsi2=rsi2)
    if not why:
        return "open"
    _result(d, s, m, why, comm, day, now)
    return "done"


def _result(d, s: dict, m: dict, why: str, comm: float, day: date, now: datetime) -> None:
    e = s["entry"]
    base, pct = e.get("max_loss_nat"), lambda x, of: round(100 * x / of, 2) if of else None
    _event(d, s["id"], "result", {**m, "why": why, "commission": comm, "pct": pct(m["pnl"], base), "pct_mid": pct(m["pnl_mid"], e.get("max_loss")),
                                  "held": calendar.trading_days_between(date.fromisoformat(s["day"]), day)}, now)


# ------------------------------------------------------------------ reading it back
def _row(r: dict) -> dict:
    x = json.loads(r["data"])
    return {**{k: r[k] for k in ("id", "ts", "day", "source", "rule", "sym", "name", "legkey", "state")}, "take": bool(r["take"]), "track": bool(r["track"]), **x}


def _events(d, kind: str, sid: int | None = None) -> list[dict]:
    q, a = "SELECT * FROM signal_events WHERE kind=?", [kind]
    if sid is not None:
        q, a = q + " AND signal_id=?", [kind, sid]
    return [{**r, "data": json.loads(r["data"])} for r in d.query(q + " ORDER BY id", a)]


def _periods(days: list[str]) -> dict[str, int]:
    """{day: which market period it belongs to}."""
    out, n, start = {}, 0, None
    for v in sorted(set(days)):
        x = date.fromisoformat(v)
        if start is None or calendar.trading_days_between(start, x) > EPISODE_DAYS:
            n, start = n + 1, x
        out[v] = n
    return out


def episodes(days: list[str]) -> int:
    return len(set(_periods(days).values()))


def _range(done: list[dict], draws: int = 1000) -> list[float] | None:
    """95% range of the average % at the bid/ask, drawing whole market periods. None under five of them: a range from less
    would look like knowledge."""
    period = _periods([r["day"] for r in done])
    groups: dict = {}
    for r in done:
        if r["result"].get("pct") is not None:
            groups.setdefault(period[r["day"]], []).append(r["result"]["pct"])
    g = [(sum(x), len(x)) for x in groups.values()]
    if len(g) < 5:
        return None
    rng, means = random.Random(1), []
    for _ in range(draws):
        pick = rng.choices(g, k=len(g))
        means.append(sum(x for x, _ in pick) / sum(k for _, k in pick))
    means.sort()
    return [round(means[int(.025 * draws)], 2), round(means[int(.975 * draws) - 1], 2)]


def _stats(rows: list[dict]) -> dict:
    """Finished paper trades of one group. Averages are None until something has finished: no evidence is not zero."""
    done = [r for r in rows if r["result"] and r["result"].get("pnl") is not None]
    pct, pct_mid = ([r["result"][k] for r in done if r["result"].get(k) is not None] for k in ("pct", "pct_mid"))
    return {"followed": len(rows), "done": len(done), "open": sum(1 for r in rows if not r["result"]),
            "unscored": (no := sum(1 for r in rows if r["result"] and r["result"].get("pnl") is None)),
            "unscored_pct": round(100 * no / (len(done) + no)) if done or no else None, "episodes": episodes([r["day"] for r in done]),
            "avg": round(sum(r["result"]["pnl"] for r in done) / len(done), 2) if done else None,
            "avg_mid": round(sum(r["result"]["pnl_mid"] for r in done) / len(done), 2) if done else None,
            "avg_pct": round(sum(pct) / len(pct), 2) if pct else None, "avg_pct_mid": round(sum(pct_mid) / len(pct_mid), 2) if pct_mid else None,
            "range": _range(done), "win": round(100 * sum(1 for r in done if r["result"]["pnl"] > 0) / len(done)) if done else None,
            "worst": min((r["result"]["pnl"] for r in done), default=None)}


def view(d, limit: int = 400) -> dict:
    """Everything the Review > Signal log page shows. Newest first."""
    sig = [_row(r) for r in d.query("SELECT * FROM signal_log ORDER BY id DESC")]
    res = {e["signal_id"]: e["data"] for e in _events(d, "result")}
    last = {e["signal_id"]: {**e["data"], "day": e["day"]} for e in _events(d, "mark")}
    fills: dict = {}
    for kind in ("fill", "close"):
        for e in _events(d, kind):    # the newest row per account and day replaces the earlier ones
            fills.setdefault((e["signal_id"], e["data"]["account"]), {"fill": {}, "close": {}})[kind][e["day"]] = e["data"]
    taken: dict = {}
    for (i, a), v in fills.items():
        if v["fill"]:
            taken.setdefault(i, []).append(a)
    for s in sig:
        s["result"], s["mark"], s["taken"] = res.get(s["id"]), last.get(s["id"]), sorted(taken.get(s["id"], []))
    rules = []
    for rule, ver in dict.fromkeys((s["rule"], s["version"]) for s in sig if s["source"] != "ticket"):    # changed rules start over
        mine = [s for s in sig if (s["rule"], s["version"]) == (rule, ver)]
        followed = [s for s in mine if s["track"]]
        yes, no = _stats([s for s in followed if s["take"]]), _stats([s for s in followed if not s["take"]])
        rules.append({"rule": rule, "version": ver, "current": ver == VERSION, "source": mine[0]["source"], "label": mine[0]["inputs"].get("label") or rule, "sym": rule.split(":")[1] if mine[0]["source"] == "index" else None,
                      "sample": SAMPLE[mine[0]["source"]], "logged": len(mine), "followed": len(followed), "taken": sum(1 for s in mine if s["taken"]), "yes": yes, "no": no,
                      "judge": "no forward evidence yet" if not yes["done"] else "too few to judge" if yes["done"] < MIN_N or yes["episodes"] < MIN_EPISODES else "enough to read"})
    rules.sort(key=lambda r: (-r["yes"]["done"], -r["logged"], r["rule"]))
    by = {s["id"]: s for s in sig}
    trades = [_trade(by[i], a, v) for (i, a), v in fills.items() if v["fill"] and i in by]
    trades.sort(key=lambda t: (t["day"], t["id"]), reverse=True)
    slip = [t["vs_mid"] for t in trades if t["vs_mid"] is not None]
    cross = [t["vs_nat"] for t in trades if t["vs_nat"] is not None]
    keep = ("id", "ts", "day", "source", "rule", "sym", "name", "state", "take", "track", "entry", "exits", "inputs", "result", "mark", "taken", "legs", "first_exp")
    return {"status": "ok" if sig else "missing", "why": None if sig else "Nothing logged yet. Ideas are logged when they appear on live quotes in "
            "market hours; nothing from before today is added.", "since": sig[-1]["day"] if sig else None, "n": len(sig),
            "n_followed": sum(1 for s in sig if s["track"]), "n_open": sum(1 for s in sig if s["track"] and not s["result"]),
            "rules": rules, "signals": [{k: s[k] for k in keep} for s in sig[:limit]], "trades": trades,
            "slip": {"n": len(slip), "vs_mid": round(sum(slip) / len(slip), 2) if slip else None,
                     "vs_nat": round(sum(cross) / len(cross), 2) if cross else None},
            "min_n": MIN_N, "min_periods": MIN_EPISODES, "lookback": FILL_LOOKBACK, "sample": SAMPLE, "chain": verify(d), "version": VERSION}


def _trade(s: dict, acct: str, v: dict) -> dict:
    """Your side of an idea, per structure. + means you paid that much more (or took in less) than the reference price."""
    f, c = list(v["fill"].values()), list(v["close"].values())
    lots, out = sum(x["lots"] for x in f), sum(x["lots"] for x in c)
    per = sum(x["cost"] for x in f) / lots
    unit, day = _units(s["legs"]), min(v["fill"])
    same = day == s["day"]        # a fill on a later day is a different market: its gap to the logged price isn't slippage
    e = s["entry"]
    ref = {k: None if e.get(k) is None or not same else round(per - e[k] / unit, 2) for k in ("mid", "nat")}
    lim = None if e.get("limit") is None else round(per - e["limit"], 2)
    comms = [x["commission"] for x in f + c]
    done = out == lots
    return {"id": s["id"], "name": s["name"], "source": s["source"], "account": acct, "day": day, "signal_day": s["day"], "state": s["state"], "lots": lots, "closed": out,
            "fill": round(per, 2), "mid": None if e.get("mid") is None else e["mid"] / unit, "nat": None if e.get("nat") is None else e["nat"] / unit,
            "limit": e.get("limit"), "vs_mid": ref["mid"], "vs_nat": ref["nat"], "vs_limit": lim, "commission": None if None in comms else round(sum(comms), 2),
            "pnl": round(-(sum(x["cost"] for x in f) + sum(x["cost"] for x in c)) - sum(comms), 2) if done and None not in comms else None,
            "paper": (s["result"] or {}).get("pnl"), "paper_units": unit}
