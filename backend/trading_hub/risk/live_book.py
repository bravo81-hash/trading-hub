"""ONE's open trades as IBKR holds them right now (C28, 29 Dec 2026).

Bhavik records what he closed and opened in ONE after the bell. Until then the last hour has to run on what IBKR holds: until
now one closed trade left "Limits room" unknown and stopped every new entry. ONE still says which legs belong together, and
IBKR says what is left of them:

- closed: IBKR no longer holds any of it, so the trade leaves the book;
- closed in part: what is left stays, with what the closed part made or lost taken from today's fills;
- rolled in one order: the new legs join the trade whose legs that order closed;
- opened: a trade of its own, "not in ONE yet", with its fill prices.

Which trade a closed contract came from is a guess only when two trades hold that contract. The account's own figures are right
either way, and the note says so. A leg that is missing at IBKR without a fill is only believed gone when the account still
shows more other options than went missing: an unfinished read must never empty the book.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from trading_hub.core import clock

from .model import ok

EPS = 1e-9
SAME_ORDER_S = 5       # fills without an order number, this close together, are one order


def contract(alias: str, cls: str, right: str, strike: float, expiry: str) -> tuple:
    from trading_hub.index import conflicts as clash
    return (alias, cls, right, round(float(strike), 4), clash.contract_day(cls, str(expiry).replace("-", "")))


def _when(f: dict) -> datetime | None:
    from trading_hub.positions import flex_export
    return flex_export._parse_fill_time(f.get("time"))


def _by_contract(fills: list[dict]) -> dict[tuple, list[dict]]:
    """{contract: its fills, newest first}, each with `qty` (signed), `at` and `order`."""
    out: dict[tuple, list[dict]] = defaultdict(list)
    for f in fills or []:
        at = _when(f)
        if f.get("right") not in ("C", "P") or not f.get("strike") or not f.get("expiry") or at is None:
            continue
        n = abs(float(f.get("shares") or 0))
        oid = f.get("permId") or f.get("orderId")
        order = (f["account"], str(oid) if oid else f"t{int(at.timestamp() // SAME_ORDER_S)}")
        out[contract(f["account"], f["tradingClass"], f["right"], f["strike"], f["expiry"])].append(
            {"qty": n if f.get("side") == "BOT" else -n, "px": f.get("price"), "comm": f.get("commission"), "at": at, "order": order})
    for rows in out.values():
        rows.sort(key=lambda r: r["at"], reverse=True)
    return out


def _took(rows: list[dict], diff: float) -> list[dict] | None:
    """The newest fills that make up `diff`, the oldest of them cut to size. None when they don't add up to it."""
    left, out = abs(diff), []
    for r in rows:
        if r["qty"] * diff <= 0:
            continue
        n = min(abs(r["qty"]), left)
        out.append({**r, "qty": n if diff > 0 else -n, "comm": abs(r["comm"]) * n / abs(r["qty"]) if ok(r["comm"]) else 0.0})
        left -= n
        if left <= EPS:
            return out
    return None


def _price(took: list[dict] | None) -> float | None:
    if not took or any(not ok(r["px"]) for r in took):
        return None
    return sum(abs(r["qty"]) * r["px"] for r in took) / sum(abs(r["qty"]) for r in took)


class _Trade:
    def __init__(self, i: int, t: dict, alias: str):
        self.i, self.alias, self.src = i, alias, t
        self.legs = [{**lg} for lg in t["legs"]]
        self.keys = [contract(alias, lg["tradingClass"], lg["right"], lg["strike"], lg.get("expiry_listed") or lg["expiry"]) for lg in t["legs"]]
        self.was = [float(lg["qty"]) for lg in t["legs"]]
        self.orders: set = set()       # the orders that closed some of it
        self.made, self.unknown, self.comm = 0.0, False, 0.0
        self.added: list[dict] = []
        self.guess = False
        self.today = True

    def share(self) -> float:
        """The largest part any leg has lost so far."""
        return max((1 - abs(lg["qty"]) / abs(w) for lg, w in zip(self.legs, self.was) if w), default=0.0)

    def cut(self, j: int, n: float, took: list[dict] | None, today: bool) -> None:
        lg = self.legs[j]
        n = min(n, abs(lg["qty"]))
        if n <= EPS:
            return
        signed = n if lg["qty"] > 0 else -n
        px, total = _price(took), sum(abs(r["qty"]) for r in took or [])
        if px is None or lg.get("open_price_missing") or not ok(lg.get("open_price")):
            self.unknown = True
        else:
            self.made += (px - lg["open_price"]) * signed * 100
            self.comm += sum(r["comm"] for r in took) * n / total
        self.orders |= {r["order"] for r in took or []}
        self.today = self.today and today
        lg["qty"] -= signed
        if abs(lg["qty"]) <= EPS:
            lg["qty"] = 0.0


