"""Glue for api/story.py: the trades of ONE's report beside the hub's prices, closes and kept marks. A trade that can't be split says why."""
from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from datetime import datetime, timedelta

from trading_hub.core import calendar, clock
from trading_hub.positions import structures
from trading_hub.positions.service import config
from trading_hub.review import journal as JR
from trading_hub.review import one_report as one
from trading_hub.review import service as RS
from trading_hub.review.trades import classify, fix_name
from trading_hub.risk import inputs
from trading_hub.risk import model as M  # noqa: N812

from . import demo as DM
from . import extremes, kept, marks, replay
from .events import MULT, Contract, Fill, fills_of, held, legs_json, steps
from .split import PARTS, learn, split

log = logging.getLogger(__name__)
INDEXES = ("SPX", "RUT", "NDX", "XSP")
SINCE_MAX = timedelta(days=6)       # a kept reading older than this is not "the last close"
OFF_USD = 5.0                       # our total and ONE's further apart than this is said on the page
_LOCK = threading.Lock()


class Source:
    """Everything a story is made from, read once. `key` changes when any of it does."""

    def __init__(self, st, demo: bool = False):
        self.demo = demo
        if demo:
            self.now, self.path, self.tz, self.settings = DM.NOW, DM.path(), DM.TZ, RS.DM.SETTINGS
            self.book, self.closes_of, self.kept, self.paths = DM.book(), DM.closes, DM.kept(), {}
            self.seen, self.prices_at = {}, DM.NOW.isoformat()
        else:
            from trading_hub.review import store as review_store
            db = review_store.from_state(st)
            data = inputs.current(st) or {}
            self.now = datetime.fromisoformat(data["as_of"]) if data.get("demo") and data.get("as_of") else clock.now_et()
            self.demo = bool(data.get("demo"))      # the hub's demo book: marked as one, and never mixed with his real report
            self.prices_at = data.get("as_of")
            self.settings, self.path, self.tz = st.settings, one.report_path(st.settings), config(st.settings)["flex_timezone"]
            self.book, self.kept = data.get("trades") or [], marks.load(db)
            self.seen = extremes.load(db)
            self.paths = {}
            for r in db.query("SELECT date, trade_key, pnl FROM trade_pnl WHERE pnl IS NOT NULL"):
                self.paths.setdefault(JR.mark_key(r["trade_key"]), {})[r["date"]] = r["pnl"]
            self.closes_of = _live_closes(st, db)
        self._closes: dict[str, dict] = {}
        self.open = {JR.mark_key(t.get("one_key") or str(t["id"])): t for t in self.book}
        self.report = one.read(self.path)[0] if self.path and (demo or not self.demo) else []

    def closes(self, sym: str) -> dict[str, float]:
        if sym not in self._closes:
            self._closes[sym] = self.closes_of(sym)
        return self._closes[sym]


def _live_closes(st, db) -> Callable[[str], dict]:
    from trading_hub.index.service import store_of
    from trading_hub.stocks import exits
    from trading_hub.stocks import service as SV  # noqa: N812
    from trading_hub.stocks import trade_stand as TS  # noqa: N812
    series, scan, S = RS.series_from(db), (st.extras.get("stocks") or {}).get("scan"), SV.settings_for(st.settings)

    def read(sym: str) -> dict[str, float]:
        if sym in INDEXES:
            return {str(d)[:10]: float(v) for d, v in series(sym).items() if v == v}
        try:
            df = exits.bars_for(TS.norm(sym), None if (scan or {}).get("demo") else scan, S, store_of(st))
        except Exception:  # noqa: BLE001 - no bars: the page says there is no price for that day
            log.warning("story: no daily bars for %s", sym, exc_info=True)
            return {}
        return {} if df is None else {str(d)[:10]: float(v) for d, v in df["Close"].items() if v == v}
    return read


def _shape(q: dict[Contract, float]) -> str:
    """What a stock trade is, from the legs it began with."""
    try:
        return (structures.detect_structures(structures.rows_from_legs([{**x, "secType": "OPT"} for x in legs_json(q)])) or ["Other"])[0]
    except (KeyError, TypeError, ValueError):
        return "Other"


