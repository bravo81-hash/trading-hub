"""D5 heads-up: event risk (macro releases and S&P 500 earnings), index and VIX futures overnight, leader spillover and
the 11 stress signals. Information only: no size, gate, ranking or pick reads this module.

Ported from OD desk/heads.py. Every source sits on its own clock and keeps its last good copy in market_meta
(`heads:<key>`), so a failure shows as an old timestamp or "feed unavailable", never as a calm reading:
* weights: State Street's daily SPY and XLK holdings files (S&P 500 weights; market-cap share if they fail);
* holdings: yfinance's top holdings of SMH;
* scan: TradingView's stock scanner (earnings dates, after-hours moves) for the S&P 500, the SOX and the top of RUT;
  dates it marks unconfirmed are checked against Nasdaq's earnings calendar;
* futures: yfinance 5-minute bars for ES, NQ and RTY, each against its own price at the last cash close;
* vx: CBOE's daily VIX futures settlements (end of day only: no free source gives them overnight).
Every network call is injectable (`get`, `post`, `download`) so tests never touch the network.
"""
from __future__ import annotations

import io
import json
import logging
import re
import threading
from datetime import date, datetime, time, timedelta, timezone

import pandas as pd

from trading_hub.core import calendar as nyse
from trading_hub.core import clock
from trading_hub.core.clock import ET
from trading_hub.market import econ

log = logging.getLogger(__name__)

UA = {"User-Agent": "Mozilla/5.0"}
RED_PCT, AMBER_PCT = 15, 5     # % of the S&P 500 reporting inside the window
TOP_KINDS = ("Payrolls", "CPI", "FOMC", "Election")
FUT_ALERT, AH_ALERT = 0.75, 5  # % moves that alert: index futures, a top-10 name out of hours
LEADER_SD, LEADER_PCT = 3, 7   # a leader's down day: σ of its last 60 sessions, or plain %
TOP_N, RUT_N, ETF_N = 10, 5, 8
ISSUER = {"GOOG": "GOOGL", "FOX": "FOXA", "NWS": "NWSA"}  # two share classes, one earnings report
FUTURES = {"ES=F": ("ES", "SPX"), "NQ=F": ("NQ", "NDX"), "RTY=F": ("RTY", "RUT")}
STRESS_BARS = ["CL=F", "^TNX", "DX-Y.NYB", "BTC-USD", "SPY", "RSP", "HYG"]
SCAN_COLS = ["name", "description", "market_cap_basic", "earnings_release_next_date", "earnings_release_next_time",
             "earnings_release_date", "premarket_change", "postmarket_change", "change", "close"]
SSGA = "https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/holdings-daily-us-en-{}.xlsx"
SOURCES = ("weights", "holdings", "scan", "nasdaq", "futures", "vx", "bars")
_lock = threading.Lock()


def _now(now=None):
    return clock.now_et(now).astimezone(timezone.utc)


def _iso(d):
    return d.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _box(st, key):
    raw = st.get_meta(f"heads:{key}")
    return json.loads(raw) if raw else {}


def _data(st, key, default=None):
    d = _box(st, key).get("data")
    return default if d is None else d


# from: OD desk/heads.py:57 (_source)
def _source(st, key, fetch, every_min, force=False, now=None):
    """Refresh one source when it's due; a failure keeps the last good copy, records why and waits 5 minutes to retry."""
    box, t = _box(st, key), _now(now)
    age = lambda k: (t - _when(box[k])).total_seconds() / 60 if box.get(k) else 1e9  # noqa: E731
    if (age("ts") < every_min and not force) or age("tried") < (0.5 if force else 5):
        return
    box["tried"] = _iso(t)
    try:
        box.update(data=fetch(), ts=_iso(t), err=None)
    except Exception as e:  # noqa: BLE001 - any feed failure is recorded, never raised into the page
        box["err"] = f"{type(e).__name__}: {str(e)[:120]}"
        log.warning("heads-up source %s failed: %s", key, box["err"])  # in hub.log too, not only on the page
    st.set_meta(f"heads:{key}", json.dumps(box))


# ------------------------------------------------------------------ sources
def _http_get(url, **kw):
    import requests
    return requests.get(url, headers=kw.pop("headers", UA), timeout=kw.pop("timeout", 30), **kw)


def _http_post(url, **kw):
    import requests
    return requests.post(url, headers=UA, timeout=30, **kw)