def follow(one_trades: list[dict], marks: list[dict], fills: list[dict], alias_of, now: datetime) -> dict:
    """{trades: ONE's trades with only the legs IBKR still holds (a closed one left out), new: legs opened since as groups,
    record: what to write down in ONE, unsure: {account: legs IBKR doesn't show and nothing explains}}. A changed trade carries
    `live`: {paid (commissions before), made, comm, unknown, closed, kept (its size against the report's, when its shape is the same), guess}."""
    today = clock.us_date(now)
    by, held, mark = _by_contract(fills), defaultdict(float), {}
    for m in marks:
        k = contract(m["account"], m["tradingClass"], m["right"], m["strike"], m["expiry"])
        held[k] += float(m["qty"])
        mark[k] = m
    out_of_map = [t for t in one_trades if not alias_of(t["account"])]
    book = [_Trade(i, t, alias_of(t["account"])) for i, t in enumerate(one_trades) if alias_of(t["account"])]
    where: dict[tuple, list[tuple[_Trade, int]]] = defaultdict(list)
    for t in book:
        for j, k in enumerate(t.keys):
            where[k].append((t, j))
    diffs = {k: held.get(k, 0.0) - sum(t.was[j] for t, j in where.get(k, [])) for k in {**held, **where}}      # in the order IBKR lists them: the same book every time
    took = {k: _took(by.get(k, []), d) for k, d in diffs.items() if abs(d) > EPS}
    is_today = lambda k: bool(took[k]) and all(clock.us_date(r["at"]) == today for r in took[k])  # noqa: E731

    # gone without a fill: believed only while the account still shows more other options than that
    n_held = defaultdict(int)
    for k, q in held.items():
        n_held[k[0]] += abs(q) > EPS
    lost = defaultdict(list)
    for k in took:
        if where.get(k) and abs(held.get(k, 0.0)) <= EPS and took[k] is None:
            lost[k[0]].append(k)
    unsure = {a: len(ks) for a, ks in lost.items() if len(ks) >= n_held[a]}
    skip = {k for a in unsure for k in lost[a]}

    cuts = {}       # contract -> how much of ONE's legs is closed
    for k, d in diffs.items():
        if abs(d) <= EPS or k in skip:
            continue
        pool = [(t, j) for t, j in where.get(k, []) if t.was[j] * d < 0]
        n = min(abs(d), sum(abs(t.was[j]) for t, j in pool))
        if n > EPS:
            cuts[k] = (pool, n)
    order_of = lambda k: {r["order"] for r in took[k] or []}  # noqa: E731
    for k, (pool, n) in sorted(cuts.items(), key=lambda x: (len(x[1][0]) > 1, x[0])):      # what only one trade holds first: it tells the rest
        whole = n >= sum(abs(t.was[j]) for t, j in pool) - EPS
        rank = sorted(pool, key=lambda x: (not (x[0].orders & order_of(k)), -x[0].share(), abs(abs(x[0].was[x[1]]) - n) > EPS, x[0].i))
        told = whole or len(pool) == 1 or bool(rank[0][0].orders & order_of(k)) != bool(rank[1][0].orders & order_of(k)) or rank[0][0].share() > rank[1][0].share() + EPS and not rank[0][0].guess
        left = n
        for limited in (True, False):
            for t, j in rank:
                part = t.share()
                most = abs(t.was[j]) * part - (abs(t.was[j]) - abs(t.legs[j]["qty"])) if limited and part > EPS and not whole else abs(t.legs[j]["qty"])
                part_n = min(left, max(most, 0.0))
                if part_n > EPS:
                    t.cut(j, part_n, took[k], is_today(k))
                    t.guess = t.guess or not told
                    left -= part_n
        assert left <= 1e-6

    groups = _opened(diffs, cuts, took, skip, where, book, mark, today)
    return {"trades": [*(_kept(t) for t in book if any(abs(lg["qty"]) > EPS for lg in t.legs) or t.added), *out_of_map], "new": groups,
            "record": _record(book, groups), "unsure": unsure}


