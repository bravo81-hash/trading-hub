"""System → Settings (N9, G15, K2/K9 settings UI). Only the keys below can be changed from the page; each is written to
settings.ui.yaml (git-ignored, read last), never to settings.local.yaml, so account IDs, tokens and passwords are never
shown or written here. Secrets stay in settings.local.yaml or the OS keyring."""
from __future__ import annotations

from typing import Any

import yaml

from trading_hub import config

# path, label, type, extra, group, why
FIELDS: list[dict] = [
    {"key": "scheduler.enabled", "label": "Automatic updates", "type": "bool", "group": "Updates",
     "why": "Update all runs by itself on the clock below (web sources; TWS views also refresh on their own in market hours)."},
    {"key": "scheduler.open_min", "label": "Every N minutes, US session open", "type": "int", "min": 5, "max": 120, "group": "Updates"},
    {"key": "scheduler.closed_min", "label": "Every N minutes, US session closed", "type": "int", "min": 15, "max": 720, "group": "Updates"},
    {"key": "prep.on", "label": "Read everything before the last hour", "type": "bool", "group": "Updates",
     "why": "On every trading day the hub reads all of it by itself, the stock scan included, on the computer that runs the hub. TWS has to be logged in there."},
    {"key": "prep.ready_min", "label": "Ready this many minutes before the close", "type": "int", "min": 30, "max": 180, "group": "Updates"},
    {"key": "app.default_account", "label": "Account shown on open", "type": "account", "group": "App"},
    {"key": "tws.port", "label": "TWS API port", "type": "choice", "choices": [7496, 7497, 4001, 4002], "group": "TWS",
     "why": "7496 TWS live, 7497 TWS paper, 4001/4002 Gateway. Takes effect on restart."},
    {"key": "tws.autoconnect", "label": "Connect to TWS on start", "type": "bool", "group": "TWS", "why": "Takes effect on restart."},
    {"key": "tws.live_lines", "label": "Live prices at once (0 = off)", "type": "int", "min": 0, "max": 80, "group": "TWS",
     "why": "IBKR gives a login about 100 streamed prices, shared with TWS's own windows (Ctrl+Alt+= in TWS shows how many are in use). Fewer here "
            "leaves more for TWS, and the rest of the book comes round more slowly. Takes effect on restart."},
    {"key": "positions.max_snapshot_age_min", "label": "Oldest IBKR snapshot for an import file (min)", "type": "int", "min": 1, "max": 120, "group": "Positions"},
    {"key": "risk.expiry_window_days", "label": "Expiry radar window (US days)", "type": "int", "min": 1, "max": 30, "group": "Risk"},
    {"key": "email.to", "label": "Report e-mail to", "type": "email", "group": "Sharing"},
    {"key": "email.from", "label": "Report e-mail from (Gmail)", "type": "email", "group": "Sharing",
     "why": "The app password goes in the OS keyring (service trading-hub, user smtp) or TRADING_HUB_SMTP_PASSWORD, never here."},
    # Phone companion (phone/): the token and key are kept in the OS keyring, never here
    {"key": "phone.enabled", "label": "Sync the phone copy", "type": "bool", "group": "Phone",
     "why": "Every few minutes the hub pushes an encrypted copy to your private GitHub repository and reads the phone's notes."},
    {"key": "phone.repo", "label": "Private sync repository (owner/name)", "type": "repo", "group": "Phone"},
    {"key": "phone.every_min", "label": "Phone sync every N minutes", "type": "int", "min": 2, "max": 120, "group": "Phone"},
    {"key": "index.pause_calendars", "label": "Pause SPX/RUT short calendars", "type": "bool", "group": "Index",
     "why": "On since 19 Dec 2026: real calendars lost $8.9k over 17 trades and the model can't price them. While on, "
            "they are left out of the new-trade screens and the chain fetch. Off = they come back, on their gates."},
    {"key": "index.watch_f49", "label": "F49 on watch only", "type": "bool", "group": "Index",
     "why": "On since 28 Dec 2026: no edge in the tests once volatility is corrected, and the same bet as A14. The hub goes on following it "
            "in the signal log, but it is never a GO. Stage warns and still sends. Trades you hold are managed as usual."},
    {"key": "index.auto.last_hour", "label": "Refresh SPX, RUT and VIX quotes by themselves in the last hour", "type": "bool", "group": "Index",
     "why": "Every 15 minutes from 14:30 to 16:00 ET, one index at a time, and never while TWS is reading something you asked "
            "for. Off = quotes only change when you press Refresh."},
    # G15: PV behaviour switches (Stocks)
    {"key": "stocks.shorts.allow_promote", "label": "Promote graded SHORT side", "type": "bool", "group": "Stocks",
     "why": "Off by default: 'No new longs' is a filter only (PV v2.3 out-of-sample result)."},
    {"key": "stocks.rules.project_intraday_volume", "label": "Project today's volume to a full day", "type": "bool", "group": "Stocks"},
    {"key": "stocks.tws.use_rth", "label": "Regular-hours bars only", "type": "bool", "group": "Stocks"},
    {"key": "stocks.pv_universe.r2000_slice", "label": "Include the Russell 2000 liquid slice", "type": "bool", "group": "Stocks"},
    {"key": "stocks.options.itm_diag.enabled", "label": "ITM diagonal plan", "type": "bool", "group": "Stocks"},
    {"key": "stocks.options.itm_diag.pullback_entry", "label": "ITM diagonal: pullback entry", "type": "bool", "group": "Stocks"},
    {"key": "stocks.options.itm_diag.short_mode", "label": "ITM diagonal: short strike mode", "type": "choice", "choices": ["dynamic", "fixed"], "group": "Stocks"},
    {"key": "stocks.options.include_pv_longs", "label": "Options universe includes PV longs", "type": "bool", "group": "Stocks"},
    {"key": "stocks.options.smsf_far_dated_diagonals", "label": "SMSF far-dated diagonals on stocks/ETFs", "type": "choice", "choices": ["allow", "block"], "group": "Stocks"},
    {"key": "stocks.falling.fund_pct", "label": "Managed futures slice (% of each account)", "type": "int", "min": 0, "max": 30, "group": "Stocks",
     "why": "Ideas > Stocks > Falling market. 10 by default, 20 is what the test used. It earned about 1.5% a year over cash and paid in 2008 and 2022."},
    {"key": "stocks.trend_funds.fund_pct", "label": "Fund trend slice (% of each account)", "type": "int", "min": 0, "max": 30, "group": "Stocks",
     "why": "Ideas > Stocks > Fund trend: six funds, decided once a month. 10 by default. It made 6.4% a year since 2007 against 10.6% for SPY, with a worst fall of 9.5% against 55%."},
    {"key": "stocks.bounce.dip_half", "label": "Index dips at half size", "type": "bool", "group": "Stocks",
     "why": "On for your first 20 dip trades: 10% of the account per ETF, 20% when the strict signal fires too. Off = 20% and 40%."},
    {"key": "stocks.iv_sweep.auto", "label": "IV sweep runs by itself", "type": "bool", "group": "Stocks"},
    {"key": "stocks.iv_sweep.include_pv_longs", "label": "IV sweep includes PV longs", "type": "bool", "group": "Stocks"},
]
BY_KEY = {f["key"]: f for f in FIELDS}
DEFAULTS = {"index.pause_calendars": True, "index.watch_f49": True, "index.auto.last_hour": True, "phone.enabled": False, "phone.every_min": 10, "phone.repo": "", "scheduler.enabled": True, "scheduler.open_min": 15, "scheduler.closed_min": 60, "prep.on": True, "prep.ready_min": 60, "tws.live_lines": 40}


