"""IBKR Flex statements: official daily NAV, deposits, withdrawals and transfers.  (B5, K9)

# from: options-desk desk/flex.py. Changes: urllib instead of requests (no new
# dependency); the token and query ID come from settings.local.yaml
# (``pnl.flex.token`` / ``pnl.flex.query_id``, git-ignored) instead of
# data/flex_key.json; per-fill commissions from the statement are not matched
# into a journal (C1 keeps TWS's commission and shows "pending" until it
# arrives); the fetch runs in a worker thread.

The TWS API keeps none of this for past days. A day's statement appears the
next morning, so TWS still supplies today. Once it does, its NAV replaces our
capture of that day (the capture moves to nav_captures, because a statement
marks options at IBKR's closing prices, which can swing a day and reverse).
A statement can only be read, never trade. The token never reaches a log,
an error message or the API.
"""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path

from trading_hub.positions.settlement import _num

from .history import FLEX, Store

log = logging.getLogger(__name__)

BASE = "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService"
HEADERS = {"User-Agent": "Java"}  # IBKR turns away some default agents
WAIT_S, TRIES = 10, 18  # a year of statements can take a couple of minutes to build
RETRY_H = 3             # today's statement isn't out yet: ask again this much later
LATER = {"1001", "1004", "1005", "1006", "1007", "1008", "1009", "1018", "1019", "1021"}
FIXES = {
    "1012": "The Flex token has expired: make a new one in Client Portal and paste it in Book → P&L → Calendar & history.",
    "1013": "IBKR refused this computer's IP address: remove the IP restriction on the Flex token.",
    "1014": "IBKR doesn't recognise that Query ID.",
    "1015": "IBKR doesn't recognise that token.",
}


class FlexError(Exception):
    pass


class FlexPending(FlexError):
    """IBKR hasn't finished the statement (a LATER code, e.g. 1019 before the morning build). Not an error."""

    def __init__(self, code: str | None, msg: str | None):
        self.code = code or ""
        super().__init__(f"IBKR is still building the statement ({msg or 'no reason given'}, code {self.code or '?'})")


def saved_token() -> str | None:
    """A token pasted in Book → P&L → Calendar & history. It wins over the settings file: it is always the newer one."""
    from trading_hub.phone.crypt import secret_get
    return (secret_get("flex_token") or "").strip() or None


def key(settings: dict) -> dict | None:
    f = ((settings.get("pnl") or {}).get("flex") or {})
    token, qid = saved_token() or str(f.get("token") or "").strip(), str(f.get("query_id") or "").strip()
    if not (token and qid) and f.get("key_file"):  # options-desk's own key file, read in place (legacy.py)
        try:
            k = json.loads(Path(f["key_file"]).expanduser().read_text(encoding="utf-8"))
            token, qid = saved_token() or str(k.get("token") or "").strip(), str(k.get("query_id") or "").strip()
        except (OSError, ValueError, AttributeError):
            return None
    return {"token": token, "query_id": qid} if token and qid else None


def _call(path: str, token: str, q: str, opener=urllib.request.urlopen) -> ET.Element:
    """One request. The token is in its URL, so no exception text from the transport is passed on."""
    url = f"{BASE}/{path}?" + urllib.parse.urlencode({"t": token, "q": q, "v": 3})
    try:
        with opener(urllib.request.Request(url, headers=HEADERS), timeout=60) as r:
            body = r.read()
    except (urllib.error.URLError, OSError) as e:
        raise FlexError(f"Could not reach IBKR ({type(e).__name__})") from None
    return ET.fromstring(body)


def _why(root) -> str:
    code = root.findtext("ErrorCode")
    return FIXES.get(code) or f"IBKR: {root.findtext('ErrorMessage') or 'no reason given'} ({code})"


def fetch(token: str, query_id: str, call=_call, sleep=time.sleep) -> ET.Element:
    """Ask IBKR to build the statement, then collect it when ready."""
    first = call("SendRequest", token, query_id)
    if first.findtext("Status") != "Success":
        if first.findtext("ErrorCode") in LATER:
            raise FlexPending(first.findtext("ErrorCode"), first.findtext("ErrorMessage"))
        raise FlexError(_why(first))
    ref = first.findtext("ReferenceCode")
    code = msg = None
    for _ in range(TRIES):
        root = call("GetStatement", token, ref)
        if root.tag == "FlexQueryResponse":
            return root
        code, msg = root.findtext("ErrorCode"), root.findtext("ErrorMessage")
        if code not in LATER:
            raise FlexError(_why(root))
        sleep(WAIT_S)
    raise FlexPending(code, msg)


def _day(s) -> str | None:
    d = (s or "").split(";")[0].replace("-", "")[:8]
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 and d.isdigit() else None


def _own(a) -> bool:
    """A sub-account: the FA master and consolidated rows only repeat them."""
    return bool(re.fullmatch(r"D?U\d+", a or ""))


def _flow(out, e, amount, kind):
    a, d = e.get("accountId"), _day(e.get("reportDate") or e.get("dateTime"))
    if _own(a) and d and amount:
        out[e.get("transactionID") or f"{kind}:{a}:{d}:{amount}"] = (d, a, amount, kind)


