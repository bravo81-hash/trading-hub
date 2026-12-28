"""One reconciliation cycle: IBKR snapshot, fill journal, ONE report, diff, import files.

Account IDs stay inside this module. Everything it returns uses the aliases
from settings ``accounts`` (MGN, SMSF), so no ID reaches the page.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any

from trading_hub.core import clock

from . import canonical, fill_history, flex_export, import_store, naming_check, one_reader, reconcile, report_in, settlement, snapshots, structures, tv_list
from . import orders as open_orders

log = logging.getLogger(__name__)

DEFAULT_MAX_AGE_MIN = 10


class Kv:
    """Small JSON values that must survive a restart (the fill journal)."""

    def __init__(self, con: sqlite3.Connection, lock: threading.RLock):
        self.con, self.lock = con, lock

    def get(self, key: str) -> Any:
        with self.lock:
            row = self.con.execute("SELECT value FROM positions_kv WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key: str, value: Any) -> None:
        with self.lock:
            self.con.execute(
                "INSERT OR REPLACE INTO positions_kv(key, value, updated_at) VALUES (?,?,?)",
                (key, json.dumps(value, default=str), datetime.now(timezone.utc).isoformat()))
            self.con.commit()


def config(settings: dict) -> dict:
    """The ``positions`` settings block with defaults filled in (A16)."""
    p = dict(settings.get("positions") or {})
    return {
        "account_map": dict(p.get("one_accounts") or {}),  # ONE group -> alias
        "ignore_one_accounts": list(p.get("ignore_one_accounts") or []),
        "tolerances": {**reconcile.DEFAULT_TOLERANCES, **(p.get("tolerances") or {})},
        "acknowledged": list(p.get("acknowledged") or []),  # "ALIAS|label"
        "flex_timezone": p.get("flex_timezone") or flex_export.DEFAULT_TZ,
        "one_export_dirs": report_in.with_folder([os.path.expanduser(d) for d in (p.get("one_export_dirs") or [])]),
        # "" turns the automatic saving off
        "one_import_dir": os.path.expanduser(import_store.DEFAULT_DIR if p.get("one_import_dir") is None
                                             else str(p["one_import_dir"])) or None,
        "max_snapshot_age_min": float(p.get("max_snapshot_age_min") or DEFAULT_MAX_AGE_MIN),
    }


class Aliases:
    """IBKR account ID -> alias. IDs not in settings become "Account 1", "Account 2", ...

    numbered by sorted ID among ``known`` (every ID in the snapshot), so the
    labels are stable between cycles and carry no fragment of the ID.
    """

    def __init__(self, accounts: dict | None, known=()):
        self.by_id = {str(v): k for k, v in (accounts or {}).items() if v and v != "U0000000"}
        unmapped = sorted({str(a).strip() for a in known if str(a).strip()} - set(self.by_id))
        self.extra = {a: f"Account {n}" for n, a in enumerate(unmapped, start=1)}

    @classmethod
    def for_snapshot(cls, accounts: dict | None, snap: dict) -> "Aliases":
        ids = list(snap.get("managed_accounts") or [])
        for key in ("legs", "fills_today", "cancelled_fills"):
            ids += [r.get("account") for r in snap.get(key) or []]
        return cls(accounts, [i for i in ids if i])

    def __call__(self, account_id: Any) -> str:
        a = str(account_id or "").strip()
        if not a:
            return ""
        if a not in self.by_id and a not in self.extra:
            self.extra[a] = f"Account {len(self.extra) + 1}"
        return self.by_id.get(a) or self.extra[a]

    def snapshot(self, snap: dict) -> dict:
        """Copy of an IBKR snapshot with every account ID replaced by its alias."""
        def fix(rows):
            return [{**r, "account": self(r.get("account"))} for r in rows or []]
        return {**snap,
                "managed_accounts": [self(a) for a in snap.get("managed_accounts") or []],
                "legs": fix(snap.get("legs")), "fills_today": fix(snap.get("fills_today")),
                "cancelled_fills": fix(snap.get("cancelled_fills"))}


def _strip_ids(rows: list[dict]) -> list[dict]:
    """Drop order and execution IDs: the page doesn't need them."""
    return [{k: v for k, v in r.items() if k not in ("execId", "permId", "orderId")} for r in rows or []]


def import_files(snap_raw: dict, completeness: dict, aliases: Aliases, tz_name: str) -> list[dict]:
    """One ONE import file per account, named POSSIBLY_INCOMPLETE when fills may be missing (A9)."""
    rows_by_acct, _ = flex_export.generate(snap_raw, tz_name)
    out = []
    for acct in sorted(set(rows_by_acct) | {a for a in completeness if a != "UNASSIGNED"}):
        comp = completeness.get(acct) or {}
        status = comp.get("status") or flex_export.POSSIBLY_INCOMPLETE
        alias = aliases(acct)
        trade_date = comp.get("trade_date") or clock.us_date().isoformat()
        out.append({
            "account": alias,
            "advisor_master": flex_export.is_advisor_master(acct),
            "rows": len(rows_by_acct.get(acct, [])),
            "status": status,
            "trade_date": trade_date,
            "baseline_source": comp.get("baseline_source"),
            "commission_pending": comp.get("commission_pending") or 0,
            "issues": [{k: v for k, v in i.items() if k != "execution_ids"}
                       | ({"executions": len(i["execution_ids"])} if i.get("execution_ids") else {})
                       for i in comp.get("discrepancies") or []],
            "file_name": flex_export.file_name(import_store.label(alias), trade_date, status),
        })
    return out


