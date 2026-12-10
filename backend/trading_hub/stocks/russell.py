"""Liquid Russell 2000 slice for the price-volume scan (small caps are where the volume edge measured).

Membership: the public iShares IWM holdings CSV, cached weekly in cache/meta/. If the download fails the
last cached list is used, and before any download has worked a shipped seed (universes/) is used.
Filter: market cap >= `min_cap_b` (cached Yahoo caps) and 20-day average dollar volume >= `min_dollar_vol_m`
(one 1-month Yahoo batch), ranked by dollar volume and capped at `max_names`.
Read-only public data; nothing here touches the broker.
"""

from __future__ import annotations

import csv
import io
import json
import time
from pathlib import Path

from trading_hub.sources import ishares

from .paths import SEED_MEMBERS, SEED_SLICE, cache_dir
from .timeutil import now_et

LIST_NAME = "R2000 liquid slice"
US_EX = ishares.US_EX
DEFAULT_URLS = ishares.DEFAULT_URLS


# from: pv scanner/russell.py:33
def cfg(settings: dict) -> dict:
    return (settings.get("pv_universe") or {})


_num = ishares._num                  # K7 parsing lives in sources/ishares.py
yahoo_symbol = ishares.yahoo_symbol
parse_holdings = ishares.parse_holdings


# from: pv scanner/russell.py:80
def _download(url: str, timeout: float = 30) -> str:
    return ishares.download(url, timeout=timeout)


# from: pv scanner/russell.py:87
def _members_cache(settings) -> Path:
    d = cache_dir(settings) / "meta"
    d.mkdir(parents=True, exist_ok=True)
    return d / "russell2000_members.json"


# from: pv scanner/russell.py:93
def _slice_cache(settings) -> Path:
    return _members_cache(settings).with_name("russell2000_liquid.json")


# from: pv scanner/russell.py:97
def _age_days(ts: float | None) -> float:
    return (time.time() - (ts or 0)) / 86400


# from: pv scanner/russell.py:101
def load_seed_members() -> tuple[list[dict], str]:
    text = SEED_MEMBERS.read_text(encoding="utf-8") if SEED_MEMBERS.exists() else ""
    rows = list(csv.DictReader(io.StringIO(text)))
    as_of = rows[0].get("as_of", "") if rows else ""
    return [{"ticker": r["ticker"], "tv": r["tv"], "name": r["name"], "sector": r["sector"], "mv": _num(r["mv"]),
             "price": _num(r["price"])} for r in rows], as_of


# from: pv scanner/russell.py:109
def members(settings: dict, force: bool = False, downloader=None) -> tuple[list[dict], dict]:
    """(members, info). Weekly cache -> download -> last cache -> shipped seed. Never raises."""
    c = cfg(settings)
    p = _members_cache(settings)
    cached = None
    if p.exists():
        try:
            cached = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            cached = None
    if cached and not force and _age_days(cached.get("ts")) < float(c.get("r2000_refresh_days", 7)):
        _record_ishares(True, cached.get("as_of", ""), cached_only=True)
        return cached["members"], {"source": "cache", "as_of": cached.get("as_of", ""), "n": len(cached["members"]),
                                   "note": ""}
    errs = []
    for url in (c.get("r2000_urls") or DEFAULT_URLS):
        try:
            rows, as_of = parse_holdings((downloader or _download)(url))
            p.write_text(json.dumps({"ts": time.time(), "as_of": as_of, "url": url, "members": rows}), encoding="utf-8")
            _record_ishares(True, as_of)
            return rows, {"source": "iShares IWM holdings (downloaded)", "as_of": as_of, "n": len(rows), "note": ""}
        except Exception as e:
            errs.append(f"{type(e).__name__}: {e}"[:120])
    note = "Russell 2000 list download failed (" + "; ".join(errs) + ")"
    _record_ishares(False, note)
    if cached:
        return cached["members"], {"source": "cache (stale)", "as_of": cached.get("as_of", ""), "n": len(cached["members"]),
                                   "note": note + "; using the last saved list."}
    rows, as_of = load_seed_members()
    return rows, {"source": "shipped seed", "as_of": as_of, "n": len(rows), "note": note + "; using the list shipped with the app."}


def _record_ishares(ok: bool, what: str, cached_only: bool = False) -> None:
    """11 Dec (freshness audit): the Russell slice's weekly list download records the "iShares IWM holdings" source.
    Only sources/ishares.fetch_holdings recorded it, and nothing on the scan path calls that, so the chip said "never"
    while the list was downloaded weekly. A list still inside its weekly window is recorded once if nothing is on file."""
    try:
        from trading_hub import state
        st = state._state    # only a running hub's state: never open a database from here (CLI, tests)
        fresh = st.fresh if st is not None else None
        if fresh is None:
            return
        if cached_only:
            if fresh.status("ishares").get("last_ok"):
                return
            fresh.ok("ishares", "weekly list (cached)", as_of=what or None)
        elif ok:
            fresh.ok("ishares", "weekly list downloaded", as_of=what or None)
        else:
            fresh.failed("ishares", what[:200])
    except Exception:  # noqa: BLE001 - no hub state (CLI, tests): nothing to record
        pass


