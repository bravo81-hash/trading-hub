"""On the computer that has the hub. A thread of the running hub: it says "I'm here" once a minute, sends a new copy when
something changed, and gives the hub away when the other computer asks for it or has taken it."""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import threading
import time
from contextlib import closing
from datetime import UTC, datetime
from typing import Callable

from trading_hub.core import db

from . import copies, link, role
from .store import Store, Taken

log = logging.getLogger(__name__)
LOOK_S = 5.0          # did he change anything?
OWNER_S = 20.0        # does this computer still have the hub?
BEAT_S = 60.0         # "I'm here"
SOON_S = 15.0         # at least this long between two copies
REST_S = 300.0        # everything the hub records by itself
WHOLE_S = 86_400.0    # the whole database again
WHOLE_SHARE = 0.3     # or when this much of it changed
STAGING_S = 6.0       # the staging process looks every 2 s whether it still may
LATE_S = 600.0        # no copy went out for this long: say so on every page


class Keeper:
    def __init__(self, store: Store, stop: Callable[[], None], sleep: Callable[[float], None] = time.sleep):
        self.store, self.stop, self.sleep = store, stop, sleep
        self.closing = False          # the hub is being given away: nothing he does here would go along any more
        self.done = threading.Event()
        self.lock = threading.Lock()
        self.dir = role.folder()
        self.copy: dict | None = None
        self.last: dict | None = None
        self.owner: dict | None = None
        self.other: dict | None = None
        self.status: dict = {"sent": None, "tried": None, "error": None, "bytes": None, "since": time.time()}
        self._print, self._at = None, {"owner": -1e9, "beat": -1e9, "copy": -1e9, "other": -1e9}
        self._load()

    # ---- the last copy that went out, kept beside the database
    def _load(self) -> None:
        try:
            c = json.loads((self.dir / "sent.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if c.get("n") == role.load()["n"] and (self.dir / "base.db").exists() and (self.dir / "sent.db").exists():
            self.copy = c

    def _me(self) -> dict:
        return role.load() or {}

    def note(self, **more) -> None:
        me = self._me()
        self.store.set_note(me["id"], {"name": me["name"], "role": "hub", "n": me["n"], "at": self.store.now(), "copy": self.copy, **more})
        self._at["beat"] = time.monotonic()

    def send(self, last: bool = False, to: str | None = None) -> bool:
        """A new copy, if anything changed. The files go first and the note that names them after, so a copy is there whole or
        not at all. Returns whether one went out."""
        with self.lock:
            me = self._me()
            self.status["tried"] = time.time()
            with closing(sqlite3.connect(f"{db.db_path().resolve().as_uri()}?mode=ro", uri=True, timeout=30)) as con:
                mark = copies.fingerprint(con)
            now = copies.image(self.dir / "now.db")
            raw = now.read_bytes()
            packed, extra = copies.extras()
            sent, whole = self.copy, self.copy is None
            if sent and not copies.changed((self.dir / "sent.db").read_bytes(), raw) and extra == sent["extras"]["print"] and len(raw) == sent["size"]:
                now.unlink()
                self._print, self._at["copy"] = mark, time.monotonic()
                self.note(**({"released": True, "to": to} if last else {}))
                self.status.update(sent=time.time(), error=None)
                return False
            seq = (sent["seq"] if sent else 0) + 1
            tag, size = f"{me['n']}-{seq}", 0
            pages: list[int] = []
            if not whole:
                base = (self.dir / "base.db").read_bytes()
                pages = copies.changed(base, raw)
                whole = len(pages) * copies.PAGE > WHOLE_SHARE * len(raw) or time.time() - sent["base"]["at"] > WHOLE_S

            def put(kind: str, body: bytes) -> str:
                nonlocal size
                size += len(body)
                self.store.put(me["id"], f"{kind}-{tag}", body)
                return f"{kind}-{tag}"
            if whole:
                import zlib
                c = {"base": {"file": put("base", zlib.compress(raw, 6)), "at": time.time()}, "pages": None}
            else:
                c = {"base": sent["base"], "pages": put("pages", copies.pack_pages(raw, pages))}
            same = sent and sent["extras"]["print"] == extra
            c |= {"extras": sent["extras"] if same else {"file": put("extras", packed), "print": extra}, "n": me["n"], "seq": seq, "size": len(raw),
                  "sha": copies.sha(raw), "made": datetime.now(UTC).isoformat(timespec="seconds"), "commit": link.running()}
            before, self.copy = self.copy, c
            try:
                self.note(**({"released": True, "to": to} if last else {}))
            except Exception:
                self.copy = before
                raise
            # what is on GitHub now, for the next comparison and for "was everything sent?" after a power cut
            if whole:
                shutil.copyfile(now, self.dir / "base.db")
            os.replace(now, self.dir / "sent.db")
            part = self.dir / "sent.json.part"
            part.write_text(json.dumps(c), encoding="utf-8")
            os.replace(part, self.dir / "sent.json")
            self.last = before
            self._print, self._at["copy"] = mark, time.monotonic()
            self.status.update(sent=time.time(), error=None, bytes=size)
        try:   # the copy before this one stays: the other computer may be fetching it
            self.store.keep_only(me["id"], {f for x in (c, before) if x for f in (x["base"]["file"], x["pages"], x["extras"]["file"]) if f})
        except Exception as e:  # noqa: BLE001 - only tidying
            log.info("old copies not removed: %s", link.why(e))
        return True

    # ---- who has the hub
    def look_owner(self) -> str:
        """keep, given (the other one asked: handed over) or lost (it took the hub while this one was silent)."""
        me = self._me()
        who, sha = self.store.owner()
        self._at["owner"] = time.monotonic()
        mine = {"id": me["id"], "name": me["name"]}
        if who is None:
            self.store.set_owner({**mine, "n": me["n"]}, sha)
        elif who["id"] == me["id"]:
            if who["n"] != me["n"]:
                me = role.save(n=who["n"])
            if (want := who.get("want")) and want["id"] != me["id"]:
                return "given" if self.give(want["id"], want.get("name") or want["id"]) else "keep"
        elif me.get("forced"):       # he said "use it here anyway" while GitHub couldn't be asked: his word counts
            self.store.set_owner({**mine, "n": who["n"] + 1, "prev": who["id"]}, sha)
            role.save(n=who["n"] + 1)
            self.copy = None
        elif who["n"] > me["n"]:
            log.warning("%s has the hub now: this one stops", who.get("name"))
            self.closing = True
            role.save(holding=False)
            self.sleep(STAGING_S)
            self.owner = who
            return "lost"
        if me.get("forced"):
            role.save(forced=False)
        self.owner = {**mine, "n": self._me()["n"]}
        return "keep"

    def give(self, to: str, name: str) -> bool:
        """Hand over cleanly: staging ends, one last copy, and only then may the other one start. If the copy can't be sent
        the hub stays here."""
        log.warning("handing the hub to %s", name)
        self.closing = True
        role.save(holding=False)
        self.sleep(STAGING_S)       # staging ends, and what he was just saving lands in the database
        try:
            self.send(last=True, to=to)
            return True
        except Exception as e:  # noqa: BLE001
            log.exception("the last copy was not sent: the hub stays here")
            role.save(holding=True, alive=time.time())
            self.closing = False
            try:
                who, sha = self.store.owner()
                self.store.set_owner({k: v for k, v in who.items() if k != "want"}, sha)
            except Exception:  # noqa: BLE001 - still wanted: tried again at the next look
                pass
            raise link.Said(f"The hub could not be handed to {name}, so it stays here: {link.why(e)}") from e

    def step(self) -> str:
        """One look. Any error leaves the hub running: GitHub being away must never stop his trading."""
        role.save(alive=time.time())
        t = time.monotonic()
        try:
            if t - self._at["owner"] >= OWNER_S:
                if (r := self.look_owner()) != "keep":
                    return r
            with closing(sqlite3.connect(f"{db.db_path().resolve().as_uri()}?mode=ro", uri=True, timeout=30)) as con:
                his = copies.fingerprint(con) != self._print
            since = t - self._at["copy"]
            if self.copy is None or since >= REST_S or his and since >= SOON_S:
                self._at["copy"] = t      # a failed one waits its turn too
                self.send()
            elif t - self._at["beat"] >= BEAT_S:
                self.note()
            if t - self._at["other"] >= BEAT_S:
                self._at["other"] = t
                self.look_other()
            if self.status["error"]:
                self.status["error"] = None
        except Taken:
            self._at["owner"] = -1e9
        except Exception as e:  # noqa: BLE001
            self.status["error"] = link.why(e)
            log.warning("the copy for the other computer: %s", link.why(e))
        return "keep"

    def look_other(self) -> None:
        cid = self._me().get("other")
        if cid is None:
            for name in self._others():
                role.save(other=name)
                cid = name
        self.other = {"id": cid, **(self.store.note(cid) or {})} if cid else None

    def _others(self) -> list[str]:
        from .store import TAG
        got = self.store._req("GET", "/releases?per_page=30").json()
        return [t[len(TAG):] for r in got if (t := str(r.get("tag_name") or "")).startswith(TAG) and t[len(TAG):] != self._me()["id"]][:1]

    def run(self) -> None:
        role.save(checked=False)
        while not self.done.is_set():
            if self.step() != "keep":
                self.stop()
                return
            self.done.wait(LOOK_S)

    # ---- for the pages
    def view(self) -> dict:
        me = self._me()
        o = self.other or {}
        now = time.time()
        late = now - (self.status["sent"] or self.status["since"])
        left = o.get("left") if (o.get("left") or {}).get("his") else None
        try:
            ago = round(self.store.now() - o["at"]) if o.get("at") else None
        except Exception:  # noqa: BLE001 - GitHub has not answered yet
            ago = None
        have = o.get("have") or {}
        behind = bool(self.copy) and (have.get("n"), have.get("seq")) != (self.copy["n"], self.copy["seq"])
        return {"on": True, "after": round(role.patience(None if me.get("peer") else "x") / 60) + 1, "name": me.get("name"), "n": me.get("n"), "closing": self.closing, "sent": self.status["sent"], "error": self.status["error"], "bytes": self.status["bytes"],
                "from": me.get("from"), "took": me.get("took"), "tickets": me.get("tickets"), "lost_keys": me.get("lost_keys"),
                "other": {"name": o["name"], "seen_s": ago, "on": ago is not None and ago < 600, "have": have.get("made"), "behind": behind, "problem": o.get("problem"),
                          "same_version": o.get("commit") == link.running()} if o.get("name") else None,
                "left": {**left, "on": o.get("name"), "seen": me.get("left_seen") == left["at"]} if left else None,
                "warn": "The other computer isn't getting your latest data" + (f" ({self.status['error']})" if self.status["error"] else "") if late > LATE_S else None}


current: Keeper | None = None
stop_hub: Callable[[], None] = lambda: None      # set by `trading_hub serve`


def view() -> dict:
    if current is not None:
        return current.view()
    return {"on": role.on(), "warn": "The link to the other computer isn't running: restart the hub" if role.on() else None}


def start() -> Keeper:
    global current
    link.running()
    current = Keeper(link.store(), lambda: stop_hub())
    threading.Thread(target=current.run, name="twin", daemon=True).start()
    return current
