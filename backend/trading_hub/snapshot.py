"""One decision snapshot (11 Dec 2026, "make every tab agree"): every tab reads the same objects.

Before this, each route worked out its own VIX/VIX3M (chain, CBOE close, readiness frame), its own size and its own
pick, at the moment the page happened to ask. The header, Session, Index Trades and the Rule cards could show four
term structures, three sizes and three different trades in the same minute.

Here one snapshot is built per set of inputs (`key`): the index chain, the FLY chains, the market refresh, the
positions / risk cycle, the freshness states, the session phase and the settings. It holds:
- `vol`: THE VIX / VIX3M / VIX9D reading (index.board.vol_now), with its source (live / close) and as-of;
- `readiness`: Market D3 with that reading;
- `gates`: the backtest VIX/VIX3M and VIX9D/VIX gates (index.board), and `families`: one size per structure family;
- per account (memoized): the Index board, the Session checks, one card per strategy and the day's verdict.

The header strip, Market readiness, Index Trades and Rule cards, Session Check and Enter and the Brief all read it.
A snapshot never changes once built; a new one gets a new `id`, and the page reloads every panel together when the
id moves (/api/shell carries it). Read-only: nothing here can reach an order path.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from datetime import datetime
from typing import Any

from trading_hub.core import clock

log = logging.getLogger(__name__)

# The freshness rows that feed a decision. Their state (and last good fetch for the polled-by-refresh ones) is in the key.
SOURCES = ("index_chain", "cboe", "yahoo", "forexfactory", "tradingview_cal", "fed_fomc", "ibkr_positions", "risk_marks",
           "ibkr_risk", "one_report", "breadth")
WATCH_OK = ("index_chain", "cboe", "yahoo", "forexfactory", "tradingview_cal", "fed_fomc", "breadth")
FLY = ("fly", "put_bwb", "put_cal", "call_cal")

_LOCK = threading.RLock()          # one build at a time; readers of a finished snapshot never wait on it
_CUR: Snapshot | None = None
_BUILDING: dict = {"key": None}
_BG = threading.Lock()             # at most one background build
BACKGROUND = True                  # tests switch the /api/shell background build off
_SEEN: dict[str, float] = {}       # account -> when a page last asked for it (monotonic)
SEEN_S = 6 * 3600


class Snapshot:
    def __init__(self, key: tuple, now: datetime):
        self.key = key
        self.id = hashlib.sha1(repr(key).encode()).hexdigest()[:10]
        self.built = now.isoformat(timespec="seconds")
        self.vol: dict = {}
        self.readiness: dict = {}
        self.gates: dict = {}
        self.switch: dict = {}           # risk/switch: calm, caution, turned or back (C37)
        self.marks: dict = {}            # {strategy: what the market says against a new one}
        self.families: list[dict] = []   # what the screens show: paused families are left out
        self.paused: list[dict] = []     # the paused ones, for the warning on Stage
        self._acct: dict[str, dict] = {}
        self._lock = threading.RLock()

    def meta(self) -> dict:
        v = self.vol or {}
        return {"id": self.id, "built": self.built, "vol": {k: v.get(k) for k in ("term", "front", "vix", "vix3m", "vix9d", "src", "asof", "said")}}


# ------------------------------------------------------------------ the key
def _meta(store, k: str) -> str | None:
    try:
        return store.get_meta(k)
    except Exception:  # noqa: BLE001
        return None


def positions_fingerprint(res: dict | None) -> tuple | None:
    """Stable content fingerprint of a positions cycle so unchanged 30 s polls do not rebuild the snapshot."""
    if not isinstance(res, dict):
        return None
    legs = tuple(sorted(
        (str(lg.get("account") or ""), str(lg.get("symbol") or ""), str(lg.get("secType") or lg.get("sec_type") or ""),
         str(lg.get("expiry") or ""), float(lg.get("strike") or 0), str(lg.get("right") or ""),
         float(lg.get("qty") if lg.get("qty") is not None else (lg.get("position") or 0)))
        for lg in (res.get("legs") or []) if isinstance(lg, dict)
    ))
    one = res.get("one")
    one_fp = (one.get("file"), one.get("source_mtime")) if isinstance(one, dict) else (None, res.get("one_error"))
    return (legs, one_fp, len(res.get("fills_today") or ()))


def quotes_old(store, now: datetime) -> tuple:
    """Which saved quotes have passed the age limit (clock.quote_age): SPX, RUT, then each FLY chain. In the key, so the cards
    stop rating old quotes when they turn old, not at the next fetch. SPX and RUT can be fetched apart, so each has its own."""
    from trading_hub.index import a14
    try:
        idx = a14.saved_ts(store)
    except Exception:  # noqa: BLE001 - unreadable: no quotes
        idx = {}
    ts = [idx.get("SPX"), idx.get("RUT"), *(_meta(store, f"fly_chain_ts:{s}:{a}") for s in FLY for a in ("MGN", "SMSF"))]
    return tuple(clock.quote_age(t, now)["stale"] for t in ts)


def key(st, now: datetime | None = None) -> tuple:
    """Cheap: what the decision depends on. A new value = a new snapshot."""
    from trading_hub.index import a14
    from trading_hub.index import service as S
    now = clock.now_et(now)
    store = S.store_of(st)
    chain_ts = _meta(store, a14.TS_KEY)
    if chain_ts is None:  # an older chain saved before the ts key existed: read it once
        chain_ts = ((a14.load_chain(store) or {}).get("ts")) or ""
    fly = tuple(_meta(store, f"fly_chain_ts:{s}:{a}") or "" for s in FLY for a in ("MGN", "SMSF"))
    try:
        fresh = {f["source"]: f for f in st.fresh.all(now)}
    except Exception:  # noqa: BLE001
        fresh = {}
    fr = tuple((s, (fresh.get(s) or {}).get("state"), (fresh.get(s) or {}).get("last_ok") if s in WATCH_OK else None)
               for s in SOURCES)
    tws = getattr(getattr(st, "tws", None), "status", None)
    try:
        cfg = hashlib.sha1(json.dumps(st.settings, sort_keys=True, default=str).encode()).hexdigest()[:8]
    except Exception:  # noqa: BLE001
        cfg = str(id(st.settings))
    return (clock.us_date(now).isoformat(), clock.session_phase(now), chain_ts, fly,
            _meta(store, "market_refreshed"), _meta(store, "cboe_refreshed"), fr,
            bool(getattr(tws, "connected", False)), positions_fingerprint(st.extras.get("positions")), id(st.extras.get("risk")),
            st.extras.get("positions_gen", 0), st.extras.get("risk_gen", 0), cfg,
            id(st.con), quotes_old(store, now))


# ------------------------------------------------------------------ build
def _build(st, k: tuple, now: datetime) -> Snapshot:
    from trading_hub.index import a14, board
    from trading_hub.index import service as S
    snap = Snapshot(k, now)
    store = S.store_of(st)
    blob = a14.load_chain(store)
    V = board.vol_now(store, blob, now)
    snap.vol = V
    with board.pinned(V):
        return _fill(st, snap, store, blob, V, now)


def _fill(st, snap: Snapshot, store, blob, V: dict, now: datetime) -> Snapshot:
    """Readiness, gates and family sizes, all on the one reading V (board.vol_now is pinned to it meanwhile)."""
    from trading_hub.api.market import _behind, _run
    from trading_hub.index import board
    from trading_hub.market import econ
    from trading_hub.market import vix_readiness as vr
    from trading_hub.risk import inputs, switch
    from trading_hub.session import check as C

    def readiness():
        ev, feed = econ.big_events(store, now)
        return vr.readiness_now(store, now, events=ev, events_feed=feed, live=V)
    try:
        rd = _run(readiness)
    except Exception as e:  # noqa: BLE001 - shown as missing, never as a size
        rd = {"missing": True, "error": f"{type(e).__name__}: {e}"}
    if isinstance(rd, dict) and isinstance(rd.get("asof"), dict):
        rd["asof"] = {**rd["asof"], "behind": _behind({"closes": rd["asof"].get("closes"),
                                                        "vol": None if rd["asof"].get("vol_live") else rd["asof"].get("vol")})}
    snap.readiness = rd
    ts = board._ts_gate(store, blob, "a14", V)
    soft = board._ts_gate(store, blob, "f49", V)
    front = next((g for g in board._a14_vol_gates(store, blob, V) if g["name"] == "VIX9D/VIX"), None)
    scare = board.scare_gate(store, V)
    snap.gates = {"ts": ts, "soft": soft, "front": front, "scare": scare}
    ok_rd = rd if isinstance(rd, dict) and not rd.get("missing") else None
    fams = C.families(ok_rd, ts, soft, front, C.paused(st.settings), C.watched(st.settings))
    # said beside a family's size, never part of it (C37: F49's scare rule, A14 under the 50-day average, the fly at its own exit line)
    snap.switch = switch.read(store, V, now, (inputs.current(st) or {}).get("spx"))
    snap.marks = switch.marks(snap.switch, V, scare)
    fams = [{**f, "warn": m["text"], "warn_tone": m["tone"]} if (m := switch.said(snap.marks.get(f["family"]))) else f for f in fams]
    snap.families = [f for f in fams if not f.get("paused")]
    snap.paused = [f for f in fams if f.get("paused")]
    return snap


def get(st, now: datetime | None = None) -> Snapshot:
    """The snapshot for the current inputs, building it if they changed (one build at a time; others wait for it)."""
    global _CUR
    now = clock.now_et(now)
    k = key(st, now)
    cur = _CUR
    if cur is not None and cur.key == k:
        return cur
    with _LOCK:
        cur = _CUR
        if cur is not None and cur.key == k:
            return cur
        _BUILDING["key"] = k
        try:
            snap = _build(st, k, now)
        finally:
            _BUILDING["key"] = None
        _CUR = snap
    from trading_hub.core import respcache
    respcache.bump()   # answers kept from the old snapshot are out of date
    log.info("decision snapshot %s built (VIX/VIX3M %s %s)", snap.id, _r(snap.vol.get("term")), snap.vol.get("src"))
    return snap


def _r(x):
    return None if x is None else round(float(x), 3)


def current() -> Snapshot | None:
    """The last snapshot built, whether or not its inputs have moved since. Builds nothing."""
    return _CUR


def peek(st, now: datetime | None = None) -> dict | None:
    """For /api/shell (every 30 s): the current snapshot's id, starting a background build when the inputs changed.
    Never blocks the shell: until the new one is ready the old id is returned."""
    cur = _CUR
    try:
        k = key(st, now)
    except Exception:  # noqa: BLE001
        return cur.meta() if cur else None
    if BACKGROUND and (cur is None or cur.key != k) and _BUILDING["key"] is None and _BG.acquire(blocking=False):
        threading.Thread(target=_bg, args=(st,), daemon=True, name="decision-snapshot").start()
    return cur.meta() if cur else None


def _bg(st) -> None:
    try:
        snap = get(st)
        for a in _warm(st):        # each account's board takes seconds: done here, not on the first click
            for_account(st, None if a == "All" else a, snap=snap, seen=False)
    except Exception:  # noqa: BLE001 - the next request builds it and shows the error
        log.exception("background decision snapshot failed")
    finally:
        _BG.release()


def _warm(st) -> list[str]:
    """The accounts to build ahead: the default one first, then those a page asked for in the last hours."""
    names = {str(a) for a in ((st.settings or {}).get("accounts") or {})} | {"All"}
    first = str((st.settings or {}).get("default_account") or "MGN")
    t = time.monotonic()
    seen = [a for a, at in sorted(_SEEN.items(), key=lambda x: -x[1]) if a in names and t - at < SEEN_S and a != first]
    return [first, *seen]


def reset() -> None:
    """Tests and a state reset: forget the snapshot."""
    global _CUR
    got = _BG.acquire(timeout=60)
    try:
        with _LOCK:
            _CUR = None
            _SEEN.clear()
    finally:
        if got:
            _BG.release()


# ------------------------------------------------------------------ per account: board, checks, cards, verdict
def _akey(account: str | None) -> str:
    a = (account or "").strip()
    return "All" if not a or a.upper() == "ALL" else a


def for_account(st, account: str | None, now: datetime | None = None, snap: Snapshot | None = None, seen: bool = True) -> dict:
    """{board, check, cards, verdict} for one account picker value, computed once per snapshot. ``seen``: a page asked
    (not the background build), so this account is built ahead next time."""
    from trading_hub.index import board
    from trading_hub.session import check as C
    from trading_hub.session import service as SV
    snap = snap or get(st, now)
    a = _akey(account)
    if seen:
        _SEEN[a] = time.monotonic()
    hit = snap._acct.get(a)
    if hit is not None:
        return hit
    with snap._lock:
        hit = snap._acct.get(a)
        if hit is not None:
            return hit
        t = clock.now_et(now)
        chk = SV.check_core(a, snap, t)
        try:
            with board.pinned(snap.vol):
                b = board.build(st, None if a == "All" else a, now=t, V=snap.vol)
        except Exception as e:  # noqa: BLE001 - the board says why; the checks still stand
            log.exception("board build failed")
            b = {"status": "missing", "why": f"{type(e).__name__}: {e}", "rows": []}
        fams = SV.with_engine(snap.families, b.get("verdicts"))   # 13 Dec (sync audit #1): FLY's yes/no on each family
        chk = {**chk, "families": fams}
        cards = SV.cards_for(b, chk["verdict"], fams, snap.readiness, C.paused(st.settings))
        final = SV.final_verdict(chk["verdict"], cards, chk["window"]["open"])
        if b.get("context") is not None:
            b["context"]["families"] = fams
        gn = gate_summary(snap, fams)
        b["gates_now"] = gn
        out = {"board": b, "check": chk, "cards": cards, "verdict": final, "snapshot": snap.meta(), "families": fams,
               "gates_now": gn}
        snap._acct[a] = out
        return out


def family_gate(family: str, gates: dict | None) -> str:
    """pass | one_size_down | blocked | missing: the VIX/VIX3M gate (A14 + calendars 0.90; F49, put BWB, fly amber
    0.90-1.00, blocked at 1.00) and, for A14, VIX9D/VIX under 0.96. Missing is never a pass."""
    gs = gates or {}
    g = gs.get("ts") if family in ("a14", "cal") else gs.get("soft")
    if not g or g.get("ok") is None:
        return "missing"
    if g.get("ok") is False:
        return "blocked"
    if family == "a14":
        f = gs.get("front")
        if not f or f.get("ok") is None:
            return "missing"
        if f.get("ok") is False:
            return "blocked"
    return "one_size_down" if g.get("step") else "pass"


def gate_summary(snap: Snapshot, fams: list[dict] | None = None) -> dict:
    """13 Dec (sync audit #6/#7): the snapshot's ratios, limits and per-family gate states in one block, so Index and
    Market show them instead of computing their own (Index said 0.94 'gate fails', Market used 0.90/1.0 for VIX9D/VIX)."""
    from trading_hub.index import board as B
    v = snap.vol or {}
    gs = snap.gates or {}

    def g(x):
        return None if not isinstance(x, dict) else {k: x.get(k) for k in ("name", "ok", "warn", "step", "value", "rule", "flips", "src", "text", "clears") if k in x or k not in ("text", "clears")}
    return {"snapshot_id": snap.id, "term": v.get("term"), "front": v.get("front"), "vix": v.get("vix"), "vix3m": v.get("vix3m"),
            "vix9d": v.get("vix9d"), "src": v.get("src"), "asof": v.get("asof"), "said": v.get("said"),
            "limits": {"term": B.TS_MAX, "term_hard": B.TS_HARD, "front": B.FRONT_MAX},
            "ts": g(gs.get("ts")), "soft": g(gs.get("soft")), "front_gate": g(gs.get("front")), "scare": g(gs.get("scare")),
            "families": [{"family": f.get("family"), "label": f.get("label"), "gate": "watch" if f.get("watch") else family_gate(f.get("family"), gs),
                          "size": f.get("size"), "state": f.get("state"), "why": f.get("why"), "flips": f.get("flips"), "warn": f.get("warn"), "warn_tone": f.get("warn_tone"),
                          "engine": f.get("engine")} for f in (fams if fams is not None else snap.families) or []]}


def bump_input(st, name: str) -> None:
    """A new positions / risk cycle: a counter in the key (id() alone can repeat once the old dict is freed)."""
    st.extras[f"{name}_gen"] = int(st.extras.get(f"{name}_gen", 0)) + 1


def public(snap: Snapshot) -> dict[str, Any]:
    return snap.meta()


ENTRY_FAMILY = {"a14": "a14", "f49": "f49", "fly": "fly", "put_bwb": "put_bwb", "put_cal": "cal", "call_cal": "cal", "cal": "cal"}


def _check(snap: Snapshot, account: str | None) -> dict:
    from trading_hub.session import service as SV
    a = _akey(account)
    done = getattr(snap, "_acct", {}).get(a)      # the page that shows Send has usually built it already
    return done["check"] if done else SV.check_core(a, snap, clock.now_et())


def _limits_warning(snap: Snapshot, account: str | None) -> dict | None:
    """A new stock trade: only the account's own limits speak against it. The VIX gates were tested on the index
    structures, not on stocks, and stay out of it."""
    c = next((c for c in _check(snap, account)["checks"] if c["id"] == "limits"), None)
    if c is None or c["state"] not in ("fail", "missing"):
        return None
    why = str(c.get("sub") or c.get("value") or "").rstrip(".")
    return {"level": "stand_aside", "text": f"No room under this account's limits: {why}."} if c["state"] == "fail" else {
        "level": "unknown", "text": f"This account's limits could not be checked: {why}."}


def _stock_warning(st, snap: Snapshot, account: str | None, strategy: str | None) -> dict | None:
    """The account's limits first, then what the market's trend says against this structure (C37), then the ZEBRAs and call spreads
    already open: they are one bet."""
    from trading_hub.risk import inputs, switch
    from trading_hub.risk.limits import navs_usd
    room, said = _limits_warning(snap, account), switch.said((getattr(snap, "marks", None) or {}).get(str(strategy)))
    words = [said["text"]] if said else []
    if strategy in switch.LONG_CALLS and account and account != "All":
        data = inputs.current(st) or {}
        b = switch.bets(data.get("trades") or [], navs_usd(data.get("margins"))).get(account) or {}
        if (b.get("pct") or 0) > switch.BET_MAX:
            words.append(f"{account}'s {b['n']} open ZEBRAs and call spreads already risk {b['pct']:.1f}% of it, over {switch.BET_MAX:g}%: they fall on the same day (judgement).")
    if room and room["level"] == "stand_aside" or not words:
        return room
    return {"level": "stand_aside" if said and said["tone"] == "r" else "caution", "text": " ".join(words) + (f" {room['text']}" if room else "")}


def _day_warning(snap: Snapshot, account: str | None) -> dict | None:
    """The top bar's "Manage only · no new entries" (data, connection, the account's limits) as an entry warning."""
    v = _check(snap, account)["verdict"]
    if v.get("state") != "no_entries":
        return None
    return {"level": "stand_aside" if v.get("tone") == "r" else "unknown",
            "text": f"Today reads {v.get('label')}. {str(v.get('why') or '').rstrip('.')}."}


def entry_warning(st, source: str, symbol: str, strategy: str | None, account: str | None = None, snap=None) -> dict | None:
    """What to say beside Send to Stage and on the ticket when the shared verdict is against this NEW trade:
    {level: "stand_aside" | "unknown" | "caution", text}, or None when it is fine. 22 Dec 2026, his choice: warn, never refuse.
    A verdict that can't be read is said so, never taken as fine. `snap`: the snapshot already read, when several are asked at once."""
    try:
        snap = snap or get(st)
        if source == "stocks":
            return _stock_warning(st, snap, account, strategy)
        fam = next((f for f in (*snap.families, *snap.paused) if f.get("family") == ENTRY_FAMILY.get(str(strategy))), None)
        own, day = _family_warning(fam, symbol), _day_warning(snap, account)
        return next((w for w in (own, day) if w and w["level"] == "stand_aside"), own or day)
    except Exception:  # noqa: BLE001 - said on the ticket, never a refusal
        log.exception("entry warning: decision snapshot unavailable")
        return {"level": "unknown", "text": "The hub's verdict could not be read, so this trade was not checked against it."}


