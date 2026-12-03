"""Stocks-tab settings: PV defaults (`defaults.yaml`) overridden by the app's `stocks:` section.

Every ported PV function takes this merged dict as `settings`, so its keys keep PV's names.
"""
from __future__ import annotations

import copy
from functools import lru_cache
from pathlib import Path

import yaml

from trading_hub import config

DEFAULTS_PATH = Path(__file__).resolve().parent / "defaults.yaml"


@lru_cache(maxsize=1)
def defaults() -> dict:
    data = yaml.safe_load(DEFAULTS_PATH.read_text(encoding="utf-8")) or {}
    return _norm(data)


def _norm(data: dict) -> dict:
    # from: pv config.py:14 (upper-case the universe lists)
    uni = data.get("universe", {}) or {}
    data["universe"] = {g: [str(t).upper().strip() for t in (v or [])] for g, v in uni.items()}
    return data


def load(app_settings: dict | None = None, db_path: str | Path | None = None) -> dict:
    """PV-shaped settings for the Stocks tab. `db_path` is the app DB (iv_hist); tests pass a temp file."""
    app_settings = app_settings or {}
    s = config._merge(copy.deepcopy(defaults()), copy.deepcopy(app_settings.get("stocks", {}) or {}))
    s = _norm(s)
    if db_path is None:
        from trading_hub.core import db
        db_path = db.db_path(app_settings) if app_settings else None
    s["_db_path"] = str(db_path) if db_path else None
    return s
