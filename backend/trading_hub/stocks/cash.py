"""Is the cash behind a short put there? (23 Dec 2026, second review: the card said cash-secured and nothing checked.)

The need is strike x 100 for every short put on the ticket that no long put covers, in US$: all legs, all combos, all lots.
A put with a long put in the same order that lasts at least as long is a spread: its loss is capped and shown as the size.
A long put in another combo of the ticket covers nothing: each combo is its own order in TWS, and one can fill alone.
What is free is IBKR's Available Funds for that account from the last risk reading, turned into US$ at IBKR's own rate, less
what other confirmed tickets already count on. In the SMSF (a cash account) that is the cash a new put can use, so a
shortfall blocks the trade there, and so does a figure that is missing or old (third review). In MGN the same put is sold on
margin: the hub says so, and warns. Nothing here is a forecast, and a figure the hub doesn't have is never "enough".
"""
from __future__ import annotations

from datetime import datetime, timedelta

from trading_hub.core import clock, freshness, smsf


def legs_of(combos: list[dict]) -> list[dict]:
    """Every leg of a ticket, each with the number of the order (combo) it goes out in."""
    return [{**lg, "order": k} for k, c in enumerate(combos or []) for lg in c.get("legs") or []]


def _puts(legs: list[dict]) -> list[tuple[str, float, float]]:
    """(expiry, strike, signed contracts) of every put. `left` (ticket_claims) wins over the leg's own size."""
    out = []
    for lg in legs:
        if str(lg["right"]).strip().upper()[:1] == "P":
            q = float(lg["qty"])
            n = float(lg["left"]) if "left" in lg else abs(q)
            out.append((str(lg["expiry"]).replace("-", "")[:8], float(lg["strike"]), n if q > 0 else -n))
    return out


def need(legs: list[dict], lots: int = 1) -> tuple[float, float]:
    """(US$ to buy the shares, contracts) if every short put here that no long put of the same order covers is assigned."""
    usd = n = 0.0
    for order in {lg.get("order") for lg in legs}:
        puts = _puts([lg for lg in legs if lg.get("order") == order])
        longs = [[e, q] for e, _, q in puts if q > 0]
        for e, k, q in sorted((p for p in puts if p[2] < 0), key=lambda p: (p[0], p[1]), reverse=True):   # the longest is the hardest to cover
            bare = -q
            for lg in longs:
                if lg[0] >= e and bare > 0:
                    used = min(bare, lg[1])
                    bare, lg[1] = bare - used, lg[1] - used
            usd, n = usd + bare * k * 100, n + bare
    lots = max(int(lots), 1)
    return usd * lots, n * lots


def _old(book: dict, now: datetime | None) -> str | None:
    """Why the funds reading is too old to count on, or None: the same 10 minutes the data line calls Greeks and margin old,
    and out of hours nothing from before the last close."""
    old = clock.reading_old(book.get("as_of"), getattr(freshness.sources().get("ibkr_risk"), "max_age", timedelta(minutes=10)), now)
    return f"the account reading {old}" if old else None


