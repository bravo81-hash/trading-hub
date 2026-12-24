"""G31 Leaders: the 20 strongest of the 500 most traded US stocks, re-picked once a month (docs/research/MULTIBAGGERS.md).

Pure functions on weekly bars, also imported by `research/leaders_bt`, so the screen and the test use the same code.
Pick = 12-1 month gain divided by the stock's own monthly swing, only above the 10-month average. A stock stays until it
falls out of the best 40 or closes a month below that average. Beside each stock: Bhavik's TradingView template
"Multi-Bagger - Investment.SK" (12-month average, strength against the S&P 500, Chande momentum) as a risk check.
Look-only: nothing here can reach an order path. Missing data stays missing.
"""
from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from trading_hub.core import clock
from trading_hub.core import calendar as nyse
from trading_hub.sources import ishares, yahoo_weekly

from .paths import LISTS_DIR, data_dir

RULES = {"universe": 500, "n": 20, "keep": 40, "trend_m": 10, "min_dollar_vol": 2e6, "liq_weeks": 12,
         "sk_avg_m": 12, "sk_rs_m": 100, "sk_cmo_m": 10, "sk_in": 25.0, "sk_out": -25.0}
SPX = "^GSPC"
SEED = LISTS_DIR / "leaders_seed.csv"
EVIDENCE = LISTS_DIR / "leaders_evidence.json"
IWB_URLS = ["https://www.ishares.com/us/products/239707/ishares-russell-1000-etf/latest-holdings.csv"]
MIN_GOT = 0.95         # fewer names than this, or fewer with the pick day's close, and the old ranking is kept
SETTLE = timedelta(hours=1)          # Yahoo's closes and the closing auction need a while: a pick day is over this long after the bell
NEAR_CLOSE = timedelta(minutes=10)   # a last trade this close to the bell counts as the day's close
CHART_WEEKS = 156


# ------------------------------------------------------------------ the rule
def month_ends(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """The last weekly bar (labelled by its Monday) of each month."""
    return index[~pd.Series(index.year * 100 + index.month, index).duplicated(keep="last").to_numpy()]


def cmo(x: pd.DataFrame, n: int) -> pd.DataFrame:
    """Chande momentum: (ups - downs) / (ups + downs) over n bars, -100 to +100."""
    d = x.diff()
    up, dn = d.clip(lower=0).rolling(n, min_periods=n).sum(), (-d.clip(upper=0)).rolling(n, min_periods=n).sum()
    return 100 * (up - dn) / (up + dn)


def signals(close: pd.DataFrame, dollar_vol: pd.DataFrame, bars: pd.DatetimeIndex | None = None) -> dict[str, pd.DataFrame]:
    """Monthly tables from weekly adjusted closes and daily dollar volume. `close` holds the S&P 500 as ^GSPC."""
    R = RULES
    me = month_ends(close.index) if bars is None else bars
    m = close.ffill(limit=2).loc[me]
    spx, s = m[SPX], m.drop(columns=[SPX])
    liq = dollar_vol.reindex(columns=s.columns).rolling(R["liq_weeks"], min_periods=8).median().loc[me]
    ok = (liq > R["min_dollar_vol"]) & s.notna() & s.shift(12).notna()
    size = liq.where(ok).rank(axis=1, ascending=False)
    gain = s.shift(1) / s.shift(12) - 1
    swing = s.pct_change(fill_method=None).rolling(12).std()
    avg = s.rolling(R["trend_m"], min_periods=R["trend_m"]).mean()
    score = gain / swing.where(swing > 0)
    uni = size <= R["universe"]
    rank = score.where(uni & (s > avg)).rank(axis=1, ascending=False, method="first")
    rs = s.div(spx, axis=0)
    rs_avg = rs.rolling(R["sk_rs_m"], min_periods=R["sk_rs_m"]).mean()
    sk_avg = s.rolling(R["sk_avg_m"], min_periods=R["sk_avg_m"]).mean()
    return {"close": s, "size": size, "gain": gain, "swing": swing, "avg": avg, "score": score, "uni": uni, "rank": rank,
            "rs": rs, "rs_avg": rs_avg, "sk_avg": sk_avg, "cmo": cmo(s, R["sk_cmo_m"])}


def replay(rank: pd.DataFrame, n: int | None = None, keep: int | None = None) -> pd.DataFrame:
    """Who is held after each month-end: keep what still ranks `keep` or better, fill up to `n` from the top."""
    n, keep = n or RULES["n"], keep or RULES["keep"]
    r = rank.to_numpy(dtype=float)
    held = np.zeros(r.shape, bool)
    cur: list[int] = []
    for i in range(len(r)):
        cur = [j for j in cur if r[i, j] <= keep]
        for j in np.argsort(np.where(np.isnan(r[i]), np.inf, r[i]), kind="stable"):
            if len(cur) >= n or np.isnan(r[i, j]):
                break
            if j not in cur:
                cur.append(int(j))
        held[i, cur] = True
    return pd.DataFrame(held, rank.index, rank.columns)


# ------------------------------------------------------------------ dates (US Eastern)
def bar_close(monday) -> date:
    """The last trading day of the week that starts on this Monday."""
    d = pd.Timestamp(monday).date() + timedelta(days=4)
    while not nyse.is_trading_day(d):
        d -= timedelta(days=1)
    return d


def last_monday(y: int, m: int) -> date:
    d = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=d.weekday())