def _get(d: dict, path: str) -> Any:
    for p in path.split("."):
        if not isinstance(d, dict) or p not in d:
            return None
        d = d[p]
    return d


def _set(d: dict, path: str, v: Any) -> None:
    *head, last = path.split(".")
    for p in head:
        d = d.setdefault(p, {})
    d[last] = v


def _stock_default(path: str) -> Any:
    from trading_hub.stocks import settings as ss
    return _get(ss.defaults(), path.removeprefix("stocks."))


def current(settings: dict) -> list[dict]:
    ui = _read_ui()
    out = []
    for f in FIELDS:
        v = _get(settings, f["key"])
        if v is None:
            v = _stock_default(f["key"]) if f["key"].startswith("stocks.") else DEFAULTS.get(f["key"])
        row = {**f, "value": v, "changed_here": _get(ui, f["key"]) is not None}
        if f["type"] == "account":
            row["choices"] = sorted((settings.get("accounts") or {}).keys())  # aliases only
        out.append(row)
    return out


def _check(f: dict, v: Any, settings: dict) -> Any:
    t = f["type"]
    if t == "bool":
        if not isinstance(v, bool):
            raise ValueError("expected true or false")
        return v
    if t == "int":
        if isinstance(v, bool) or not isinstance(v, int) or not f["min"] <= v <= f["max"]:
            raise ValueError(f"expected a whole number {f['min']}–{f['max']}")
        return v
    if t == "choice":
        if v not in f["choices"]:
            raise ValueError(f"expected one of {f['choices']}")
        return v
    if t == "account":
        if v not in (settings.get("accounts") or {}):
            raise ValueError("unknown account alias")
        return v
    if t == "repo":
        import re
        if v in ("", None):
            return ""
        if not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", v.strip()):
            raise ValueError("expected owner/name")
        return v.strip()
    if t == "email":
        if v in ("", None):
            return ""
        if not isinstance(v, str) or "@" not in v or len(v) > 200 or any(c.isspace() for c in v):
            raise ValueError("expected an e-mail address")
        return v
    raise ValueError("not editable")


def _ui_path():
    return config.root() / config.UI_FILE


def _read_ui() -> dict:
    p = _ui_path()
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}


def save(settings: dict, changes: dict) -> dict:
    """Validate every change first; write none unless all are valid. Returns the new merged settings."""
    errs, good = {}, {}
    for k, v in changes.items():
        f = BY_KEY.get(k)
        if not f:
            errs[k] = "not editable from the page"
            continue
        try:
            good[k] = _check(f, v, settings)
        except ValueError as e:
            errs[k] = str(e)
    if errs:
        raise ValueError(errs)
    ui = _read_ui()
    for k, v in good.items():
        _set(ui, k, v)
    p = _ui_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text("# Written by System → Settings. Delete a line to fall back to settings.local.yaml.\n"
                   + yaml.safe_dump(ui, sort_keys=True), encoding="utf-8")
    tmp.replace(p)
    return config.load_settings()