# from: OD desk/heads.py:72
def parse_ssga(content: bytes):
    """State Street's holdings workbook to ({ticker: weight %}, as-of date)."""
    df = pd.read_excel(io.BytesIO(content), header=None)
    i = next(k for k in range(15) if str(df.iloc[k, 0]).strip().lower() == "name")
    h = df.iloc[i + 1:].copy()
    h.columns = [str(c).strip() for c in df.iloc[i]]
    w = {str(t).strip(): float(x) for t, x in zip(h["Ticker"], h["Weight"])
         if isinstance(t, str) and t.strip() not in ("", "-") and pd.notna(x)}
    if len(w) < 20:
        raise ValueError("too few holdings")
    stamp = next((str(v) for v in df.iloc[:i, 1] if "as of" in str(v).lower()), "")
    m = re.search(r"\d{1,2}-[A-Za-z]{3}-\d{4}", stamp)
    return w, datetime.strptime(m[0], "%d-%b-%Y").date().isoformat() if m else None


def _weights(get):
    out = {}
    for t in ("spy", "xlk"):
        r = get(SSGA.format(t))
        r.raise_for_status()
        out[t], out[t + "_asof"] = parse_ssga(r.content)
    return out


def _holdings():
    import yfinance as yf

    from trading_hub.sources.yfinance_src import YF_LOCK
    with YF_LOCK:
        h = yf.Ticker("SMH").funds_data.top_holdings
    names = [str(s) for s in h.index[:ETF_N]]
    if not names:
        raise ValueError("no holdings")
    return names


# from: OD desk/heads.py:103
def parse_scan(rows, tag):
    out = {}
    for x in rows:
        v = dict(zip(SCAN_COLS, x["d"]))
        if v["name"]:
            out[v["name"]] = {"sym": v["name"], "name": v["description"], "cap": v["market_cap_basic"],
                              "next": v["earnings_release_next_date"], "code": v["earnings_release_next_time"],
                              "last": v["earnings_release_date"], "pre": v["premarket_change"], "post": v["postmarket_change"],
                              "chg": v["change"], "close": v["close"], "idx": [tag]}
    return out


def _scan(post):
    def one(symbols, n):
        body = {"columns": SCAN_COLS, "symbols": symbols, "range": [0, n], "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"}}
        r = post("https://scanner.tradingview.com/america/scan", json=body)
        r.raise_for_status()
        return r.json().get("data") or []
    spx = parse_scan(one({"symbolset": ["SYML:SP;SPX"]}, 700), "SPX")
    if len(spx) < 400:
        raise ValueError(f"only {len(spx)} S&P 500 names")
    out = dict(spx)
    for tag, ss, n in (("RUT", "SYML:TVC;RUT", RUT_N), ("SOX", "SYML:NASDAQ;SOX", 60)):
        for sym, r in parse_scan(one({"symbolset": [ss]}, n), tag).items():
            out[sym] = {**r, "idx": out[sym]["idx"] + [tag]} if sym in out else r
    return out


def _nasdaq(get, now):
    """{symbol: [day, session]} for the next week: the cross-check on dates TradingView marks unconfirmed."""
    out, d = {}, clock.us_date(now)
    headers = {**UA, "Accept": "application/json", "Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"}
    for k in range(8):
        day = d + timedelta(days=k)
        if day.weekday() >= 5:
            continue
        r = get("https://api.nasdaq.com/api/calendar/earnings", params={"date": day.isoformat()}, headers=headers, timeout=20)
        r.raise_for_status()
        for x in (r.json().get("data") or {}).get("rows") or []:
            out.setdefault(x["symbol"].replace("/", "."), [day.isoformat(), x.get("time") or ""])
    if not out:
        raise ValueError("empty calendar")
    return out


def last_cash_close(now=None) -> datetime:
    """The last regular-session close that has passed (13:00 ET on early closes)."""
    d = nyse.last_completed_session(now)
    return datetime.combine(d, nyse.close_time(d), tzinfo=ET)


def _yf_5m(symbols):
    import yfinance as yf

    from trading_hub.sources.yfinance_src import YF_LOCK
    with YF_LOCK:
        # since the last week of 2026 Yahoo answers "5d" and dated requests for futures without a single bar, and "1mo" with all of them (BUG-233)
        return yf.download(symbols, period="1mo", interval="5m", prepost=True, auto_adjust=False, progress=False,
                           group_by="ticker", threads=False)


