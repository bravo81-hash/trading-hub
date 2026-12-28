"""Every strategy on one example trade: its picture, its figures and its plan (24 Dec 2026, Bhavik: fold the two video pages into the hub).

The text is library.yaml and not_used.yaml. The rest is worked out here with the parts a real trade uses: the Modeler's strikes and
curves, and the trade plan's rules. So this page can't say one thing and a real trade's plan another. The example is a made-up
stock at $100 with 30% volatility, or SPX at 6,000 with 16%: model prices, no market data, nothing of his.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import yaml

from trading_hub.core import clock
from trading_hub.desk import playbooks
from trading_hub.modeler import chain as C  # noqa: N812
from trading_hub.modeler import figures as F  # noqa: N812
from trading_hub.modeler import shapes as S  # noqa: N812
from trading_hub.tradeplan import odds, rules

HERE = Path(__file__).resolve().parent
STOCK, INDEX = ("EXAMPLE", 100.0, 0.30), ("SPX", 6000.0, 0.16)
STATUS = {"keep": ("Keep trading it", "g"), "small": ("Keep it small", "g"), "tight": ("Only on tight quotes", "a"), "mid": ("Only with a fill near the mid", "a"),
          "paper": ("Paper-trade it first", "a"), "unproven": ("Unproven, small only", "a"), "paused": ("Paused", "n"), "watch": ("Watch only", "n")}
RESULT = {"lost": "Tested, not worth it", "untested": "Not tested"}
_kept: dict = {}


def _yaml(name: str) -> list[dict]:
    return yaml.safe_load((HERE / name).read_text(encoding="utf-8")) or []


def text(paused: tuple = (), watch: tuple = ()) -> list[dict]:
    """library.yaml with each entry's playbook beside it. A paused family stays, marked as paused: this page explains, it offers nothing."""
    books = {r["id"]: r for r in playbooks.load()}
    out = []
    for r in _yaml("library.yaml"):
        status = "paused" if r.get("family") in paused else "unproven" if r["status"] == "paused" else "watch" if r.get("family", r["id"]) in watch else r["status"]
        word, tone = STATUS[status]
        side = lambda k: [{"text": x["text"], "video": bool(x.get("video"))} if isinstance(x, dict) else {"text": x, "video": False} for x in r[k]]  # noqa: B023, E731
        out.append({**r, "status": status, "status_label": word, "tone": tone, "good": side("good"), "bad": side("bad"), "playbook": books.get(r.get("playbook"))})
    return out


def not_used() -> list[dict]:
    return [{**r, "label": RESULT[r["result"]]} for r in _yaml("not_used.yaml")]


def _chain(index: bool, now: datetime) -> dict:
    t, spot, iv = INDEX if index else STOCK
    return C.open_demo(t, spot, iv, now)


def _index_legs(r: dict, chain: dict, now: datetime) -> list[dict]:
    today, out = clock.us_date(now), []
    for qty, right, pct, days in r["example"]["legs"]:
        e = C.pick_expiry(chain["listed"], 1, 400, days, today, friday=True)
        k = min(chain["listed"][e]["strikes"], key=lambda x: abs(x - chain["spot"] * (1 + pct / 100)))
        out.append({"qty": qty, "right": right, "strike": k, "expiry": e})
    return out