def import_csv(snap_raw: dict, aliases: Aliases, alias: str, tz_name: str) -> str:
    rows_by_acct, _ = flex_export.generate(snap_raw, tz_name)
    rows = next((r for a, r in rows_by_acct.items() if aliases(a) == alias), [])
    return flex_export.to_csv(rows)


async def run_cycle(ib: Any, settings: dict, kv: Kv, prints: settlement.PrintCache | None,
                    now: datetime | None = None, one_path: str | None = None) -> dict:
    """Everything the Positions tab shows, in one dict. Raises nothing for missing ONE data."""
    cfg = config(settings)
    now = now or datetime.now(timezone.utc)

    raw = await canonical.build_snapshot(ib, now=now)
    all_fills = raw.get("fills_today") or []  # TWS can still report earlier days; the journal keeps today only
    raw, completeness, journal = flex_export.update_execution_journal(raw, kv.get("flex_journal"), now=now)
    aliases = Aliases.for_snapshot(settings.get("accounts"), raw)
    kv.put("flex_journal", journal)
    ibkr = aliases.snapshot(raw)

    path = one_path or one_reader.find_default_csv(cfg["one_export_dirs"])
    one = None
    one_error = None
    if path:
        try:
            one = one_reader.build_one_snapshot(path, as_of=clock.us_date(now))
            wants = {(t.get("underlying"), str(t.get("expiry"))) for t in one.get("unsettled_trades") or []}
            if wants and ib is not None:
                closes = await settlement.collect_settlement_closes(ib, wants, prints)
                one_reader.apply_settlement(one["unsettled_trades"], closes)
            for t in one.get("unsettled_trades") or []:
                t["settlement_note"] = one_reader.settlement_note(t) if t.get("settlement") else None
        except Exception as exc:  # a bad export must not hide the IBKR side
            log.exception("ONE report unreadable")
            one, one_error = None, f"{os.path.basename(path)}: {exc}"
    else:
        one_error = "No ONE Summary or Detail report found in the export folders."

    result: dict[str, Any] = {
        "captured_at": ibkr["captured_at"],
        "accounts": sorted(set(ibkr["managed_accounts"]) - {""}),
        "legs": [{**leg, "label": canonical.leg_label(leg)} for leg in ibkr["legs"]],
        "fills_today": _strip_ids(ibkr["fills_today"]),
        "cancelled_fills": _strip_ids(ibkr["cancelled_fills"]),
        "ibkr_errors": raw.get("errors") or [],
        "unlabelled_exec_times": raw.get("unlabelled_exec_times") or 0,
        "import_files": import_files(raw, completeness, aliases, cfg["flex_timezone"]),
        "one": None,
        "one_error": one_error,
        "recon": None,
        "orders": await open_orders.read(ib, raw["legs"], aliases) if ib is not None else {"status": "missing", "why": "TWS is not connected", "orders": []},
        "naming": [],
        "held": structures.aggregate(structures.rows_from_legs(ibkr["legs"])),
    }
    if one is not None:
        recon = reconcile.reconcile_snapshots(ibkr, one, cfg, now=now)
        recon["fills_today"] = result["fills_today"]
        recon["cancelled_fills"] = result["cancelled_fills"]
        recon["one_source"] = os.path.basename(recon.get("one_source") or "")
        for finds in recon["accounts"].values():
            for f in finds:
                f["actionable"] = reconcile.is_actionable_finding(f)
        result["recon"] = recon
        mtime = one.get("source_mtime")
        result["one"] = {
            "file": os.path.basename(path or ""),
            "modified_at": datetime.fromtimestamp(mtime, timezone.utc).isoformat() if mtime else None,
            "groups": one.get("accounts") or [],
            "trades": len(one.get("trades") or []),
        }
        result["naming"] = naming_check.report(one.get("raw_legs") or [], cfg["account_map"])
    if (settings.get("tradingview") or {}).get("positions_list", True):
        confirmed = ib is not None and bool(result["accounts"]) and not result["ibkr_errors"]
        tv_list.write(ibkr["legs"], confirmed=confirmed)  # TradingView "Hub · Positions" list (aliases only)
    result["_all_fills"] = all_fills
    result["_fills_now"] = ibkr["fills_today"]      # with their order numbers: which legs were one order (risk/live_book.py)
    result["_fills_earlier"] = fill_history.update(kv, today=clock.us_date(now), fills_today=ibkr["fills_today"], tws_fills=all_fills,
                                                   alias=aliases, captured_at=ibkr["captured_at"])
    result["_raw"] = raw  # kept server-side for the import CSV; never sent to the page
    return result


def save_imports(result: dict, settings: dict, kv: Kv) -> str | None:
    """Save this cycle's ONE import files (one_import_dir). Returns the error text, or None."""
    cfg = config(settings)
    raw = result["_raw"]
    aliases = Aliases.for_snapshot(settings.get("accounts"), raw)
    return import_store.save(
        cfg["one_import_dir"], files=result["import_files"],
        csv_for=lambda alias: import_csv(raw, aliases, alias, cfg["flex_timezone"]),
        all_fills=result["_all_fills"], alias=aliases, kv=kv, captured_at=result["captured_at"],
        tz_name=cfg["flex_timezone"], ibkr_errors=bool(result["ibkr_errors"]))


def public(result: dict | None) -> dict | None:
    return None if result is None else {k: v for k, v in result.items() if not k.startswith("_")}


def fresh_raw(result: dict | None, settings: dict, now: datetime | None = None) -> dict:
    """The last IBKR snapshot, refused if too old to build an import file from (A11)."""
    if not result:
        raise snapshots.StaleSnapshotError("No IBKR snapshot yet. Press Check now.")
    return snapshots.require_fresh(result["_raw"], max_age_minutes=config(settings)["max_snapshot_age_min"],
                                   now=now)