def _opened(diffs: dict, cuts: dict, took: dict, skip: set, where: dict, book: list[_Trade], mark: dict, today) -> list[dict]:
    """What IBKR holds more of than ONE. A roll's new legs go to the trade it closed legs of (`_Trade.added`); the rest are
    returned as groups: one per order of several legs, and one per account and ticker for single legs and for those without a fill."""
    legs: dict = defaultdict(list)       # order -> its new legs
    for k, d in diffs.items():
        if abs(d) <= EPS or k in skip:
            continue
        more = abs(d) - (cuts[k][1] if k in cuts else 0.0)
        if more <= EPS:
            continue
        left, m = more, mark[k]
        for r in took[k] or [{"qty": d, "px": None, "comm": 0.0, "at": None, "order": None}]:
            n = min(abs(r["qty"]), left)
            if n > EPS:
                legs[r["order"]].append({"key": k, "mark": m, "qty": n if d > 0 else -n, "px": r["px"], "comm": r["comm"] * n / abs(r["qty"]), "at": r["at"]})
                left -= n
    groups: dict = {}
    for order, rows in legs.items():
        if order is not None:
            hit = [t for t in book if order in t.orders and t.src["underlying"] == rows[0]["mark"]["underlying"]]
            if not hit and len({r["key"] for r in rows}) > 1:       # more of a trade he has already: every leg is that one trade's
                own = [{t.i for t, _j in where.get(r["key"], [])} for r in rows]
                hit = [t for t in book if all(s == {t.i} for s in own)]
            if len(hit) == 1:
                hit[0].added += rows
                hit[0].today = hit[0].today and all(clock.us_date(r["at"]) == today for r in rows)
                continue
        several = order is not None and len({r["key"] for r in rows}) > 1
        a, u = rows[0]["key"][0], rows[0]["mark"]["underlying"]
        for r in rows:      # without an order the rows can be of several accounts and tickers
            a, u = r["key"][0], r["mark"]["underlying"]
            tag = f"{order[1]}" if several else "single" if r["at"] else "older"
            g = groups.setdefault((a, u, tag), {"account": a, "underlying": u, "seen": r["at"] is not None, "legs": {}, "at": None, "today": r["at"] is not None})
            x = g["legs"].setdefault((r["key"], r["qty"] > 0), {"mark": r["mark"], "qty": 0.0, "cost": 0.0, "comm": 0.0, "priced": True})
            x["qty"] += r["qty"]
            x["priced"] = x["priced"] and ok(r["px"])
            x["cost"] += r["qty"] * (r["px"] if ok(r["px"]) else 0.0)
            x["comm"] += r["comm"]
            if r["at"]:
                g["at"] = min(g["at"] or r["at"], r["at"])
                g["today"] = g["today"] and clock.us_date(r["at"]) == today
    return _joined(list(groups.values()))


def _joined(groups: list[dict]) -> list[dict]:
    """The same trade sent in two orders is one trade of twice the size."""
    out: list[dict] = []
    for g in sorted(groups, key=lambda g: (g["account"], g["underlying"], not g["seen"], g["at"].timestamp() if g["at"] else 0.0)):
        unit = min(abs(x["qty"]) for x in g["legs"].values())
        g["shape"] = {k: round(x["qty"] / unit, 6) for k, x in g["legs"].items()}
        twin = next((o for o in out if o["seen"] and g["seen"] and o["shape"] == g["shape"]), None)
        if twin is None:
            out.append(g)
            continue
        for k, x in g["legs"].items():
            for f in ("qty", "cost", "comm"):
                twin["legs"][k][f] += x[f]
            twin["legs"][k]["priced"] = twin["legs"][k]["priced"] and x["priced"]
        twin["today"] = twin["today"] and g["today"]
    return out


def _times(t: _Trade) -> float | None:
    """How many times its old size the trade is now, when every leg changed alike (2 lots of 4 closed: 0.5; 10 added to 1: 11). None when it has another
    shape now: ONE's margin belongs to the old one, and says nothing about this one (BUG-177)."""
    was, now = defaultdict(float), defaultdict(float)
    for k, w, lg in zip(t.keys, t.was, t.legs):
        was[k] += w
        now[k] += lg["qty"]
    for r in t.added:
        now[r["key"]] += r["qty"]
    if any(abs(was.get(k, 0.0)) <= EPS for k in now):
        return None
    times = {round(q / was[k], 6) for k, q in now.items()}
    return next(iter(times)) if len(times) == 1 and min(times) > EPS else None


