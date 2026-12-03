"""C5 Index scanners: SPX/RUT structures, today's pick, verdict, alternatives and the A13 conflict check.

Settings live under `index:` (F15 flags): skip_same_side, check_live, avoid[], prefer_monthly,
include_weeklies{strategy: bool}, event_calendar[].
"""
from __future__ import annotations


def cfg(settings: dict | None) -> dict:
    return ((settings or {}).get("index") or {}) if isinstance(settings, dict) else {}
