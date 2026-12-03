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
    text = (root / "settings.local.yaml").read_text()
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
    assert (root / "settings.local.yaml").read_text() == "app:\n  port: 8800\n"
