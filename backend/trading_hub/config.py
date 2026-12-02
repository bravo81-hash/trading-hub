"""Settings: settings.example.yaml defaults, overridden by settings.local.yaml (git-ignored)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_settings(root: Path | None = None) -> dict[str, Any]:
    root = root or Path(os.environ.get("TRADING_HUB_ROOT", ROOT))
    settings: dict[str, Any] = {}
    for name in ("settings.example.yaml", "settings.local.yaml"):
        p = root / name
        if p.exists():
            settings = _merge(settings, yaml.safe_load(p.read_text(encoding="utf-8")) or {})
    return settings
