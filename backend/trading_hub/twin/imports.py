"""ONE's import files on the computer where ONE runs (BUG-210, 31 Dec 2026).

The hub saves them in Downloads of the computer it runs on. Since it moved to the Mac, nothing new came into the folder on the
PC, where he imports them. So the waiting PC fetches them over the private link, into its own folder, once a minute. Only the PC can
ask the Mac; the other way round isn't needed, because with the hub on the PC the files are saved there anyway."""
from __future__ import annotations

import logging
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from trading_hub import config
from trading_hub.core import clock
from trading_hub.positions import import_store, service

from . import role

log = logging.getLogger(__name__)
EVERY_S = 60.0


def bring(peer: str, folder: str | None, mine: set[str], get=None) -> int:
    """The other hub's saved files, written here when new or changed. `mine`: the names brought so far, so a file the hub took back (every
    fill of it was busted) goes here too, and one this computer made itself stays. Returns how many were written."""
    if not peer or not folder:
        return 0
    if get is None:
        import requests
        get = requests.get

    def ask(path: str, **headers):
        r = get(f"{peer.rstrip('/')}/api/{path}", headers=headers, timeout=15)
        r.raise_for_status()
        return r
    if ask("health").json().get("waiting"):
        return 0
    there, here, n, token = ask("positions/saved").json()["files"], Path(folder), 0, None
    for f in there:
        at = datetime.fromisoformat(f["saved_at"]).timestamp()
        if import_store.same(here, f["name"], at):
            mine.add(f["name"])
            continue
        token = token or ask("shell").json()["token"]
        if import_store.put(here, f["name"], ask(f"positions/saved/{quote(f['name'])}", **{"X-Hub-Token": token}).content.decode("utf-8"), at):
            mine.add(f["name"])
            n += 1
    for name in mine - {f["name"] for f in there}:
        import_store.take_back(here, name)
        mine.discard(name)
    import_store.prune(folder, clock.now_et().date().isoformat())
    return n


def loop(over: threading.Event) -> None:
    """Beside the waiting page, in a thread of its own: a Mac that doesn't answer must not hold up taking over from it."""
    mine: set[str] = set()
    while not over.wait(5.0 if not mine else EVERY_S):
        try:
            if n := bring((role.load() or {}).get("peer") or "", service.config(config.load_settings())["one_import_dir"], mine):
                log.info("%d ONE import file(s) brought from the other computer", n)
        except Exception as e:  # noqa: BLE001  the other one is off, or a file is open in another program: tried again
            log.info("ONE import files not brought: %s", type(e).__name__)
            over.wait(EVERY_S)
