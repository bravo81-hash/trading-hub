"""Structurer record (G10b) and the income tool log (G10d): paper record of the Options Structurer's own cards and
of the ITM diagonal (income) cards, scored later. Look-only. Ported from PV scanner/options_journal.py; rows live in the
hub database (options_cards, income_cards). C6's structurer calls `record` / `record_income` on live (non-demo) runs.

P/L is a HOLD-TO-EXPIRY BASELINE: the card rules take 50-75% of max profit early, so this is not what following the
rules would have made. Calendars/diagonals are not scored at expiry (the long leg is still open): ret20 only.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

COLS = ["date", "ticker", "state", "key", "name", "liquidity", "account", "spot", "net_mid", "net_nat", "max_loss",
        "max_profit", "legs", "expiry", "source", "ret20", "close_exp", "pnl_exp", "pnl_pct", "status", "one_sided", "hedge"]
REAL = {"spot", "net_mid", "net_nat", "max_loss", "max_profit", "ret20", "close_exp", "pnl_exp", "pnl_pct", "one_sided", "hedge"}
TABLE = "options_cards"
BASELINE = "hold-to-expiry baseline"
DEDUPE_DAYS = 10
INCOME_KEYS = {"itm_diag"}
INCOME_TABLE = "income_cards"
INCOME_COLS = ["date", "ticker", "key", "account", "liquidity", "spot", "net_mid", "net_nat", "leaps_strike", "leaps_expiry",
               "short_strike", "short_expiry", "collected", "net_delta", "upside_loss", "source", "status", "entry"]
INCOME_REAL = {"spot", "net_mid", "net_nat", "leaps_strike", "short_strike", "collected", "net_delta", "upside_loss"}


# from: PV scanner/options_journal.py:49 (record)
def record(db, result: dict) -> int:
    """Log every card of a structurer result. Re-running the same day replaces that day's row."""
    if not result or result.get("demo"):
        return 0
    n = 0
    con = db.con
    with db.lock, con:
        for r in result.get("rows", []):
            cs = r["cs"]
            for st in r.get("top", []):
                if st.get("key") in INCOME_KEYS:          # v2.4.5: the income tool has its own log (record_income)
                    continue
                legs = [{k: l[k] for k in ("qty", "right", "strike", "expiry", "dte")} for l in st["legs"]]
                first = min(l["expiry"] for l in st["legs"])
                one_sided = int(any(l.get("stale") for l in st["legs"]))
                hedge = int(cs["state"] == "Hedge Candidate")
                con.execute(f"INSERT OR REPLACE INTO {TABLE} ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))})",
                            (cs["date"], cs["ticker"], cs["state"], st["key"], st["name"], st["liquidity"], result.get("account", ""),
                             st["spot"], st["net_mid"], st["net_nat"], st["max_loss"], st["max_profit"], json.dumps(legs), first,
                             (r.get("chain") or {}).get("source", ""), None, None, None, None, "open", one_sided, hedge))
                n += 1
    return n


