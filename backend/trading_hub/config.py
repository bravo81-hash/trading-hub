"""Settings: settings.example.yaml defaults, overridden by settings.local.yaml, then by settings.ui.yaml (both
git-ignored). settings.ui.yaml is written only by System → Settings, and only for the keys listed in system/settings_ui.py."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
UI_FILE = "settings.ui.yaml"


def root() -> Path:
    """Repo root (or TRADING_HUB_ROOT): where the settings files and data/ live."""
    return Path(os.environ.get("TRADING_HUB_ROOT", ROOT))


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_settings(root_dir: Path | None = None) -> dict[str, Any]:
    r = root_dir or root()
    settings: dict[str, Any] = {}
    for name in ("settings.example.yaml", "settings.local.yaml", UI_FILE):
        p = r / name
        if p.exists():
            settings = _merge(settings, yaml.safe_load(p.read_text(encoding="utf-8")) or {})
    return settings
