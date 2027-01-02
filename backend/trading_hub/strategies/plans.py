"""Trade plans in dot points, and the flashcards made from them (1 Jan 2027, Bhavik: "all the trade plans in dot points ... don't give me text dump").

The words are plans.yaml. Every number that a rule in the hub applies is a {placeholder} there and is read here from the code
that applies it, his own settings included, so the page can't say one thing and a real trade's plan another. Read-only.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from trading_hub.index import board, f49
from trading_hub.review import a14_scoring
from trading_hub.risk import exposure, switch
from trading_hub.risk.plans import CARDS
from trading_hub.stocks import bounce, dips, exits, falling, ideas, leaders, trend6
from trading_hub.stocks import trade_stand as TS  # noqa: N812

PATH = Path(__file__).resolve().parent / "plans.yaml"
GROUPS = [{"id": "index", "label": "Index", "say": "SPX and RUT options"}, {"id": "options", "label": "Options", "say": "Options on stocks and ETFs"},
          {"id": "shares", "label": "Shares", "say": "Shares and ETFs"}, {"id": "falling", "label": "Falling", "say": "When the market falls"}]
PARTS = ("when", "avoid", "entry", "setup", "manage", "turn")
KINDS = ("target", "stop", "close", "market", "time", "none")
PROOF = {"tested": "Tested", "partly": "Partly tested", "judgement": "Judgement"}
NOTE = {"paused": "Paused: the hub doesn't offer it now. Kept here to know, not to trade.", "watch": "Watch only: the hub follows its results but doesn't offer it."}


def _n(x: float) -> str:
    return f"{abs(x):g}"


def _line(x: float) -> str:
    return f"{x:.2f}"


def numbers(stocks: dict | None = None) -> dict:
    """Every number plans.yaml names, from where the hub applies it. `stocks`: the stocks settings, for the sizes he can change."""
    s = stocks or {}
    A, P, F, L, C, Z = (CARDS[k] for k in ("A14", "Put BWB", "F49", "Allantis", "TimeEdge", "TimeZone"))
    R, B = a14_scoring.rule(stop=A["stop"], time_dte=A["time_dte"]), bounce.RULES
    d, fa, six = dips.size_cfg(s.get("bounce") or {}), falling.cfg_of(s.get("falling")), trend6.cfg_of(s.get("trend_funds"))
    X = exits.SETUPS
    return {
        "ts": _line(board.TS_MAX), "hard": _line(board.TS_HARD), "front": _line(board.FRONT_MAX), "scare": _n(100 * board.SCARE_MAX), "scare_days": board.SCARE_DAYS, "fast": switch.FAST_N, "bet": _n(switch.BET_MAX), "itm": {"give": _n(((s.get("options") or {}).get("itm_diag") or {}).get("giveback_pct", 35))},
        "a14": {"tp": _n(A["tp"]), "tp_rut": _n(A["tp_by"]["RUT"]), "stop": _n(A["stop"]), "stop_line": _line(A["stop_ivts"]["SPX"]), "decide": _n(A["decide"]),
                "time": A["time_dte"], "band": _n(R["delta_band"]), "reshape": A["reshape_from"], "cap": R["cap"], "dte": R["entry_dte"], "lo": R["dte_lo"], "hi": R["dte_hi"], "nav": _n(R["stop_nav"])},
        "put_bwb": {"tp": _n(P["tp"]), "time": P["time_dte"], "long": P["below_shorts_from_dte"]},
        "f49": {"tp": _n(F["tp"]), "stop": _n(F["stop"]), "time": F["time_dte"], "cap": f49.CAP},
        "fly": {"tp": _n(L["tp"]), "stop": _n(L["stop"]), "decide": _n(L["decide"]), "market": _line(L["regime_exit"]["*"]), "days": L["max_days"], "time": L["time_dte"]},
        "cal": {"tp": _n(C["tp"]), "stop": _n(C["stop"]), "stop_tz": _n(Z["stop"]), "market": _line(C["regime_exit"]["*"]), "time": C["time_dte"], "time_tz": Z["time_dte"]},
        "zebra": {"time": TS.TIME_DTE, "wide": _n(ideas.WIDE), "tv": _n(ideas.TIME_VALUE)}, "spread": {"lo": TS.SPREAD_TAKE[0], "hi": TS.SPREAD_TAKE[1], "time": TS.TIME_DTE}, "put": {"take": TS.PUT_TAKE, "time": TS.PUT_DTE, "csp_min": _n((s.get("options") or {}).get("csp_min_credit_pct", 1.5)), "width_min": _n((s.get("options") or {}).get("put_spread_min_credit_pct", 12))},
        "diag": {"left_lo": TS.ROLL_LEFT[0], "left_hi": TS.ROLL_LEFT[1], "roll_lo": TS.ROLL_DTE[0], "roll_hi": TS.ROLL_DTE[1], "take_lo": TS.CAMPAIGN_TAKE[0], "take_hi": TS.CAMPAIGN_TAKE[1], "stop": _n(TS.CAMPAIGN_STOP)},
        "dip": {"trend": B["trend_len"], "slope": B["slope_len"], "rsi_in": _n(B["rsi_in"]), "rsi_out": _n(B["rsi_out"]), "pctb": _line(B["pctb_max"]), "stoch": _n(B["stoch_max"]), "hold": B["max_hold"], "dte": B["dte"],
                "short": _n(100 * B["short_delta"]), "risk": _n((s.get("bounce") or {}).get("risk_pct", 3)), "size": _n(d["size_pct"]), "strict": _n(d["strict_pct"])},
        "scan": {"heavy": _n((s.get("rules") or {}).get("heavy_vol", 1.5)), "strong": _n((s.get("rules") or {}).get("strong_vol", 2.0))}, "risk": {"lo": _n(exits.RISK_PCT[0]), "hi": _n(exits.RISK_PCT[1])},
        "brk": {"atr": _n(X["BRK26"]["stop_atr"])}, "wash": {"atr": _n(X["WASH"]["stop_atr"]), "r": _n(X["WASH"]["target_r"]), "review": X["WASH"]["review"]},
        "lead": {"n": leaders.RULES["n"], "keep": leaders.RULES["keep"]}, "six": {"look": trend6.LOOK, "pct": _n(six["fund_pct"])}, "mes": {"n": exposure.TREND_N, "band": _n(100 * exposure.BAND)},
        "fall": {"pct": _n(fa["fund_pct"]), "drift": _n(fa["drift_pct"]), "risk": _n(fa["put_risk_pct"]), "dte": falling.DTE, "buy": _n(100 * falling.BUY_DELTA), "sell": _n(100 * falling.SELL_DELTA), "hold": falling.HOLD},
    }


def _gauge(pid: str) -> dict | None:
    """The card's lines on one scale, for the picture: {stop, decide, target, of, stop_of: the one index that has the stop}. Only where they are fixed percentages of one thing."""
    card = {"a14": "A14", "f49": "F49", "fly_diagonal": "Allantis", "calendars": "TimeEdge"}.get(pid)
    if card:
        c = CARDS[card]
        return {"stop": c["stop"], "decide": c.get("decide"), "target": c["tp"], "of": "margin", "stop_of": "RUT" if c.get("stop_ivts") else None}
    if pid in ("pmcc", "itm_diag"):
        return {"stop": TS.CAMPAIGN_STOP, "decide": None, "target": TS.CAMPAIGN_TAKE[0], "of": "the long call's cost"}
    return None


