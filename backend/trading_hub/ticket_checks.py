"""The short list beside Send to Stage (23 Dec 2026): what the hub checked about this ticket, line by line, before it goes.

Nothing here decides anything new. Each line runs the rule `tickets.create` and `tickets.confirm` will run (or the shared
verdict), so a red line is a ticket that would be refused, and he sees it before he presses. State: ok · warn · stop ·
missing. `missing` is "the hub could not check this", never a pass. Read-only: no order code here.
"""
from __future__ import annotations

from trading_hub import ticket_prices, tickets
from trading_hub.core import smsf

OK, WARN, STOP, MISSING = "ok", "warn", "stop", "missing"


def _line(cid: str, label: str, state: str, text: str) -> dict:
    return {"id": cid, "label": label, "state": state, "text": text}


def _prices(settings: dict, prices: dict, closing: bool) -> dict:
    why = None if closing else tickets.price_problem(settings, prices)
    if why or prices["source"] == ticket_prices.NONE:
        return _line("prices", "Prices", WARN if closing else STOP, why or prices["text"])
    if prices["weak"]:
        n = len(prices["weak"])
        return _line("prices", "Prices", WARN, f"{prices['text']}; {n} leg{'s' if n > 1 else ''} without a live bid and ask")
    return _line("prices", "Prices", OK, prices["text"])


def _clash(settings: dict, account: str, symbol: str, combos: list[dict], positions: dict | None, closing: bool, lots: int) -> dict:
    label = "You hold it" if closing else "Clash with open trades"
    chk = tickets.clash_check(settings, account, symbol, combos, positions, closing, lots)
    if chk["status"] == "not_checked":
        return _line("clash", label, MISSING, "IBKR positions have not been read yet")
    if why := tickets.positions_problem(settings, positions, account):
        return _line("clash", label, WARN, f"{why}: refresh positions before you confirm")
    if closing:
        return _line("clash", label, OK, f"{account} holds every leg at IBKR")
    if chk["flags"]:
        return _line("clash", label, WARN, "; ".join(chk["flags"][:2]))
    return _line("clash", label, OK, f"no strike shared with {account}'s open {symbol} trades")


def _verdict(warning: dict | None) -> dict:
    if warning is None:
        return _line("verdict", "Hub's verdict", OK, "not against this trade")
    return _line("verdict", "Hub's verdict", WARN if warning["level"] == "stand_aside" else MISSING, warning["text"])


def rows(st, body: dict, prices: dict, warning: dict | None, money: dict | None) -> list[dict]:
    """The lines for a new ticket or a close, in the order he reads them."""
    s, closing = st.settings, body.get("closing") is True
    source, symbol = str(body.get("source") or ""), str(body.get("symbol") or "").strip().upper()
    out = [_prices(s, prices, closing)]
    try:
        account = tickets.account_alias(s, body.get("account"))
    except tickets.TicketError as e:
        return [*out, _line("account", "Account", STOP, str(e))]
    try:
        combos = tickets.legs_only(body, source, symbol)
    except tickets.TicketError as e:
        return [*out, _line("legs", "Legs", STOP, str(e))]
    try:
        out.append(_clash(s, account, symbol, combos, st.extras.get("positions"), closing, tickets.lots_of(body)))
    except tickets.TicketError as e:
        out.append(_line("clash", "You hold it" if closing else "Clash with open trades", STOP, str(e)))
    if smsf.is_smsf(account) and not closing:
        try:
            tickets.smsf_check(s, account, symbol, combos, {}, None)
            out.append(_line("smsf", "SMSF rules", OK, "the hub's SMSF blocks (index call calendars and diagonals) don't apply here"))
        except tickets.TicketError as e:
            out.append(_line("smsf", "SMSF rules", STOP, str(e)))
    if money:
        short = money["level"] == "short"
        out.append(_line("cash", "Cash behind it", OK if money["level"] == "ok" else MISSING if not short else STOP if smsf.is_smsf(account) else WARN, money["text"]))
    return out if closing else [*out, _verdict(warning)]


def first_stop(lines: list[dict]) -> str | None:
    return next((x["text"] for x in lines if x["state"] == STOP), None)
