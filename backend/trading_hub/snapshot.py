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
from datetime import datetime
from typing import Any

from trading_hub.core import clock

log = logging.getLogger(__name__)

# The freshness rows that feed a decision. Their state (and last good fetch for the polled-by-refresh ones) is in the key.
SOURCES = ("index_chain", "cboe", "yahoo", "forexfactory", "tradingview_cal", "fed_fomc", "ibkr_positions", "risk_marks",
           "ibkr_risk", "one_report", "breadth")
WATCH_OK = ("index_chain", "cboe", "yahoo", "forexfactory", "tradingview_cal", "fed_fomc", "one_report", "breadth")
FLY = ("fly", "put_bwb", "put_cal", "call_cal")

_LOCK = threading.RLock()          # one build at a time; readers of a finished snapshot never wait on it
_CUR: Snapshot | None = None
_BUILDING: dict = {"key": None}
_BG = threading.Lock()             # at most one background build
BACKGROUND = True                  # tests switch the /api/shell background build off


class Snapshot:
    def __init__(self, key: tuple, now: datetime):
        self.key = key
        self.id = hashlib.sha1(repr(key).encode()).hexdigest()[:10]
        self.built = now.isoformat(timespec="seconds")
        self.vol: dict = {}
        self.readiness: dict = {}
        self.gates: dict = {}
        self.families: list[dict] = []
        self._acct: dict[str, dict] = {}
        self._lock = threading.RLock()

    def meta(self) -> dict:
        v = self.vol or {}
        return {"id": self.id, "built": self.built, "vol": {k: v.get(k) for k in ("term", "front", "vix", "vix3m", "vix9d", "src", "asof")}}


# ------------------------------------------------------------------ the key
def _meta(store, k: str) -> str | None:
    try:
        return store.get_meta(k)
    except Exception:  # noqa: BLE001
        return None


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
            bool(getattr(tws, "connected", False)), id(st.extras.get("positions")), id(st.extras.get("risk")),
            st.extras.get("positions_gen", 0), st.extras.get("risk_gen", 0), cfg,
            id(st.con))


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
    snap.gates = {"ts": ts, "soft": soft, "front": front}
    ok_rd = rd if isinstance(rd, dict) and not rd.get("missing") else None
    snap.families = C.families(ok_rd, ts, soft, front)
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
        for_account(st, None, snap=snap)   # the default account's board, so the first page load after a change is quick
    except Exception:  # noqa: BLE001 - the next request builds it and shows the error
        log.exception("background decision snapshot failed")
    finally:
        _BG.release()


def reset() -> None:
    """Tests and a state reset: forget the snapshot."""
    global _CUR
    got = _BG.acquire(timeout=60)
    try:
        with _LOCK:
            _CUR = None
    finally:
        if got:
            _BG.release()


# ------------------------------------------------------------------ per account: board, checks, cards, verdict
def _akey(account: str | None) -> str:
    a = (account or "").strip()
    return "All" if not a or a.upper() == "ALL" else a


def for_account(st, account: str | None, now: datetime | None = None, snap: Snapshot | None = None) -> dict:
    """{board, check, cards, verdict} for one account picker value, computed once per snapshot."""
    from trading_hub.index import board
    from trading_hub.session import service as SV
    snap = snap or get(st, now)
    a = _akey(account)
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
        cards = SV.cards_for(b, chk["verdict"], snap.families, snap.readiness)
        final = SV.final_verdict(chk["verdict"], cards, chk["window"]["open"])
        if b.get("context") is not None:
            b["context"]["families"] = snap.families
        out = {"board": b, "check": chk, "cards": cards, "verdict": final, "snapshot": snap.meta()}
        snap._acct[a] = out
        return out


def bump_input(st, name: str) -> None:
    """A new positions / risk cycle: a counter in the key (id() alone can repeat once the old dict is freed)."""
    st.extras[f"{name}_gen"] = int(st.extras.get(f"{name}_gen", 0)) + 1


def public(snap: Snapshot) -> dict[str, Any]:
    return snap.meta()
