"""Token for state-changing routes (BUG-16).

TM ran "send email" and "check now" as plain GETs, so any web page open in the same
browser could trigger them. Here every state-changing route is POST and needs the
`X-Hub-Token` header. The token is random per server start and handed to the page
by `/api/shell`; a page on another origin can't read that response (no CORS), so it
can't learn the token. The Origin check is a second fence.
"""
from __future__ import annotations

import hmac
import secrets

from fastapi import Header, HTTPException, Request

TOKEN = secrets.token_urlsafe(32)
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def _origin_ok(origin: str | None) -> bool:
    if not origin:  # same-origin fetches from some browsers, curl, tests
        return True
    host = origin.split("://", 1)[-1].split("/", 1)[0]
    host = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    return host in ALLOWED_HOSTS


def host_ok(host_header: str | None) -> bool:
    """DNS-rebinding fence: only answer requests addressed to localhost."""
    if not host_header:
        return False
    h = host_header.rsplit(":", 1)[0] if not host_header.endswith("]") else host_header
    return h in ALLOWED_HOSTS


def _check(request: Request, x_hub_token: str | None) -> None:
    if not host_ok(request.headers.get("host")) or not _origin_ok(request.headers.get("origin")):
        raise HTTPException(403, "cross-origin request refused")
    if not x_hub_token or not hmac.compare_digest(x_hub_token, TOKEN):
        raise HTTPException(403, "missing or wrong X-Hub-Token")


def reading_token(request: Request, x_hub_token: str | None = Header(default=None)) -> None:
    """The same check on a GET that hands out a file of his fills: only the hub's own page can fetch it."""
    _check(request, x_hub_token)


def require_token(request: Request, x_hub_token: str | None = Header(default=None)) -> None:
    """FastAPI dependency: `@router.post(..., dependencies=[Depends(require_token)])`."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        raise HTTPException(405, "state-changing routes must be POST")
    _check(request, x_hub_token)
