"""Command line (A17, G11, G14): `python -m trading_hub <command>`. Read-only like the hub; nothing here places orders.

  serve                 run the hub (same as uvicorn trading_hub.app:app on app.port)
  update [--only K ...] one "Update all" run without the page (web steps; TWS steps need the running hub)
  report [--send]       print the session e-mail as HTML, or send it (L1)
  offline --out F       write the encrypted offline file (asks for the passphrase) (L4/L2)
  site                  build site/build/index.html, market data only, with the leak check (L3)
  tws-test              port and session checks (F13)
  check-update [--pull] how far behind upstream; --pull fast-forwards (N8)
  scan [PV flags]       Stocks scan (G11/G14): --mode auto/tws/free, --lists, --ticker, --account, --no-r2000 ...
  move out|in FILE      take the whole hub to another computer in one encrypted file (docs/MAC.md)
  twin on|join|status   one hub, two computers: who has it, and the copy the other one keeps (docs/MAC.md)
  cutover [--report]    X: compare with TWS Matcher and log it; --report says if a full week matched
  analysis ...          the offline diagnostics (B7, B8): same as python -m trading_hub.analysis
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
from pathlib import Path


def _print(o) -> None:
    print(json.dumps(o, indent=1, default=str))


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["analysis"]:
        from trading_hub.analysis.__main__ import main as amain
        return amain(argv[1:])
    if argv[:1] == ["scan"]:
        from trading_hub.stocks.cli import main as smain
        return smain(argv[1:])
    ap = argparse.ArgumentParser(prog="python -m trading_hub", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    u = sub.add_parser("update")
    u.add_argument("--only", nargs="*", default=None)
    r = sub.add_parser("report")
    r.add_argument("--send", action="store_true")
    o = sub.add_parser("offline")
    o.add_argument("--out", required=True)
    sub.add_parser("site")
    sub.add_parser("tws-test")
    c = sub.add_parser("check-update")
    c.add_argument("--pull", action="store_true")
    x = sub.add_parser("cutover", help="X: compare the hub with TWS Matcher now and log it; --report for the week")
    x.add_argument("--report", action="store_true")
    sub.add_parser("scan", help="Stocks scan; see python -m trading_hub scan --help")
    sub.add_parser("analysis", help="see python -m trading_hub analysis --help")
    t = sub.add_parser("twin", help="one hub, two computers: on (where the hub runs), join ADDRESS (the other one), status")
    t.add_argument("what", choices=["on", "join", "status"])
    t.add_argument("address", nargs="?")
    t.add_argument("--name", help="what this computer is called on the pages, for example Mac")
    m = sub.add_parser("move", help="take the whole hub to another computer in one encrypted file")
    m.add_argument("way", choices=["out", "in"])
    m.add_argument("file")
    a = ap.parse_args(argv)
    if a.cmd == "twin":
        return _twin(a)
    if a.cmd == "move":      # before anything opens the database here
        return _move(a.way, Path(a.file))

    from trading_hub import config, state
    if a.cmd == "serve":
        import uvicorn
        log_file = None
        if sys.stdout is None or sys.stderr is None or os.environ.get("TRADING_HUB_LOG") == "file":   # the last: started by macOS
            # pythonw (the launcher) has no console: uvicorn's log setup would crash, so log to data/hub.log.
            # 11 Dec: hub.log is a rotating log file (5 MB x 3); stray prints and crash tracebacks go to hub-console.log,
            # started fresh each run (a second open handle on hub.log would stop it rotating on Windows).
            log = config.root() / "data" / "hub.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            log_file = str(log)
            sys.stdout = sys.stderr = open(log.with_name("hub-console.log"), "w", encoding="utf-8", buffering=1)  # noqa: SIM115
        from trading_hub.twin import serve
        return serve.run(int((config.load_settings().get("app") or {}).get("port", 8800)), log_config(log_file))
    st = state.get()
    if a.cmd == "update":
        from trading_hub.system import update
        asyncio.run(update.run("cli", only=a.only))
        _print(update.status["steps"])
        return 0 if all(s["state"] != "failed" for s in update.status["steps"]) else 1
    if a.cmd == "report":
        from trading_hub.system import report
        if a.send:
            res = report.send(st)
            _print(res)
            return 0 if res["ok"] else 1
        print(report.build(st)[1])
        return 0
    if a.cmd == "offline":
        from trading_hub.app import app
        from trading_hub.system import share
        pw = getpass.getpass("Passphrase (12+ characters): ")
        if pw != getpass.getpass("Again: "):
            print("Passphrases differ.", file=sys.stderr)
            return 2
        html, info = share.build_offline(app, st.settings, pw)
        Path(a.out).write_text(html, encoding="utf-8")
        _print({"file": a.out, **info})
        return 0
    if a.cmd == "site":
        from trading_hub.app import app
        from trading_hub.system import share
        html, rep = share.build_public(app, st.settings)
        if html is None:
            _print(rep)
            return 1
        out = config.root() / "site" / "build" / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html, encoding="utf-8")
        _print({**rep, "file": str(out)})
        return 0
    if a.cmd == "tws-test":
        from trading_hub.system import diag
        _print(asyncio.run(diag.test(st)))
        return 0
    if a.cmd == "cutover":
        from trading_hub import cutover
        if a.report:
            _print(cutover.summary())
            return 0
        rec = cutover.run(st.settings, cutover.http_get)
        cutover.log(rec)
        _print(rec)
        return 0 if rec["ok"] else 1
    if a.cmd == "check-update":
        from trading_hub.system import updater
        res = updater.update() if a.pull else updater.check()
        _print(res)
        return 0 if res.get("ok") else 1
    return 2


def _twin(a) -> int:
    from trading_hub.twin import link, role
    try:
        if a.what == "on":
            d = link.turn_on(a.name)
        elif a.what == "join":
            if not a.address:
                raise ValueError("Give the address of the running hub: twin join https://....ts.net")
            d = link.join(a.address, a.name)
        else:
            d = role.load() or {"linked": False}
        _print({k: d[k] for k in ("name", "repo", "n", "holding", "linked") if k in d})
        return 0
    except Exception as e:  # noqa: BLE001 - one line, not a page of code
        print(link.why(e), file=sys.stderr)
        return 2


def _move(way: str, path: Path) -> int:
    from trading_hub.system import move
    pw = os.environ.get("TRADING_HUB_MOVE_PASSPHRASE") or getpass.getpass("Passphrase (12+ characters" + (", or Enter for a made-up one): " if way == "out" else "): "))
    try:
        if way == "out":
            if not pw:
                pw = move.passphrase()
                print(f"Passphrase, needed on the other computer: {pw}", file=sys.stderr)
            elif not os.environ.get("TRADING_HUB_MOVE_PASSPHRASE") and pw != getpass.getpass("Again: "):
                raise move.MoveError("Passphrases differ.")
            _print(move.pack(path, pw))
        else:
            _print(move.unpack(path, pw))
    except move.MoveError as e:
        print(e, file=sys.stderr)
        return 2
    return 0


def log_config(log_file: str | None = None) -> dict:
    """9 Dec 2026: hub.log lines carry a timestamp, and the hub's own INFO lines (update steps) are kept.
    11 Dec: ib_async's loggers (and anything else that reached Python's untimestamped last-resort handler) go through
    the same timestamped handler at WARNING, with harmless repeats folded; with `log_file` (pythonw) every logger writes
    to one rotating hub.log."""
    import copy

    from uvicorn.config import LOGGING_CONFIG

    from trading_hub.core import logsetup
    c = copy.deepcopy(LOGGING_CONFIG)
    for f in c["formatters"].values():
        f["fmt"] = "%(asctime)s " + f["fmt"]
        f["datefmt"] = "%Y-%m-%d %H:%M:%S%z"
    c["formatters"]["hubfile"] = {"format": logsetup.FMT, "datefmt": logsetup.DATEFMT}
    c.setdefault("filters", {})["repeats"] = {"()": "trading_hub.core.logsetup.RepeatFilter"}
    c["handlers"]["other"] = {"class": "logging.StreamHandler", "formatter": "hubfile", "filters": ["repeats"],
                              "stream": "ext://sys.stderr"}
    c["loggers"]["trading_hub"] = {"handlers": ["default"], "level": "INFO", "propagate": False}
    c["loggers"]["ib_async"] = {"handlers": ["other"], "level": "WARNING", "propagate": False}
    c["root"] = {"handlers": ["other"], "level": "WARNING"}
    if log_file:   # ONE rotating handler (one open handle) shared by every logger
        c["handlers"]["file"] = logsetup.file_handler_config(log_file)
        for lg in [*c["loggers"].values(), c["root"]]:
            lg["handlers"] = ["file"]
    return c


if __name__ == "__main__":
    raise SystemExit(main())

