"""On the computer that waits: it keeps the newest copy, and decides when the hub is started here.

It takes over by itself only when GitHub answers and says the other computer has been silent for 3 minutes (it says "I'm here"
once a minute), twice in a row, and the other hub doesn't answer over the private link either. When GitHub can't be asked it
waits: he can still press "use it here anyway". """
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import threading
import time
import zlib
from datetime import UTC, datetime
from typing import Callable

from . import copies, link, role
from .store import Store, Taken

log = logging.getLogger(__name__)
LOOK_S = 15.0
NET_S = 60.0         # a computer that starts before its network: this long before its own old note is believed
TELL_S = 300.0
IDEAS_RETRY_S = 60.0
ASK_S = 120.0       # how long the other computer gets to hand over before the page offers "anyway"


class Waiter:
    def __init__(self, store: Store, alive: Callable[[str], bool] | None = None, sleep: Callable[[float], None] = time.sleep):
        self.born = time.monotonic()
        self.store, self.sleep = store, sleep
        self.alive = alive or hub_answers
        self.dir = role.folder()
        self.have = self._load()
        self.who: dict | None = None
        self.sha: str | None = None
        self.theirs: dict = {}
        self.silent = 0               # looks in a row without a sign of the other one
        self.first: tuple[int, float] | None = None      # (the owner's number, when it was first seen here)
        self.told = -1e9
        self.asked: float | None = None
        self.ideas_after = -1e9
        self.anyway = threading.Event()
        self.wake = threading.Event()
        self.lock = threading.RLock()
        self.status: dict = {"error": None, "looked": None, "say": "looking for the other computer", "taking": False, "problem": None}

    # ---- the copy kept here
    def _load(self) -> dict | None:
        try:
            c = json.loads((self.dir / "standby.json").read_text(encoding="utf-8"))
            return c if (self.dir / "standby.db").exists() and (self.dir / "standby.extras").exists() else None
        except (OSError, ValueError):
            return None

    def fetch(self, cid: str, c: dict) -> None:
        """Bring the copy `c` here, whole and checked, or leave the one that is here."""
        if self.have and ((self.have["n"], self.have["seq"]) == (c["n"], c["seq"]) or c["n"] < self.have["n"]):
            return      # the one here, or one of an earlier time (a hub that has just moved names its old copy until the new one is out)
        base, mark = self.dir / "got-base.db", self.dir / "got-base.txt"
        want = f"{cid}/{c['base']['file']}"
        if not (base.exists() and mark.exists() and mark.read_text(encoding="utf-8") == want):
            mark.unlink(missing_ok=True)
            base.write_bytes(zlib.decompress(self.store.get(cid, c["base"]["file"])))
            mark.write_text(want, encoding="utf-8")
        raw = base.read_bytes()
        if c["pages"]:
            raw = copies.add_pages(raw, self.store.get(cid, c["pages"]))
        new = self.dir / "standby.db.part"
        try:
            if copies.sha(raw) != c["sha"]:
                raise ValueError("the copy came in damaged")
            new.write_bytes(raw)
            copies.check(new)
        except ValueError:
            mark.unlink(missing_ok=True)      # fetched again next time
            raise
        extras = None
        if not self.have or self.have["extras"]["print"] != c["extras"]["print"]:
            extras = self.store.get(cid, c["extras"]["file"])
            copies.check_extras(extras)
        (self.dir / "standby.json").unlink(missing_ok=True)      # until every part is the new one
        self.have = None
        os.replace(new, self.dir / "standby.db")
        if extras is not None:
            part = self.dir / "standby.extras.part"
            part.write_bytes(extras)
            os.replace(part, self.dir / "standby.extras")
        (self.dir / "standby.json").write_text(json.dumps(c), encoding="utf-8")
        self.have = c

    def bring_ideas(self, cid: str, c: dict | None) -> None:
        """The other computer's last stock scan (N22). It is large and can be made again, so it never holds up the rest."""
        i, mark = (c or {}).get("ideas"), self.dir / "standby.ideas.json"
        if not i or time.monotonic() < self.ideas_after:
            return
        try:
            if mark.exists() and json.loads(mark.read_text(encoding="utf-8")) == i:
                return
            raw = self.store.get(cid, i["file"])
            mark.unlink(missing_ok=True)
            part = self.dir / "standby.ideas.part"
            part.write_bytes(raw)
            os.replace(part, self.dir / "standby.ideas")
            mark.write_text(json.dumps(i), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            self.ideas_after = time.monotonic() + IDEAS_RETRY_S
            log.warning("the stock scan was not fetched: %s", link.why(e))

    def _ideas_here(self) -> float | None:
        """The time of the scan that is kept here, for the page on the other computer."""
        try:
            return json.loads((self.dir / "standby.ideas.json").read_text(encoding="utf-8"))["at"]
        except (OSError, ValueError, KeyError):
            return None

    def _put_ideas(self) -> None:
        """Into its place, when it is newer than the scan this computer made itself."""
        try:
            at = json.loads((self.dir / "standby.ideas.json").read_text(encoding="utf-8"))["at"]
            own, to = copies.ideas("pkl"), copies.ideas("in")
            if own.exists() and own.stat().st_mtime >= at:
                return
            to.parent.mkdir(parents=True, exist_ok=True)
            part = to.with_name(to.name + ".part")
            shutil.copyfile(self.dir / "standby.ideas", part)
            os.utime(part, (at, at))
            os.replace(part, to)
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa: BLE001 - the hub starts without it, and says the ideas are old
            log.warning("the stock scan was not put in place: %s", link.why(e))

    def tidy(self) -> dict | None:
        """This computer had the hub until now, or never was linked: keep what its database holds that never went out."""
        me = role.load()
        if me.get("checked") or me.get("taking"):
            return me.get("left")
        left = copies.leave_behind(self.dir / "sent.db")
        role.save(checked=True, **({"left": left} if left else {}))
        return left or me.get("left")

    # ---- one look
    def look(self) -> bool:
        """True: start the hub here now (everything is in its place)."""
        with self.lock:
            return self._look()

    def _look(self) -> bool:
        me = role.load()
        if me.get("holding") and not me.get("checked"):      # it had the hub when it stopped. Still so?
            who, _ = self.store.owner()
            if who is None or who["id"] == me["id"] or me.get("forced") and (role.may_claim(me) or not link.has_run(self.store, who, max(role.SILENT_S, time.time() - float(me.get("alive") or 0) - 60))):      # never less than its silence: right after a restart it would ask about no time at all (BUG-228)
                role.save(alive=time.time(), **({"n": who["n"]} if who and who["id"] == me["id"] else {}))
                return True
            role.save(holding=False, forced=0)      # an old word, and the other one has had the hub since: its data is the newest (BUG-221)
        self.tidy()
        self.who, self.sha = self.store.owner()
        self.status["looked"] = time.time()
        if self.who is None:
            self.status["say"] = "no computer has the hub yet"
            return self.anyway.is_set() and self.take()
        who = self.who
        self.theirs = self.store.note(who["id"]) or {}
        if self.first is None or self.first[0] != who["n"]:
            self.first, self.silent = (who["n"], time.monotonic()), 0
        fresh = self.theirs.get("role") == "hub" and self.theirs.get("n") == who["n"]       # its note is from this time it has the hub
        mine = who["id"] == me["id"]
        if me.get("left") and self.theirs.get("left_seen") == me["left"]["at"]:
            role.save(left=None)      # he looked at it, on the other computer
        c = self.theirs.get("copy")
        if c and not mine:
            self.fetch(who["id"], c)
        self.tell()
        gone = self.store.now() - self.theirs["at"] if fresh else time.monotonic() - self.first[1]
        self.silent = self.silent + 1 if gone > (role.SILENT_S if mine else role.patience(me.get("peer"))) else 0
        if self.anyway.is_set():
            return self.take()
        if fresh and self.theirs.get("released") and self.theirs.get("to") in (None, me["id"]) and not mine:
            return self.take()
        if self.silent >= 2:
            if not mine and self.alive(me.get("peer") or ""):
                self.status["say"] = f"{who['name']} has stopped sending copies, but its hub still answers"
                return False
            return self.take()
        if self.asked and time.monotonic() - self.asked > ASK_S:
            self.status["say"] = f"{who['name']} hasn't handed over yet"
        else:
            self.status["say"] = f"asking {who['name']} to finish and hand over" if self.asked else f"the hub runs on {who['name']}"
        return False

    def tell(self) -> None:
        """This computer's own note: that it is on, and which copy it has. The hub shows it."""
        me, t = role.load(), time.monotonic()
        have = {k: self.have[k] for k in ("n", "seq", "made")} if self.have else None
        note = {"name": me["name"], "role": "waiting", "have": have, "commit": link.running(), "left": me.get("left"), "problem": self.status["problem"], "ideas": self._ideas_here()}
        mine = self.who and self.who["id"] == me["id"]
        if t - self.told < TELL_S and note == getattr(self, "_said", None) or mine:
            return      # while the hub counts as this computer's, its note still names the newest copy
        old = self.store.note(me["id"]) or {}
        keep = old.get("copy") if not (self.have and self.have["n"] >= self.who["n"]) else None      # until the new hub has sent its own
        self.store.set_note(me["id"], {**note, "at": self.store.now(), "copy": keep})
        if keep is None and old.get("copy"):
            self.store.keep_only(me["id"], set())
        self.told, self._said = t, note

    # ---- taking over
    def ask(self) -> None:
        """He pressed "use it on this computer": ask the other one to finish and hand over. It looks every 20 seconds."""
        with self.lock:
            who, sha = self.store.owner()
            me = role.load()
            if who and who["id"] != me["id"]:
                self.store.set_owner({**who, "want": {"id": me["id"], "name": me["name"]}}, sha)
            self.asked = time.monotonic()
        self.wake.set()

    def _whole(self) -> None:
        """The copy kept here is still the one that came in, and every part of it can be put in place. A file that went bad on this disk is fetched again."""
        try:
            if copies.sha((self.dir / "standby.db").read_bytes()) != self.have["sha"]:
                raise ValueError("the database isn't the one that came in")
            copies.check(self.dir / "standby.db")
            copies.check_extras((self.dir / "standby.extras").read_bytes())
        except (ValueError, OSError, sqlite3.Error) as e:
            (self.dir / "standby.json").unlink(missing_ok=True)
            self.have = None
            self.anyway.clear()
            raise ValueError("the copy on this computer can't be read any more: it is fetched again when GitHub answers") from e

    def take(self) -> bool:
        me = role.load()
        mine = self.who and self.who["id"] == me["id"]
        # the hub was here last, and nobody else has started it since: the database in place is the newest there is
        own = (mine or self.who and self.who.get("prev") == me["id"] and not (self.have and self.have["n"] >= self.who["n"])) and me.get("n") and not me.get("taking")
        if not own and self.have is None:
            self.status["say"] = "there is no copy here to start from"
            self.anyway.clear()
            return False
        if not own:
            self._whole()      # before GitHub names this computer, not after
        self.status.update(taking=True, say="starting the hub here")
        frm = (self.who or {}).get("name")
        try:
            n, t = (self.who["n"] if self.who else 0) + 1, time.time()
            self.store.set_owner({"id": me["id"], "name": me["name"], "n": n, "prev": (self.who or {}).get("id")}, self.sha)
            if not own and not mine:      # one more copy may have come in the meantime
                last = (self.store.note(self.who["id"]) or {}).get("copy")
                if last:
                    try:
                        self.fetch(self.who["id"], last)
                    except Exception as e:  # noqa: BLE001 - the one that is here is whole, unless it was just being replaced
                        log.warning("the very last copy was not fetched: %s", link.why(e))
                        self.have = self._load()
                        if self.have is None:
                            raise
                    self.bring_ideas(self.who["id"], last)
        except Taken:
            self.status.update(taking=False, say="the other computer was quicker")
            return False
        except Exception:
            self.status["taking"] = False
            raise
        return self._start(n, frm, own, seen=t)

    def take_anyway(self) -> bool:
        """GitHub can't be asked and he wants the hub here now. The link is put right as soon as GitHub answers (keeper)."""
        me = role.load()
        if self.have is None and not me.get("n"):
            raise ValueError("There is no copy on this computer to start from")
        own = not me.get("taking") and (self.have is None or (me.get("n") or 0) >= self.have["n"])
        if not own:
            self._whole()
            self.tidy()      # what this computer never sent is kept before the copy takes its place
        return self._start(me.get("n") or (self.have or {}).get("n") or 0, None, own, forced=True)

    def _start(self, n: int, frm: str | None, own: bool, forced: bool = False, seen: float = 0.0) -> bool:
        tickets, lost = 0, []
        if not own:
            role.save(taking=True, n=n)      # broken off from here on: the next look does all of it again
            new = self.dir / "taking.db"
            shutil.copyfile(self.dir / "standby.db", new)
            copies.check(new)
            tickets = copies.ready_tickets(new, frm or "the other computer")
            lost = copies.put_extras((self.dir / "standby.extras").read_bytes())
            shutil.copyfile(self.dir / "standby.db", self.dir / "sent.db")      # all this computer has is on GitHub already
            copies.put_db(new)
            self._put_ideas()
        (self.dir / "sent.json").unlink(missing_ok=True)        # its first copy goes out whole
        role.save(n=n, holding=True, checked=False, taking=False, forced=time.time() if forced else 0, here=0, alive=time.time(), seen=seen, tickets=tickets, lost_keys=lost,
                  **{"from": frm, "took": datetime.now(UTC).isoformat(timespec="seconds"), "made": (self.have or {}).get("made")})
        log.warning("the hub starts here now, taken over from %s%s", frm or "the other computer", " without asking GitHub" if forced else "")
        return True

    def step(self) -> bool:
        try:
            go = self.look()
            self.status["error"] = None
            return go
        except Exception as e:  # noqa: BLE001
            self.status.update(error=link.why(e), say="GitHub can't be reached, so it isn't known whether the other computer has the hub")
            self.silent = 0
            log.warning("waiting: %s", link.why(e))
            me = role.load()
            # it had the hub when it stopped: a restart without internet. By itself only while the other one can't have started
            # yet; after that it is his to say (BUG-201)
            if me.get("holding") and not me.get("checked") and not me.get("taking") and (role.word(me) or time.monotonic() - self.born >= NET_S and role.sure(me)):
                return True
            if self.anyway.is_set():
                self.anyway.clear()
                try:
                    with self.lock:
                        return self.take_anyway()
                except Exception as x:  # noqa: BLE001 - shown on the page, which has to stay
                    log.exception("could not start here")
                    self.status.update(error=link.why(x), taking=False)
            return False

    def run(self, over: threading.Event, follow: Callable[[str], str | None] | None = None) -> bool:
        """Until the hub starts here (True), or this program has to start again with a newer version (False)."""
        while not over.is_set():
            if self.step():
                return True
            if self.who and self.who["id"] != (role.load() or {}).get("id"):
                self.bring_ideas(self.who["id"], self.theirs.get("copy"))       # after the look, so a button he presses isn't held up
            c = (self.have or {}).get("commit")
            if follow and c and c != link.running():
                said = follow(c)
                if said == "updated":
                    return False
                self.status["problem"] = said
            self.wake.wait(LOOK_S)
            self.wake.clear()
        return False

    def view(self) -> dict:
        me = role.load()
        who = self.who or {}
        return {"waiting": True, "name": me["name"], "say": self.status["say"], "error": self.status["error"], "taking": self.status["taking"], "problem": self.status["problem"],
                "can": bool(self.have or me.get("n")), "had": bool(not who and me.get("holding")),
                "hub": who.get("name"), "peer": me.get("peer"), "copy": (self.have or {}).get("made"),
                "asked": self.asked is not None, "after": round(role.patience(me.get("peer")) / 60) + 1, "slow": bool(self.asked and time.monotonic() - self.asked > ASK_S), "left": me.get("left")}


def hub_answers(peer: str) -> bool:
    """The other hub itself, over the private link (only the PC can ask the Mac)."""
    if not peer:
        return False
    import requests
    try:
        d = requests.get(f"{peer.rstrip('/')}/api/health", timeout=8).json()
    except (requests.RequestException, ValueError):
        return False
    return d.get("app") == "trading-hub" and not d.get("waiting")
