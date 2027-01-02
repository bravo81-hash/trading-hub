"""C37: the "Market turned" list. One answer for the PC and the phone; the logic is risk/switch.py. Read-only."""
from __future__ import annotations

from fastapi import APIRouter

from trading_hub import snapshot, state
from trading_hub.api import manage, risk_trades
from trading_hub.risk import exposure, feed, switch
from trading_hub.stocks import service as SV  # noqa: N812
from trading_hub.stocks import trade_stand as TS  # noqa: N812

router = APIRouter(prefix="/api/risk", tags=["risk"])


def _shares(held: dict[str, dict], rows: list[dict]) -> list[dict]:
    """Stocks past their exit line that no open option trade speaks for."""
    told = {TS.norm(r.get("underlying")) for r in rows}
    return [h for t, h in held.items() if h.get("status") == "act" and t not in told]


@router.get("/switch")
def get_switch() -> dict:
    """The step the market is in, what to close in which order, the hedge for what is left, what to leave alone and what could be new."""
    st = state.get()
    snap = snapshot.get(st)
    sw, scare = snap.switch, (snap.gates or {}).get("scare")
    out = {"status": "ok", "switch": sw, "choices": switch.choices(sw, scare, snap.vol)}
    data = manage._data(st)
    if not data:
        return SV.jsonable({**out, "book": {"status": "missing", "why": "no option prices yet: connect TWS and refresh"}})
    now = manage._now(data)
    rows = manage.rows_of(st, data)
    q = switch.queue(rows, _shares(manage._held(st, data), rows))
    shut = {str(r["id"]) for g in q["groups"] for r in g["rows"] if r["id"]}
    tickers = {r["underlying"]: r["account"] for g in q["groups"] for r in g["rows"] if r["kind"] == "shares"}
    ex = exposure.build(data, now, risk_trades._links(st, data), feed.smile_day(st, "SPX"))
    shut |= {str(i["id"]) for i in ex.get("items") or [] if str(i["id"]).startswith("held:") and i["underlying"] in tickers and i["slope"][ex["moves"].index(0)] > 0}
    return SV.jsonable({**out, "book": {"status": "ok", **q, "hedge": switch.hedge(ex, shut, sw.get("step") or "unknown"), "as_of": data.get("as_of"), "demo": bool(data.get("demo"))}})
