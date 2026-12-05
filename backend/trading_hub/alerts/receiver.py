"""TradingView webhook listener: one write-only route, separate from the hub.

    python -m trading_hub.alerts.receiver        (127.0.0.1:8801 by default; only runs with a secret set)

TradingView can only post to ports 80/443 on a public address and can't add headers, so a tunnel
(Tailscale Funnel or Cloudflare Tunnel) forwards https://<name>/tv/<secret> to this listener on localhost.
The hub itself (8800) is never exposed: it keeps its localhost-only Host fence and token. This listener:
  - answers only POST /tv/<secret>; everything else is 404, nothing is ever read back out
  - refuses to start without a secret of 24+ characters (keyring "trading-hub"/"tv_webhook", else
    settings tradingview.webhook_secret in settings.local.yaml)
  - caps the body at 4 KB and the rate at 30 a minute, and can require TradingView's published sender IPs
  - stores the alert as a note. It cannot place, stage or change orders (tests/test_no_order_code.py).
"""
from __future__ import annotations

import hmac
import logging
import time
from collections import deque

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from trading_hub import alerts, config
from trading_hub.core.db import open_db

# TradingView's documented webhook senders (support article "About webhooks").
TV_IPS = {"52.89.214.238", "34.212.75.30", "54.218.53.128", "52.32.178.7"}
RATE_PER_MIN = 30
log = logging.getLogger(__name__)


def load_secret(settings: dict) -> str | None:
    try:
        import keyring  # optional
        s = keyring.get_password("trading-hub", "tv_webhook")
        if s:
            return s
    except Exception:  # noqa: BLE001 - no keyring backend
        pass
    return ((settings.get("tradingview") or {}).get("webhook_secret") or None)


def client_ip(request: Request) -> str:
    """Behind a tunnel the peer is the tunnel; the sender is in the forwarding header the tunnel sets."""
    for h in ("cf-connecting-ip", "x-forwarded-for"):
        v = request.headers.get(h)
        if v:
            return v.split(",")[0].strip()
    return request.client.host if request.client else ""


def build_app(secret: str, con, require_tv_ips: bool = False) -> Starlette:
    if not secret or len(secret) < 24:
        raise ValueError("tradingview webhook secret missing or shorter than 24 characters")
    hits: deque[float] = deque()

    async def tv(request: Request):
        if not hmac.compare_digest(request.path_params.get("secret", ""), secret):
            return PlainTextResponse("not found", status_code=404)
        if require_tv_ips and client_ip(request) not in TV_IPS:
            return PlainTextResponse("not found", status_code=404)
        now = time.monotonic()
        while hits and now - hits[0] > 60:
            hits.popleft()
        if len(hits) >= RATE_PER_MIN:
            return PlainTextResponse("slow down", status_code=429)
        hits.append(now)
        raw = await request.body()
        if len(raw) > alerts.MAX_BODY:
            return PlainTextResponse("too large", status_code=413)
        alerts.store(con, raw)
        return PlainTextResponse("ok")

    async def nothing(request: Request):
        return PlainTextResponse("not found", status_code=404)

    return Starlette(routes=[Route("/tv/{secret}", tv, methods=["POST"]),
                             Route("/{path:path}", nothing, methods=["GET", "POST", "PUT", "DELETE", "HEAD"])])


def main() -> int:
    import uvicorn
    s = config.load_settings()
    tvs = s.get("tradingview") or {}
    secret = load_secret(s)
    if not secret or len(secret) < 24:
        print("No TradingView webhook secret (24+ characters) in the keyring or settings.local.yaml: not starting.")
        return 1
    app = build_app(secret, open_db(), bool(tvs.get("require_tv_ips", False)))
    uvicorn.run(app, host="127.0.0.1", port=int(tvs.get("webhook_port", 8801)), log_level="warning",
                access_log=False)   # the secret is in the path: keep it out of the logs
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
