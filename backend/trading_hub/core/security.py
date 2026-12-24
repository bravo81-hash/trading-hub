"""Token for state-changing routes (BUG-16).

TM ran "send email" and "check now" as plain GETs, so any web page open in the same
browser could trigger them. Here every state-changing route is POST and needs the
`X-Hub-Token` header. The token is random per server start and handed to the page
by `/api/shell`; a page on another origin can't read that response (no CORS), so it
can't learn the token. The Origin check is a second fence.

One hub for two computers (24 Dec 2026): the hub on the Mac still listens on 127.0.0.1 only. `tailscale serve` on the same Mac
takes https from his own devices and passes it on, with the name of the person who asked (`Tailscale-User-Login`; it
removes that header from what comes in). A request for one of `app.private_names` is answered only with a login in
`app.private_users`. Both empty: localhost only, as always.
"""
from __future__ import annotations

import hmac
import secrets

from fastapi import Header, HTTPException, Request

TOKEN = secrets.token_urlsafe(32)
LOGIN = "tailscale-user-login"
# serve adds the first two to everything it passes on, and takes the Tailscale ones out of what comes in
HANDED_ON = ("x-forwarded-host", "x-forwarded-for", LOGIN, "tailscale-headers-info", "tailscale-funnel-request")
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


_private: dict[str, frozenset[str]] = {"names": frozenset(), "users": frozenset()}


def allow_private(settings: dict | None) -> None:
    """Read app.private_names and app.private_users (called once, when the hub starts)."""
    a = (settings or {}).get("app") or {}
    names = frozenset(str(x).strip().lower().rstrip(".") for x in a.get("private_names") or [] if str(x).strip())
    users = frozenset(str(x).strip().lower() for x in a.get("private_users") or [] if str(x).strip())
    if bad := [n for n in names if not n.endswith(".ts.net")]:
        raise ValueError(f"app.private_names: only a Tailscale name (….ts.net) can be let in, not {bad[0]}")
    if names and not users:
        raise ValueError("app.private_names needs app.private_users: the Tailscale login that may open the hub")
    _private.update(names=names, users=users)


def _host(value: str) -> str:
    return (value.rsplit(":", 1)[0] if not value.endswith("]") else value).lower()


def private_ok(host_header: str | None, login: str | None) -> bool:
    """A request that came over the private link, from him."""
    return bool(host_header and login) and _host(host_header) in _private["names"] and login.strip().lower() in _private["users"]


def _origin_ok(origin: str | None) -> bool:
    if not origin:  # same-origin fetches from some browsers, curl, tests
        return True
    host = origin.split("://", 1)[-1].split("/", 1)[0]
    return _host(host) in ALLOWED_HOSTS


def host_ok(host_header: str | None) -> bool:
    """DNS-rebinding fence: only answer requests addressed to localhost."""
    if not host_header:
        return False
    return _host(host_header) in ALLOWED_HOSTS


def request_ok(request: Request) -> bool:
    """Addressed to localhost, or over the private link by him. What `app.localhost_only` asks of every request.
    `tailscale serve` passes the Host on as the other device wrote it, so "localhost" counts only without its marks: a
    request that was handed on needs his login (BUG-130)."""
    here = host_ok(request.headers.get("host")) and not any(h in request.headers for h in HANDED_ON)
    return here or private_ok(request.headers.get("host"), request.headers.get(LOGIN))


def _same_site(request: Request) -> bool:
    """The page that asks is the hub's own: over the private link the origin must be that very name."""
    origin, host = request.headers.get("origin"), request.headers.get("host")
    if host_ok(host):
        return _origin_ok(origin)
    return not origin or origin.lower() == f"https://{(host or '').lower().removesuffix(':443')}"    # an origin leaves https's own port out


def _check(request: Request, x_hub_token: str | None) -> None:
    if not request_ok(request) or not _same_site(request):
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