def _futures(download, now):
    close = last_cash_close(now)
    df = download(list(FUTURES))
    out = []
    for s, (name, idx) in FUTURES.items():
        c = df[s]["Close"].dropna() if s in df.columns.get_level_values(0) else pd.Series(dtype=float)
        out.append({"sym": name, "index": idx, **move_since(c, close)})
    if not any(r["last"] for r in out):
        raise ValueError("no bars")
    return {"close": _iso(close), "rows": out}


# from: OD desk/heads.py:156
def move_since(closes: pd.Series, close: datetime) -> dict:
    """A future's change since the bar ending at the cash close, from a 5-minute close series (tz-aware index)."""
    empty = {"last": None, "ref": None, "chg": None, "at": None, "spark": []}
    if not len(closes):
        return empty
    before, after = closes[closes.index < close], closes[closes.index >= close]
    if not len(before):
        return empty
    ref, last = float(before.iloc[-1]), float(closes.iloc[-1])
    step = max(len(after) // 48, 1)
    return {"last": last, "ref": ref, "chg": 100 * (last / ref - 1), "at": _iso(closes.index[-1].to_pydatetime()),
            "spark": [round(100 * (float(v) / ref - 1), 3) for v in after.iloc[::step]]}


# from: OD desk/heads.py:171
def parse_vx(text: str) -> list[dict]:
    """CBOE's settlement CSV to the monthly VIX futures [{sym, expiry, px}] (weeklies repeat the monthly's value)."""
    df = pd.read_csv(io.StringIO(text))
    df = df[df["Symbol"].astype(str).str.fullmatch(r"VX/[A-Z]\d")]
    rows = [{"sym": r["Symbol"], "expiry": str(r["Expiration Date"])[:10], "px": float(r["Price"])} for _, r in df.iterrows()]
    return sorted(rows, key=lambda r: r["expiry"])


def _vx(get, now):
    """The two latest settlement files: front vs second month, and the same spread the session before."""
    d, got = clock.us_date(now), []
    for k in range(10):
        day = d - timedelta(days=k)
        if day.weekday() >= 5:
            continue
        r = get("https://www.cboe.com/us/futures/market_statistics/settlement/csv", params={"dt": day.isoformat()}, timeout=20)
        rows = parse_vx(r.text) if r.status_code == 200 and r.text.startswith("Product") else []
        if len(rows) >= 2:
            got.append((day.isoformat(), rows))
        if len(got) == 2:
            break
    if not got:
        raise ValueError("no settlement file")
    day, rows = got[0]
    prev = got[1][1] if len(got) > 1 else None
    return {"date": day, "front": rows[0], "second": rows[1], "spread": rows[1]["px"] - rows[0]["px"],
            "prev_spread": prev[1]["px"] - prev[0]["px"] if prev else None}


def _bars(st, daily):
    from trading_hub.sources import yfinance_src
    syms = sorted(set(leader_names(st) + STRESS_BARS))
    st.put_bars(yfinance_src.fetch_bars(syms, "1y", daily))
    return {"n": len(syms)}


def refresh(st, now=None, force=False, get=None, post=None, download=None, daily=None, holdings=None) -> dict:
    """Every source that is due; `force` also forces the two that move minute to minute. Failures stay in each box."""
    if not _lock.acquire(blocking=False):
        return {"running": True}
    get, post = get or _http_get, post or _http_post
    try:
        _source(st, "weights", lambda: _weights(get), 720, now=now)
        _source(st, "holdings", holdings or _holdings, 1200, now=now)
        _source(st, "scan", lambda: _scan(post), 8, force=force, now=now)
        _source(st, "nasdaq", lambda: _nasdaq(get, now), 120, now=now)
        _source(st, "futures", lambda: _futures(download or _yf_5m, now), 8, force=force, now=now)
        _source(st, "vx", lambda: _vx(get, now), 120, now=now)
        _source(st, "bars", lambda: _bars(st, daily), 25, now=now)
        return {"ok": True, "failed": [k for k in SOURCES if _box(st, k).get("err")]}
    finally:
        _lock.release()


def stale(st, now=None, minutes=10) -> bool:
    """True when the futures copy is missing or older than `minutes` (the page then asks for a background refresh)."""
    box = _box(st, "futures")
    return not box.get("ts") or (_now(now) - _when(box["ts"])).total_seconds() > minutes * 60


def running() -> bool:
    return _lock.locked()


# ------------------------------------------------------------------ who matters
# from: OD desk/heads.py:245
def issuers(scan: dict, w: dict | None) -> dict:
    """S&P 500 members by issuer with their weight: Alphabet's two share classes count as one."""
    members = [r for r in scan.values() if "SPX" in r["idx"]]
    total = sum(r["cap"] or 0 for r in members) or 1
    out = {}
    for r in members:
        key = ISSUER.get(r["sym"], r["sym"])
        wt = w.get(r["sym"], 0.0) if w else 100.0 * (r["cap"] or 0) / total
        if key in out:
            out[key]["weight"] += wt
        else:
            out[key] = {**r, "sym": key, "weight": wt}
    return out


def _issuers(st):
    return issuers(_data(st, "scan", {}), (_data(st, "weights") or {}).get("spy") or {})


# from: OD desk/heads.py:262
def leaders(st) -> dict:
    """{symbol: why it's watched}: the top 10 S&P 500 issuers, the top 5 RUT names and the leaders of SMH and XLK."""
    iss, scan, w = _issuers(st), _data(st, "scan", {}), _data(st, "weights") or {}
    out: dict[str, list[str]] = {}
    for s in sorted(iss, key=lambda k: -iss[k]["weight"])[:TOP_N]:
        out.setdefault(s, []).append("SPX top 10")
    for s in [r["sym"] for r in scan.values() if "RUT" in r["idx"]][:RUT_N]:
        out.setdefault(s, []).append("RUT top 5")
    for s in (_data(st, "holdings") or [])[:ETF_N]:
        out.setdefault(ISSUER.get(s, s), []).append("SMH")
    for s in sorted(w.get("xlk") or {}, key=lambda k: -w["xlk"][k])[:ETF_N]:
        out.setdefault(ISSUER.get(s, s), []).append("XLK")
    return out


def leader_names(st) -> list[str]:
    from trading_hub.sources.yfinance_src import yf_symbol
    return [yf_symbol(s) for s in leaders(st)]


# ------------------------------------------------------------------ event risk
# from: OD desk/heads.py:298
def report_time(r: dict, nasdaq: dict):
    """When a name reports: (UTC time, session, confirmed). TradingView's code 1 = after the close, -1 = before the open;
    0 is its estimate, so Nasdaq's date wins there."""
    if r.get("next") and r.get("code") in (1, -1):
        return datetime.fromtimestamp(r["next"], timezone.utc), "after close" if r["code"] == 1 else "before open", True
    hit = nasdaq.get(r["sym"]) or (nasdaq.get("BRK.A") if r["sym"].startswith("BRK") else None)
    if hit:
        at, session = {"time-after-hours": ("16:30", "after close"), "time-pre-market": ("08:00", "before open")}.get(hit[1], ("12:00", "time not set"))
        return datetime.fromisoformat(f"{hit[0]}T{at}:00").replace(tzinfo=ET).astimezone(timezone.utc), session, session != "time not set"
    if r.get("next"):
        return datetime.fromtimestamp(r["next"], timezone.utc), "estimated", False
    return None, None, False


# from: OD desk/heads.py:313
def earnings_rows(now: datetime, iss: dict, nasdaq: dict, watched: dict, scan: dict) -> list[dict]:
    """Upcoming reports over the next week, biggest first within each session."""
    pool = {**{s: r for s, r in scan.items() if s in watched}, **iss}
    rows, end = [], nyse.window_end(now, 24 * 7)
    top = set(sorted(iss, key=lambda k: -iss[k]["weight"])[:TOP_N])
    for s, r in pool.items():
        when, session, firm = report_time(r, nasdaq)
        if when and now <= when <= end:
            us = when.astimezone(ET)
            rows.append({"sym": s, "name": r["name"], "when": _iso(when),
                         "zones": econ.two_zones(when) if firm else f"{us:%a} {us.day} {us:%b}, US date",
                         "session": session, "firm": firm, "weight": round(r.get("weight") or 0, 2), "top": s in top,
                         "groups": watched.get(s, [])})
    return sorted(rows, key=lambda x: (x["when"], -x["weight"]))


# from: OD desk/heads.py:330
def event_score(now: datetime, macro: list, earn: list, feeds: dict) -> dict:
    """Green, amber or red for the next sessions, or unknown when a feed is down and nothing else says otherwise.
    feeds: {"macro": bool, "earnings": bool}."""
    w24, w48 = nyse.window_end(now, 24), nyse.window_end(now, 48)
    inw = lambda rows, key, end: [r for r in rows if now <= _when(r[key]) <= end]  # noqa: E731
    e24, e48 = inw(earn, "when", w24), inw(earn, "when", w48)
    m24, m48 = inw(macro, "date", w24), inw(macro, "date", w48)
    p24, p48 = sum(r["weight"] for r in e24), sum(r["weight"] for r in e48)
    top24, top48 = [m for m in m24 if m.get("kind") in TOP_KINDS], [m for m in m48 if m.get("kind") in TOP_KINDS]
    other = [m for m in m24 if (m.get("importance") or 0) >= 1 and m.get("kind") not in TOP_KINDS]
    big = [r for r in e24 if r["top"]]
    names = lambda rows: ", ".join(dict.fromkeys(r.get("title") or r["sym"] for r in rows))  # noqa: E731
    red, amber = [], []
    if p24 > RED_PCT:
        red.append(f"{p24:.1f}% of the S&P 500 reports within 24 trading hours")
    if top24:
        red.append(f"{names(top24)} within 24 trading hours")
    if not red:
        if p24 >= AMBER_PCT:
            amber.append(f"{p24:.1f}% of the S&P 500 reports within 24 trading hours")
        if big:
            amber.append(f"top-10 name reporting within 24 trading hours: {names(big)}")
        if top48:
            amber.append(f"{names(top48)} within 48 trading hours")
        if other:
            amber.append(f"high-impact release within 24 trading hours: {names(other)}")
        if p48 > RED_PCT:
            amber.append(f"{p48:.1f}% of the S&P 500 reports within 48 trading hours")
    down = [k for k, up in (("macro calendar", feeds.get("macro")), ("earnings", feeds.get("earnings"))) if not up]
    level = "red" if red else "amber" if amber else "unknown" if down else "green"
    why = red or amber or ([f"{' and '.join(down)} feed unavailable, so a quiet reading can't be trusted"] if down
                           else ["no top-tier release or heavy earnings in the next two sessions"])
    e_up = feeds.get("earnings")  # with the earnings feed down the share reporting is unknown, not 0%
    return {"level": level, "why": why, "pct24": round(p24, 1) if e_up else None, "pct48": round(p48, 1) if e_up else None, "w24": _iso(w24), "w48": _iso(w48), "feeds_down": down}


# from: OD desk/heads.py:366
def by_session(earn: list, n: int = 5) -> list[dict]:
    """% of the S&P 500 reporting per trading day, split before the open and after the close, for the chart."""
    days: dict[str, dict] = {}
    for r in earn:
        d = _when(r["when"]).astimezone(ET).date().isoformat()
        x = days.setdefault(d, {"day": d, "pre": 0.0, "post": 0.0})
        x["pre" if r["session"] == "before open" else "post"] += r["weight"]
    return [{**d, "pre": round(d["pre"], 2), "post": round(d["post"], 2)} for d in sorted(days.values(), key=lambda x: x["day"])[:n]]


# ------------------------------------------------------------------ overnight
# from: OD desk/heads.py:377
def session(now: datetime) -> str:
    """Which quote counts now: premarket 04:00-09:30 ET on weekdays, regular hours, otherwise after hours."""
    t = now.astimezone(ET)
    if t.weekday() >= 5:
        return "post"
    return "pre" if time(4) <= t.time() < time(9, 30) else "regular" if time(9, 30) <= t.time() < time(16) else "post"


def overnight(st, now: datetime) -> dict:
    fut, vx = _data(st, "futures"), _data(st, "vx")
    iss = _issuers(st)
    top = sorted(iss.values(), key=lambda r: -r["weight"])[:TOP_N]
    sess = session(now)
    label = {"pre": "premarket", "post": "after hours", "regular": "regular session"}[sess]
    movers, alerts = [], []
    for r in top:
        v = r.get(sess) if sess != "regular" else r.get("chg")
        hot = sess != "regular" and v is not None and abs(v) > AH_ALERT
        movers.append({"sym": r["sym"], "name": r["name"], "weight": round(r["weight"], 2), "move": v, "alert": hot})
        if hot:
            alerts.append(f"{r['sym']} {v:+.1f}% {label}")
    rows = []
    for f in (fut or {}).get("rows", []):
        s = st.series(f["index"]).dropna()
        cash = float(s.iloc[-1]) if len(s) else None
        hot = f["chg"] is not None and abs(f["chg"]) > FUT_ALERT
        rows.append({**f, "cash": cash, "implied": cash * (1 + f["chg"] / 100) if cash and f["chg"] is not None else None, "alert": hot})
        if hot:
            alerts.append(f"{f['sym']} {f['chg']:+.2f}% since the cash close")
    return {"session": label, "close": (fut or {}).get("close"), "futures": rows, "vx": vx, "movers": movers, "alerts": alerts}


def gaps_now(st) -> dict:
    """{index: % since the cash close} for the Risk gap what-if (ES for SPX, RTY for RUT, NQ for NDX)."""
    fut = _data(st, "futures") or {}
    return {"ts": _box(st, "futures").get("ts"), "close": fut.get("close"),
            "chg": {f["index"]: f["chg"] for f in fut.get("rows", []) if f.get("chg") is not None}}


# ------------------------------------------------------------------ leader spillover
# from: OD desk/heads.py:425
def leader_moves(closes: pd.Series, sessions: int = 2) -> list[dict]:
    """A close series to its last sessions' moves: [{date, ret, z}], σ from the 60 sessions before each day."""
    r = 100 * closes.pct_change().dropna()
    out = []
    for k in range(sessions):
        i = len(r) - 1 - k
        if i < 30:
            break
        sd = r.iloc[max(0, i - 60):i].std()
        out.append({"date": str(r.index[i])[:10], "ret": round(float(r.iloc[i]), 2), "z": round(float(r.iloc[i] / sd), 2) if sd else None})
    return out


def is_break(m: dict) -> bool:
    return m["ret"] <= -LEADER_PCT or (m["z"] is not None and m["z"] <= -LEADER_SD)


def live_breaks(moves: list, now: datetime) -> list:
    """Breaks that still count. A break flags the next session, so it expires at that session's close."""
    fresh = nyse.last_completed_session(now).isoformat()
    return [m for m in moves if is_break(m) and m["date"] >= fresh]


def _day(d) -> str:
    d = date.fromisoformat(str(d)[:10])
    return f"{d:%a} {d.day} {d:%b}"


# from: OD desk/heads.py:467
def spillover(st, now: datetime) -> dict:
    """Each leader's last two sessions. A live break by a top-10 issuer or SMH is an alert; the other leaders are shown only."""
    from trading_hub.sources.yfinance_src import yf_symbol
    who, iss = leaders(st), _issuers(st)
    rows, alerts = [], []
    spy = st.closes("SPY")
    for s in list(who) + ["SMH"]:
        c = st.closes(yf_symbol(s)).iloc[-90:]
        if len(c) < 40:
            continue
        c.index = [str(x)[:10] for x in c.index]
        mv = leader_moves(c)
        if not mv:
            continue
        counts = s == "SMH" or "SPX top 10" in who.get(s, [])
        hit = live_breaks(mv, now)
        old = [m for m in mv if is_break(m) and m not in hit]
        rows.append({"sym": s, "groups": who.get(s, ["ETF"]), "weight": round(iss[s]["weight"], 2) if s in iss else None, "moves": mv,
                     "alert": bool(hit) and counts, "broke": bool(hit), "expired": _day(old[0]["date"]) if old else None})
        if hit and counts:
            m = hit[0]
            alerts.append(f"{s} {m['ret']:+.1f}% on {_day(m['date'])}" + (f" ({m['z']:+.1f}σ)" if m["z"] is not None else ""))
    rows.sort(key=lambda r: (not r["alert"], r["moves"][0]["z"] if r["moves"][0]["z"] is not None else 0))
    return {"date": str(spy.index[-1])[:10] if len(spy) else None, "rows": rows, "alerts": alerts}


# ------------------------------------------------------------------ stress combo
def _closes_at(st, sym, idx, adj=False):
    c = st.closes(sym, adj)
    if not len(c):
        return pd.Series(index=idx, dtype=float)
    c.index = [str(x)[:10] for x in c.index]
    return c[~c.index.duplicated()].sort_index().reindex(idx, method="ffill")


# from: OD desk/heads.py:497
def stress_frame(st, sessions: int = 330):
    """One row per S&P session: the readings and whether each signal fired. Cross-assets are taken at the S&P's sessions,
    so BTC's weekend moves land on Monday. Rules are one-sided where only one side is stress (HYG, BTC)."""
    idx = st.series("SPX").dropna().index[-sessions:]
    ix = lambda s: st.series(s).dropna().reindex(idx, method="ffill")  # noqa: E731
    v9, v3, vv, sk, ad, nl = ix("VIX9D"), ix("VIX3M"), ix("VVIX"), ix("SKEW"), ix("BR.SPX.AD"), ix("BR.SPX.NL")
    spy, rsp, hyg = _closes_at(st, "SPY", idx, True), _closes_at(st, "RSP", idx, True), _closes_at(st, "HYG", idx, True)
    oil, tnx, dxy, btc = (_closes_at(st, s, idx) for s in ("CL=F", "^TNX", "DX-Y.NYB", "BTC-USD"))
    r93 = v9 / v3
    rel = (rsp / spy).pct_change(5, fill_method=None) * 100
    spy5 = spy.pct_change(5, fill_method=None) * 100
    z = lambda x, n=60: (x / x.rolling(n).std().shift(1))  # noqa: E731
    pc = lambda x: x.pct_change(fill_method=None)  # noqa: E731
    skd = sk.diff()
    fired = pd.DataFrame({
        "ts_up": (r93.diff() > 0) & (r93.diff().shift(1) > 0) & (r93.diff(2) >= 0.05),
        "vvix": (vv >= 100) | (pc(vv) * 100 >= 10),
        "skew": (skd / skd.rolling(120).std().shift(1)).abs() >= 2,
        "rsp": (spy5 >= 0) & (rel <= -(rel.rolling(250, min_periods=120).std())),
        "ad": (spy5 > 0) & (ad.rolling(5).sum() < 0),
        "lows": nl >= 5,
        "oil": z(pc(oil)).abs() >= 2,
        "tnx": z(tnx.diff()).abs() >= 2,
        "dxy": z(pc(dxy)).abs() >= 2,
        "hyg": z(pc(hyg)) <= -2,
        "btc": z(pc(btc)) <= -2,
    }, index=idx)
    read = {"ts_up": r93, "vvix": vv, "skew": sk, "rsp": rel, "ad": ad.rolling(5).sum(), "lows": nl, "oil": pc(oil) * 100,
            "tnx": tnx.diff() * 100, "dxy": pc(dxy) * 100, "hyg": pc(hyg) * 100, "btc": pc(btc) * 100}
    return fired, pd.DataFrame(read, index=idx)


SIGNALS = {  # id: (group, name, how it fires, reading format)
    "ts_up": ("Vol curve", "VIX9D/VIX3M rising", "up two sessions running, by 0.05 or more", "{:.3f}"),
    "vvix": ("Vol curve", "VVIX", "100 or higher, or up 10% in a day", "{:.1f}"),
    "skew": ("Vol curve", "SKEW change", "a day's change of 2σ or more, either way", "{:.1f}"),
    "rsp": ("Breadth", "RSP lagging SPY", "SPY flat or up over 5 sessions while RSP lags it by 1σ or more", "{:+.2f}% vs SPY, 5 days"),
    "ad": ("Breadth", "Advance/decline divergence", "SPY up over 5 sessions, net advancers negative (S&P 500 members)", "{:+.0f} pts, 5-day sum"),
    "lows": ("Breadth", "New 52-week lows", "5% or more of S&P 500 members", "{:.1f}% of members"),
    "oil": ("Cross-asset", "Oil", "a 2σ day, either way", "{:+.1f}%"),
    "tnx": ("Cross-asset", "10-year yield", "a 2σ day, either way", "{:+.1f} bp"),
    "dxy": ("Cross-asset", "Dollar index", "a 2σ day, either way", "{:+.2f}%"),
    "hyg": ("Cross-asset", "High yield (HYG)", "a 2σ down day", "{:+.2f}%"),
    "btc": ("Cross-asset", "Bitcoin", "a 2σ down day", "{:+.1f}%"),
}
STRESS_AMBER, STRESS_RED = 3, 5


def stress(st) -> dict:
    """How many of the 11 signals fire on the last session. A signal with no reading is None (no data), never 'off'."""
    fired, read = stress_frame(st)
    if not len(fired):
        return {"n": None, "of": len(SIGNALS), "signals": [], "hist": [], "no_data": [s[1] for s in SIGNALS.values()], "level": "unknown"}
    last = read.iloc[-1]
    sig = []
    for k, (group, name, rule, f) in SIGNALS.items():
        v = last[k]
        have = pd.notna(v)
        sig.append({"id": k, "group": group, "name": name, "rule": rule, "on": bool(fired[k].iloc[-1]) if have else None,
                    "reading": f.format(float(v)) if have else "no data"})
    n = fired.sum(axis=1)
    year = n.iloc[-252:]
    rate = fired.iloc[-252:].mean() * 100
    have_year = read.iloc[-252:].notna().any()
    for s in sig:  # a signal with no reading all year has no firing rate (missing, never 0%)
        s["rate"] = round(float(rate[s["id"]]), 1) if bool(have_year[s["id"]]) else None
    now_n = int(n.iloc[-1])
    return {"n": now_n, "of": sum(1 for s in sig if s["on"] is not None), "date": str(fired.index[-1])[:10], "signals": sig,
            "level": "red" if now_n >= STRESS_RED else "amber" if now_n >= STRESS_AMBER else "calm",
            "pct": round(100.0 * float((year < now_n).mean())), "hist": [{"d": str(d)[:10], "n": int(v)} for d, v in n.iloc[-30:].items()],
            "no_data": [s["name"] for s in sig if s["on"] is None]}


# ------------------------------------------------------------------ the page's one read
FEEDS = (("scan", "Earnings and after-hours (TradingView)", 26), ("nasdaq", "Earnings cross-check (Nasdaq)", 72),
         ("weights", "S&P 500 weights (State Street)", 96), ("holdings", "SMH holdings (yfinance)", 200),
         ("futures", "Index futures (yfinance)", 26), ("vx", "VIX futures settlements (CBOE)", 96))


def feeds(st, cal: dict, now=None) -> dict:
    """Each source's state: a source is down when it has no copy or the copy is older than its limit."""
    out = {}
    t = _now(now)
    for key, name, stale_h in FEEDS:
        b = _box(st, key)
        age = (t - _when(b["ts"])).total_seconds() / 3600 if b.get("ts") else None
        out[key] = {"name": name, "ts": b.get("ts"), "err": b.get("err"), "ok": age is not None and age <= stale_h}
    out["calendar"] = {"name": "Economic calendar", "ts": None, "err": None, "ok": cal["feed"] != "unavailable", "state": cal["feed"], "note": cal.get("note") or ""}
    return out


def week_end(now: datetime) -> datetime:
    """The end of the ET week being traded: from Saturday on, the week ahead."""
    d = now.astimezone(ET).date()
    if d.weekday() >= 5:
        d += timedelta(days=7 - d.weekday())
    return datetime.combine(d + timedelta(days=6 - d.weekday()), time(23, 59), tzinfo=ET)


def payload(st, now=None) -> dict:
    """Reads cached copies only, so any request can call it."""
    t = _now(now)
    d0 = t.date()
    cal = econ.calendar(st, d0.isoformat(), (d0 + timedelta(days=14)).isoformat(), widen=False, now=now)
    macro = [r for r in cal["result"] if _when(r["date"]) >= t]
    scan = _data(st, "scan", {})
    earn = earnings_rows(t, _issuers(st), _data(st, "nasdaq", {}), leaders(st), scan)
    f = feeds(st, cal, now)
    score = event_score(t, macro, earn, {"macro": f["calendar"]["ok"], "earnings": f["scan"]["ok"]})
    sp = spillover(st, t)
    stv = stress(st)
    night = overnight(st, t)
    return {"ts": _box(st, "futures").get("ts") or _box(st, "scan").get("ts"), "now": _iso(t), "score": score, "macro": macro,
            "earnings": earn, "sessions": by_session(earn), "overnight": night, "leaders": sp, "stress": stv, "feeds": f,
            "feed_note": cal.get("note") or "", "live_to": cal.get("live_to"), "known_to": cal.get("known_to"),
            "coming_to": nyse.window_end(t, 72).isoformat(), "week_to": week_end(t).isoformat(),
            "weights_asof": (_data(st, "weights") or {}).get("spy_asof"), "alerts": night["alerts"] + sp["alerts"],
            "validated": "Heuristic: the event, overnight and stress thresholds are OD's choices and untested"}