# from: pv scanner/russell.py:138
def _dollar_volume(tickers: list[str], downloader=None, progress=None, retry_wait: float = 20.0) -> dict[str, float]:
    """20-day average close x volume ($M) from 1-month Yahoo bars, in batches of 100. A batch that comes back
    mostly empty (Yahoo rate limit) is retried once after a pause."""
    if downloader is None:
        from .data import _yf_download as downloader  # noqa: WPS433
    out = {}
    empty_run = 0
    chunks = [tickers[i:i + 100] for i in range(0, len(tickers), 100)]
    for n, ch in enumerate(chunks, 1):
        got = {}
        for attempt in range(2):
            try:
                got = downloader(ch, "1mo") or {}
            except Exception:
                got = {}
            if len(got) >= 0.5 * len(ch) or attempt:
                break
            time.sleep(retry_wait)
        empty_run = 0 if got else empty_run + 1
        if empty_run >= 2:
            raise RuntimeError("Yahoo returned no bars for two batches in a row (offline or rate-limited)")
        for t, df in got.items():
            if df is None or not len(df):
                continue
            tail = df.tail(20)
            out[t] = float((tail["Close"] * tail["Volume"]).mean() / 1e6)
        if progress:
            progress(n / len(chunks), f"R2000 dollar volume {n}/{len(chunks)}")
    return out


# from: pv scanner/russell.py:169
def build_slice(settings: dict, rows: list[dict], caps_fetcher=None, bars_downloader=None, progress=None) -> dict:
    """Filter members to the liquid slice. Returns {'tickers', 'tv', 'stats', ...}."""
    from .sizing import refresh_caps

    c = cfg(settings)
    min_cap = float(c.get("r2000_min_cap_b", 1.0)) * 1e9
    min_dv = float(c.get("r2000_min_dollar_vol_m", 10))
    max_n = int(c.get("r2000_max_names", 400))
    ratio = float(c.get("r2000_cap_per_iwm_dollar", 34))      # IWM holds ~1/34-1/45 of each member: prefilter only
    t0 = time.time()
    pre = [r for r in rows if (r.get("mv") or 0) * ratio >= 0.7 * min_cap and (r.get("price") or 0) >= 3]
    caps = refresh_caps(settings, [r["ticker"] for r in pre], fetcher=caps_fetcher, progress=progress)
    cap_ok = []
    for r in pre:
        cap = (caps.get(r["ticker"]) or {}).get("cap")
        if (cap if cap else (r.get("mv") or 0) * ratio) >= min_cap:
            cap_ok.append(r)
    dv = _dollar_volume([r["ticker"] for r in cap_ok], bars_downloader, progress,
                        retry_wait=float(c.get("r2000_retry_wait_s", 20)))
    liquid = sorted([r for r in cap_ok if dv.get(r["ticker"], 0) >= min_dv], key=lambda r: -dv[r["ticker"]])
    keep = liquid[:max_n]
    return {"ts": time.time(), "built": now_et().isoformat(timespec="minutes"), "secs": round(time.time() - t0, 1),
            "tickers": [r["ticker"] for r in keep], "tv": {r["ticker"]: r["tv"] for r in keep},
            "dollar_vol_m": {r["ticker"]: round(dv[r["ticker"]], 1) for r in keep},
            "stats": {"members": len(rows), "prefilter": len(pre), "cap_ok": len(cap_ok), "liquid": len(liquid),
                      "kept": len(keep), "min_cap_b": min_cap / 1e9, "min_dollar_vol_m": min_dv, "max_names": max_n}}


# from: pv scanner/russell.py:197
def load_seed_slice() -> dict:
    tv = {}
    if SEED_SLICE.exists():
        for tok in SEED_SLICE.read_text(encoding="utf-8").replace("\n", ",").split(","):
            tok = tok.strip()
            if ":" in tok:
                ex, s = tok.split(":", 1)
                tv[yahoo_symbol(s)] = tok
    return {"tickers": list(tv), "tv": tv, "stats": {"kept": len(tv)}, "built": "shipped seed"}


# from: pv scanner/russell.py:208
def cached_slice(settings: dict) -> dict | None:
    p = _slice_cache(settings)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


# from: pv scanner/russell.py:218
def load_slice(settings: dict, force: bool = False, offline: bool = False, downloader=None, caps_fetcher=None,
               bars_downloader=None, progress=None) -> tuple[dict, dict]:
    """(slice, info). Rebuilt weekly; any failure falls back to the last slice, then the shipped seed. Never raises."""
    c = cfg(settings)
    cached = cached_slice(settings)
    fresh = cached and _age_days(cached.get("ts")) < float(c.get("r2000_refresh_days", 7))
    if offline or (fresh and not force):
        sl = cached or load_seed_slice()
        return sl, {"source": "cache" if cached else "shipped seed", "n": len(sl["tickers"]), "note": ""}
    try:
        rows, minfo = members(settings, force=force, downloader=downloader)
        sl = build_slice(settings, rows, caps_fetcher, bars_downloader, progress)
        if len(sl["tickers"]) < 50:
            raise ValueError(f"only {len(sl['tickers'])} names passed the filters")
        sl["members_source"], sl["as_of"] = minfo["source"], minfo.get("as_of", "")
        _slice_cache(settings).write_text(json.dumps(sl), encoding="utf-8")
        return sl, {"source": f"rebuilt from {minfo['source']}", "n": len(sl["tickers"]), "note": minfo.get("note", "")}
    except Exception as e:
        sl = cached or load_seed_slice()
        return sl, {"source": "cache (stale)" if cached else "shipped seed", "n": len(sl["tickers"]),
                    "note": f"Russell 2000 slice rebuild failed ({type(e).__name__}: {e}); using the "
                            f"{'last saved' if cached else 'shipped'} slice."}
