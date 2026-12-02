"""Ticker lists: settings.yaml defaults + TradingView watchlist exports.

TradingView exports look like `NASDAQ:AAPL,NYSE:JPM,###LONG SIDE,NASDAQ:NFLX`.
`###NAME` starts a section. Non-US symbols, spreads (`!`) and pairs (`/`) are
skipped. Parser ported from Claude's app.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .paths import OPTIONS_DIR, WATCHLIST_DIR

US_EXCHANGES = {"NASDAQ", "NYSE", "AMEX", "ARCA", "NYSEARCA", "BATS", "CBOE", "OTC"}

# Index / sector / bond / commodity / crypto ETFs: the chat found no volume edge
# on indexes, so these get regime/sector context only, never a volume signal.
# (Ported from Claude's app.)
INDEX_LIKE = {
    "SPY", "QQQ", "IWM", "DIA", "VOO", "VTI", "IVV", "RSP", "MDY", "IJR",
    "XLF", "XLK", "XLY", "XLU", "XLP", "XLV", "XLE", "XLI", "XLRE", "XLB", "XLC",
    "SMH", "SOXX", "XBI", "KRE", "XHB", "XRT", "TLT", "HYG", "GLD", "SLV", "EEM",
    "FXI", "EWJ", "USO", "UNG", "IBIT", "FBTC", "ETHA", "GBTC",
}



# from: pv scanner/universe.py:32
@dataclass
class TickerMeta:
    ticker: str
    tv_symbol: str
    lists: list[str] = field(default_factory=list)
    sections: list[str] = field(default_factory=list)


# from: pv scanner/universe.py:39
def parse_watchlist(text: str) -> list[tuple[str, str, str]]:
    """-> [(yahoo_symbol, tv_symbol, section)]"""
    out, section, seen = [], "", set()
    toks = []
    for chunk in re.split(r"[,\n\r]+", text or ""):
        chunk = chunk.strip()
        if chunk.startswith("###"):          # section names can contain spaces ("###LONG SIDE")
            toks.append(chunk)
        else:
            toks.extend(re.split(r"[\t ]+", chunk))
    for tok in toks:
        tok = tok.strip()
        if not tok:
            continue
        if tok.startswith("###"):
            section = tok.lstrip("#").strip().title()
            continue
        if ":" in tok:
            ex, sym = tok.split(":", 1)
            if ex.upper() not in US_EXCHANGES:
                continue
            tv = f"{ex.upper()}:{sym.upper()}"
        else:
            sym, tv = tok, tok.upper().lstrip("$")
            sym = sym.lstrip("$")
        if not sym or "!" in sym or "/" in sym:
            continue
        y = sym.upper().replace(".", "-")
        if y not in seen:
            seen.add(y)
            out.append((y, tv, section))
    return out


# from: pv scanner/universe.py:73
def builtin_watchlists(folder: Path | None = None) -> dict[str, str]:
    folder = folder or WATCHLIST_DIR
    if not folder.exists():
        return {}
    return {p.stem: p.read_text(encoding="utf-8", errors="ignore") for p in sorted(folder.glob("*.txt"))}


# from: pv scanner/universe.py:80
def tv_link(tv_symbol: str) -> str:
    return f"https://www.tradingview.com/chart/?symbol={tv_symbol}"


# from: pv scanner/universe.py:84
def build_universe(settings: dict, use_defaults: bool = True, lists: list[str] | None = None,
                   extra_text: dict[str, str] | None = None, pasted: list[str] | None = None) -> dict[str, TickerMeta]:
    """Combine the YAML default universe, chosen watchlists and pasted tickers."""
    meta: dict[str, TickerMeta] = {}

    def add(t: str, tv: str, lst: str, sec: str = ""):
        m = meta.setdefault(t, TickerMeta(t, tv))
        if ":" in tv and ":" not in m.tv_symbol:
            m.tv_symbol = tv
        if lst and lst not in m.lists:
            m.lists.append(lst)
        if sec and sec not in m.sections:
            m.sections.append(sec)

    if use_defaults:
        for g, names in settings.get("universe", {}).items():
            for t in names:
                add(t, t.replace("-", "."), "Default")
    texts = builtin_watchlists()
    texts.update(extra_text or {})
    for name in lists or []:
        for y, tv, sec in parse_watchlist(texts.get(name, "")):
            add(y, tv, name, sec)
    for t in pasted or []:
        add(t, t.replace("-", "."), "Pasted")
    return meta


# from: pv scanner/universe.py:112
def is_index_like(ticker: str, settings: dict | None = None) -> bool:
    t = ticker.upper()
    if t in INDEX_LIKE or t.startswith("^"):
        return True
    if settings:
        return t in set(settings.get("universe", {}).get("etf", [])) or t in set(
            str(x).upper() for x in settings.get("index_like_extra", []) or [])
    return False


# ---------------------------------------------------------------- v2.2.1: two universes

MY_POSITIONS = "My Positions"



# from: pv scanner/universe.py:127
def read_symbol_file(path: Path) -> list[str]:
    """One symbol per line (or comma separated); '#' comments allowed; exchange prefixes stripped."""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0]
        for tok in re.split(r"[,\s]+", line):
            tok = tok.strip().upper()
            if not tok:
                continue
            if ":" in tok:
                tok = tok.split(":", 1)[1]
            out.append(tok.replace(".", "-"))
    return list(dict.fromkeys(out))


# from: pv scanner/universe.py:142
def options_universe(settings: dict, folder: Path | None = None, held: list[str] | None = None) -> dict[str, list[str]]:
    """{ticker: [source lists]} for the Options Structurer: shipped TradingView lists + index ETFs.
    C6: "My Positions" is the held tickers from the positions service (`held`), not a shipped file."""
    c = settings.get("options", {}) or {}
    folder = folder or OPTIONS_DIR
    out: dict[str, list[str]] = {}
    for name in c.get("universe_lists") or ["Liquid 100", "Nasdaq 100", "My Positions"]:
        p = folder / f"{name}.txt"
        if name == MY_POSITIONS:
            for t in held or []:
                out.setdefault(str(t).upper(), []).append(name)
        elif p.exists():
            for t in read_symbol_file(p):
                out.setdefault(t, []).append(name)
    for t in c.get("universe_etfs") or []:
        out.setdefault(str(t).upper(), []).append("Index ETFs")
    return out


# from: pv scanner/universe.py:157
def pv_universe_counts(settings: dict, lists: list[str], use_defaults: bool, r2000: list[str] | None) -> dict:
    """Counts for the sidebar: names per source and the de-duplicated total."""
    meta = build_universe(settings, use_defaults, lists)
    base = set(meta)
    r = set(r2000 or [])
    return {"lists": len(base), "r2000": len(r), "r2000_new": len(r - base), "total": len(base | r)}
