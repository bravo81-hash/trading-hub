"""First start picks up the old apps' account setup (no typing), never overwrites real IDs, copies no secrets."""
import json

import yaml

from trading_hub import legacy

TM = {"account_map": {"SMSF": "U2000002", "A14+HV7": "U1000001", "Test": "U9"}, "ignore_one_accounts": ["Test"],
      "one_export_dirs": ["~/Downloads"], "flex_timezone": "Australia/Sydney",
      "account_codes": {"U1000001": "MGN", "U2000002": "SMSF"}, "tolerances": {"price_abs": 0.05},
      "acknowledged": ["U1000001|SPX 20270115 6000P"], "email": {"password": "secret-app-password"}}
OD = {"risk": {"account_map": {"Other": "U3000003"}, "account_labels": {"U1000001": "MGN", "U3000003": "Borg"}}}


def _home(tmp_path):
    h = tmp_path / "home"
    (h / "TWS-Matcher").mkdir(parents=True)
    (h / "options-desk").mkdir()
    (h / "TWS-Matcher" / "config.json").write_text(json.dumps(TM))
    (h / "options-desk" / "config.local.json").write_text(json.dumps(OD))
    return h


def test_imports_accounts_and_one_groups_once(tmp_path):
    root = tmp_path / "hub"
    root.mkdir()
    (root / "settings.local.yaml").write_text("app:\n  port: 8800\n")
    info = legacy.import_if_needed(root, {}, home=_home(tmp_path))
    assert info and info["aliases"] == ["Borg", "MGN", "SMSF"] and info["one_groups"] == 3
    text = (root / "settings.local.yaml").read_text(encoding="utf-8")
    s = yaml.safe_load(text)
    assert s["app"]["port"] == 8800
    assert s["accounts"] == {"MGN": "U1000001", "SMSF": "U2000002", "Borg": "U3000003"}
    assert s["positions"]["one_accounts"] == {"SMSF": "SMSF", "A14+HV7": "MGN", "Other": "Borg"}
    assert s["positions"]["acknowledged"] == ["MGN|SPX 20270115 6000P"]
    assert s["positions"]["ignore_one_accounts"] == ["Test"]
    assert "secret-app-password" not in text and "email" not in s
    # second start: real IDs are there, so nothing is imported again (an edit always wins)
    assert legacy.import_if_needed(root, {}, home=_home(tmp_path / "again")) is None


def test_nothing_found_or_switched_off_leaves_the_file_alone(tmp_path):
    root = tmp_path / "hub"
    root.mkdir()
    (root / "settings.local.yaml").write_text("app:\n  port: 8800\n")
    assert legacy.import_if_needed(root, {}, home=tmp_path / "empty") is None
    assert legacy.import_if_needed(root, {"legacy": {"enabled": False}}, home=_home(tmp_path)) is None
    assert (root / "settings.local.yaml").read_text(encoding="utf-8") == "app:\n  port: 8800\n"


def test_imports_options_desk_limits_with_desk_changes(tmp_path):
    import sqlite3
    h = _home(tmp_path)
    od = {**OD, "risk": {**OD["risk"], "stress": {"limit_pct": 10, "cap_pct": 20, "move": 4}}}
    (h / "options-desk" / "config.local.json").write_text(json.dumps(od))
    (h / "options-desk" / "data").mkdir()
    con = sqlite3.connect(h / "options-desk" / "data" / "desk.db")
    con.execute("CREATE TABLE limit_changes (id INTEGER PRIMARY KEY AUTOINCREMENT, made TEXT, key TEXT, old REAL, new REAL, effective TEXT)")
    con.executemany("INSERT INTO limit_changes (made, key, old, new, effective) VALUES (?,?,?,?,?)",
                    [("2026-01-05", "cap:F49", None, 15, "2026-01-05"), ("2026-01-06", "stress", 10, 8, "2026-01-06"),
                     ("2099-01-01", "cap:total", None, 30, "2099-01-02")])  # not in force yet: left out
    con.commit()
    con.close()
    root = tmp_path / "hub"
    root.mkdir()
    # accounts already imported earlier: only the limits are added, the IDs stay as they are
    (root / "settings.local.yaml").write_text("# Setup imported from the old apps:\n#   /old/TWS Matcher/config.json\n"
                                              "accounts:\n  MGN: U1000001\nrisk:\n  expiry_window_days: 7\n")
    info = legacy.import_if_needed(root, {}, home=h)
    assert info and info["limits"] == ["cap:A14", "cap:F49", "stress"] and "aliases" not in info
    text = (root / "settings.local.yaml").read_text(encoding="utf-8")
    assert "#   /old/TWS Matcher/config.json" in text and "options-desk" in text.split("\n", 3)[2]
    s = yaml.safe_load(text)
    assert s["accounts"] == {"MGN": "U1000001"} and s["risk"]["expiry_window_days"] == 7
    assert s["risk"]["limits"] == {"stress": 8, "cap:A14": 20, "cap:F49": 15, "move": 4}
    assert legacy.import_if_needed(root, {}, home=h) is None  # there now: never imported again


def test_no_desk_limits_imports_none():
    assert legacy.od_limits({"risk": {"stress": {"limit_pct": None}}}) == {}
    assert legacy.od_limits(None) == {}


def test_points_pnl_history_and_flex_at_the_old_apps_files_without_copying_the_token(tmp_path):
    h = _home(tmp_path)
    (h / "options-desk" / "data").mkdir()
    (h / "options-desk" / "data" / "desk.db").write_bytes(b"")
    (h / "options-desk" / "data" / "flex_key.json").write_text(json.dumps({"token": "tok-SECRET", "query_id": "42", "set": "x"}))
    (h / "TWS-Matcher" / "nav_history.json").write_text("[]")
    root = tmp_path / "hub"
    root.mkdir()
    (root / "settings.local.yaml").write_text("accounts:\n  MGN: U1000001\nrisk:\n  limits:\n    stress: 10\n")
    info = legacy.import_if_needed(root, {}, home=h)
    text = (root / "settings.local.yaml").read_text(encoding="utf-8")
    s = yaml.safe_load(text)
    assert info["pnl"] == ["flex", "seed_od_db", "seed_tm_nav_history"]
    assert s["pnl"]["seed_od_db"].endswith("desk.db") and s["pnl"]["seed_tm_nav_history"].endswith("nav_history.json")
    assert "tok-SECRET" not in text and s["accounts"] == {"MGN": "U1000001"}
    from trading_hub.pnl import flex
    assert flex.key(s) == {"token": "tok-SECRET", "query_id": "42"}  # read in place from options-desk's file
    assert legacy.import_if_needed(root, {}, home=h) is None  # once
