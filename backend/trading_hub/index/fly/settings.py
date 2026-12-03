"""FLY engine settings: the packaged defaults (defaults.yaml) with `index.fly:` from settings.local.yaml on top.

from: FLY config.py (load_settings). The regime thresholds come from market/regime.FLY_SETTINGS so C4 and
the FLY engine read one copy.
"""
from __future__ import annotations

import copy
from functools import lru_cache
from pathlib import Path

import yaml

from trading_hub.market.regime import FLY_SETTINGS

DEFAULTS_PATH = Path(__file__).with_name("defaults.yaml")


@lru_cache(maxsize=1)
def _defaults() -> dict:
    with DEFAULTS_PATH.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def load_settings(settings: dict | None = None, events: list[dict] | None = None) -> dict:
    """The FLY settings dict the ported modules expect. ``settings`` is the hub settings; ``events`` are
    extra {date, name} rows (the economic calendar) added to `event_calendar`."""
    hub = settings or {}
    idx = hub.get("index") or {}
    data = _merge(_defaults(), idx.get("fly") or {})
    data = _merge(data, copy.deepcopy(FLY_SETTINGS))
    data["dte_pairs"] = [tuple(int(x) for x in p) for p in data["dte_pairs"]]
    data["bwb_skips"] = [int(x) for x in data["bwb_skips"]]
    data["event_calendar"] = list(data.get("event_calendar") or []) + list(events or [])
    # the hub's F15 flags (index: prefer_monthly / include_weeklies) win over the FLY copies
    if "prefer_monthly" in idx:
        data["prefer_monthly"] = bool(idx["prefer_monthly"])
    if "include_weeklies" in idx:
        for s in (data.get("strategies") or {}).values():
            s["include_weeklies"] = bool(idx["include_weeklies"])
    data["alternatives"] = {**(data.get("alternatives") or {}), **(idx.get("alternatives") or {})}
    return data
