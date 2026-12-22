"""Is the cash behind a short put there? (23 Dec 2026, second review: the card said cash-secured and nothing checked.)

The need is strike x 100 for every short put on the ticket that no long put covers, in US$: all legs, all combos, all lots.
A put with a long put on the same ticket that lasts at least as long is a spread: its loss is capped and shown as the size.
What is free is IBKR's Available Funds for that account from the last risk reading, turned into US$ at IBKR's own rate, less
what other confirmed tickets already count on. In the SMSF (a cash account) that is the cash a new put can use, so a
shortfall blocks the trade there, and so does a figure that is missing or old (third review). In MGN the same put is sold on
margin: the hub says so, and warns. Nothing here is a forecast, and a figure the hub doesn't have is never "enough".
"""
from __future__ import annotations

from datetime import datetime, timedelta

from trading_hub.core import calendar, clock, freshness, smsf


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
    """(US$ to buy the shares, contracts) if every short put here that no long put covers is assigned."""
    puts = _puts(legs)
    longs = [[e, q] for e, _, q in puts if q > 0]
    usd = n = 0.0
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
    try:
        got = datetime.fromisoformat(str(book.get("as_of")).replace("Z", "+00:00"))
    except ValueError:
        return "the account reading has no time on it"
    t = clock.now_et(now)
    got = got if got.tzinfo else got.replace(tzinfo=clock.ET)
    limit = getattr(freshness.sources().get("ibkr_risk"), "max_age", timedelta(minutes=10))
    if calendar.is_rth(t):
        return f"the account was last read {(t - got) / timedelta(minutes=1):.0f} minutes ago" if t - got > limit else None
    last = calendar.session_close(calendar.last_completed_session(t))
    return "the account was last read before the last close" if last and got < last else None


def behind(book: dict | None, account: str, legs: list[dict], lots: int = 1, others: list[dict] | None = None, now: datetime | None = None) -> dict | None:
    """{level: ok | short | unknown, text}, or None when no short put here is left bare. `book`: risk.inputs.current(st).
    `others`: ticket_claims.on_the_way rows for this account."""
    usd_need, n = need(legs, lots)
    if not usd_need:
        return None
    acct = smsf.alias(account)
    m = ((book or {}).get("margins") or {}).get(acct) or {}
    free, cur = m.get("available"), str(m.get("currency") or "").upper()
    rate = 1.0 if cur == "USD" else m.get("rate")
    what = f"${usd_need:,.0f} buys the shares if {'this put is' if n <= 1 else f'these {n:g} puts are'} assigned"
    margin = "" if smsf.is_smsf(acct) else f" In {acct or 'this account'} it is sold on margin, not secured by cash: IBKR holds only part of that."
    why = ("this is the demo book" if (book or {}).get("demo") else
           f"no Available Funds from IBKR for {acct or 'this account'}" if free is None else
           f"no {cur or 'currency'} rate from IBKR" if not rate else _old(book, now))
    if why:
        return {"level": "unknown", "text": f"{what}. Cash not checked: {why}.{margin}"}
    usd, at = free / rate, (clock.et_and_melbourne(book.get("as_of")) or {}).get("et") or "an unknown time"
    held = [(o["id"], need(o["legs"])[0]) for o in others or [] if not o["closing"] and o["source"] == "stocks"]
    held = [(i, x) for i, x in held if x]
    taken = sum(x for _, x in held)
    less = f", ${taken:,.0f} of it already behind ticket{'s' if len(held) > 1 else ''} {', '.join(f'#{i}' for i, _ in held)}" if held else ""
    ok = usd - taken >= usd_need
    return {"level": "ok" if ok else "short", "text": f"{what}; {acct} has ${usd:,.0f} free ({at}){less}{'' if ok else ', not enough'}.{margin}"}


def problem(account: str, c: dict | None) -> str | None:
    """Why this ticket can't go, or None. Only the SMSF is stopped: there the cash has to be there, and known to be."""
    if not c or c["level"] == "ok" or not smsf.is_smsf(account):
        return None
    return c["text"] if c["level"] == "short" else f"{c['text']} The SMSF needs the cash, so press Refresh and send it again."


def opens(body: dict) -> list[dict]:
    """The legs a new Stocks ticket opens, or [] for a close or an index ticket (cash-settled: no shares to buy)."""
    if body.get("source") != "stocks" or body.get("closing") is True:
        return []
    return [lg for c in body.get("combos") or [] for lg in c.get("legs") or []]


def on_cards(book: dict | None, cards: list[dict | None], now: datetime | None = None) -> None:
    """Adds `cash` {account: behind} to every cash-secured-put card, and blocks it in the SMSF when the cash isn't there."""
    for c in cards:
        if not c or c.get("key") != "csp" or not c.get("legs"):
            continue
        c["cash"] = {a: behind(book, a, c["legs"], now=now) for a in ("MGN", "SMSF")}
        s = c["cash"]["SMSF"]
        c["smsf"], c["smsf_note"] = {"ok": "Allowed", "short": "Blocked", "unknown": "Check"}[s["level"]], s["text"]