def example(r: dict, now: datetime) -> dict:
    """One lot of the strategy on its example chain: legs, risk graph, figures, plan."""
    index, today = r["group"] == "index", clock.us_date(now)
    chain = _chain(index, now)
    if index:
        legs = _index_legs(r, chain, now)
        C.add_demo(chain, [C.key(x["expiry"], x["strike"], x["right"]) for x in legs], {}, now)
    else:
        shape = "bull_call" if r["id"] == "bounce" else r["start"]
        if r["id"] == "bounce":       # the same spread, 30 days out: the card's own tenor
            e = C.pick_expiry(chain["listed"], 24, 45, 30, today)
            slots = {"m": e}
        else:
            slots = S.expiries(chain, shape, now)
        C.add_demo(chain, [w for e in dict.fromkeys(slots.values()) for w in C.wants_of(chain, e, now)], {}, now)
        legs = S.pick(chain, S.STOCK[shape], slots)
    part = F.added_part(chain, legs, now)
    if not isinstance(part, F.Part):
        raise ValueError(f"{r['id']}: {part}")
    end, spot = part.first, chain["spot"]
    o = F.outcome([part], end, spot)
    plan = rules.build({"strategy": r["rules"], "underlying": chain["ticker"], "legs": part.legs}, parts=[part], spot=spot, now=now, margin=-o["max_loss"] if o["max_loss"] else None,
                       fill=F.fill(part.legs))
    if r["id"] == "bounce":       # its exit is a signal: random steps say nothing about it
        _bounce(plan, now)
        plan["odds"] = None
    else:
        plan["odds"] = odds.simulate([part], plan, spot, chain["iv"], now)
    rng = F.reach(chain, [part.legs], end, now)
    days = max((end - now).total_seconds() / 86400, 0.0)
    cap, how = F.capital(o["legs"], o["max_loss"], part.cost)
    label = {"name": r["name"], "account": None, "underlying": chain["ticker"], "strategy": r["id"]}
    return {"ticker": "a $100 stock" if not index else "SPX at 6,000", "legs": [{**{k: x[k] for k in ("qty", "strike", "right", "expiry")}, "delta": x["mark"]["delta"], "mid": x["mark"]["mid"], "dte": C.dte(x["expiry"], today)} for x in part.legs],
            "graph": F.graph(r["id"], [part], end, spot, now, rng, 0, 0, label), "plan": plan,
            "figures": {"max_gain": o["max_gain"], "max_loss": o["max_loss"], "breakevens": o["breakevens"], "estimated": any(x["exp_at"] > end for x in part.legs), **F.odds([part], end, spot, chain["iv"], now, o["max_loss"]),
                        "em": spot * chain["iv"] * (days / 365) ** 0.5, "dte": round(days), "capital": cap, "capital_how": how, "fill": F.fill(part.legs), "greeks": F.greeks([part], spot, now)}}


def _bounce(plan: dict, now: datetime) -> None:
    """The bounce has exits of its own (docs/research/BOUNCE.md), not the plain call spread's."""
    from trading_hub.core import calendar
    d = clock.us_date(now)
    for _ in range(10):
        d = calendar.next_trading_day(d)
    plan["exits"] = [
        rules._rule("signal", "close", "The bounce is done: RSI(2) closes above 70", "Close it in the last hour of that day. This usually takes 2 to 5 days.", rules.TESTED, hard=True),
        rules._rule("time", "time", "Time is up on day 10", "Close it, win or lose.", rules.TESTED, hard=True, date=d.isoformat()),
        rules._rule("nostop", "none", "What you paid is the stop", "No loss stop. SPY, QQQ and IWM together get 3% of the account at most.", rules.TESTED, usd=plan["max_loss"])]
    plan["manage"], plan["name"], plan["key"] = [], "bounce", "bounce"
    plan["enter"] = [{"id": "when", "label": "When", "text": "Last half hour, 3:30 to 4 PM New York, on the day the signal fires."},
                     {"id": "if", "label": "Only if", "text": "Above the 200-day average, the 50-day average rising, and RSI(2), %B and Stochastic all oversold."}, *[e for e in plan["enter"] if e["id"] == "price"]]
    first, last = (datetime.fromisoformat(plan[k]).date() for k in ("first", "last"))
    plan["marks"] = rules.calendar_of(clock.us_date(now), clock.us_date(now), first, last, plan["exits"], [])
    plan["prices"] = [x for x in plan["prices"] if x["kind"] not in ("target", "stop")]


def build(now: datetime, paused: tuple = (), watch: tuple = ()) -> dict:
    """Everything the four pages show. The examples only change with the date, so they are worked out once a day."""
    key = (clock.us_date(now).isoformat(), paused, watch)
    if _kept.get("key") != key:
        at = clock.now_et(now).replace(hour=15, minute=30, second=0, microsecond=0)
        _kept.update(key=key, out={"status": "ok", "rows": [{**r, "example": example(r, at)} for r in text(paused, watch)], "not_used": not_used()})
    return _kept["out"]
