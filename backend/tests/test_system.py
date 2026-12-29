"""C9 System: scheduler, settings UI, sharing (scrub, encryption, leak gate), e-mail report, TWS test, updater, routes."""
import asyncio
import json
import subprocess

import pytest
import yaml
from fastapi.testclient import TestClient

from trading_hub import config, state
from trading_hub.core import security
from trading_hub.system import diag, report, scrub, settings_ui, share, update, updater

H = {"X-Hub-Token": security.TOKEN}


def client():
    from trading_hub.app import app
    return TestClient(app, base_url="http://localhost:8800")


def test_settings_ui_validates_all_then_writes_ui_file_only(hub_root):
    st = state.get()
    with pytest.raises(ValueError) as e:
        settings_ui.save(st.settings, {"scheduler.open_min": 3, "accounts.MGN": "U1234567", "tws.port": 7497})
    errs = e.value.args[0]
    assert set(errs) == {"scheduler.open_min", "accounts.MGN"}  # account IDs are never editable here
    assert not (hub_root / config.UI_FILE).exists()  # nothing written when any change is bad
    new = settings_ui.save(st.settings, {"scheduler.open_min": 20, "stocks.shorts.allow_promote": True, "email.to": ""})
    assert new["scheduler"]["open_min"] == 20 and new["stocks"]["shorts"]["allow_promote"] is True
    ui = yaml.safe_load((hub_root / config.UI_FILE).read_text(encoding="utf-8"))
    assert ui == {"email": {"to": ""}, "scheduler": {"open_min": 20}, "stocks": {"shorts": {"allow_promote": True}}}
    assert "autoconnect: false" in (hub_root / "settings.local.yaml").read_text(encoding="utf-8")  # local file untouched
    rows = {r["key"]: r for r in settings_ui.current(new)}
    assert rows["scheduler.open_min"]["changed_here"] and rows["stocks.options.itm_diag.short_mode"]["value"] == "dynamic"
    assert rows["app.default_account"]["choices"] == ["MGN", "SMSF"]  # aliases, never IDs
    with pytest.raises(ValueError):
        settings_ui.save(st.settings, {"scheduler.enabled": "yes"})


def test_update_skips_tws_steps_without_tws_and_records_failures():
    calls = []

    async def runner(key):
        calls.append(key)
        if key == "heads":
            raise RuntimeError("tradingview down")
        return {"skipped": "not set up"} if key == "flex" else {"partial": "not refreshed: cboe"}
    assert asyncio.run(update.run("manual", runner=runner))
    by = {s["key"]: s for s in update.status["steps"]}
    assert calls == ["market", "heads", "flex"]  # positions/risk/pnl never called with TWS down
    assert by["positions"]["state"] == "skipped" and "TWS" in by["positions"]["detail"]
    assert by["heads"]["state"] == "failed" and "tradingview down" in by["heads"]["detail"]
    assert by["flex"]["state"] == "skipped" and by["market"]["state"] == "partial" and "cboe" in by["market"]["detail"]
    p = update.payload(state.get())
    assert p["finished"] and p["every"]["open_min"] == 15
    assert p["next_auto"] is None and p["auto"]["timer"] is False   # the full timer is off (18 Dec 2026): never promise a time
    state.get().settings["workspaces"] = {"legacy_auto_refresh": True}
    assert update.payload(state.get())["next_auto"]
    # once TWS connects, the skipped TWS steps make the next automatic update due now, not an hour later
    from datetime import UTC, datetime
    st = state.get()
    now = datetime.now(UTC)
    assert update.next_auto(st, now) > now
    from types import SimpleNamespace
    old = st.tws
    try:
        st.tws = SimpleNamespace(status=SimpleNamespace(connected=True), ib=object())
        assert update.next_auto(st, now) == now
    finally:
        st.tws = old