class Trade:
    """One trade ready to tell: its fills, its prices and its volatilities."""

    def __init__(self, src: Source, key: str, row: dict | None, live: dict | None):
        self.src, self.key, self.live = src, key, live
        self.ticker = (live or {}).get("underlying") or row["underlying"]
        self.name = (live or {}).get("name") or fix_name(row["name"], (src.settings.get("review") or {}).get("name_fixes")) or key
        group = row["account"] if row else ""
        self.account = (live or {}).get("account") or JR.account_alias(src.settings, group) or JR.mark_key(group)
        self.fills = fills_of(row, src.tz) if row else []
        self.partial = False
        if live and not self.fills:                 # ONE's report doesn't have it: the legs that are on, from the day it was opened
            self.partial, self.fills = True, _from_legs(live)
        self.is_open = bool(held(self.fills, src.now)) and (row is None or row["status"] == "Open")
        self.one_pnl = row.get("pnl") if row and not self.is_open else None
        self.marks = {marks.contract_of(x, self.ticker): (x.get("mark") or {}).get("mid") for x in (live or {}).get("legs") or []}
        self.spot = (live or {}).get("spot")
        strat = (live or {}).get("strategy") or classify(group, self.name)
        first = steps(self.fills, src.now)[:1] if self.fills else []
        self.strategy = strat if strat != "Other" or self.ticker in INDEXES or not first else _shape(first[0]["on"])
        self.closes = src.closes(self.ticker)
        self.kept = src.kept.get(key) or []
        self._vols = None

    @property
    def vols(self):
        if self._vols is None:
            self._vols = learn(self.fills, self.closes, self.src.now, live=self.spot, marks=self.marks, kept=self.kept)
        return self._vols

    def end(self) -> datetime:
        if self.is_open:
            return self.src.now
        return max([f.at for f in self.fills] + [f.c.ends for f in self.fills if f.c in held(self.fills)])

    def last_close(self) -> dict | None:
        """The reading kept at the end of the session before this one."""
        now = self.src.now
        today = clock.us_date(now)
        start = calendar.session_open(today)
        session = today if start and now >= start else calendar.previous_trading_day(today)
        old = [m for m in self.kept if m["date"] < session.isoformat() and now - m["at"] < SINCE_MAX]
        return old[-1] if old else None

    def why(self, since: str = "entry") -> dict:
        """The split, from the first fill or from the last close."""
        if not self.fills:
            return {"ok": False, "why": "ONE's report has no fills for it"}
        if self.is_open and not self.live:
            return {"ok": False, "why": "not priced yet: connect TWS and refresh"}
        base = None
        if since == "close":
            if (base := self.last_close()) is None:
                return {"ok": False, "why": "the hub keeps each trade's prices from the session it was updated in: this starts with the next close"}
        out = split(self.fills, self.closes, self.src.now, live=self.spot, marks=self.marks, vols=self.vols, since=base)
        if out["ok"] and self.partial and since == "entry":
            real = self.live.get("one_pnl") or 0.0          # what ONE booked already, with no fills to split: commissions, or closed legs
            to = "costs" if real < 0 and not self.live.get("closed_legs") else "other"
            out = {**out, to: out[to] + real, "pnl": out["pnl"] + real}
        if base:
            out["from"] = base["date"]
        return out

    def head(self) -> dict:
        return {"key": self.key, "id": (self.live or {}).get("id"), "name": self.name, "ticker": self.ticker, "account": self.account, "strategy": self.strategy, "open": self.is_open,
                "from": clock.us_date(self.fills[0].at).isoformat() if self.fills else None, "to": None if self.is_open or not self.fills else clock.us_date(self.end()).isoformat(),
                "expiries": sorted({f.c.expiry for f in self.fills}), "steps": len(steps(self.fills, self.src.now))}


def _from_legs(t: dict) -> list[Fill]:
    if not t.get("opened") or any(x.get("open_price") is None for x in t["legs"]):
        return []
    at = clock.now_et(datetime.fromisoformat(t["opened"]))
    return [Fill(at, marks.contract_of(x, t["underlying"]), float(x["qty"]), float(x["open_price"])) for x in t["legs"]]


def trades(src: Source) -> list[Trade]:
    """Every trade of the report, and any open one the report doesn't have. One odd trade never hides the others."""
    out, seen = [], set()
    for r in src.report:
        key = JR.mark_key(f"{r['account']}#{r['trade_id']}")
        if key in seen:
            continue
        seen.add(key)
        try:
            out.append(Trade(src, key, r, src.open.get(key)))
        except Exception:  # noqa: BLE001
            log.warning("story: %s left out", key, exc_info=True)
    out += [Trade(src, k, None, t) for k, t in src.open.items() if k not in seen and t.get("legs")]
    return [t for t in out if t.fills or t.live]


def _stamp(st, demo: bool) -> tuple:
    if demo:
        return ("demo",)
    path, data = one.report_path(st.settings), inputs.current(st) or {}
    return (path, path and os.path.getmtime(path), data.get("as_of"), len(data.get("trades") or []), clock.us_date().isoformat())


def _all(st, demo: bool) -> tuple[Source, list[Trade], dict]:
    """The trades, kept until ONE's report or the hub's prices change; callers arriving together share the one reading."""
    box, stamp = st.extras.setdefault("story", {}), _stamp(st, demo)
    with _LOCK:
        hit = box.get(demo)
        if not hit or hit[0] != stamp:
            src = Source(st, demo)
            hit = box[demo] = (stamp, src, trades(src), {})
        return hit[1], hit[2], hit[3]


def _meta(src: Source) -> dict:
    return {"demo": src.demo, "as_of": src.now.isoformat(timespec="seconds"), "prices_at": src.prices_at, "file": os.path.basename(src.path) if src.path else None, "model": True}