def _family_warning(fam: dict | None, symbol: str) -> dict | None:
    from trading_hub.session import check as C
    if fam is None:
        return {"level": "unknown", "text": "The hub has no verdict for this strategy, so this trade was not checked against one."}
    row = {**fam, **((fam.get("by_sym") or {}).get("SPX" if symbol == "SPXW" else "RUT" if symbol == "RUTW" else symbol) or {})}
    what = f"{fam.get('label')} on {symbol}"
    if fam.get("watch"):
        if fam.get("would") == C.STAND_ASIDE:
            return {"level": "stand_aside", "text": f"{fam['why']}. Today it is Stand aside as well: {fam.get('gates_why')}."}
        return {"level": "stand_aside" if fam.get("warn_tone") == "r" else "caution", "text": f"{fam['why']}." + (f" {fam['warn']}" if fam.get("warn") else "")}
    if row.get("size") == C.STAND_ASIDE:
        return {"level": "stand_aside", "text": f"The hub says Stand aside for {what}: {row.get('why')}."}
    if not row.get("size") or row.get("state") == C.MISSING:
        return {"level": "unknown", "text": f"The hub can't size {what} right now: {row.get('why') or 'data missing'}."}
    if fam.get("warn"):
        return {"level": "stand_aside" if fam.get("warn_tone") == "r" else "caution", "text": str(fam["warn"])}
    return None
