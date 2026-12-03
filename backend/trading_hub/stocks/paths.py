"""Where the Stocks tab keeps its files (replaces PV `config.APP_DIR` / `config.cache_dir`).

Shipped lists (TradingView watchlists, options universes, Russell seed, evidence seed) live in
`stocks/lists/` inside the package. Downloaded bars and meta caches live under the repo's
git-ignored `data/` folder, never inside the package.
"""
from __future__ import annotations

from pathlib import Path

from trading_hub import config

PKG_DIR = Path(__file__).resolve().parent
LISTS_DIR = PKG_DIR / "lists"
WATCHLIST_DIR = LISTS_DIR / "watchlists"
OPTIONS_DIR = LISTS_DIR / "options"
SEED_SLICE = LISTS_DIR / "russell2000_liquid_seed.txt"
SEED_MEMBERS = LISTS_DIR / "russell2000_members_seed.csv"  # not shipped: the liquid-slice seed is enough
EVIDENCE_SEED = LISTS_DIR / "evidence_seed.json"


def data_dir() -> Path:
    d = config.root() / "data" / "stocks"
    d.mkdir(parents=True, exist_ok=True)
    return d


# from: pv config.py:24
def cache_dir(settings: dict) -> Path:
    d = Path((settings.get("data", {}) or {}).get("cache_dir") or "cache")
    if not d.is_absolute():
        d = data_dir() / d
    d.mkdir(parents=True, exist_ok=True)
    return d


def evidence_path() -> Path:
    return data_dir() / "evidence.json"


# from: pv config.py:32
def parse_pasted(text: str) -> list[str]:
    """'aapl, msft nvda\\nbrk.b' -> ['AAPL', 'MSFT', 'NVDA', 'BRK-B'] (G13 paste box)."""
    out: list[str] = []
    for raw in (text or "").replace(",", " ").replace(";", " ").split():
        t = raw.strip().upper().replace(".", "-").lstrip("$")
        if t and t not in out:
            out.append(t)
    return out
