"""Ready-made trades for the modeler: the hub's own stock cards by their deltas, a few plain ones, and for SPX and RUT the best
structure per strategy the hub's board has today.

A stock card here is only its shape (the deltas and days on its card, stocks/defaults.yaml and options_structures.py): Find ideas
also looks at the chart, the liquidity and the credit. `card`: the hub has rules for it. The others are plain structures he may
want to look at; the hub never tested them and says so.
"""
from __future__ import annotations

from datetime import datetime

from trading_hub.core import clock

from . import chain as C

# key: (name, what it is for, hub card?, {slot: (min days, max days, aim)}, [(qty, right, slot, call or put delta, side of the first leg)])
STOCK = {
    "zebra": ("ZEBRA", "Moves like 100 shares, loss capped", True, {"m": (55, 95, 75)}, [(2, "C", "m", .70, 0), (-1, "C", "m", .50, 1)]),
    "bull_call": ("Bull call spread", "Up, for a small fixed cost", True, {"m": (55, 95, 75)}, [(1, "C", "m", .50, 0), (-1, "C", "m", .28, 1)]),
    "diagonal": ("Call diagonal", "Slowly up, rent from the short call", True, {"f": (110, 150, 130), "n": (24, 45, 35)}, [(1, "C", "f", .70, 0), (-1, "C", "n", .30, 1)]),
    "itm_diag": ("Income diagonal", "Sideways: sells time value every 2-3 weeks", True, {"l": (300, 560, 420), "s": (12, 24, 17)}, [(1, "C", "l", .86, 0), (-1, "C", "s", .67, 1)]),
    "csp": ("Short put", "Paid to wait for a lower price", True, {"n": (24, 45, 35)}, [(-1, "P", "n", -.20, 0)]),
    "bull_put": ("Bull put spread", "Not down: the short put with its loss capped", True, {"n": (24, 45, 35)}, [(-1, "P", "n", -.20, 0), (1, "P", "n", -.05, -1)]),
    "long_call": ("Long call", "Up, and soon", False, {"m": (55, 95, 75)}, [(1, "C", "m", .60, 0)]),
    "bear_put": ("Bear put spread", "Down, for a fixed cost", False, {"m": (55, 95, 75)}, [(1, "P", "m", -.50, 0), (-1, "P", "m", -.25, -1)]),
    "long_put": ("Long put", "Down, or insurance for shares", False, {"m": (55, 95, 75)}, [(1, "P", "m", -.40, 0)]),
}
INDEX = {
    "bull_put": ("Put spread", "Not down, loss capped", False, {"n": (24, 45, 35)}, [(-1, "P", "n", -.20, 0), (1, "P", "n", -.10, -1)]),
    "bear_put": ("Put debit spread", "Down, for a fixed cost", False, {"n": (24, 60, 45)}, [(1, "P", "n", -.40, 0), (-1, "P", "n", -.20, -1)]),
}
BOARD = {"a14": ("A14 put BWB", "Calm or up, room below"), "f49": ("F49 tent", "A slow fall to one straddle below"),
         "fly": ("Fly + call diagonal", "Near the price, with an upside leg"), "put_bwb": ("FLY put BWB", "Calm or up, longer dated")}
KIND_OF = {"call_spread": "bull_call", "short_put": "csp", "put_spread": "bull_put", "zebra": "zebra", "diagonal": "diagonal"}


class NoShape(ValueError):
    """This structure can't be built now; the message says why."""


def board_rows(board: dict | None, sym: str) -> dict[str, dict]:
    """{family: the board's best row for this index}."""
    out: dict = {}
    for r in (board or {}).get("rows") or []:
        if r.get("sym") == sym and r.get("family") in BOARD and r.get("legs") and (r["family"] not in out or (r.get("score") or 0) > (out[r["family"]].get("score") or 0)):
            out[r["family"]] = r
    return out


def menu(ticker: str, best: dict) -> list[dict]:
    """What he can start from: [{key, name, say, card, ok, why}]."""
    plain = [{"key": k, "name": v[0], "say": v[1], "card": v[2], "ok": True, "why": None} for k, v in (INDEX if C.is_index(ticker) else STOCK).items()]
    if not C.is_index(ticker):
        return plain
    return [{"key": k, "name": n, "say": s, "card": True, "ok": k in best,
             "why": None if k in best else f"the board has no {n} on {ticker} now: read its options on Today first"} for k, (n, s) in BOARD.items()
            if k in best or ticker == "SPX" or k in ("a14", "f49")] + plain


