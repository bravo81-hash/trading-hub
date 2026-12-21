"""Reuse heavy GET results until the data behind them changes (the "blank screen" fix, 4 Dec).

Market, Index, Stocks, Review and Desk reads are CPU-bound pandas work that ran again on every click,
up to 37 s each. Many at once starved the rest of the hub (/api/shell waited 16 s). Here:
- a GET answer is kept until a data source reports in (`bump()`, called by the freshness registry and after any
  successful POST) or MAX_AGE_S passes, whichever is first;
- identical GETs arriving together share one computation;
- at most HEAVY_SLOTS heavy computations run at once, so light routes keep answering.
Only 200 JSON answers are kept. Status-polling routes are never cached (NO_CACHE).
"""
from __future__ import annotations

import asyncio
import threading
import time

from starlette.requests import Request
from starlette.responses import Response

PREFIXES = ("/api/market/", "/api/index/", "/api/stocks/", "/api/review/", "/api/desk/", "/api/workspaces/")
NO_CACHE = ("/api/market/recorder", "/api/stocks/iv", "/api/stocks/scan", "/api/stocks/quick", "/api/stocks/job",
            "/api/review/journal/export", "/api/review/signals", "/api/workspaces/stocks/profile/",
            # 19 Dec 2026: live book views stay uncached. They carry exit/stop alerts, marks and the TWS pill, and
            # the workspaces module already keeps positions 30 s and the regime 120 s; a 120 s copy on top hid fresh
            # stop/target flags and a TWS drop for up to two minutes. Nothing bumps the generation when marks tick.
            "/api/workspaces/markets", "/api/workspaces/index/manage", "/api/workspaces/stocks/manage",
            # 22 Dec 2026: the bounce check reads TWS's forming bar in the last hour; a 120 s copy would show old prices.
            "/api/stocks/bounce")
MAX_AGE_S = 120.0
MAX_ITEMS = 300
HEAVY_SLOTS = 3
# Cheap reads (milliseconds) that must not queue behind heavy pandas views (5 Dec: Held plans sat on "Loading…"
# while three Market/Index views held the slots during a scan). Still cached; they just skip the slot queue.
LIGHT = ("/api/stocks/held-plans", "/api/stocks/ideas", "/api/stocks/universes", "/api/stocks/structurer",
         "/api/stocks/roll", "/api/freshness", "/api/workspaces/index/new")

_gen = 0
_gen_lock = threading.Lock()
_store: dict[str, tuple[int, float, Response]] = {}
_inflight: dict[str, asyncio.Future] = {}
_slots: asyncio.Semaphore | None = None


def bump() -> None:
    """New data arrived somewhere: every kept answer is out of date."""
    global _gen
    with _gen_lock:
        _gen += 1


def generation() -> int:
    return _gen


def clear() -> None:
    _store.clear()
    bump()


def cacheable(request: Request) -> bool:
    p = request.url.path
    if request.query_params.get("refresh", "").lower() in ("1", "true"):
        return False
    return request.method == "GET" and p.startswith(PREFIXES) and not p.startswith(NO_CACHE)


def _copy(r: Response) -> Response:
    out = Response(r.body, status_code=r.status_code, media_type=r.media_type)
    out.headers["x-hub-cache"] = "hit"
    return out


async def middleware(request: Request, call_next):
    global _slots
    if request.method != "GET":
        resp = await call_next(request)
        if resp.status_code < 400 and request.url.path.startswith("/api/"):
            bump()
        return resp
    if not cacheable(request):
        return await call_next(request)
    key = str(request.url.path) + "?" + str(request.url.query)
    now = time.monotonic()
    hit = _store.get(key)
    if hit and hit[0] == _gen and now - hit[1] < MAX_AGE_S:
        return _copy(hit[2])
    fut = _inflight.get(key)
    if fut is not None:
        r = await asyncio.shield(fut)
        return _copy(r) if r is not None else await call_next(request)
    fut = asyncio.get_running_loop().create_future()
    _inflight[key] = fut
    kept: Response | None = None
    try:
        if _slots is None:
            _slots = asyncio.Semaphore(HEAVY_SLOTS)
        gen = _gen
        if request.url.path in LIGHT:
            resp = await call_next(request)
            body = b"".join([chunk async for chunk in resp.body_iterator])
        else:
            async with _slots:
                resp = await call_next(request)
                body = b"".join([chunk async for chunk in resp.body_iterator])
        out = Response(body, status_code=resp.status_code, headers=dict(resp.headers))
        if resp.status_code == 200 and (resp.headers.get("content-type") or "").startswith("application/json"):
            kept = Response(body, status_code=200, media_type="application/json")
            if gen == _gen:  # nothing changed while it ran
                if len(_store) >= MAX_ITEMS:
                    _store.pop(next(iter(_store)))
                _store[key] = (gen, time.monotonic(), kept)
        return out
    finally:
        _inflight.pop(key, None)
        if not fut.done():
            fut.set_result(kept)
