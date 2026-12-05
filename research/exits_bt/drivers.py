"""Driver map for the held stock/ETF positions: 120-session correlation and beta of daily returns against the market,
the sector ETF and macro series (10-year yield change, dollar, crude, gold). Daily bars: PV's Yahoo cache (stocks) and
options-desk desk.db (ETFs, ^TNX, DX-Y.NYB, CL=F). Information for the roadmaps, not a signal test."""
import sqlite3
import sys

import numpy as np
import pandas as pd

STK = sys.argv[1] if len(sys.argv) > 1 else "/tmp/stk"
DB = "/tmp/bt/desk_pc.db"
con = sqlite3.connect(DB)


def dbs(sym):
    r = con.execute("select date, c from bars_daily where symbol=? order by date", (sym + "|adj",)).fetchall() or \
        con.execute("select date, c from bars_daily where symbol=? order by date", (sym,)).fetchall()
    return pd.Series({pd.Timestamp(d): v for d, v in r}, dtype=float)


def px(sym):
    try:
        return pd.read_parquet(f"{STK}/{sym}.parquet")["Close"].astype(float)
    except Exception:
        return dbs(sym)


MAP = {  # ticker: (sector / peer ETF, peers, macro drivers)
    "AAPL": ("XLK", ["MSFT", "QQQ"], ["^TNX", "DX-Y.NYB"]),
    "CVX": ("XLE", ["XOM"], ["CL=F", "^TNX"]),
    "DIS": ("XLC", ["NFLX", "XLY"], ["^TNX"]),
    "GLD": ("GLD", [], ["DX-Y.NYB", "^TNX"]),
    "GOOGL": ("XLC", ["META", "QQQ"], ["^TNX"]),
    "INTC": ("SMH", ["AMD", "NVDA"], ["^TNX"]),
    "JNJ": ("XLV", ["MRK", "XLP"], ["^TNX"]),
    "NFLX": ("XLC", ["DIS", "QQQ"], ["^TNX"]),
    "NKE": ("XLY", ["LULU", "ROST"], ["DX-Y.NYB", "^TNX"]),
    "NVDA": ("SMH", ["AMD", "AVGO"], ["^TNX"]),
    "PANW": ("QQQ", ["CRWD", "FTNT"], ["^TNX"]),
    "TSCO": ("XLY", ["HD", "ROST"], ["^TNX"]),
}
spy = px("SPY")
rows = []
for t, (sec, peers, mac) in MAP.items():
    s = px(t)
    r = np.log(s).diff()
    out = {"ticker": t}
    for name in ["SPY", sec] + peers + mac:
        x = dbs(name) if name in ("^TNX", "DX-Y.NYB", "CL=F") else px(name)
        rx = x.diff() if name == "^TNX" else np.log(x).diff()  # yield: change in points
        j = pd.concat([r, rx], axis=1, join="inner").dropna().iloc[-120:]
        if len(j) < 60 or name == t:
            continue
        c = j.corr().iloc[0, 1]
        b = np.cov(j.iloc[:, 0], j.iloc[:, 1])[0, 1] / j.iloc[:, 1].var()
        out[name] = f"{c:+.2f} (b {b:+.2f})"
    s2 = s.iloc[-250:]
    sec_px = px(sec)
    rs = (s.iloc[-1] / s.iloc[-64]) / (sec_px.iloc[-1] / sec_px.iloc[-64]) - 1 if sec != t else np.nan
    rs_spy = (s.iloc[-1] / s.iloc[-64]) / (spy.iloc[-1] / spy.iloc[-64]) - 1
    out.update({"last": s.index[-1].date(), "RS63 vs sector": f"{100*rs:+.1f}%", "RS63 vs SPY": f"{100*rs_spy:+.1f}%"})
    rows.append(out)
for o in rows:
    print(o)
