"""One module per outside data source (K-IDs). Shared code: change in its own small commit.

Every fetcher takes an injectable `get(url, params=None, headers=None, timeout=...)` that returns an
object with `.status_code` and `.text` (a requests-compatible session works), so tests never touch
the network. Fetchers report to the freshness registry when one is given, and raise SourceError
(never return zeros) when a source is down: missing data is shown as missing.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

UA = {"User-Agent": "Mozilla/5.0"}
Getter = Callable[..., Any]


class SourceError(RuntimeError):
    """A source could not be read (offline, HTTP error, unexpected format)."""


def default_get() -> Getter:
    import requests  # lazy: tests inject their own getter
    return requests.get


def fetch_text(url: str, get: Getter | None = None, params: dict | None = None, headers: dict | None = None,
               timeout: float = 20) -> str:
    try:
        r = (get or default_get())(url, params=params, headers={**UA, **(headers or {})}, timeout=timeout)
    except Exception as e:  # offline, DNS, timeout
        raise SourceError(f"{url}: {type(e).__name__}: {e}") from e
    if getattr(r, "status_code", 200) != 200:
        raise SourceError(f"{url}: HTTP {r.status_code}")
    return r.text


def report(fresh, name: str, fn: Callable[[], Any]):
    """Run fn, marking the freshness source ok / failed. Re-raises SourceError."""
    try:
        out = fn()
    except Exception as e:
        if fresh is not None:
            fresh.failed(name, f"{type(e).__name__}: {e}")
        raise
    if fresh is not None:
        fresh.ok(name)
    return out