def test_scrub_and_leak_gate():
    s = {"accounts": {"MGN": "U7654321", "SMSF": "U0000000"}}
    w = scrub.scrubber(s)
    out = w({"a": "U7654321 and U9999999 mail me@x.com", "k": [{"U7654321": 1}]})
    assert out["a"].startswith("MGN and acct-x") and "(e-mail)" in out["a"] and out["k"] == [{"MGN": 1}]
    assert scrub.leaks(json.dumps(out), s) == []
    assert scrub.leaks("U7654321", s) == ["an account ID"] and scrub.leaks("a@b.co", s) == ["an e-mail address"]


def test_offline_file_round_trip_and_no_plaintext():
    blob = share.encrypt({"risk": {"secret": "held SPX 6000P"}}, "correct horse battery")
    assert share.decrypt(blob, "correct horse battery") == {"risk": {"secret": "held SPX 6000P"}}
    html = share.offline_html(blob)
    assert "6000P" not in html and "crypto.subtle" in html and "<script src" not in html
    with pytest.raises(ValueError):
        share.encrypt({}, "short")
    with pytest.raises(Exception):
        share.decrypt(blob, "wrong passphrase!!")


def test_public_page_refuses_a_leak(monkeypatch):
    s = {"accounts": {"MGN": "U7654321"}}
    monkeypatch.setattr(share, "collect", lambda app, paths: {"market/regime": {"note": "ok"}})
    html, rep = share.build_public(None, s)
    assert html and "ok" in html and rep["views"] == 1
    monkeypatch.setattr(share, "scrubber", lambda s: (lambda o: o))  # a scrub that missed something
    monkeypatch.setattr(share, "collect", lambda app, paths: {"market/regime": {"note": "U7654321"}})
    html, rep = share.build_public(None, s)
    assert html is None and "account ID" in rep["error"]
    monkeypatch.setattr(share, "collect", lambda app, paths: {"market/regime": {"missing": "HTTP 500"}})
    assert share.build_public(None, s)[0] is None


def test_report_says_missing_and_refuses_without_addresses():
    st = state.get()
    subject, body = report.build(st)
    assert "NOT CHECKED" in subject and body.count("Missing:") == 3 and "<script" not in body
    st.extras["positions"] = {"fills_today": [], "recon": {"accounts": {"U7654321": [
        {"status": "QTY_MISMATCH", "label": "SPX 6000P", "ibkr_qty": -2, "one_qty": -1, "actionable": True},
        {"status": "MATCH", "label": "RUT", "actionable": False}]}, "ghost_trades": []}}
    st.settings["accounts"]["MGN"] = "U7654321"
    subject, body = report.build(st)
    assert "1 TO FIX" in subject and "U7654321" not in body and ">MGN<" in body
    assert report.send(st) == {"ok": False, "error": "Set the report e-mail from/to in System → Settings."}


def test_tws_test_without_session(monkeypatch):
    monkeypatch.setattr(diag, "port_open", lambda h, p, timeout=2.0: False)
    r = asyncio.run(diag.test(state.get()))
    assert r["ok"] is False and r["checks"][0]["detail"].startswith("Couldn't connect")
    assert r["checks"][2]["ok"] is None  # quote not tried: missing, not failed or passed
    assert diag.explain(326).startswith("Client ID already in use")


def _git(cwd, *a):
    subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True)


def test_updater_fast_forwards_only(hub_root, tmp_path_factory):
    up = tmp_path_factory.mktemp("up")
    _git(up, "init", "-q", "-b", "main")
    for c in (up,):
        _git(c, "config", "user.email", "t@t"), _git(c, "config", "user.name", "t")
    (up / "f.txt").write_text("1")
    _git(up, "add", "."), _git(up, "commit", "-qm", "one")
    root = hub_root / "repo"
    subprocess.run(["git", "clone", "-q", str(up), str(root)], check=True)
    _git(root, "config", "user.email", "t@t"), _git(root, "config", "user.name", "t")
    config_root = config.root
    try:
        config.root = lambda: root
        assert updater.check()["behind"] == 0
        (up / "pyproject.toml").write_text("x")
        _git(up, "add", "."), _git(up, "commit", "-qm", "two")
        c = updater.check()
        assert c["behind"] == 1 and c["incoming"][0].endswith("two")
        (root / "f.txt").write_text("local edit")
        assert "local changes" in updater.update()["error"]
        _git(root, "checkout", "f.txt")
        r = updater.update()
        assert r["updated"] and r["behind"] == 0 and "pyproject.toml" in r["detail"]
    finally:
        config.root = config_root


