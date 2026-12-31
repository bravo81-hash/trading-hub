"""This computer's own note, `data/twin.json`. It never travels in a copy.

`holding` says whether this computer has the hub. The staging process reads it before every pass, so two of them never send
orders. `alive` is written by the running hub: after a power cut `holding` is still true on disk, and staging must not start on
that alone, because the other computer may have taken over meanwhile.

`seen` is the last moment GitHub took this computer's "I'm here" and still named it as the one with the hub. The other computer
counts its silence from there, so once that is nearly as old as the other's patience, nothing new is sent to TWS from here
(`may_send`): with its internet gone, this computer can't know that the other one has started."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from trading_hub import config

SILENT_S, BLIND_S = 180.0, 1800.0     # how long the hub is silent before the other computer takes it: see `patience`
WORD_S = 7200.0      # how long "the other one is off" counts (heuristic: his last hour and some room): then he is asked again
ALIVE_S = 120.0      # shorter than the silence the other computer waits for (SILENT_S)
_LOCK = threading.RLock()


def path() -> Path:
    return config.root() / "data" / "twin.json"


def folder() -> Path:
    d = config.root() / "data" / "twin"
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def load() -> dict | None:
    """None: this hub runs on one computer only. A note that can't be read raises: guessing could start a second hub."""
    p = path()
    for n in range(5):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            break
        except FileNotFoundError:
            return None
        except (OSError, ValueError):     # being replaced this very moment (Windows)
            if n == 4:
                raise
            time.sleep(0.05)
    if not isinstance(d, dict) or not d.get("id"):
        raise ValueError("data/twin.json is damaged")
    return d


def save(**changes) -> dict:
    with _LOCK:
        d = {**(load() or {}), **changes}
        p = path()
        p.parent.mkdir(parents=True, exist_ok=True)
        part = p.with_name(p.name + f".{os.getpid()}.part")
        part.write_text(json.dumps(d, indent=1), encoding="utf-8")
        for n in range(10):
            try:
                os.replace(part, p)
                break
            except PermissionError:      # Windows: the staging process is reading it
                if n == 9:
                    raise
                time.sleep(0.05)
        return d


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:30]
    if not s:
        raise ValueError("Give this computer a name, for example Mac")
    return s


def patience(peer: str | None) -> float:
    """A computer that can ask the other hub itself (`peer`) knows quickly that it is really off. One that can't would take the
    hub out of his hands whenever his internet drops, in the middle of a session: it waits half an hour, or for his word."""
    return SILENT_S if peer else BLIND_S


def lease(d: dict) -> float:
    """How long after `seen` the other computer can't have started its hub yet: its patience, less a margin."""
    p = patience(None if d.get("peer") else "x")      # the one this computer can ask is the one that can't ask back
    return p - max(30.0, p / 6)


def sure(d: dict, now: float | None = None) -> bool:
    return 0 <= (now or time.time()) - float(d.get("seen") or 0) <= lease(d)


def word(d: dict, now: float | None = None, *, of: tuple[str, ...] = ("here", "forced")) -> bool:
    """He said that the other computer is off (`here` on the Stage page, `forced` on the waiting page, each the time of his press), and not long ago
    (BUG-221: it had no end, so what was true one evening still sent orders weeks later). A note of before 31 Dec 2026 says only "true": that is over."""
    now = now or time.time()
    return any(0 <= now - float(d.get(k) or 0) <= WORD_S for k in of)


def may_claim(d: dict, now: float | None = None) -> bool:
    """He pressed "start it here anyway" not long ago, so the hub may be taken from the computer GitHub names. A press on "send from here" says less: it
    lets orders go out, and must not bring an old "start it here" back to life (BUG-228)."""
    return word(d, now, of=("forced",))


def may_send(now: float | None = None) -> bool:
    """A new order may go to TWS from here: this computer has the hub, and the other one can't have started it meanwhile, or he
    said that it is off (`word`), which ends when GitHub answers again and after two hours."""
    try:
        d = load()
    except (OSError, ValueError):
        return False
    return d is None or bool(d.get("holding")) and (word(d, now) or sure(d, now))


def on() -> bool:
    return path().exists()


def holding() -> bool:
    """This computer has the hub (always, when there is only one). Unreadable counts as no."""
    try:
        d = load()
    except (OSError, ValueError):
        return False
    return d is None or bool(d.get("holding"))


def may_start_staging(now: float | None = None) -> bool:
    try:
        d = load()
    except (OSError, ValueError):
        return False
    if d is None:
        return True
    return bool(d.get("holding")) and 0 <= (now or time.time()) - float(d.get("alive") or 0) <= ALIVE_S
