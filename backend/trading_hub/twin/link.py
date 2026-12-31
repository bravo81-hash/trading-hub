"""Settings of the link between the two computers, and the few things both sides need."""
from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
import time

from trading_hub import config
from trading_hub.phone import crypt
from trading_hub.system import updater

from . import role
from .store import Store

log = logging.getLogger(__name__)


def store() -> Store:
    d = role.load() or {}
    token, key = crypt.secret_get("phone_github"), crypt.secret_get("twin_key")
    if not (d.get("repo") and token and key):
        raise ValueError("this computer has no key or token for the copy: link the two computers again (docs/MAC.md)")
    return Store(d["repo"], token, key)


def has_run(s: Store, who: dict, ago: float) -> bool:
    """Has the computer that GitHub names run its hub in the last `ago` seconds? By its own note, on GitHub's clock."""
    note = s.note(who["id"]) or {}
    return note.get("role") == "hub" and note.get("n") == who["n"] and bool(note.get("at")) and s.now() - float(note["at"]) < ago


def commit() -> str | None:
    rc, out = updater._git("rev-parse", "HEAD")
    return out if rc == 0 else None


_running: list = []


def running() -> str | None:
    """The version this program was started from: a git pull since then doesn't change that."""
    if not _running:
        _running.append(commit())
    return _running[0]


class Said(RuntimeError):
    """A message in plain words, shown as it is."""


def why(e: Exception) -> str:
    """One line for the page. Never a token: requests puts the address in its errors, not the headers."""
    return (str(e) if isinstance(e, Said) else f"{type(e).__name__}: {e}")[:200]


def default_name() -> str:
    return "Mac" if sys.platform == "darwin" else "PC" if os.name == "nt" else socket.gethostname()[:20] or "Computer"


def start_again() -> None:
    """The same program afresh: a hub that gave the hub away keeps nothing in memory. macOS starts it again by itself
    (KeepAlive), and so does whoever set TRADING_HUB_SUPERVISED."""
    if sys.platform == "darwin" and os.environ.get("TRADING_HUB_LOG") == "file" or os.environ.get("TRADING_HUB_SUPERVISED"):
        return
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    subprocess.Popen([sys.executable, "-m", "trading_hub", "serve"], cwd=config.ROOT / "backend", stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, **flags)


# ------------------------------------------------------------------ linking the two
def turn_on(name: str | None = None) -> dict:
    """On the computer that runs the hub now. The other one joins afterwards."""
    from trading_hub.phone import service
    c = service.cfg(config.load_settings())
    if role.on():
        raise ValueError("The two computers are linked already")
    if not (c["repo"] and crypt.secret_get("phone_github")):
        raise ValueError("Set up the phone copy first (System, Phone): the hub's copy goes to the same private repository")
    name = (name or default_name()).strip()
    cid = role.slug(name)
    if not crypt.secret_get("twin_key"):
        crypt.secret_set("twin_key", crypt.new_key())
    s = Store(c["repo"], crypt.secret_get("phone_github"), crypt.secret_get("twin_key"))
    s.ready()
    who, sha = s.owner()
    if who and who["id"] != cid:        # linking again after `data/twin.json` was removed here: never take a hub that is running
        note = s.note(who["id"]) or {}
        if s.now() - float(note.get("at") or 0) < role.BLIND_S:
            raise ValueError(f"The hub runs on {who['name']}. Link this computer to it instead, with the command for the other computer")
    n, t = (who["n"] if who else 0) + 1, time.time()
    s.set_owner({"id": cid, "name": name, "n": n}, sha)
    return role.save(id=cid, name=name, repo=c["repo"], n=n, holding=True, checked=False, seen=t)


def handout() -> dict:
    """What the other computer needs to join. Only over the private link or on this computer, with the page's token."""
    d = role.load()
    if d is None:
        raise ValueError("Turn it on here first: System, Computers")
    return {"repo": d["repo"], "token": crypt.secret_get("phone_github"), "key": crypt.secret_get("twin_key"), "id": d["id"], "name": d["name"]}


def join(address: str, name: str | None = None) -> dict:
    """On the other computer: ask the running hub for the key, over the private link."""
    import requests
    if role.on():
        raise ValueError("This computer is linked already")
    base = address.strip().rstrip("/")
    if not (base.startswith("https://") and base.endswith(".ts.net")):
        raise ValueError("Give the private address of the running hub (https://….ts.net)")
    token = requests.get(f"{base}/api/shell", timeout=20).json()["token"]
    r = requests.post(f"{base}/api/twin/handout", headers={"X-Hub-Token": token}, timeout=20)
    if r.status_code != 200:
        raise ValueError(f"The hub didn't hand out the key: {r.json().get('detail', r.status_code)}")
    d = r.json()
    name = (name or default_name()).strip()
    cid = role.slug(name)
    if cid == d["id"]:
        raise ValueError(f"The other computer is called {d['name']} already: give this one another name")
    Store(d["repo"], d["token"], d["key"]).ready()
    crypt.secret_set("phone_github", d["token"])
    crypt.secret_set("twin_key", d["key"])
    return role.save(id=cid, name=name, repo=d["repo"], n=0, holding=False, checked=False, peer=f"{base}/")