def pick_dates(today: date, closed: bool) -> tuple[date, date]:
    """(the last pick day that is over, the next one). `closed`: today's session has ended."""
    out, (y, m) = [], (today.year, today.month)
    for k in range(-2, 2):
        t = y * 12 + (m - 1) + k
        out.append(bar_close(last_monday(t // 12, t % 12 + 1)))
    past = [d for d in out if d < today or (d == today and closed)]
    return past[-1], next(d for d in out if d > past[-1])


def _closed(now) -> bool:
    """Today's closes are settled (an hour after the bell, early closes too), or there is no session today."""
    end = nyse.session_close(now.date())
    return end is None or now >= end + SETTLE


def _has_close(bars: pd.DataFrame, day: date) -> bool:
    """These bars hold that day's close: a bar for its week, and a last trade no earlier than just before the bell."""
    if pd.Timestamp(day - timedelta(days=day.weekday())) not in bars.index:
        return False
    at = bars.attrs.get("traded")
    return at is None or datetime.fromtimestamp(at, UTC) >= nyse.session_close(day) - NEAR_CLOSE


# ------------------------------------------------------------------ names and download
def seed() -> dict[str, dict]:
    df = pd.read_csv(SEED, keep_default_na=False)
    return {r.ticker: {"name": r.name_, "sector": r.sector or None} for r in df.itertuples()}


def names(get=None) -> tuple[dict[str, dict], str | None]:
    """The seed list plus today's Russell 1000 (iShares IWB), so new listings join. A failed download is said, not hidden."""
    out = seed()
    try:
        rows, _asof, _url = ishares.fetch_holdings(IWB_URLS, get=get)
    except Exception as e:  # noqa: BLE001 - any source error: the seed still works, and the page says so
        return out, f"Russell 1000 list not read ({type(e).__name__}): newer listings may be missing"
    for r in rows:
        out[r["ticker"]] = {"name": r["name"].title() if r["name"].isupper() else r["name"], "sector": r["sector"] or None, "listed": True}
    return out, None


def _clean(x, d=4):
    if x is None or isinstance(x, str | bool | int):
        return x
    x = float(x)
    return round(x, d) if math.isfinite(x) else None


def build(bars: dict[str, pd.DataFrame], meta: dict[str, dict], today: date, closed: bool,
          traits: dict[str, dict] | None = None) -> dict:
    """The saved page: today's basket, who came and went, the best 40, all 500 for the map, and weekly charts."""
    close = pd.DataFrame({t: b["close"] for t, b in bars.items()}).sort_index()
    dv = pd.DataFrame({t: b["close_raw"] * b["volume"] / 5 for t, b in bars.items()}).reindex(close.index)
    if SPX not in close:
        raise RuntimeError("no S&P 500 bars: strength against the market can't be measured")
    pick, nxt = pick_dates(today, closed)
    pick_bar = pd.Timestamp(pick - timedelta(days=pick.weekday()))
    ends = month_ends(close.index)
    ends = ends[ends <= pick_bar]
    if not len(ends) or ends[-1] != pick_bar:
        raise RuntimeError(f"the bars stop before the last pick day, {pick}")
    s = signals(close, dv, ends)
    held = replay(s["rank"])
    now_i = close.index[-1]
    preview = signals(close, dv, ends if now_i == pick_bar else ends[ends < now_i].append(pd.DatetimeIndex([now_i])))
    i, last = len(ends) - 1, ends[-1]
    cur = held.loc[last]
    before = held.iloc[i - 1] if i else cur & False
    rk, rk_now = s["rank"].loc[last], preview["rank"].iloc[-1]
    px = close.ffill(limit=2).iloc[-1]
    uni = s["uni"].loc[last]

    def row(t: str) -> dict:
        h, j = held[t].to_numpy(), i
        while j > 0 and h[i] and h[j - 1]:
            j -= 1
        c, a, k, r, ra = (s[x][t].iloc[-1] for x in ("close", "sk_avg", "cmo", "rs", "rs_avg"))
        out = {"t": t, "name": meta.get(t, {}).get("name"), "sector": meta.get(t, {}).get("sector"),
               "rank": _clean(rk.get(t), 0), "rank_now": _clean(rk_now.get(t), 0), "gain": _clean(s["gain"][t].iloc[-1]),
               "swing": _clean(s["swing"][t].iloc[-1] * math.sqrt(12)), "price": _clean(px.get(t), 2),
               "avg": _clean(s["avg"][t].iloc[-1], 2), "above": bool(c > s["avg"][t].iloc[-1]) if pd.notna(c) else None,
               "held": bool(cur.get(t, False)),
               "sk": {"avg": None if pd.isna(a) or pd.isna(c) else bool(c > a), "rs": None if pd.isna(ra) else bool(r > ra),
                      "cmo": _clean(k, 1)}}
        if out["held"]:
            p0 = s["close"][t].iloc[j]
            out.update(since=str(bar_close(ends[j])), since_gain=_clean(px[t] / p0 - 1), new=j == i)
        if traits is not None:
            out["traits"] = traits.get(t)
        return out

    top = [t for t in rk.dropna().sort_values().index if rk[t] <= RULES["keep"]]
    basket = sorted(cur.index[cur], key=lambda t: rk[t])
    rows = {t: row(t) for t in dict.fromkeys(basket + top)}
    weeks = close.index[-CHART_WEEKS:]
    charts = {t: [_clean(x, 2) for x in close[t].reindex(weeks)] for t in rows}
    dots = [[t, _clean(100 * s["swing"][t].iloc[-1] * math.sqrt(12), 1), _clean(100 * s["gain"][t].iloc[-1], 1)]
            for t in uni.index[uni] if t not in rows and pd.notna(s["swing"][t].iloc[-1])]
    return {"at": time.time(), "bars_to": str(bar_close(now_i) if closed or bar_close(now_i) < today else today),
            "pick_day": str(pick), "next_pick": str(nxt), "basket": basket, "top": top, "rows": rows, "dots": dots,
            "came": [t for t in basket if not before.get(t, False)], "left": [t for t in before.index[before] if not cur.get(t, False)],
            "weeks": [str(w.date()) for w in weeks], "charts": charts, "n_universe": int(uni.sum())}


# ------------------------------------------------------------------ company accounts (Yahoo): context, not part of the pick
def traits_of(acc: dict | None) -> dict | None:
    """Profitability, growth of the company's assets and new shares, from the last two yearly accounts."""
    if not acc:
        return None
    ta = acc.get("annualTotalAssets") or {}
    ys = sorted(ta)
    if len(ys) < 2 or ta[ys[-1]] <= 0 or ta[ys[-2]] <= 0:
        return None
    a, b = ys[-2], ys[-1]

    def v(k, y):
        return (acc.get("annual" + k) or {}).get(y)
    gp, op, sh0, sh1 = v("GrossProfit", b), v("OperatingIncome", b), v("OrdinarySharesNumber", a), v("OrdinarySharesNumber", b)
    out = {"year": b, "gross": None if gp is None else gp / ta[b], "operating": None if op is None else op / ta[b],
           "assets_up": ta[b] / ta[a] - 1, "shares_up": sh1 / sh0 - 1 if sh0 and sh1 else None}
    out["burning"] = None if out["operating"] is None else bool(out["operating"] < 0 and out["assets_up"] > 0.2)
    return {k: _clean(x) for k, x in out.items()}


def path() -> Path:
    return data_dir() / "leaders.json"


_SHAPE = {"at": int | float, "bars_to": str, "pick_day": str, "next_pick": str, "basket": list, "top": list, "rows": dict, "dots": list,
          "came": list, "left": list, "weeks": list, "charts": dict}


def load() -> dict | None:
    """The saved ranking, or None when there is none or the file is damaged or of another shape: it is then ranked again."""
    try:
        d = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or any(not isinstance(d.get(k), t) for k, t in _SHAPE.items()):
        return None
    return d if d["basket"] and all(isinstance(d["rows"].get(t), dict) and t in d["charts"] for t in d["basket"]) else None


def evidence() -> dict:
    return json.loads(EVIDENCE.read_text(encoding="utf-8"))


def refresh(get=None, workers: int = 6, now=None) -> dict:
    """Download weekly bars for every name (about a minute), rank them, save the page. Raises, and keeps the old page, when
    too few names came back or too few have the pick day's close. `now` is read once, before the download: a pick day that
    settles meanwhile is simply picked by the next run."""
    now = now or clock.now_et()
    meta, note = names(get)
    want = [*meta, SPX]
    with ThreadPoolExecutor(workers) as ex:
        got = dict(zip(want, ex.map(lambda t: yahoo_weekly.weekly_or_none(t, get=get), want), strict=True))
    bars = {t: b for t, b in got.items() if b is not None}
    today, closed = now.date(), _closed(now)
    pick = pick_dates(today, closed)[0]
    # counted on today's Russell 1000 when it was read: names on the saved list disappear over the years (takeovers)
    core = [t for t in meta if meta[t].get("listed")] or list(meta)
    have = [t for t in core if t in bars]
    if len(have) < MIN_GOT * len(core):
        raise RuntimeError(f"Yahoo gave bars for {len(have)} of {len(core)} stocks: the old ranking is kept")
    whole = sum(_has_close(bars[t], pick) for t in have)
    if whole < MIN_GOT * len(core) or (SPX in bars and not _has_close(bars[SPX], pick)):
        raise RuntimeError(f"Yahoo has the close of {pick} for only {whole} of {len(core)} stocks so far: the old ranking is kept")
    out = build(bars, meta, today, closed)
    with ThreadPoolExecutor(workers) as ex:
        acc = dict(zip(out["rows"], ex.map(lambda t: yahoo_weekly.accounts_or_none(t, get=get), out["rows"]), strict=True))
    for t, r in out["rows"].items():
        r["traits"] = traits_of(acc[t])
    out.update(note=note, asked=len(want), got=len(bars))
    p = path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, allow_nan=False), encoding="utf-8")
    tmp.replace(p)
    return out


def due(now=None) -> bool:
    """True when nothing is saved, a pick day has passed since, or the saved bars are over six days old."""
    now = now or clock.now_et()
    d = load()
    if not d:
        return True
    return d["pick_day"] != str(pick_dates(now.date(), _closed(now))[0]) or time.time() - d["at"] > 6 * 86400


def view(now=None) -> dict:
    d = load()
    ev, rules = evidence(), dict(RULES)
    if d is None:
        return {"status": "none", "evidence": ev, "rules": rules}
    return {"status": "ok", **d, "due": due(now), "evidence": ev, "rules": rules}
