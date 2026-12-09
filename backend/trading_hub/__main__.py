"""Command line (A17, G11, G14): `python -m trading_hub <command>`. Read-only like the hub; nothing here places orders.

  serve                 run the hub (same as uvicorn trading_hub.app:app on app.port)
  update [--only K ...] one "Update all" run without the page (web steps; TWS steps need the running hub)
  report [--send]       print the session e-mail as HTML, or send it (L1)
  offline --out F       write the encrypted offline file (asks for the passphrase) (L4/L2)
  site                  build site/build/index.html, market data only, with the leak check (L3)
  tws-test              port and session checks (F13)
  check-update [--pull] how far behind upstream; --pull fast-forwards (N8)
  scan [PV flags]       Stocks scan (G11/G14): --mode auto/tws/free, --lists, --ticker, --account, --no-r2000 ...
  cutover [--report]    X: compare with TWS Matcher and log it; --report says if a full week matched
  analysis ...          the offline diagnostics (B7, B8): same as python -m trading_hub.analysis
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import json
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
    a = ap.parse_args(argv)

    from trading_hub import config, state
    if a.cmd == "serve":
        import uvicorn
        if sys.stdout is None or sys.stderr is None:
            # pythonw (the launcher) has no console: uvicorn's log setup would crash, so log to data/hub.log
            log = config.root() / "data" / "hub.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            sys.stdout = sys.stderr = open(log, "a", encoding="utf-8", buffering=1)  # noqa: SIM115  kept open for the run
        uvicorn.run("trading_hub.app:app", host="127.0.0.1", port=int((config.load_settings().get("app") or {}).get("port", 8800)),
                    log_config=log_config())
        return 0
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


def log_config() -> dict:
    """9 Dec 2026: hub.log lines carry a timestamp, and the hub's own INFO lines (update steps) are kept."""
    import copy

    from uvicorn.config import LOGGING_CONFIG
    c = copy.deepcopy(LOGGING_CONFIG)
    for f in c["formatters"].values():
        f["fmt"] = "%(asctime)s " + f["fmt"]
        f["datefmt"] = "%Y-%m-%d %H:%M:%S%z"
    c["loggers"]["trading_hub"] = {"handlers": ["default"], "level": "INFO", "propagate": False}
    return c


if __name__ == "__main__":
    raise SystemExit(main())