def _kept(t: _Trade) -> dict:
    """The trade as `feed.build` reads it."""
    cut = t.share() > EPS
    if not cut and not t.added:
        return t.src
    legs = [lg for lg in t.legs if abs(lg["qty"]) > EPS]
    legs += [{"tradingClass": r["mark"]["tradingClass"], "underlying": r["mark"]["underlying"], "expiry": r["mark"]["expiry"], "expiry_listed": None, "right": r["mark"]["right"], "strike": r["mark"]["strike"],
              "qty": r["qty"], "open_price": r["px"], "open_price_missing": not ok(r["px"]), "comm": 0.0} for r in t.added]
    return {**t.src, "legs": legs, "live": {"paid": sum(lg.get("comm") or 0.0 for lg in t.src["legs"]), "made": t.made, "comm": t.comm + sum(r["comm"] for r in t.added), "unknown": t.unknown, "closed": sum(1 for lg, w in zip(t.legs, t.was) if abs(lg["qty"] - w) > EPS),
                                            "kept": _times(t), "guess": t.guess}}


def _record(book: list[_Trade], groups: list[dict]) -> list[dict]:
    """[{account, what, name, today, guess}] for ONE after the bell. `what`: closed, reduced, rolled, added, opened, older."""
    out = []
    for t in book:
        cut, left = t.share() > EPS, any(abs(lg["qty"]) > EPS for lg in t.legs)
        if cut or t.added:
            what = "rolled" if cut and t.added else "added" if t.added else "reduced" if left else "closed"
            out.append({"account": t.alias, "what": what, "name": t.src.get("trade_name") or f"{t.src['underlying']} trade", "today": t.today, "guess": t.guess})
    for g in groups:
        out.append({"account": g["account"], "what": "opened" if g["seen"] else "older", "name": g["underlying"], "today": g["today"], "guess": False})
    return out


def as_trade(g: dict, spot: float | None, taken: set, ticket: dict | None = None) -> dict:
    """A group of `follow`'s `new` as a trade of the risk inputs. `ticket`: the hub's own ticket it was sent with, for its strategy."""
    a, u, at = g["account"], g["underlying"], g["at"]
    tid = base = f"extra:{a}:{u}" + (f":{clock.now_et(at):%H%M}" if at else "")
    n = 2
    while tid in taken:
        tid, n = f"{base}-{n}", n + 1
    taken.add(tid)
    legs = [{"qty": x["qty"], "strike": x["mark"]["strike"], "right": x["mark"]["right"], "expiry": x["mark"]["expiry"], "root": x["mark"]["tradingClass"],
             # without a fill its cost isn't known: counted from its price now, as something held and not as something made. No price either: not known, never zero (BUG-178)
             "open_price": x["cost"] / x["qty"] if x["priced"] else x["mark"]["mid"] if ok(x["mark"]["mid"]) else None,
             "mark": mark_of(x["mark"])} for x in g["legs"].values() if abs(x["qty"]) > EPS]
    name = str((ticket or {}).get("name") or "").strip()
    strategy = str((ticket or {}).get("strategy") or "").strip() or None
    return {"id": tid, "trade_id": None, "name": f"{name or f'{u} options'}, not in ONE yet" if g["seen"] else f"{u} options not in ONE", "account": a, "underlying": u,
            "strategy": strategy, "spot": spot, "margin": None, "opened": clock.now_et(at).isoformat() if at else None, "legs": legs,
            "one_pnl": -sum(x["comm"] for x in g["legs"].values()), "new": True}


def mark_of(m: dict) -> dict:
    return {"mid": m["mid"], "iv": m["iv"], "quote": m.get("quote"), **({"src": m["price_src"]} if m.get("price_src") else {})}


WORDS = {"closed": "closed {}", "reduced": "closed part of {}", "rolled": "changed {}", "added": "added to {}", "opened": "opened {} options", "older": "{} options ONE doesn't have"}


def words(rows: list[dict[str, Any]]) -> str:
    """"MGN: closed SPX A14, opened RUT options; SMSF: …": what is to be written down in ONE."""
    by: dict[str, list[str]] = defaultdict(list)
    for r in rows:
        by[r["account"]].append(WORDS[r["what"]].format(r["name"]) + (" (or its twin with the same legs)" if r["guess"] else ""))
    return "; ".join(f"{a}: {', '.join(xs)}" for a, xs in sorted(by.items()))
