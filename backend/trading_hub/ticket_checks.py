"""The short list beside Send to Stage (23 Dec 2026): what the hub checked about this ticket, line by line, before it goes.

Nothing here decides anything new. Each line runs the rule `tickets.create` and `tickets.confirm` will run (or the shared
verdict), so a red line is a ticket that would be refused, and he sees it before he presses. State: ok · warn · stop ·
missing. `missing` is "the hub could not check this", never a pass. Read-only: no order code here.
"""
from __future__ import annotations

from datetime import datetime

from trading_hub import ticket_prices, tickets
from trading_hub.core import clock, smsf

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


def _exit(source: str, symbol: str, strategy: str, combos: list[dict]) -> dict | None:
    """How the hub will tell him to leave this trade (the trade card its Exit plan will use). None for stocks, whose exit
    is on the idea itself."""
    if source != "index":
        return None
    from trading_hub.review import signals
    if strategy not in signals.INDEX_CARDS:
        return _line("exit", "Exit plan", MISSING, "no trade card for this strategy: the hub won't plan its exit")
    first = min(str(lg["expiry"]).replace("-", "")[:8] for c in combos for lg in c["legs"])
    x = signals.index_exits(strategy, symbol, (datetime.strptime(first, "%Y%m%d").date() - clock.us_date()).days)
    bits = [f"close at +{x['tp']:g}% of margin" if "tp" in x else None,
            f"stop {x['stop']:g}%".replace("-", "−") + (f" (when VIX/VIX3M closes at {x['stop_term']:g} or more)" if "stop_term" in x else "") if "stop" in x else None,
            "stop on a close below the short strikes" if x.get("below_shorts") else None,
            f"out when VIX/VIX3M closes at {x['exit_term']:g} or more" if "exit_term" in x else None,
            f"out at {x['time_dte']:g} days to expiry" if "time_dte" in x else f"out after {100 * x['time_frac']:.0f}% of its days" if "time_frac" in x else None]
    return _line("exit", "Exit plan", OK, f"{', '.join(b for b in bits if b)} ({x['card']} card)")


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
    if closing:
        return out
    try:
        leave = _exit(source, symbol, str(body.get("strategy") or ""), combos)
    except (ValueError, KeyError, TypeError) as e:   # an odd expiry must not hide the other lines
        leave = _line("exit", "Exit plan", MISSING, f"could not be worked out: {e}"[:120])
    return [*out, *([leave] if leave else []), _verdict(warning)]


def first_stop(lines: list[dict]) -> str | None:
    return next((x["text"] for x in lines if x["state"] == STOP), None)