CHANGED = "2027-01-02"      # the day the plans below `was` changed


def _exit(rows: list, fill) -> list[dict]:
    return [{"kind": k, "text": fill(x)} for k, x in rows]


def _was(p: dict) -> dict | None:
    """The parts that read differently before CHANGED, as they were. Plain words: the old numbers are no rule of the hub any more."""
    w = p.get("was")
    return {"until": CHANGED, **{k: _exit(v, str) if k == "exit" else v for k, v in w.items()}} if w else None


def build(rows: list[dict], stocks: dict | None = None) -> dict:
    """{groups, rows}. `rows`: library.text(), whose name, status and test a strategy keeps when it is in both files."""
    v, lib, out = numbers(stocks), {r["id"]: r for r in rows}, []
    fill = lambda x: x.format(**v)  # noqa: E731
    for p in yaml.safe_load(PATH.read_text(encoding="utf-8")):
        r = lib.get(p["id"])
        own = {"name": r["name"], "say": r["say"], "wants": r["wants"], "status_label": r["status_label"], "tone": r["tone"], "test": p.get("test") or r["edge"]["label"], "note": NOTE.get(r["status"])} if r else {
            "name": p["name"], "say": p["say"], "wants": p["wants"], "status_label": p["status"][0], "tone": p["status"][1], "test": p["test"], "note": None}
        out.append({"id": p["id"], "group": p["group"], "open": p["open"], **own, "library": bool(r), **{k: [fill(x) for x in p[k]] for k in PARTS},
                    "exit": _exit(p["exit"], fill), "was": _was(p), "why": p.get("why"), "proof": [PROOF[x] for x in p["proof"]], "gauge": _gauge(p["id"]), "sketch": p.get("sketch"), "shape": p.get("shape")})
    return {"groups": GROUPS, "rows": out}
