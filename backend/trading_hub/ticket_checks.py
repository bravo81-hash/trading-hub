"""The short list beside Send to Stage (23 Dec 2026): what the hub checked about this ticket, line by line, before it goes.

Nothing here decides anything new. Each line runs the rule `tickets.create` and `tickets.confirm` will run (or the shared
verdict), so a red line is a ticket that would be refused, and he sees it before he presses. State: ok · warn · stop ·
missing · info. `missing` is "the hub could not check this", never a pass; the page asks for one tick when a line is warn or
missing, and `info` is a fact with no rule behind it. Read-only: no order code here.
"""
from __future__ import annotations

from datetime import datetime

from trading_hub import hedge_ticket, ticket_prices, tickets
from trading_hub.core import clock, smsf
from trading_hub.risk import inputs
from trading_hub.stocks import cash
from trading_hub.stocks import trade_stand as T  # noqa: N812

OK, WARN, STOP, MISSING, INFO = "ok", "warn", "stop", "missing", "info"
# interactivebrokers.com, "How long will my GTC order continue to work?", read 26 Dec 2026
# IBKR also ends one after 90 days without a login: he logs in every trading day, so the line leaves it out
STANDS = "until it fills or you cancel it. IBKR ends it at the end of next quarter, or on a split or merger"


def _line(cid: str, label: str, state: str, text: str) -> dict:
    return {"id": cid, "label": label, "state": state, "text": text}


def _prices(settings: dict, prices: dict, closing: bool, standing: bool = False) -> dict:
    if standing:
        return _line("prices", "Prices", INFO, "from your target, not today's price")
    why = None if closing else tickets.price_problem(settings, prices)
    if why or prices["source"] == ticket_prices.NONE:
        return _line("prices", "Prices", WARN if closing else STOP, why or prices["text"])
    if prices["weak"]:
        n = len(prices["weak"])
        return _line("prices", "Prices", WARN, f"{prices['text']}; {n} leg{'s' if n > 1 else ''} without a live bid and ask")
    return _line("prices", "Prices", OK, prices["text"])


def _clash(settings: dict, account: str, symbol: str, combos: list[dict], positions: dict | None, closing: bool, lots: int,
           others: list[dict]) -> dict:
    label = "You hold it" if closing else "Clash with open trades"
    chk = tickets.clash_check(settings, account, symbol, combos, positions, closing, lots, others=others)
    if chk["status"] == "not_checked":
        return _line("clash", label, MISSING, "IBKR positions have not been read yet")
    if why := tickets.positions_problem(settings, positions, account):
        return _line("clash", label, WARN, f"{why}: refresh positions before you confirm")
    if chk.get("waiting"):
        return _line("clash", label, WARN, "; ".join(chk["waiting"]))
    if closing:
        return _line("clash", label, OK, f"{account} holds every leg at IBKR, and no other ticket closes it")
    if chk["flags"]:
        return _line("clash", label, WARN, "; ".join(chk["flags"][:2]))
    if symbol in hedge_ticket.PLAIN and not combos[0]["legs"][0]["right"]:
        return _line("clash", "IBKR positions", OK, "read, for what you hold already")
    return _line("clash", label, OK, f"no strike shared with {account}'s open {symbol} trades")


def _roll(settings: dict, account: str, symbol: str, combos: list[dict], positions: dict | None, lots: int, others: list[dict]) -> dict:
    chk = tickets.roll_check(settings, account, symbol, combos, lots, positions, others)
    if why := tickets.positions_problem(settings, positions, account):
        return _line("clash", "You hold it", WARN, f"{why}: refresh positions before you confirm")
    if chk["flags"]:
        return _line("clash", "You hold it", WARN, "; ".join(chk["flags"][:2]))
    if n := chk["bare_calls"]:
        return _line("clash", "You hold it", WARN, f"{account} holds the legs it closes, but {n:g} short call{'s stay' if n > 1 else ' stays'} with no shares or long call behind, as now: nothing caps the loss")
    return _line("clash", "You hold it", OK, f"{account} holds the legs it closes, and it adds no uncovered short")


def _moved(account: str, combos: list[dict], lots: int, book: dict | None) -> dict | None:
    """What a roll in the SMSF says about the cash behind a bare short put when it needs no more than the put it closes. A roll is
    checked on the difference only, so nobody looked whether the rest is there: said, never a pass."""
    usd, _n = cash.need(tickets.roll_cash(combos)[0], lots)
    if not usd or not smsf.is_smsf(account):
        return None
    free = (((book or {}).get("margins") or {}).get(account) or {})
    has = "its free cash has not been read" if free.get("available") is None else f"{account} has {free['available']:,.0f} {str(free.get('currency') or '').upper()} free now"
    return _line("cash", "Cash behind it", INFO, f"${usd:,.0f} if assigned, no more than the put it closes. Not checked again on a roll; {has}")


def _verdict(warning: dict | None) -> dict:
    if warning is None:
        return _line("verdict", "Hub's verdict", OK, "not against this trade")
    return _line("verdict", "Hub's verdict", WARN if warning["level"] in ("stand_aside", "caution") else MISSING, warning["text"])


