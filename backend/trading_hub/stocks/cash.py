"""Is the cash behind a short put there? (23 Dec 2026, second review: the card said cash-secured and nothing checked.)

The need is strike x 100 x lots in US$. What is free is IBKR's Available Funds for that account from the last risk reading,
turned into US$ at IBKR's own rate. In the SMSF (a cash account) that is the cash a new put can use, so a shortfall blocks
the trade there. In MGN the same put is sold on margin: the hub says so, and warns when the account couldn't fund the shares.
Nothing here is a forecast, and a figure the hub doesn't have is "not checked", never "enough".
"""
from __future__ import annotations

from trading_hub.core import clock, smsf


def behind_put(book: dict | None, account: str, strike: float, lots: int = 1) -> dict:
    """{level: ok | short | unknown, text}. `book`: risk.inputs.current(st)."""
    acct, need = str(account or "").upper(), strike * 100 * max(int(lots), 1)
    what = f"${need:,.0f} buys the shares if this put is assigned"
    m = ((book or {}).get("margins") or {}).get(acct) or {}
    free, cur = m.get("available"), str(m.get("currency") or "").upper()
    rate = 1.0 if cur == "USD" else m.get("rate")
    if (book or {}).get("demo"):
        return {"level": "unknown", "text": f"{what}. Cash not checked: this is the demo book."}
    if free is None or not rate:
        why = f"no Available Funds from IBKR for {acct or 'this account'}" if free is None else f"no {cur or 'currency'} rate from IBKR"
        return {"level": "unknown", "text": f"{what}. Cash not checked: {why}."}
    usd = free / rate
    at = (clock.et_and_melbourne(book.get("as_of")) or {}).get("et") or "an unknown time"
    margin = "" if smsf.is_smsf(acct) else f" In {acct or 'this account'} it is sold on margin, not secured by cash: IBKR holds only part of that."
    return {"level": "ok" if usd >= need else "short",
            "text": f"{what}; {acct} has ${usd:,.0f} free ({at}){'' if usd >= need else ', not enough'}.{margin}"}


def lone_put(body: dict) -> float | None:
    """The strike when a new Stocks ticket is one short put and nothing else, whatever the request calls it."""
    legs = [lg for c in body.get("combos") or [] for lg in c.get("legs") or []]
    if body.get("source") != "stocks" or body.get("closing") is True or len(legs) != 1:
        return None
    try:
        lg = legs[0]
        return float(lg["strike"]) if int(lg["qty"]) < 0 and str(lg["right"]).upper()[:1] == "P" else None
    except (KeyError, TypeError, ValueError):
        return None


def on_cards(book: dict | None, cards: list[dict | None]) -> None:
    """Adds `cash` {account: behind_put} to every cash-secured-put card, and blocks it in the SMSF when the cash isn't there."""
    for c in cards:
        if not c or c.get("key") != "csp" or not c.get("legs"):
            continue
        c["cash"] = {a: behind_put(book, a, c["legs"][0]["strike"]) for a in ("MGN", "SMSF")}
        s = c["cash"]["SMSF"]
        c["smsf"], c["smsf_note"] = {"ok": "Allowed", "short": "Blocked", "unknown": "Check"}[s["level"]], s["text"]