def expiries(chain: dict, shape: str, now: datetime) -> dict[str, str]:
    """{slot: expiry} for a structure picked by delta."""
    spec = (INDEX if C.is_index(chain["ticker"]) else STOCK).get(shape)
    if spec is None:
        raise NoShape("the hub doesn't know this structure")
    out, today = {}, clock.us_date(now)
    for slot, (lo, hi, aim) in spec[3].items():
        if (e := C.pick_expiry(chain["listed"], lo, hi, aim, today)) is None:
            raise NoShape(f"{spec[0]} needs an expiry {lo} to {hi} days away, and {chain['ticker']} has none listed")
        out[slot] = e
    return out


def build(chain: dict, shape: str, now: datetime) -> list[dict]:
    """One lot of the structure on this chain. Its expiries' strips must have been read."""
    return pick(chain, (INDEX if C.is_index(chain["ticker"]) else STOCK)[shape], expiries(chain, shape, now))


def pick(chain: dict, spec: tuple, slots: dict[str, str]) -> list[dict]:
    """The legs of a structure (a row of STOCK or INDEX) on these expiries, each at the strike nearest its delta."""
    legs: list[dict] = []
    for qty, right, slot, aim, side in spec[4]:
        rows = [(k, q) for (e, k, r), q in chain["quotes"].items() if e == slots[slot] and r == right and q["mid"] is not None and q["delta"] is not None
                and (not side or side * (k - legs[0]["strike"]) > 0)]
        if not rows:
            raise NoShape(f"no strike with a bid and an ask for the {'short' if qty < 0 else 'long'} {'call' if right == 'C' else 'put'}, {slots[slot]}")
        k = min(rows, key=lambda x: (round(abs(x[1]["delta"] - aim), 3), x[0]))[0]
        legs.append({"qty": qty, "right": right, "strike": k, "expiry": slots[slot]})
    return legs


def from_board(row: dict, chain: dict) -> list[dict]:
    if any(not C.REACH[0] * chain["spot"] <= float(lg["strike"]) <= C.REACH[1] * chain["spot"] for lg in row["legs"]):
        raise NoShape(f"the board's {BOARD[row['family']][0]} was worked out at another index level: refresh it on Today first")
    return [{"qty": int(lg["qty"]), "right": lg["right"], "strike": float(lg["strike"]), "expiry": C.key(lg["expiry"], 0, "C")[0]} for lg in row["legs"]]


def strategy_of(ticker: str, legs: list[dict], hint: str | None, spot: float | None = None) -> str:
    """The strategy a ticket of these legs should carry, so Stage checks it by the right card: the structure he started from as
    long as the legs still have its shape, else what the legs are, else "custom". A shape stretched out of all proportion is custom too:
    a ZEBRA whose short call is nowhere near the price (`spot`), a put butterfly with one wing over four times the other."""
    if not C.is_index(ticker):
        from trading_hub.stocks import trade_stand as TS  # noqa: N812
        kind = KIND_OF.get(TS.shape_of([{**x, "qty": float(x["qty"])} for x in legs])[0], "custom")
        if kind == "zebra" and spot and not 0.85 * spot <= next(x["strike"] for x in legs if x["qty"] < 0) <= 1.15 * spot:
            return "custom"
        return "itm_diag" if kind == "diagonal" and hint == "itm_diag" else kind
    puts = sorted((x for x in legs if x["right"] == "P"), key=lambda x: -x["strike"])
    bwb = (len(legs) == 3 and len(puts) == 3 and len({x["expiry"] for x in legs}) == 1 and puts[0]["qty"] > 0
           and puts[0]["qty"] == puts[2]["qty"] and puts[1]["qty"] == -2 * puts[0]["qty"])
    if bwb:
        a, b = puts[0]["strike"] - puts[1]["strike"], puts[1]["strike"] - puts[2]["strike"]
        bwb = 0 < a <= 4 * b and b <= 4 * a
    if hint in ("a14", "f49", "put_bwb") and bwb:
        return hint
    if hint == "fly" and len(legs) == 5 and len(puts) == 3 and len({x["expiry"] for x in legs}) == 2:
        return hint
    return "custom"