def behind(book: dict | None, account: str, legs: list[dict], lots: int = 1, others: list[dict] | None = None, now: datetime | None = None,
           freed: list[dict] | None = None, index: bool = False) -> dict | None:
    """{level: ok | short | unknown, text}, or None when no short put here is left bare. `book`: risk.inputs.current(st).
    `others`: ticket_claims.on_the_way rows for this account. `freed`: held legs a roll closes in the same order, whose cash
    comes free with it, so only the difference has to be there. `index`: cash-settled puts, where the strike is what they can cost at worst."""
    usd_need, n = need(legs, lots)
    back = need(freed or [], lots)[0]
    usd_need -= back
    if usd_need <= 0:
        return None
    acct = smsf.alias(account)
    m = ((book or {}).get("margins") or {}).get(acct) or {}
    free, cur = m.get("available"), str(m.get("currency") or "").upper()
    rate = 1.0 if cur == "USD" else m.get("rate")
    what = f"${usd_need:,.0f}{' more' if back else ''} buys the shares if {'this put is' if n <= 1 else f'these {n:g} puts are'} assigned"
    if index:
        what = f"${usd_need:,.0f} is the most {'this put' if n <= 1 else f'these {n:g} puts'} can cost, with no long put behind"
    margin = "" if smsf.is_smsf(acct) else f" In {acct or 'this account'} it is sold on margin, not secured by cash: IBKR holds only part of that."
    why = ("this is the demo book" if (book or {}).get("demo") else
           f"no Available Funds from IBKR for {acct or 'this account'}" if free is None else
           f"no {cur or 'currency'} rate from IBKR" if not rate else _old(book, now))
    if why:
        return {"level": "unknown", "text": f"{what}. Cash not checked: {why}.{margin}"}
    usd, at = free / rate, (clock.et_and_melbourne(book.get("as_of")) or {}).get("et") or "an unknown time"
    held = [(o["id"], max(need(o["legs"])[0] - need(o.get("freed") or [])[0], 0.0)) for o in others or [] if not o["closing"] and (o["source"] == "stocks" or smsf.is_smsf(acct))]
    held += [(o["id"], max(float(o.get("cost") or 0.0), 0.0)) for o in others or [] if o["source"] == "hedge" and smsf.is_smsf(acct)]      # shares it pays for in full
    held = [(i, x) for i, x in held if x]
    taken = sum(x for _, x in held)
    less = f", ${taken:,.0f} of it already behind ticket{'s' if len(held) > 1 else ''} {', '.join(f'#{i}' for i, _ in held)}" if held else ""
    ok = usd - taken >= usd_need
    return {"level": "ok" if ok else "short", "text": f"{what}; {acct} has ${usd:,.0f} free ({at}){less}{'' if ok else ', not enough'}.{margin}"}


def short_of(book: dict | None, account: str, usd_need: float, others: list[dict] | None = None, now: datetime | None = None) -> str | None:
    """Why the SMSF's cash doesn't pay for something bought outright (shares of a hedge, C27), or None. Same reading, same age rule as `behind`;
    what other confirmed tickets cost, or need behind their puts, is no longer free."""
    acct = smsf.alias(account)
    m = ((book or {}).get("margins") or {}).get(acct) or {}
    free, cur = m.get("available"), str(m.get("currency") or "").upper()
    rate = 1.0 if cur == "USD" else m.get("rate")
    why = ("this is the demo book" if (book or {}).get("demo") else f"no Available Funds from IBKR for {acct}" if free is None else
           f"no {cur or 'currency'} rate from IBKR" if not rate else _old(book, now))
    if why:
        return f"it costs ${usd_need:,.0f} and the cash is not checked: {why}. Press Refresh and send it again"
    taken = sum(max(float(o.get("cost") or 0.0), 0.0) + need(o["legs"])[0] for o in others or [] if not o["closing"])
    left = free / rate - taken
    return None if left >= usd_need else f"it costs ${usd_need:,.0f} and {acct} has ${max(left, 0.0):,.0f} free" + (f", after ${taken:,.0f} for tickets on their way" if taken else "")


def problem(account: str, c: dict | None) -> str | None:
    """Why this ticket can't go, or None. Only the SMSF is stopped: there the cash has to be there, and known to be."""
    if not c or c["level"] == "ok" or not smsf.is_smsf(account):
        return None
    return c["text"] if c["level"] == "short" else f"{c['text']} The SMSF needs the cash, so press Refresh and send it again."


def opens(body: dict) -> list[dict]:
    """The legs a new ticket opens whose bare short puts need cash: a Stocks ticket's, and an index one's in the SMSF (BUG-160). [] for a close."""
    if body.get("closing") is True or not (body.get("source") == "stocks" or smsf.is_smsf(body.get("account"))):
        return []
    return legs_of(body.get("combos"))


def on_cards(book: dict | None, cards: list[dict | None], now: datetime | None = None) -> None:
    """Adds `cash` {account: behind} to every cash-secured-put card, and blocks it in the SMSF when the cash isn't there."""
    for c in cards:
        if not c or c.get("key") != "csp" or not c.get("legs"):
            continue
        c["cash"] = {a: behind(book, a, c["legs"], now=now) for a in ("MGN", "SMSF")}
        s = c["cash"]["SMSF"]
        c["smsf"], c["smsf_note"] = {"ok": "Allowed", "short": "Blocked", "unknown": "Check"}[s["level"]], s["text"]