_SHORT_PUT = (f"take {T.PUT_TAKE}% of the credit; close or roll out when the stock closes through the short strike; "
              f"out by {T.PUT_DTE} days to expiry")
STOCK_EXITS = {   # the rules Book > Manage will check once he holds it (stocks/trade_stand.py)
    "bull_call": f"take {T.SPREAD_TAKE[0]}-{T.SPREAD_TAKE[1]}% of the maximum; out before the last {T.TIME_DTE} days",
    "zebra": f"exit on a close below support, or at about {T.TIME_DTE} days to expiry",
    "csp": _SHORT_PUT, "bull_put": _SHORT_PUT,
    "diagonal": (f"roll the short call at {T.ROLL_LEFT[0]}-{T.ROLL_LEFT[1]}% of its price or {T.ROLL_DTE[0]}-{T.ROLL_DTE[1]} days; "
                 f"take +{T.CAMPAIGN_TAKE[0]}-{T.CAMPAIGN_TAKE[1]}% of the long call's cost, stop at {T.CAMPAIGN_STOP}%".replace("-30", "−30")),
}


def _uncovered(room: dict, n: int) -> float:
    """Short calls that lose the shares behind them when `n` more are sold (tickets.share_room)."""
    left = lambda sold: max(room["calls"] - max(room["has"] - sold, 0.0) // 100, 0.0)  # noqa: E731
    return left(room["sold"] + n) - left(room["sold"])


def _hedge(st, account: str, symbol: str, combos: list[dict], lots: int, held: dict | None, prices: dict) -> list[dict]:
    """The lines only a futures or share hedge has: what it is worth, whether the account may hold it, and what he has of it already."""
    p, lg, mid = hedge_ticket.PLAIN[symbol], combos[0]["legs"][0], (prices["legs"] or [{}])[0].get("mid")
    out = []
    if mid:
        usd = lots * p.mult * mid
        what = f"${usd:,.0f} of the S&P" if symbol != "SH" else f"${usd:,.0f} of SH, which moves against the S&P each day"
        loss = "a rise" if (lg["qty"] < 0) != (symbol == "SH") else "a fall"
        out.append(_line("size", "Size", INFO, f"{what}. {loss.capitalize()} of 5% costs about ${0.05 * usd:,.0f} on it, and nothing caps that" if lg["qty"] < 0 or p.sec == "FUT" else f"{what}. {loss.capitalize()} of 5% costs about ${0.05 * usd:,.0f} on it"))
    has = sum(float(x.get("qty") or 0) for x in (held or {}).get("legs") or [] if x.get("secType") == p.sec and str(x.get("account") or "").upper() == account
              and str(x.get("underlying") or "").upper() == symbol)
    if has:
        out.append(_line("held", "You hold", INFO, f"{has:+,g} {p.many} in {account}: this {'closes part or all of it' if has * lg['qty'] < 0 else 'adds to it'}".replace("-", "−")))
    mine = {**combos[0], "limit": None if mid is None else lg["qty"] * mid}
    with st.lock:
        why = tickets.hedge_check(st.con, st.settings, inputs.current(st), account, symbol, [mine], lots, held)
        room = tickets.share_room(st.con, st.settings, account, symbol, held) if p.sec == "STK" and lg["qty"] < 0 and not smsf.is_smsf(account) else None
    if room and (n := _uncovered(room, lots)):
        out.append(_line("bare", "Uncovered calls", WARN, f"it sells shares that stand behind your short {symbol} calls: {n:g} of them would have nothing behind, and nothing caps the loss"))
    if smsf.is_smsf(account) and why is None and mid is None and lg["qty"] > 0:
        out.append(_line("smsf", "SMSF rules", MISSING, f"cash not checked: no price for {symbol}"))
    elif smsf.is_smsf(account):
        out.append(_line("smsf", "SMSF rules", STOP, why) if why else _line("smsf", "SMSF rules", OK, "bought outright, from cash that is there" if lg["qty"] > 0 else "sells shares it holds, and no call or other ticket needs them"))
    elif p.sec == "FUT":
        out.append(_line("smsf", "Futures", INFO, "TWS refuses it if this account has no permission for futures"))
    return out


def _exit(source: str, symbol: str, strategy: str, combos: list[dict], hedge: bool = False) -> dict:
    """How the hub will tell him to leave this trade: the trade card its Exit plan will use, or the stock structure's rules."""
    if hedge:
        return _line("exit", "Exit plan", INFO, "a hedge has no target or stop: take it off when its reason is gone. Book > Risk > Exposure shows what the book still needs")
    if source != "index":
        if strategy in STOCK_EXITS:
            return _line("exit", "Exit plan", OK, f"{STOCK_EXITS[strategy]} (judgement)")
        if strategy in ("itm_diag", "bear_ir"):
            return _line("exit", "Exit plan", INFO, "its exit rules are on its own card; Book > Manage doesn't check them")
        return _line("exit", "Exit plan", MISSING, "no exit rules for this structure: the hub won't plan its exit")
    from trading_hub.review import signals
    if strategy not in signals.INDEX_CARDS:
        return _line("exit", "Exit plan", MISSING, "no trade card for this strategy: the hub won't plan its exit")
    first = min(str(lg["expiry"]).replace("-", "")[:8] for c in combos for lg in c["legs"])
    x = signals.index_exits(strategy, symbol, (datetime.strptime(first, "%Y%m%d").date() - clock.us_date()).days)
    bits = [f"close at +{x['tp']:g}% of margin" if "tp" in x else None,
            f"stop {x['stop']:g}%".replace("-", "−") + (f" (when VIX/VIX3M closes at {x['stop_term']:g} or more)" if "stop_term" in x else "") if "stop" in x else None,
            "stop on a close below the short strikes" if x.get("below_shorts") else None,
            f"out when VIX/VIX3M closes at {x['exit_term']:g} or more" if "exit_term" in x else None,
            f"out at {x['time_dte']:g} days to expiry" if "time_dte" in x else f"out after {100 * x['time_frac']:.0f}% of its days" if "time_frac" in x else None,
            f"out by day {x['max_days']:g} in the trade" if "max_days" in x else None]
    return _line("exit", "Exit plan", OK, f"{', '.join(b for b in bits if b)} ({x['card']} card)")


def rows(st, body: dict, prices: dict, warning: dict | None, money: dict | None, spot: float | None = None) -> list[dict]:
    """The lines for a new ticket, a close or a roll, in the order he reads them."""
    s, closing, rolling = st.settings, body.get("closing") is True, body.get("rolling") is True
    source, symbol = str(body.get("source") or ""), str(body.get("symbol") or "").strip().upper()
    standing = closing and body.get("standing") is True
    out = [_prices(s, prices, closing, standing)]
    try:
        account = tickets.account_alias(s, body.get("account"))
    except tickets.TicketError as e:
        return [*out, _line("account", "Account", STOP, str(e))]
    try:
        combos = tickets.legs_only(body, source, symbol)
    except tickets.TicketError as e:
        return [*out, _line("legs", "Legs", STOP, str(e))]
    if standing:
        why = tickets.standing_problem(combos, spot)
        out.append(_line("stands", "How long", STOP if why else INFO, f"no standing order: {why}" if why else STANDS))
    try:
        held = st.extras.get("positions")
        with st.lock:
            others = tickets.others(st.con, s, account, (held or {}).get("captured_at")) if closing or rolling else []
        if rolling:
            combos = tickets.mark_roll(s, account, symbol, combos, held)
        out.append(_roll(s, account, symbol, combos, held, tickets.lots_of(body), others) if rolling else _clash(s, account, symbol, combos, held, closing, tickets.lots_of(body), others))
    except tickets.TicketError as e:
        out.append(_line("clash", "You hold it" if closing or rolling else "Clash with open trades", STOP, str(e)))
    if closing:
        with st.lock:
            why = tickets.close_problem(st.con, s, inputs.current(st), account, symbol, combos, tickets.lots_of(body), held, others, index=source == "index")
        if why:
            out.append(_line("bare", "What it leaves", STOP, why))
    if tickets.bare_rules(source, account) and not (closing or rolling):
        with st.lock:
            sent = tickets.others(st.con, s, account, (held or {}).get("captured_at"), new=False)
        if bare := tickets.bare_calls(s, account, symbol, combos, tickets.lots_of(body), held, sent):
            out.append(_line("bare", "Uncovered calls", {"stop": STOP, "warn": WARN}.get(bare[0], MISSING), bare[1]))
    if smsf.is_smsf(account) and source != "hedge" and not (closing or rolling):
        try:
            tickets.smsf_check(s, account, symbol, combos, {}, None)
            out.append(_line("smsf", "SMSF rules", OK, "the hub's SMSF blocks (index call calendars and diagonals) don't apply here"))
        except tickets.TicketError as e:
            out.append(_line("smsf", "SMSF rules", STOP, str(e)))
    if money:
        why = cash.problem(account, money)
        out.append(_line("cash", "Cash behind it" if smsf.is_smsf(account) else "Sold on margin",
                         STOP if why else {"ok": OK, "short": WARN}.get(money["level"], MISSING), why or money["text"]))
    elif rolling and (moved := _moved(account, combos, tickets.lots_of(body), inputs.current(st))):
        out.append(moved)
    if closing or rolling:
        return out
    if source == "hedge":
        out += _hedge(st, account, symbol, combos, tickets.lots_of(body), held, prices)
    try:
        leave = _exit(source, symbol, str(body.get("strategy") or ""), combos, hedge_ticket.is_hedge(body))
    except (ValueError, KeyError, TypeError) as e:   # an odd expiry must not hide the other lines
        leave = _line("exit", "Exit plan", MISSING, f"could not be worked out: {e}"[:120])
    return [*out, leave, *([] if hedge_ticket.is_hedge(body) else [_verdict(warning)])]       # the verdict is about entries: a hedge is none


def first_stop(lines: list[dict]) -> str | None:
    return next((x["text"] for x in lines if x["state"] == STOP), None)