def test_system_routes_need_token_and_answer():
    c = client()
    for path in ("/api/system/update", "/api/system/settings", "/api/system/offline", "/api/system/public-site",
                 "/api/system/updater", "/api/system/report/send"):
        assert c.post(path, json={}).status_code == 403, path
    for path in ("/api/system/update", "/api/system/settings", "/api/system/about", "/api/system/report/preview"):
        assert c.get(path).status_code == 200, path
    r = c.post("/api/system/settings", json={"scheduler.closed_min": 90}, headers=H)
    assert r.status_code == 200 and state.get().settings["scheduler"]["closed_min"] == 90
    assert c.post("/api/system/settings", json={"tws.read_client_id": 77}, headers=H).status_code == 422
    assert c.post("/api/system/offline", json={"passphrase": "short"}, headers=H).status_code == 422
    r = c.post("/api/system/offline", json={"passphrase": "a long enough phrase"}, headers=H)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and "crypto.subtle" in r.text


def test_built_page_is_served_outside_api_only(tmp_path, monkeypatch):
    from trading_hub import app as app_mod
    dist = tmp_path / "frontend" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("<html>hub</html>")
    (dist / "a.js").write_text("js")
    monkeypatch.setattr(app_mod, "DIST", dist)
    c = client()
    assert c.get("/").text == "<html>hub</html>" and c.get("/a.js").text == "js"
    assert c.get("/%2e%2e/%2e%2e/settings.local.yaml").text == "<html>hub</html>"  # never outside the build folder
    assert c.get("/api/market/refresh").status_code == 405  # API routes unchanged


def test_serve_without_a_console_logs_to_a_file(monkeypatch, tmp_path):
    """pythonw (the launcher) has no stdout/stderr; serve must not crash in uvicorn's log setup."""
    import sys
    from types import SimpleNamespace

    import uvicorn

    from trading_hub import __main__ as cli
    from trading_hub import config
    seen = {}
    monkeypatch.setattr(config, "root", lambda: tmp_path)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(uvicorn, "Config", lambda *a, **k: seen.update(out=sys.stdout, cfg=k.get("log_config")))
    monkeypatch.setattr(uvicorn, "Server", lambda cfg: SimpleNamespace(run=lambda: None, started=True))
    assert cli.main(["serve"]) == 0
    # 11 Dec: hub.log is a rotating handler (5 MB x 3) every logger shares; prints go to hub-console.log
    assert seen["out"] is not None and (tmp_path / "data" / "hub-console.log").exists()
    fh = seen["cfg"]["handlers"]["file"]
    assert fh["class"] == "logging.handlers.RotatingFileHandler" and fh["filename"] == str(tmp_path / "data" / "hub.log")
    assert fh["maxBytes"] == 5 * 1024 * 1024 and fh["backupCount"] == 3
    assert seen["cfg"]["loggers"]["ib_async"] == {"handlers": ["file"], "level": "WARNING", "propagate": False}
    seen["out"].close()


def test_update_due_at_once_after_a_restart_with_tws_up():
    """Seen live: after a restart Risk stayed empty until the next hourly update. With TWS up and nothing in
    memory yet, the first automatic update is due now; once it has run, the normal clock applies."""
    import json
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace
    st = state.get()
    now = datetime.now(UTC)
    update._meta_store().set_meta(update.META, json.dumps({"finished": (now - timedelta(minutes=5)).isoformat(),
                                                           "source": "auto", "steps": []}))
    old, saved = st.tws, dict(update.status)
    try:
        update.status.update(finished=None, steps=[])
        st.tws = SimpleNamespace(status=SimpleNamespace(connected=True), ib=object())
        assert update.next_auto(st, now) == now
        st.extras["risk"] = {"as_of": "x"}
        assert update.next_auto(st, now) > now
    finally:
        st.tws = old
        st.extras.pop("risk", None)
        update.status.clear()
        update.status.update(saved)