def overview(st, since: str = "entry", demo: bool = False) -> dict:
    """Every trade with its split: what the lists and the totals of the page are made of."""
    src, all_, memo = _all(st, demo)
    if not all_:
        return {**_meta(src), "status": "missing", "why": "No ONE report in the export folders, and no open trade is priced yet.", "trades": []}
    with _LOCK:
        if since not in memo:
            memo[since] = []
            for t in all_:
                if since == "close" and not t.is_open:
                    continue
                w = t.why(since)
                row = {**t.head(), "ok": w["ok"], "why": w.get("why"), "pnl": w.get("pnl") if w["ok"] else t.one_pnl, "since": w.get("from"), **{k: w.get(k) for k in PARTS}}
                memo[since].append(row)
            memo[since].sort(key=lambda r: (r["open"], r["to"] or r["from"] or ""), reverse=True)     # open ones, then the newest closed
    return {**_meta(src), "status": "ok", "since": since, "trades": memo[since]}


def closing(st, demo: bool = False) -> dict:
    """I10: how much of its best result each closed trade kept, and what holding on would have made."""
    src, all_, memo = _all(st, demo)
    if not all_:
        return {**_meta(src), "status": "missing", "why": "No ONE report in the export folders, and no open trade is priced yet.", "trades": []}
    with _LOCK:
        if "kept" not in memo:
            memo["kept"] = kept.rows(all_, src.now)
    return {**_meta(src), "status": "ok", "trades": memo["kept"]}


def open_ones(st, demo: bool = False) -> dict:
    """Every open trade's story in one answer, without the daily risk graphs: for the phone copy."""
    data = {} if demo else inputs.current(st) or {}
    if not demo and not data.get("trades"):
        return {"status": "missing", "why": "no open trade is priced yet: connect TWS and refresh", "trades": {}}
    src, all_, memo = _all(st, demo)
    with _LOCK:
        if "open" not in memo:
            memo["open"] = {}
            for t in all_:
                if not t.is_open or not t.live:
                    continue
                try:
                    s = _tell(src, t)
                except Exception:  # noqa: BLE001 - one odd trade never hides the others
                    log.warning("story: %s left out of the open ones", t.key, exc_info=True)
                    continue
                days = (s.get("replay") or {}).get("days") or []
                memo["open"][str(t.live["id"])] = {**{k: s.get(k) for k in ("why_none", "partial", "pnl", "split", "today", "off", "kept_days", "from", "range")},
                                                   "steps": s.get("steps") if s["status"] == "ok" else [], "days": [[d["d"], d["s"], d["pnl"], d["src"]] for d in days]}
    # the reading's own time, not this moment's: the phone says how old it is
    return {**_meta(src), "as_of": src.now.isoformat(timespec="seconds") if demo else data.get("as_of"), "demo": demo or bool(data.get("demo")), "status": "ok", "trades": memo["open"]}


def story(st, key: str | None = None, tid: str | None = None, demo: bool = False) -> dict | None:
    """One trade told from its first fill: its steps, its days and why it made or lost money."""
    src, all_, _memo = _all(st, demo)
    t = next((x for x in all_ if (key and x.key == key) or (tid and str((x.live or {}).get("id")) == tid)), None)
    return None if t is None else _tell(src, t)


def _tell(src: Source, t: Trade) -> dict:
    head = {**_meta(src), "status": "ok", **t.head(), "partial": t.partial}
    if not t.fills:
        return {**head, "status": "missing", "why_none": "ONE's report has no fills for this trade yet: export it again."}
    st_, w = steps(t.fills, src.now), t.why()
    final = None
    if t.is_open and t.live:
        p = M.prep(t.live, src.now)
        final = p.get("pnl_now") if p.get("priced") else w.get("pnl")
    elif not t.is_open:
        final = t.one_pnl if t.one_pnl is not None else w.get("pnl")
    kept = src.paths.get(t.key) or {}
    days = replay.frames(t.fills, t.closes, t.vols, src.now, t.end(), live=t.spot if t.is_open else None, final=final, kept=kept, step_days={s["date"] for s in st_})
    off = w["pnl"] - final if w["ok"] and final is not None and abs(w["pnl"] - final) > OFF_USD else None
    return {**head, "pnl": final, "split": w, "today": t.why("close") if t.is_open else None, "off": off, "replay": days, "kept_days": len(kept),
            "range": extremes.view((days or {}).get("days") or [], src.seen.get(t.key) or [], final, src.now, clock.us_date(t.fills[0].at).isoformat(),
                                   bool(t.live) and all((x.get("mark") or {}).get("mid") is not None and (x["mark"].get("quote") or "live") == "live" and x["mark"].get("src") in (None, M.MID_SRC) for x in t.live.get("legs") or [])) if t.is_open else None,
            "steps": [{"kind": s["kind"], "title": s["title"], "date": s["date"], "at": s["at"].isoformat(), "on": legs_json(s["on"]), "off": legs_json(s["off"]), "after": legs_json(s["after"]),
                       "cash": s["cash"], "comm": s["comm"], "early": s["kind"] != "expire" and (e := calendar.session_close(clock.us_date(s["at"]))) is not None and e - s["at"] > timedelta(minutes=90)} for s in st_],
            "margin": (t.live or {}).get("margin"), "mult": MULT}
