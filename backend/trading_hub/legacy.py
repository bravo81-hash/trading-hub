"""Picks up the account setup the old apps already have, so a new install needs no typing.

TWS Matcher's config.json holds the IBKR account IDs with their codes (MGN, SMSF), the ONE group -> account map,
the ONE export folders, tolerances and acknowledged findings. options-desk's config.local.json holds the same IDs
with labels (and any extra account, e.g. a third one), and the desk's risk limits: config.local.json's risk.stress
(limit_pct = stress limit, cap_pct = A14 cap, move) plus every later change made on its Rules page (data/desk.db). On first start, when settings.local.yaml has no real
account IDs, this reads whichever of those files exist on this computer and writes the hub's equivalents into
settings.local.yaml (git-ignored, never committed). Nothing else is copied: no e-mail passwords, no tokens.
Accounts are imported while settings.local.yaml has no real IDs; limits while it has no risk.limits values. Once there,
nothing is imported again, so an edit there always wins.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger(__name__)
PLACEHOLDER = "U0000000"

# where the old apps live on Bhavik's PCs (home-relative); settings `legacy.tm_dirs` / `legacy.od_dirs` add more
TM_DIRS = ["TWS-Matcher", "TWS Matcher", "TWS-Matcher-Share", "Downloads/TWS-Matcher", "Downloads/TWS Matcher",
           "Downloads/TWS-Matcher/TWS-Matcher", "Documents/TWS-Matcher", "Documents/TWS Matcher", "Desktop/TWS-Matcher"]
OD_DIRS = ["options-desk", "Downloads/options-desk", "Documents/options-desk"]


def _read_json(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _find(home: Path, dirs: list[str], name: str) -> Path | None:
    for d in dirs:
        p = (Path(d).expanduser() if d.startswith(("~", "/")) or ":" in d else home / d) / name
        if p.is_file():
            return p
    return None


def _real(v: Any) -> bool:
    return bool(v) and str(v).strip() not in ("", PLACEHOLDER, "IBKR_ACCOUNT_ID")


def build(tm: dict | None, od: dict | None) -> dict:
    """The settings.local.yaml keys the hub needs, from the old apps' configs. {} when nothing usable."""
    alias_of: dict[str, str] = {}  # IBKR ID -> alias
    for acct, code in ((tm or {}).get("account_codes") or {}).items():
        if _real(acct) and code and code != "ACCOUNT_CODE":
            alias_of[str(acct)] = str(code)
    for acct, label in (((od or {}).get("risk") or {}).get("account_labels") or {}).items():
        if _real(acct) and label and str(acct) not in alias_of:
            alias_of[str(acct)] = str(label)
    if not alias_of:
        return {}
    accounts: dict[str, str] = {}
    for acct, alias in alias_of.items():  # aliases must be unique: a repeat keeps the first, the next gets a suffix
        a, n = alias, 2
        while a in accounts:
            a, n = f"{alias} {n}", n + 1
        accounts[a] = acct
        alias_of[acct] = a
    groups = dict((tm or {}).get("account_map") or {})
    groups.update({k: v for k, v in (((od or {}).get("risk") or {}).get("account_map") or {}).items() if k not in groups})
    pos: dict[str, Any] = {"one_accounts": {g: alias_of[str(i)] for g, i in groups.items()
                                            if g != "ONE_ACCOUNT_NAME" and str(i) in alias_of}}
    if tm:
        for k in ("ignore_one_accounts", "one_export_dirs", "flex_timezone", "tolerances"):
            if tm.get(k):
                pos[k] = tm[k]
        ack = []
        for a in tm.get("acknowledged") or []:  # TM keys findings by account ID; the hub by alias
            acct, _, label = str(a).partition("|")
            if label and acct in alias_of:
                ack.append(f"{alias_of[acct]}|{label}")
        if ack:
            pos["acknowledged"] = ack
    return {"accounts": accounts, "positions": pos}


def od_limits(od: dict | None, changes: list[dict] = ()) -> dict:
    """risk.limits from options-desk: its config values, then each change made in the desk in order. {} when none."""
    st = ((od or {}).get("risk") or {}).get("stress") or {}
    out: dict[str, Any] = {k: v for k, v in (("stress", st.get("limit_pct")), ("cap:A14", st.get("cap_pct"))) if v is not None}
    for r in changes:  # oldest first; the hub's own Limits applies tighter/looser timing from here on
        out[str(r["key"])] = r["new"]
    out = {k: v for k, v in out.items() if v is not None}
    if out and st.get("move"):
        out["move"] = st["move"]
    return out


def _od_changes(od_p: Path | None, today: str) -> list[dict]:
    """The desk's limit changes in force by `today`, read-only. [] when there's no desk database."""
    db = od_p.parent / "data" / "desk.db" if od_p else None
    if not db or not db.is_file():
        return []
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            con.row_factory = sqlite3.Row
            return [dict(r) for r in con.execute(
                "SELECT key, new FROM limit_changes WHERE effective <= ? ORDER BY id", (today,))]
        finally:
            con.close()
    except sqlite3.Error:
        return []  # no table yet: the config values stand