# from: PV scanner/options_journal.py:94 (record_income)
def record_income(db, result: dict) -> int:
    """Paper-log ITM diagonal cards on their own (kept out of the PV evidence and the structurer record).
    `collected` = the short call's extrinsic at the card, the base for the time-value monitor. v2.4.6: only PASS / CHECK
    cards, and one per ticker per cycle: no new card while an earlier one's short call has not expired (a same-day
    re-run still replaces its own row)."""
    if not result or result.get("demo"):
        return 0
    n = 0
    con = db.con
    with db.lock, con:
        for r in result.get("rows", []):
            cs = r["cs"]
            for st in r.get("top", []):
                if st.get("key") not in INCOME_KEYS or st.get("liquidity") not in ("PASS", "CHECK"):
                    continue
                if (r.get("income_watch") or {}).get("source") == "Position":
                    continue                                   # a real position is tracked from TWS, not from a paper card
                prior = con.execute(f"SELECT date FROM {INCOME_TABLE} WHERE ticker=? AND short_expiry>=? AND date<>? LIMIT 1",
                                    (cs["ticker"], cs["date"], cs["date"])).fetchone()
                if prior:
                    continue                                   # this cycle already has its card
                x = st.get("extra") or {}
                con.execute(f"INSERT OR REPLACE INTO {INCOME_TABLE} ({', '.join(INCOME_COLS)}) VALUES "
                            f"({', '.join('?' * len(INCOME_COLS))})",
                            (cs["date"], cs["ticker"], st["key"], result.get("account", ""), st["liquidity"], st["spot"],
                             st["net_mid"], st["net_nat"], x.get("leaps_strike"), x.get("leaps_expiry"), x.get("short_strike"),
                             x.get("short_expiry"), x.get("short_extrinsic"), x.get("net_delta"), x.get("upside_loss"),
                             (r.get("chain") or {}).get("source", ""), "open", x.get("entry_kind") or "range"))
                n += 1
    return n


# from: PV scanner/options_journal.py:127 (open_income)
def open_income(db, ticker: str, today: str | None = None) -> dict | None:
    """The oldest logged ITM diagonal for `ticker` whose short call has not expired (the cycle the monitor tracks), or None."""
    con = db.con
    q = f"SELECT {', '.join(INCOME_COLS)} FROM {INCOME_TABLE} WHERE ticker=?"
    args = [ticker.upper()]
    if today:
        q += " AND short_expiry>=?"
        args.append(today)
    row = con.execute(q + " ORDER BY date ASC LIMIT 1", args).fetchone()      # the oldest unexpired card = this cycle
    return dict(zip(INCOME_COLS, row)) if row else None


# from: PV scanner/options_journal.py:140 (load_income)
def load_income(db) -> pd.DataFrame:
    con = db.con
    with db.lock:
        df = pd.read_sql_query(f"SELECT * FROM {INCOME_TABLE} ORDER BY date DESC, ticker", con)
    return df


# from: PV scanner/options_journal.py:147 (_payoff)
def _payoff(legs: list[dict], S: float) -> float:
    return sum(l["qty"] * (max(S - l["strike"], 0) if l["right"] == "C" else max(l["strike"] - S, 0)) for l in legs)


# from: PV scanner/options_journal.py:151 (fill_outcomes)
def fill_outcomes(db, frames: dict) -> int:
    """Fill ret20 and the at-expiry P/L from daily bars (any frame with a Close column)."""
    con = db.con
    rows = con.execute(f"SELECT date, ticker, state, key, account, legs, expiry, net_nat, max_loss, ret20, pnl_exp FROM {TABLE} "
                       "WHERE ret20 IS NULL OR (pnl_exp IS NULL AND status != 'not scored')").fetchall()
    done = 0
    with db.lock, con:
        for d, t, state, key, acct, legs_j, exp, net_nat, max_loss, ret20, pnl in rows:
            f = frames.get(t)
            if f is None and t in ("SPX", "RUT", "NDX"):
                f = frames.get("^" + t)
            if f is None or not len(f):
                continue
            close = f["Close"].astype(float)
            idx = close.index
            pos = idx.searchsorted(pd.Timestamp(d), side="right") - 1
            if pos < 0:
                continue
            upd = {}
            if ret20 is None and pos + 20 < len(close):
                upd["ret20"] = round((close.iloc[pos + 20] / close.iloc[pos] - 1) * 100, 3)
            legs = json.loads(legs_j)
            multi_exp = len({l["expiry"] for l in legs}) > 1
            if pnl is None and (multi_exp or net_nat is None):   # no real entry price: nothing to score
                upd["status"] = "not scored"
            elif pnl is None and pd.Timestamp(exp) <= idx[-1]:
                pe = idx.searchsorted(pd.Timestamp(exp), side="right") - 1
                S = float(close.iloc[pe])
                p = _payoff(legs, S) - float(net_nat)
                upd.update(close_exp=round(S, 4), pnl_exp=round(p, 4),
                           pnl_pct=round(p / max_loss * 100, 1) if max_loss else None, status="expired")
            if upd:
                sets = ", ".join(f"{k}=?" for k in upd)
                con.execute(f"UPDATE {TABLE} SET {sets} WHERE date=? AND ticker=? AND state=? AND key=? AND account=?",
                            (*upd.values(), d, t, state, key, acct))
                done += 1
    return done