def parse(root: ET.Element) -> dict:
    nav, flows = {}, {}
    for r in root.iter("EquitySummaryByReportDateInBase"):
        a, d, v = r.get("accountId"), _day(r.get("reportDate")), _num(r.get("total"))
        if _own(a) and d and v and not r.get("model"):
            nav[(d, a)] = (v, r.get("currency"))
    for c in root.iter("CashTransaction"):
        if (c.get("type") or "").startswith("Deposits") and (c.get("levelOfDetail") or "").upper() != "SUMMARY" \
                and c.get("currency") != "BASE_SUMMARY":
            _flow(flows, c, (_num(c.get("amount")) or 0.0) * (_num(c.get("fxRateToBase")) or 1.0), "deposit")
    for t in root.iter("Transfer"):  # between accounts; a position moved in or out changes NAV like cash
        sign = {"IN": 1.0, "OUT": -1.0}.get(t.get("direction"))
        moved = abs(_num(t.get("cashTransfer")) or 0.0) * (_num(t.get("fxRateToBase")) or 1.0)
        if sign:
            _flow(flows, t, sign * (moved + abs(_num(t.get("positionAmountInBase")) or 0.0)), "transfer")
    sections = {"Net Asset Value (NAV) Summary in Base": nav,
                "Cash Transactions": root.find(".//CashTransactions"), "Transfers (ACATS, Internal)": root.find(".//Transfers")}
    st = list(root.iter("FlexStatement"))
    return {"nav": nav, "flows": flows, "missing": [k for k, v in sections.items() if v is None or v == {}],
            "from": min((d for d in (_day(s.get("fromDate")) for s in st) if d), default=""),
            "to": max((d for d in (_day(s.get("toDate")) for s in st) if d), default="")}


def store(st: Store, p: dict) -> dict:
    now = datetime.now(UTC).isoformat(timespec="seconds")
    held = {(r["date"], r["account"]) for r in st.q("SELECT date, account FROM account_daily")}
    st.w(f"""INSERT OR REPLACE INTO nav_captures SELECT date, account, nav FROM account_daily
             WHERE date=? AND account=? AND nav IS NOT NULL AND source<>'{FLEX}'""", list(p["nav"]), many=True)
    st.w("""INSERT INTO account_daily (date, account, nav, currency, source, updated) VALUES (?,?,?,?,?,?)
            ON CONFLICT(date, account) DO UPDATE SET nav=excluded.nav, currency=excluded.currency,
            source=excluded.source, updated=excluded.updated""",
         [(d, a, v, c, FLEX, now) for (d, a), (v, c) in p["nav"].items()], many=True)
    st.w("INSERT OR REPLACE INTO cash_flows VALUES (?,?,?,?,?)", [(k, *v) for k, v in p["flows"].items()], many=True)
    return {"ts": now, "from": p["from"], "to": p["to"], "through": max((d for d, _ in p["nav"]), default=None),
            "nav_days": len({d for d, _ in p["nav"]}), "new_days": len(set(p["nav"]) - held),
            "flows": len(p["flows"]), "missing": p["missing"]}


def run(st: Store, settings: dict, call=_call, sleep=time.sleep) -> dict:
    """Fetch, parse and store one statement. Blocking: call from a worker thread."""
    k = key(settings)
    if not k:
        return {"error": "IBKR Flex isn't set up: add pnl.flex.token and pnl.flex.query_id to settings.local.yaml."}
    now = datetime.now(UTC).isoformat(timespec="seconds")
    try:
        p = parse(fetch(k["token"], k["query_id"], call, sleep))
        if not p["nav"]:
            raise FlexError("The statement has no daily NAV for a sub-account: check the query's NAV section, "
                            "and that it's by account, not consolidated.")
        out = store(st, p)
        st.set_meta("flex_last", out)
        st.set_meta("flex_try", {"ts": now})
        return {"ok": True, "detail": f"NAV through {out['through']}, {out['flows']} cash flow(s)"}
    except FlexPending as e:  # IBKR's own "not yet": amber, retried later, keeps the code for the log
        log.info("flex statement not ready: IBKR code %s", e.code)
        through = st.meta("flex_last").get("through")
        st.set_meta("flex_try", {"ts": now, "pending": e.code or "?"})
        return {"pending": True, "code": e.code, "through": through,
                "detail": f"Flex waiting on IBKR · through {through or 'no statement yet'}"}
    except Exception as e:  # noqa: BLE001  reported, never with the token
        msg = str(e).replace(k["token"], "(token)")[:240]
        log.warning("flex import failed: %s", msg)
        st.set_meta("flex_try", {"ts": now, "error": msg})
        return {"error": msg}


def skip_reason(st: Store, settings: dict, now: datetime, last_session: str) -> str | None:
    """Why the loop needn't ask IBKR now. The last finished session's statement comes the next morning."""
    if not key(settings):
        return "not set up"
    through, tried = st.meta("flex_last").get("through"), st.meta("flex_try").get("ts")
    if through and through >= last_session:
        return f"statements current through {through}"
    if tried:
        ago = now - datetime.fromisoformat(tried)
        if ago.total_seconds() < RETRY_H * 3600:
            return f"asked IBKR {int(ago.total_seconds() // 60)} min ago"
    return None


def info(st: Store, settings: dict) -> dict:
    """Status for the page. Never the token."""
    from trading_hub.phone.crypt import secret_where
    last, tried = st.meta("flex_last"), st.meta("flex_try")
    return {"configured": bool(key(settings)), "token_in": secret_where("flex_token") or "settings", "last": last or None, "through": last.get("through"),
            "tried": tried.get("ts"), "error": tried.get("error"), "pending": tried.get("pending")}