def _has_limits(cur: dict) -> bool:
    lim = (cur.get("risk") or {}).get("limits") or {}
    return any(v is not None for k, v in lim.items() if k != "move")


def _has_pnl(cur: dict) -> bool:
    p = cur.get("pnl") or {}
    return bool(p.get("seed_od_db") or p.get("seed_tm_nav_history") or (p.get("flex") or {}).get("token")
                or (p.get("flex") or {}).get("key_file"))


def pnl_sources(home: Path, cfg: dict) -> dict:
    """Paths (never contents) of the old apps' P&L history and options-desk's Flex key file. The history is
    imported once by api/pnl.seed; the Flex token stays in options-desk's own file and is read from there."""
    od = list(cfg.get("od_dirs") or []) + OD_DIRS
    out: dict[str, Any] = {}
    db = _find(home, od, "data/desk.db")
    if db:
        out["seed_od_db"] = str(db)
    nav = _find(home, list(cfg.get("tm_dirs") or []) + TM_DIRS, "nav_history.json")
    if nav:
        out["seed_tm_nav_history"] = str(nav)
    fk = _find(home, od, "data/flex_key.json")
    k = _read_json(fk) if fk else None
    if k and k.get("token") and k.get("query_id"):
        out["flex"] = {"key_file": str(fk)}
    return out


def import_if_needed(root_dir: Path, settings: dict, home: Path | None = None) -> dict | None:
    """Write the old apps' account setup (while there are no real IDs) and options-desk's risk limits (while there are
    none) into settings.local.yaml.
    Returns what was imported (with the sources, no IDs), or None when nothing was done."""
    local = root_dir / "settings.local.yaml"
    try:
        cur = (yaml.safe_load(local.read_text(encoding="utf-8")) or {}) if local.exists() else {}
    except (OSError, yaml.YAMLError):
        return None  # a local file we can't read is never overwritten
    need_acc = not any(_real(v) for v in (cur.get("accounts") or {}).values())
    need_lim = not _has_limits(cur)
    need_pnl = not _has_pnl(cur)
    if not (need_acc or need_lim or need_pnl):
        return None
    home = home or Path.home()
    cfg = settings.get("legacy") or {}
    if cfg.get("enabled") is False:
        return None
    tm_p = _find(home, list(cfg.get("tm_dirs") or []) + TM_DIRS, "config.json")
    od_p = _find(home, list(cfg.get("od_dirs") or []) + OD_DIRS, "config.local.json")
    tm = _read_json(tm_p) if tm_p else None
    if tm is not None and "account_codes" not in tm and "account_map" not in tm:
        tm, tm_p = None, None  # some other app's config.json
    od = _read_json(od_p) if od_p else None
    new = build(tm, od) if need_acc else {}
    lim = {}
    if need_lim and od is not None:
        from trading_hub.risk.limits import session_date
        lim = od_limits(od, _od_changes(od_p, session_date().isoformat()))
    pnl = pnl_sources(home, cfg) if need_pnl else {}
    if not new and not lim and not pnl:
        return None
    merged = dict(cur)
    info: dict[str, Any] = {"from": [str(p) for p in ((tm_p, od_p) if new else (od_p,) if lim else ()) if p]}
    if pnl:
        merged["pnl"] = {**(cur.get("pnl") or {}), **pnl}
        if pnl.get("flex"):
            merged["pnl"]["flex"] = {**((cur.get("pnl") or {}).get("flex") or {}), **pnl["flex"]}
        info["pnl"] = sorted(k for k in pnl)
        info["from"] += [v for v in (pnl.get("seed_od_db"), pnl.get("seed_tm_nav_history"), (pnl.get("flex") or {}).get("key_file")) if v]
    if new:
        merged["accounts"] = new["accounts"]
        merged["positions"] = {**(cur.get("positions") or {}), **new["positions"]}
        info.update(aliases=sorted(new["accounts"]), one_groups=len(new["positions"].get("one_accounts") or {}))
    if lim:
        risk = dict(cur.get("risk") or {})
        risk["limits"] = {**(risk.get("limits") or {}), **lim}
        merged["risk"] = risk
        info["limits"] = sorted(k for k in lim if k != "move")
    seen = []  # sources named by an earlier import stay named
    if local.exists():
        for line in local.read_text(encoding="utf-8").splitlines():
            if not line.startswith("#"):
                break
            if line.startswith("#   "):
                seen.append(line[4:].strip())
    sources = list(dict.fromkeys(seen + info["from"]))
    note = ("# Setup imported from the old apps (trading_hub/legacy.py):\n"
            + "".join(f"#   {p}\n" for p in sources)
            + "# Edit freely: what is here is never imported again. Never commit this file.\n")
    body = yaml.safe_dump(merged, sort_keys=False, allow_unicode=True)
    local.write_text(note + body, encoding="utf-8")
    log.info("imported setup from the old apps: %s", info)
    return info