# from: PV scanner/options_journal.py:191 (load)
def load(db) -> pd.DataFrame:
    con = db.con
    with db.lock:
        df = pd.read_sql_query(f"SELECT * FROM {TABLE} ORDER BY date DESC, ticker", con)
    return df


# from: PV scanner/options_journal.py:198 (dedupe)
def dedupe(df: pd.DataFrame, days: int = DEDUPE_DAYS) -> pd.DataFrame:
    """One card per ticker + structure per `days` trading days (the first one counts), like the PV journal."""
    if df is None or df.empty:
        return df
    d = df.copy()
    d["_dt"] = pd.to_datetime(d["date"]).dt.date
    keep = []
    for _, g in d.sort_values("date").groupby(["ticker", "key"], sort=False):
        last = None
        for i, r in g.iterrows():
            if last is None or np.busday_count(last, r["_dt"]) >= days:
                keep.append(i)
                last = r["_dt"]
    return d.loc[sorted(keep)].drop(columns="_dt")


# from: PV scanner/options_journal.py:214 (summary)
def summary(df: pd.DataFrame, min_n: int = 30, days: int = DEDUPE_DAYS) -> dict:
    """v2.4 (re-review B): PASS cards scored on their own; cards with any one-sided leg left out; one card per ticker +
    structure per `days` trading days. by_structure rows carry a 'status' of 'PASS' or 'CHECK/FAIL'.
    P/L columns are a hold-to-expiry baseline."""
    empty = {"n": 0, "n_logged": 0, "n_one_sided": 0, "n_repeats": 0, "by_structure": [], "by_state": [], "basis": BASELINE}
    if df is None or df.empty:
        return empty
    n_logged = int(len(df))
    one = df["one_sided"].fillna(1).astype(float) > 0 if "one_sided" in df else pd.Series(False, index=df.index)
    clean = df[~one]
    dd = dedupe(clean, days)
    out = {"n": int(len(dd)), "n_logged": n_logged, "n_one_sided": int(one.sum()),
           "n_repeats": int(len(clean) - len(dd)), "by_structure": [], "by_state": [], "basis": BASELINE}
    if dd.empty:
        return out
    dd = dd.assign(status=np.where(dd["liquidity"] == "PASS", "PASS", "CHECK/FAIL"))
    for (name, status), g in dd.groupby(["name", "status"]):
        sc = g.dropna(subset=["pnl_pct"])
        out["by_structure"].append({"structure": name, "status": status, "cards": int(len(g)), "scored": int(len(sc)),
                                    "avg_pnl_pct": None if sc.empty else round(float(sc["pnl_pct"].mean()), 1),
                                    "win_rate": None if sc.empty else round(float((sc["pnl_exp"] > 0).mean() * 100), 1),
                                    "judge": "too few to judge" if len(sc) < min_n else ""})
    out["by_structure"].sort(key=lambda r: (r["status"] != "PASS", r["structure"]))
    for st, g in dd.drop_duplicates(["date", "ticker", "state"]).groupby("state"):
        r = g.dropna(subset=["ret20"])
        out["by_state"].append({"state": st, "cards": int(len(g)), "finished": int(len(r)),
                                "avg_ret20": None if r.empty else round(float(r["ret20"].mean()), 2),
                                "judge": "too few to judge" if len(r) < min_n else ""})
    return out
