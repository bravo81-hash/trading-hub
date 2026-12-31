"""On the computer that has the hub. A thread of the running hub: it says "I'm here" once a minute, sends a new copy when
something changed, and gives the hub away when the other computer asks for it or has taken it."""
from __future__ import annotations

import json
import logging
import os
import re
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
IDEAS_RETRY_S = 300.0
IDEAS_WAIT_S = 45.0    # a hub that is being moved waits this long for a scan on its way out
LATE_S = 600.0        # no copy went out for this long: say so on every page


class Keeper:
    def __init__(self, store: Store, stop: Callable[[], None], sleep: Callable[[float], None] = time.sleep):
        self.store, self.stop, self.sleep = store, stop, sleep
        self.beating = False          # "I'm here" has a thread of its own: a large copy on a slow line may take minutes
        self.odd: tuple | None = None
        self.carrying = False         # the scan (about 50 MB) has a thread of its own too
        self.carry: str | None = None      # its file on GitHub until the note names it
        self.says = threading.Lock()
        self.half: bool | None = None      # a copy was begun and hasn't gone out. None: this program doesn't know yet (BUG-232)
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

    def _number(self, n: int, sent: dict | None) -> int:
        """The next copy's number. GitHub refuses a second file of the same name, so a number that was used for a copy that failed half-way is never
        used again (BUG-232: every later try got the same number, and the other computer no new data)."""
        used = [sent["seq"] if sent else 0]
        if self.half is not False:
            used += [int(m[1]) for f in self.store.files(self._me()["id"]) if (m := re.fullmatch(rf"(?:base|pages|extras)-{n}-(\d+)", f))]
        self.half = True
        return max(used) + 1

    def note(self, store: Store | None = None, **more) -> None:
        s = store or self.store
        with self.says:
            if self.closing and not more:      # nothing may overwrite "handed over"
                return
            me = self._me()
            # before its first copy is out, the note goes on naming the one that is there
            copy = self.copy or ((s.note(me["id"]) or {}).get("copy") if not more else None)
            s.set_note(me["id"], {"name": me["name"], "role": "hub", "n": me["n"], "at": s.now(), "copy": copy, "left_seen": me.get("left_seen"), **more})

    def beat(self, store: Store | None = None) -> None:
        """"I'm here", and then: does GitHub still name this computer? Only both together say that the other one hasn't started
        (`role.may_send`). The time counts from before the first question, by the clock that goes on while a computer sleeps."""
        s, t = store or self.store, time.time()
        who, _ = s.owner()          # first, so that the note's time is GitHub's of this moment
        me = self._me()
        if who and who["id"] == me["id"] and not self.closing:
            self.note(s)
            who, _ = s.owner()
        if who and who["id"] == me["id"]:
            role.save(seen=t, here=0)
        elif who:
            role.save(seen=0.0, here=0)     # `look_owner` ends the hub, or takes it back on his word; until then only a fresh word sends (BUG-228)
            self._at["owner"] = -1e9
        self._at["beat"] = time.monotonic()

    def _beats(self, store: Store) -> None:
        while not self.done.wait(LOOK_S) and not self.closing:
            role.save(alive=time.time())
            if time.monotonic() - self._at["beat"] >= BEAT_S:
                try:
                    self.beat(store)
                except Exception as e:  # noqa: BLE001 - `step` shows what GitHub says
                    log.info("\"I'm here\" did not go out: %s", link.why(e))

    # ---- the last stock scan (N22): beside the copy, never in its way
    def _ideas_at(self) -> float | None:
        """The scan that has not gone out yet, by its file's time. None: nothing to send."""
        try:
            at = copies.ideas("z").stat().st_mtime
        except OSError:
            return None
        return at if self.copy and (self.copy.get("ideas") or {}).get("at") != at else None

    def send_ideas(self, store: Store | None = None) -> bool:
        s, at, n = store or self.store, self._ideas_at(), self._me()["n"]
        if at is None:
            return False
        raw = copies.ideas("z").read_bytes()
        self.carry = f"ideas-{n}-{int(time.time() * 1000)}"
        try:
            s.put(self._me()["id"], self.carry, raw)
            who, _ = s.owner()
            if not who or who["id"] != self._me()["id"]:       # the other computer has the hub since: as in `beat`
                return False
            with self.lock:
                if self.copy is None or self.copy["n"] != n:
                    return False
                self.copy = {**self.copy, "ideas": {"file": self.carry, "at": at}}
                self._keep_copy()
                self.note(s)
        finally:
            self.carry = None
        return True

    def _ideas(self, store: Store) -> None:
        after = 0.0
        while not self.done.wait(LOOK_S):
            if time.monotonic() >= after:
                try:
                    self.send_ideas(store)
                except Exception as e:  # noqa: BLE001 - his own data goes its own way
                    after = time.monotonic() + IDEAS_RETRY_S
                    log.warning("the stock scan did not go out to the other computer: %s", link.why(e))

    def _keep_copy(self) -> None:
        part = self.dir / "sent.json.part"
        part.write_text(json.dumps(self.copy), encoding="utf-8")
        os.replace(part, self.dir / "sent.json")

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
            seq = self._number(me["n"], sent)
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
                self.store.ready()        # once a day: is the repository still private?
                c = {"base": {"file": put("base", zlib.compress(raw, 6)), "at": time.time()}, "pages": None}
            else:
                c = {"base": sent["base"], "pages": put("pages", copies.pack_pages(raw, pages))}
            same = sent and sent["extras"]["print"] == extra
            c |= {"extras": sent["extras"] if same else {"file": put("extras", packed), "print": extra}, "n": me["n"], "seq": seq, "size": len(raw),
                  "sha": copies.sha(raw), "made": datetime.now(UTC).isoformat(timespec="seconds"), "commit": link.running(), "ideas": (sent or {}).get("ideas")}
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
            self._keep_copy()
            self.last = before
            self._print, self._at["copy"] = mark, time.monotonic()
            self.status.update(sent=time.time(), error=None, bytes=size)
            self.half = False
        try:   # the copy before this one stays: the other computer may be fetching it
            self.store.keep_only(me["id"], {f for x in (c, before) if x for f in (x["base"]["file"], x["pages"], x["extras"]["file"], (x.get("ideas") or {}).get("file")) if f} | {f for f in (self.carry, ((self.copy or {}).get("ideas") or {}).get("file")) if f})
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
        elif me.get("forced") and (role.may_claim(me) or not link.has_run(self.store, who, role.SILENT_S)):
            # he said "use it here anyway" while GitHub couldn't be asked: his word counts, an old one only while the other one is really off
            self.store.set_owner({**mine, "n": who["n"] + 1, "prev": who["id"]}, sha)
            role.save(n=who["n"] + 1)
            self.copy, self._at["beat"] = None, -1e9
        elif who["n"] <= me["n"] and self.odd != (who["id"], who["n"]):
            # GitHub names the other computer with a number that isn't newer: an old answer, or a file put back. Asked once more
            self.odd = (who["id"], who["n"])
            return "keep"
        else:
            log.warning("%s has the hub now: this one stops", who.get("name"))
            self.closing = True
            role.save(holding=False, forced=0)
            self.sleep(STAGING_S)
            self.owner = who
            return "lost"
        self.odd = None
        if me.get("forced"):
            role.save(forced=0)
        self.owner = {**mine, "n": self._me()["n"]}
        return "keep"

    def give(self, to: str, name: str) -> bool:
        """Hand over cleanly: staging ends, one last copy, and only then may the other one start. If the copy can't be sent
        the hub stays here."""
        log.warning("handing the hub to %s", name)
        until = time.monotonic() + IDEAS_WAIT_S
        while self.carrying and self._ideas_at() and time.monotonic() < until:      # a scan that has just finished goes along
            self.sleep(1.0)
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
            if not self.beating and t - self._at["beat"] >= BEAT_S:
                self.beat()
            with closing(sqlite3.connect(f"{db.db_path().resolve().as_uri()}?mode=ro", uri=True, timeout=30)) as con:
                his = copies.fingerprint(con) != self._print
            since = t - self._at["copy"]
            if self.copy is None or since >= REST_S or his and since >= SOON_S:
                self._at["copy"] = t      # a failed one waits its turn too
                self.send()
            if t - self._at["other"] >= BEAT_S:
                self._at["other"] = t
                self.look_other()
            if self.status["error"] and not self.half:       # why a copy didn't go out stays until one does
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

    def run(self, beats: Store | None = None, ideas: Store | None = None) -> None:
        role.save(checked=False, here=0)
        if beats:
            self.beating = True
            try:
                self.beat(beats)
            except Exception as e:  # noqa: BLE001 - tried again in a few seconds
                log.info("\"I'm here\" did not go out: %s", link.why(e))
            threading.Thread(target=self._beats, args=(beats,), name="twin-beat", daemon=True).start()
        if ideas:
            self.carrying = True
            threading.Thread(target=self._ideas, args=(ideas,), name="twin-ideas", daemon=True).start()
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
        # what never went out: of the other computer, or of this one before the hub came back to it
        lefts = [{**x, "on": n, "seen": me.get("left_seen") == x["at"]} for x, n in ((o.get("left"), o.get("name")), (me.get("left"), me.get("name"))) if (x or {}).get("his")]
        left = next((x for x in lefts if not x["seen"]), lefts[0] if lefts else None)
        try:
            ago = round(self.store.now() - o["at"]) if o.get("at") else None
        except Exception:  # noqa: BLE001 - GitHub has not answered yet
            ago = None
        have = o.get("have") or {}
        behind = bool(self.half and self.status["error"]) or bool(self.copy) and (have.get("n"), have.get("seq")) != (self.copy["n"], self.copy["seq"])
        return {"on": True, "after": round(role.patience(None if me.get("peer") else "x") / 60) + 1, "name": me.get("name"), "n": me.get("n"), "closing": self.closing, "sent": self.status["sent"], "error": self.status["error"], "bytes": self.status["bytes"],
                "from": me.get("from"), "took": me.get("took"), "tickets": me.get("tickets"), "lost_keys": me.get("lost_keys"),
                "other": {"name": o["name"], "seen_s": ago, "on": ago is not None and ago < 600, "have": have.get("made"), "behind": behind, "problem": o.get("problem"),
                          "ideas": o.get("ideas"), "ideas_behind": bool(at := ((self.copy or {}).get("ideas") or {}).get("at")) and o.get("ideas") != at,
                          "same_version": o.get("commit") == link.running()} if o.get("name") else None,
                "left": left, "sending": role.may_send(),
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
    threading.Thread(target=current.run, args=(link.store(), link.store()), name="twin", daemon=True).start()
    return current
