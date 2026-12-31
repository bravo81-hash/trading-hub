"""One hub, two computers (N21, 30 Dec 2026): a Mac and a PC, each with a folder of its own, and a stand-in for GitHub that
behaves like the real one where it matters (a write based on an old version is refused, times are the server's)."""
import base64
import json
import re
import shutil
import sqlite3
import time
from contextlib import closing
from email.utils import formatdate

import pytest
import yaml

import trading_hub.app  # noqa: F401  every table of the hub
from trading_hub import config, tickets
from trading_hub.core import db
from trading_hub.phone import crypt, github
from trading_hub.phone.github import GitHubError
from trading_hub.twin import copies, keeper, link, role, store, waiter


class Answer:
    def __init__(self, code, body=None, raw=b"", at=0.0):
        self.status_code, self._body, self.content, self.text = code, body, raw, json.dumps(body)
        self.headers = {"Date": formatdate(at, usegmt=True)}

    def json(self):
        return self._body


class GitHub:
    """One private repository."""

    def __init__(self):
        self.t, self.down, self.private, self.n = 1_798_000_000.0, False, True, 0
        self.file, self.sha, self.rel, self.assets, self.up = None, None, {}, {}, []
        self.headers, self.bad_notes = {}, 0

    def id(self):
        self.n += 1
        return self.n

    def request(self, method, url, timeout=None, json=None, params=None, data=None, headers=None):      # noqa: A002
        if self.down:
            raise ConnectionError("no internet")
        p = re.sub(r"^https://\w+\.github\.com/repos/me/sync", "", url).split("?")[0]
        ok = lambda body=None, code=200, raw=b"": Answer(code, body, raw, self.t)      # noqa: E731
        if p == "":
            return ok({"private": self.private, "default_branch": "main"})
        if p.startswith("/git/ref"):
            return ok({})
        if p == "/contents/hub-owner.json":
            if method == "GET":
                return ok({"content": self.file, "sha": self.sha}) if self.file else ok(code=404)
            if (json.get("sha") or None) != self.sha:
                return ok({"message": "does not match"}, 409)
            self.file, self.sha = json["content"], f"s{self.id()}"
            return ok({"content": {"sha": self.sha}})
        if m := re.fullmatch(r"/releases/tags/(.+)", p):
            r = next((r for r in self.rel.values() if r["tag_name"] == m[1]), None)
            return ok(r) if r else ok(code=404)
        if p == "/releases" and method == "POST":
            r = {"id": self.id(), "tag_name": json["tag_name"], "body": ""}
            self.rel[r["id"]] = r
            return ok(r, 201)
        if p == "/releases":
            return ok(list(self.rel.values()))
        if m := re.fullmatch(r"/releases/(\d+)", p):
            if self.bad_notes:
                self.bad_notes -= 1
                return ok({"message": "server error"}, 500)
            self.rel[int(m[1])]["body"] = json["body"]
            return ok({})
        if m := re.fullmatch(r"/releases/(\d+)/assets", p):
            if method == "POST":
                assert url.startswith("https://uploads.")
                if any(a["name"] == params["name"] and a["r"] == int(m[1]) for a in self.assets.values()):
                    return ok({"message": "already_exists"}, 422)
                a = {"id": self.id(), "name": params["name"], "r": int(m[1]), "raw": data}
                self.assets[a["id"]] = a
                self.up.append((a["name"], len(data)))
                return ok({}, 201)
            return ok([{"id": a["id"], "name": a["name"]} for a in self.assets.values() if a["r"] == int(m[1])])
        if m := re.fullmatch(r"/releases/assets/(\d+)", p):
            if method == "DELETE":
                del self.assets[int(m[1])]
                return ok(code=204)
            return ok(raw=self.assets[int(m[1])]["raw"])
        raise AssertionError(f"{method} {p}")


class Pair:
    def __init__(self, tmp, mp):
        self.tmp, self.mp, self.hub = tmp, mp, GitHub()
        mp.setattr(store, "Repo", lambda repo, token, session=None: github.Repo("me/sync", "tok", self.hub))
        mp.setattr(link, "running", lambda: "a" * 40)
        for n in ("mac", "pc"):
            (tmp / n / "data").mkdir(parents=True)

    def at(self, who):
        self.mp.setenv("TRADING_HUB_ROOT", str(self.tmp / who))
        return self.tmp / who

    def con(self, who):
        self.at(who)
        return db.open_db(db.db_path())

    def keeper(self, who):
        self.at(who)
        k = keeper.Keeper(link.store(), lambda: None, sleep=lambda s: None)
        role.save(checked=False)
        return k

    def waiter(self, who, alive=lambda p: False):
        self.at(who)
        return waiter.Waiter(link.store(), alive=alive, sleep=lambda s: None)

    def step(self, x, who, seconds=0):
        self.at(who)
        self.hub.t += seconds
        for a in ("_at",):
            if hasattr(x, a):
                x._at = {k: -1e9 for k in x._at}
        return x.step()


@pytest.fixture
def two(tmp_path, monkeypatch):
    p = Pair(tmp_path, monkeypatch)
    mac = p.at("mac")
    (mac / "settings.local.yaml").write_text(yaml.safe_dump({
        "phone": {"repo": "me/sync"}, "accounts": {"MGN": "U1", "SMSF": "U2"}, "risk": {"limit": 7},
        "app": {"port": 8800, "private_names": ["mac.x.ts.net"], "private_users": ["me@x"]},
        "tws": {"places": [{"name": "Mac", "host": "127.0.0.1", "port": 7496}], "live_lines": 40}, "positions": {"one_dirs": ["/Users/me/Downloads"]}}))
    (mac / "settings.ui.yaml").write_text(yaml.safe_dump({"index": {"watch_f49": False}}))
    crypt.secret_set("phone_github", "tok")
    crypt.secret_set("flex_token", "new-flex")
    con = p.con("mac")
    con.execute("CREATE TABLE IF NOT EXISTS big (a TEXT)")
    con.executemany("INSERT INTO big VALUES (?)", [(f"{i} " * 40,) for i in range(4000)])
    con.commit()
    con.close()
    (mac / "data" / "one-reports").mkdir()
    (mac / "data" / "one-reports" / "30 Dec ONESummaryReport.csv").write_text("TradeId")
    (mac / "data" / "stocks" / "cache" / "tws").mkdir(parents=True)
    (mac / "data" / "stocks" / "cache" / "tws" / "SPY.csv").write_text("bars")
    (mac / "data" / "stocks" / "last_ideas.pkl").write_bytes(b"x")
    d = link.turn_on("Mac")
    key = link.handout()
    pc = p.at("pc")
    (pc / "settings.local.yaml").write_text(yaml.safe_dump({"accounts": {"MGN": "U1"}, "app": {"port": 8811}, "tws": {"port": 7496},
                                                           "positions": {"one_dirs": ["C:\\Users\\me\\Downloads"]}, "old": 1}))
    crypt.secret_set("flex_token", "dead-flex")
    crypt.secret_set("phone_github", key["token"])
    crypt.secret_set("twin_key", key["key"])
    con = p.con("pc")
    con.execute("CREATE TABLE before (a)")
    con.execute("INSERT INTO before VALUES (1)")
    con.commit()
    con.close()
    role.save(id="pc", name="PC", repo="me/sync", n=0, holding=False, checked=False, peer="https://mac.x.ts.net/")
    assert d["holding"]
    return p


def say(p, who, text):
    con = p.con(who)
    con.execute("INSERT OR REPLACE INTO journal_notes VALUES ('t1', ?, 'now')", (text,))
    con.commit()
    con.close()


def said(p, who):
    con = p.con(who)
    r = con.execute("SELECT note FROM journal_notes").fetchone()
    con.close()
    return r and r[0]


def ticket(p, who, status, tid=None):
    con = p.con(who)
    cur = con.execute("INSERT INTO stage_tickets (id, created, source, account, symbol, name, quantity, combos, status, confirmed) VALUES (?, '2026-12-30T15:00:00-05:00',"
                      " 'index', 'MGN', 'SPX', 'x', 1, '[{\"name\": \"a\", \"legs\": []}]', ?, '2026-12-30T15:01:00-05:00')", (tid, status))
    con.commit()
    con.close()
    return cur.lastrowid


def test_the_mac_goes_off_and_the_pc_has_everything(two):
    k, w = two.keeper("mac"), two.waiter("pc")
    say(two, "mac", "roll it on Friday")
    tid = ticket(two, "mac", "confirmed")
    assert two.step(k, "mac") == "keep"
    assert not two.step(w, "pc") and w.have["seq"] == 1
    first = sum(n for _, n in two.hub.up)
    say(two, "mac", "no, roll it today")
    two.step(k, "mac", 20)
    assert [n.split("-")[0] for n, _ in two.hub.up] == ["base", "extras", "pages"]       # only what changed
    assert two.hub.up[-1][1] < first / 3
    assert not two.step(w, "pc", 20) and w.have["seq"] == 2
    # the PC joined with a database of its own: kept, never thrown away
    assert not (two.at("pc") / "data" / "left-behind" / "looking.db").exists() and len(list((two.at("pc") / "data" / "left-behind").glob("hub-*.db"))) == 1
    # the Mac is cut off
    assert not two.step(w, "pc", 150)
    assert not two.step(w, "pc", 20)      # silent once
    assert two.step(w, "pc", 20) and role.holding() and role.may_start_staging()
    assert said(two, "pc") == "no, roll it today"
    con = two.con("pc")
    t = tickets.get(con, tid)
    assert t["status"] == "failed" and "look in TWS" in t["result"]["messages"][0]      # never sent twice
    con.close()
    assert ticket(two, "pc", "new") > tid + 100      # an order in TWS is known by this number
    s = yaml.safe_load((two.at("pc") / "settings.local.yaml").read_text())
    assert s["risk"] == {"limit": 7} and s["accounts"] == {"MGN": "U1", "SMSF": "U2"} and "old" not in s
    assert s["app"] == {"port": 8811} and s["tws"] == {"port": 7496, "live_lines": 40} and s["positions"]["one_dirs"] == ["C:\\Users\\me\\Downloads"]
    assert yaml.safe_load((two.at("pc") / "settings.ui.yaml").read_text()) == {"index": {"watch_f49": False}}
    assert crypt.secret_get("flex_token") == "new-flex"
    assert (two.at("pc") / "data" / "one-reports" / "30 Dec ONESummaryReport.csv").exists() and not (two.at("pc") / "data" / "stocks").exists()


def off(two):
    """The PC took over from a Mac that went dark."""
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    two.step(w, "pc", 200)
    assert two.step(w, "pc", 20)
    return k, two.keeper("pc")


def test_a_pc_that_was_off_the_whole_time_still_gets_the_newest_copy(two):
    """On holiday: the PC was off for days, the Mac worked on and went off, and only then does the PC start. The copy is on GitHub."""
    k, w = two.keeper("mac"), two.waiter("pc")
    say(two, "mac", "before the holiday")
    two.step(k, "mac")
    two.step(w, "pc")
    for day in range(3):        # the PC is off; a new whole copy a day, and the old ones are removed
        k.copy["base"]["at"] = 0
        say(two, "mac", f"day {day}")
        two.step(k, "mac", 86_400)
    w = two.waiter("pc")        # the Mac went dark two days ago, and the PC starts afresh
    assert not two.step(w, "pc", 2 * 86_400)
    assert two.step(w, "pc", 15) and role.holding() and role.may_start_staging()      # its second look, 15 seconds later
    assert said(two, "pc") == "day 2"


def test_the_mac_comes_back_and_waits_and_what_it_never_sent_is_kept(two):
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    say(two, "mac", "typed in the last second")
    two.step(w, "pc", 200)
    assert two.step(w, "pc", 20)
    kp = two.keeper("pc")
    say(two, "pc", "typed on the PC")
    two.step(kp, "pc")
    two.at("mac")
    role.save(alive=time.time() - 600)
    assert role.holding() and not role.may_start_staging()      # after the power cut its own note still says so, and staging waits
    m = two.waiter("mac")
    assert not two.step(m, "mac") and not role.holding()
    left = role.load()["left"]
    assert left["his"] == {"journal": 1}
    kept = sqlite3.connect(two.at("mac") / "data" / "left-behind" / left["file"])
    assert kept.execute("SELECT note FROM journal_notes").fetchone()[0] == "typed in the last second"
    kept.close()
    two.step(m, "mac", 400)
    two.step(kp, "pc")
    two.step(kp, "pc")
    v = kp.view()
    assert v["left"]["on"] == "Mac" and v["other"]["on"] and v["other"]["have"] and v["warn"] is None
    # the PC goes off: the Mac takes it back with what was typed there
    two.step(m, "mac", 1900)
    assert two.step(m, "mac", 20) and said(two, "mac") == "typed on the PC"
    s = yaml.safe_load((two.at("mac") / "settings.local.yaml").read_text())
    assert s["app"]["private_names"] == ["mac.x.ts.net"] and s["app"]["port"] == 8800 and s["tws"]["places"] and s["positions"]["one_dirs"] == ["/Users/me/Downloads"]


def test_a_mac_that_only_lost_its_internet_stops_when_it_is_back(two):
    k, kp = off(two)
    two.step(kp, "pc")
    assert two.step(k, "mac") == "lost" and k.closing
    two.at("mac")
    assert not role.holding()
    two.at("pc")
    assert role.holding()


def test_he_moves_it_himself_and_nothing_is_left(two):
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    say(two, "mac", "just now")
    two.at("pc")
    w.ask()
    assert two.step(k, "mac") == "given" and k.closing and not role.holding()
    m = two.waiter("mac")
    assert not two.step(m, "mac")           # started again: it waits
    assert two.step(w, "pc") and said(two, "pc") == "just now"
    assert not two.step(m, "mac") and "left" not in role.load()


def test_nobody_comes_for_a_hub_that_was_handed_over(two):
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    w.ask()
    say(two, "mac", "still here")
    two.step(k, "mac")
    m = two.waiter("mac")
    two.step(m, "mac")
    two.step(m, "mac", 200)
    assert two.step(m, "mac", 20) and said(two, "mac") == "still here"


def test_the_last_copy_fails_and_the_hub_stays(two):
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    w.ask()
    say(two, "mac", "x")
    two.mp.setattr(k.store, "put", lambda *a: (_ for _ in ()).throw(GitHubError("HTTP 500")))
    assert two.step(k, "mac") == "keep" and role.holding() and not k.closing and "stays here" in k.status["error"]
    assert "want" not in k.store.owner()[0]


def test_github_away_never_stops_the_hub_and_never_starts_a_second(two):
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    two.hub.down = True
    assert two.step(k, "mac") == "keep" and role.holding() and k.status["error"]
    for _ in range(5):
        assert not two.step(w, "pc", 500)
    m = two.waiter("mac")                      # a restart without internet: it had the hub
    m.born -= 61
    assert two.step(m, "mac")
    two.at("pc")
    w.anyway.set()                             # his own word
    assert two.step(w, "pc") and role.load()["forced"]
    kp = two.keeper("pc")
    two.hub.down = False
    assert two.step(kp, "pc") == "keep" and not role.load()["forced"]
    assert two.step(k, "mac") == "lost"


def test_a_hub_that_still_answers_is_not_taken_over(two):
    k, w = two.keeper("mac"), two.waiter("pc", alive=lambda p: p == "https://mac.x.ts.net/")
    two.step(k, "mac")
    two.step(w, "pc")
    for _ in range(4):
        assert not two.step(w, "pc", 300)
    assert "still answers" in w.status["say"]


def ages(seconds, **more):
    """This computer's last sure sign from GitHub is that old."""
    role.save(seen=time.time() - seconds, **more)


def test_two_hubs_never_both_send_orders(two):
    """BUG-200: the Mac loses its internet and runs on, the PC takes over after its three minutes. By then the Mac sends nothing."""
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    assert role.may_send() and role.lease(role.load()) == 150 < role.SILENT_S
    two.step(w, "pc")
    two.at("mac")
    two.hub.down = True
    for passed, may in ((100, True), (149, True), (151, False), (4000, False)):
        ages(passed)
        two.step(k, "mac")
        assert role.holding() and role.may_send() is may, passed       # the hub itself runs on
    two.hub.down = False
    two.step(w, "pc", 200)
    assert two.step(w, "pc", 20) and role.may_send()
    two.at("mac")
    assert not role.may_send()
    k.beat()                                     # GitHub is back, and names the PC
    assert role.load()["seen"] == 0 and not role.may_send()
    assert two.step(k, "mac") == "lost" and not role.may_send()


def test_the_computer_on_the_road_has_longer(two):
    off(two)
    two.at("pc")
    assert role.lease(role.load()) == 1500 < role.BLIND_S      # the Mac waits half an hour for it
    ages(1400)
    assert role.may_send()
    ages(1501)
    assert not role.may_send()
    ages(-30)                                    # a clock that was put back proves nothing
    assert not role.may_send()


def test_his_word_that_the_other_one_is_off_ends_when_github_answers(two, monkeypatch):
    from fastapi import HTTPException

    from trading_hub.api import twin as api
    k = two.keeper("mac")
    two.step(k, "mac")
    monkeypatch.setattr(keeper, "current", k)
    ages(600)
    assert not k.view()["sending"]
    assert api.post_send_here()["sending"] and role.load()["here"]
    two.step(k, "mac")
    assert role.may_send() and not role.load()["here"]
    role.save(holding=False)
    with pytest.raises(HTTPException):
        api.post_send_here()


def test_a_confirmed_ticket_waits_and_is_not_failed(two):
    import asyncio

    from trading_hub.staging import runner
    k = two.keeper("mac")
    two.step(k, "mac")
    tid = ticket(two, "mac", "confirmed")
    con = two.con("mac")
    con.execute("UPDATE stage_tickets SET confirmed=?", (runner.clock.now_et().isoformat(timespec="seconds"),))
    con.commit()
    ages(600)
    s = {"staging": {"enabled": True}}
    assert asyncio.run(runner.tick(None, con, s)) == 0
    assert con.execute("SELECT status FROM stage_tickets WHERE id=?", (tid,)).fetchone()[0] == "confirmed"
    assert tickets.status(con, s)["waits_for_github"]
    two.step(k, "mac")
    assert not tickets.status(con, s)["waits_for_github"]
    con.close()


def test_a_sign_of_life_does_not_wait_for_a_large_copy(two):
    k = two.keeper("mac")
    two.step(k, "mac")
    first = k.copy
    ages(100)
    say(two, "mac", "x")
    real = k.store.put

    def slow(cid, name, raw):
        k.beat()                                 # its own thread does this while the file goes up
        return real(cid, name, raw)
    k.store.put = slow
    two.step(k, "mac")
    assert k.copy["seq"] == first["seq"] + 1 and k.store.note("mac")["copy"] == k.copy
    assert time.time() - role.load()["seen"] < 5


def test_nothing_overwrites_handed_over(two):
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    w.ask()
    assert two.step(k, "mac") == "given"
    k.note()
    assert k.store.note("mac")["released"]


def test_a_new_hub_names_the_copy_that_is_there_until_its_first_is_out(two):
    """Its first whole copy can take minutes. If it goes off meanwhile, a computer that was off all along still finds one."""
    k = two.keeper("mac")
    two.step(k, "mac")
    before = k.copy
    k.copy = None
    k.beat()
    assert k.store.note("mac")["copy"] == before


def test_the_owner_file_decides_at_any_number(two):
    k = two.keeper("mac")
    two.step(k, "mac")
    who, sha = k.store.owner()
    k.store.set_owner({"id": "pc", "name": "PC", "n": who["n"]}, sha)
    assert two.step(k, "mac") == "keep" and not role.may_send()        # asked once more before the hub is ended
    assert two.step(k, "mac") == "lost" and not role.holding()


def test_offline_only_a_hub_nobody_can_have_taken_starts_by_itself(two):
    """BUG-201: the Mac comes back after a day without internet. Its own note says it has the hub; the PC may have had it for hours."""
    k = two.keeper("mac")
    two.step(k, "mac")
    ages(86_400)
    two.hub.down = True
    m = two.waiter("mac")
    m.born -= 3600
    assert not two.step(m, "mac")
    v = m.view()
    assert v["error"] and v["can"] and v["had"]
    m.anyway.set()
    assert two.step(m, "mac") and role.load()["forced"] and role.may_send()     # his own word


def test_starting_anyway_keeps_what_never_went_out(two):
    """BUG-202: without GitHub the copy took the place of this computer's database before anyone looked at what was only there."""
    k, w = two.keeper("mac"), two.waiter("pc")
    say(two, "mac", "from the Mac")
    two.step(k, "mac")
    two.step(w, "pc")
    say(two, "pc", "only on the PC")
    two.at("pc")
    shutil.copyfile(w.dir / "standby.db", w.dir / "sent.db")
    role.save(checked=False, left=None)
    two.hub.down = True
    w.anyway.set()
    assert two.step(w, "pc") and said(two, "pc") == "from the Mac"
    left = role.load()["left"]
    kept = sqlite3.connect(two.tmp / "pc" / "data" / "left-behind" / left["file"])
    assert kept.execute("SELECT note FROM journal_notes").fetchone()[0] == "only on the PC"
    kept.close()
    v = two.keeper("pc").view()["left"]
    assert v["on"] == "PC" and v["seen"] is False


def test_a_bad_copy_is_found_before_the_hub_is_taken(two, monkeypatch):
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    good = w.have
    say(two, "mac", "x")
    two.step(k, "mac")
    monkeypatch.setattr(copies, "check", lambda p: (_ for _ in ()).throw(ValueError("the copy of the database failed its check")))
    assert not two.step(w, "pc") and "failed its check" in w.status["error"]
    assert w.have == good and w._load() == good
    with pytest.raises(ValueError, match="settings and files"):
        copies.check_extras(b"nothing")


def test_linking_again_never_takes_a_running_hub(two):
    k = two.keeper("mac")
    two.step(k, "mac")
    pc = two.at("pc")
    s = yaml.safe_load((pc / "settings.local.yaml").read_text())
    (pc / "settings.local.yaml").write_text(yaml.safe_dump({**s, "phone": {"repo": "me/sync"}}))
    role.path().unlink()
    with pytest.raises(ValueError, match="The hub runs on Mac"):
        link.turn_on("PC")
    assert k.store.owner()[0]["id"] == "mac" and not role.on()
    two.hub.t += 4000                            # the Mac has been dead for over an hour
    assert link.turn_on("PC")["n"] == 2
    role.path().unlink()
    assert link.turn_on("PC")["n"] == 3          # its own note lost: it still has the hub


def test_moving_it_before_github_knows_this_hub(two, monkeypatch):
    from fastapi import HTTPException

    from trading_hub.api import twin as api
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    two.step(k, "mac")
    monkeypatch.setattr(keeper, "current", k)
    monkeypatch.setattr(k.store, "owner", lambda: (None, None))
    with pytest.raises(HTTPException) as e:
        two.at("mac")
        api.post_move()
    assert e.value.status_code == 409 and "half a minute" in e.value.detail


def test_both_reach_for_it_and_one_gets_it(two):
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    two.step(w, "pc", 200)
    who, sha = k.store.owner()
    real = w.store.set_owner

    def late(d, s):
        k.store.set_owner({**who, "n": who["n"]}, sha)        # the Mac was first
        w.store.set_owner = real
        return real(d, s)
    w.store.set_owner = late
    assert not two.step(w, "pc", 20) and not role.holding()


def test_broken_off_while_taking_over_it_is_done_again(two, monkeypatch):
    k, w = two.keeper("mac"), two.waiter("pc")
    say(two, "mac", "whole")
    two.step(k, "mac")
    two.step(w, "pc")
    two.step(w, "pc", 200)
    real = copies.put_db
    monkeypatch.setattr(copies, "put_db", lambda p: (_ for _ in ()).throw(OSError("power")))
    assert not two.step(w, "pc", 20) and not role.holding() and role.load()["taking"]
    monkeypatch.setattr(copies, "put_db", real)
    w = two.waiter("pc")        # it starts again: GitHub says the hub is here, the database isn't yet
    two.step(w, "pc")
    w.first = (w.first[0], w.first[1] - 500)
    two.step(w, "pc")
    assert two.step(w, "pc") and said(two, "pc") == "whole"


def test_a_restart_goes_on_from_the_last_copy(two):
    k = two.keeper("mac")
    two.step(k, "mac")
    n = len(two.hub.up)
    k = two.keeper("mac")
    two.step(k, "mac")
    assert k.copy and len(two.hub.up) == n
    say(two, "mac", "x")
    two.step(k, "mac")
    say(two, "mac", "y")
    two.step(k, "mac")
    say(two, "mac", "z")
    two.step(k, "mac")
    assert {a["name"].split("-")[0] for a in two.hub.assets.values()} == {"base", "extras", "pages"} and len(two.hub.assets) == 4     # this copy and the one before


def test_nothing_on_github_can_be_read_or_swapped(two):
    k = two.keeper("mac")
    two.step(k, "mac")
    everything = b"".join(a["raw"] for a in two.hub.assets.values()) + base64.b64decode(two.hub.file) + b"".join(r["body"].encode() for r in two.hub.rel.values())
    assert b"new-flex" not in everything and b"SQLite" not in everything and b"Mac" not in base64.b64decode(two.hub.file)
    names = {a["name"]: a for a in two.hub.assets.values()}
    base, extras = (next(a for n, a in names.items() if n.startswith(x)) for x in ("base", "extras"))
    base["raw"] = extras["raw"]
    w = two.waiter("pc")
    assert not two.step(w, "pc") and w.have is None and "damaged" in w.status["error"]


def test_a_public_repository_is_refused(tmp_path, monkeypatch):
    p = Pair(tmp_path, monkeypatch)
    p.hub.private = False
    p.at("mac")
    (tmp_path / "mac" / "settings.local.yaml").write_text(yaml.safe_dump({"phone": {"repo": "me/sync"}}))
    crypt.secret_set("phone_github", "tok")
    with pytest.raises(GitHubError, match="not private"):
        link.turn_on("Mac")
    assert not role.on() and role.holding() and role.may_start_staging()       # one computer, as always


def test_every_table_of_his_is_there(two):
    con = two.con("mac")
    there = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for t, skip in copies.HIS.items():
        assert t in there and set(skip) <= {r[1] for r in con.execute(f"PRAGMA table_info({t})")}, t
    con.close()


@pytest.mark.parametrize("a, b", [(b"", b"x" * 9000), (b"a" * 9000, b"a" * 4096 + b"b" * 5000), (b"a" * 20000, b"a" * 5000), (b"q" * 8192, b"q" * 8192)])
def test_pages(a, b):
    assert copies.add_pages(a, copies.pack_pages(b, copies.changed(a, b))) == b


def test_the_copy_can_only_write_where_it_belongs(tmp_path, monkeypatch):
    import io
    import tarfile
    import zlib
    monkeypatch.setenv("TRADING_HUB_ROOT", str(tmp_path))
    for bad in ("../x", "backend/x.py", "data/twin.json", "data/../launcher/x", "data/trading_hub.db"):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo(bad)
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
        with pytest.raises(ValueError, match="doesn't belong"):
            copies.put_extras(zlib.compress(buf.getvalue()))
    assert config.root() == tmp_path and not (tmp_path / "data").exists()


def test_bad_internet_on_the_road_does_not_take_the_hub_from_the_pc(two):
    """The Mac can't ask the PC whether its hub still runs, so four minutes without GitHub prove nothing."""
    off(two)
    w = two.waiter("mac")
    two.step(w, "mac")
    kp = two.keeper("pc")
    two.step(kp, "pc")
    two.step(w, "mac", 1)
    assert not two.step(w, "mac", 1500) and not two.step(w, "mac", 20)
    assert not two.step(w, "mac", 400) and two.step(w, "mac", 20)      # past half an hour, seen twice


def test_a_mac_that_starts_before_its_network_waits_a_minute(two, monkeypatch):
    k = two.keeper("mac")
    two.step(k, "mac")
    w = two.waiter("mac")
    two.hub.down = True
    assert not two.step(w, "mac")          # its own note says it has the hub, but the PC may have taken it
    w.born -= 61
    assert two.step(w, "mac")              # still no internet: a restart must not leave him without a hub


def test_the_other_computers_signs_of_life_do_not_come_along(two):
    """BUG-199: for a minute after the first real move Stage said "ready" with the Mac's heartbeat, and the launcher waited to start staging."""
    from trading_hub.staging import runner
    con = two.con("mac")
    runner.heartbeat(con, True, 17496, "client 77 on Trading PC", "Trading PC")
    assert tickets.status(con, {"staging": {"enabled": True}})["process"]["alive"]
    con.close()
    off(two)
    con = two.con("pc")
    assert not tickets.status(con, {"staging": {"enabled": True}})["process"]["alive"]
    con.close()


@pytest.mark.parametrize("restart", [False, True])
def test_a_copy_that_failed_half_way_is_followed_by_a_good_one(two, restart):
    """BUG-232, live on 31 Dec 2026: the file went up, GitHub answered 500 to the note, and every later try used the same name."""
    k = two.keeper("mac")
    two.step(k, "mac")
    say(two, "mac", "new")
    two.at("mac")
    two.hub.bad_notes = 1
    with pytest.raises(GitHubError):
        k.send()
    if restart:
        k = two.keeper("mac")
    assert two.step(k, "mac") == "keep" and k.status["error"] is None
    n, seq = k.copy["n"], k.copy["seq"]
    assert seq == 3 and k.copy["pages"] == f"pages-{n}-{seq}" and [a["name"] for a in two.hub.assets.values()].count(k.copy["pages"]) == 1
    assert f"pages-{n}-{seq - 1}" not in {a["name"] for a in two.hub.assets.values()}      # the one that no note names is gone
    w = two.waiter("pc")
    two.step(w, "pc")
    assert w.have["seq"] == seq


def test_a_failed_copy_is_said_until_one_goes_out(two):
    """BUG-232: the next look, with nothing to send, cleared the reason and the page said that the other computer wasn't behind."""
    k = two.keeper("mac")
    two.step(k, "mac")
    w = two.waiter("pc")
    two.step(w, "pc")
    two.step(k, "mac")
    assert k.view()["other"]["behind"] is False
    say(two, "mac", "new")
    two.at("mac")
    two.hub.bad_notes = 1
    k._at |= {"copy": -1e9, "beat": time.monotonic()}
    assert k.step() == "keep" and "500" in k.status["error"]
    k._at = dict.fromkeys(k._at, time.monotonic())       # a look at which nothing is due
    assert k.step() == "keep" and "500" in k.status["error"] and k.view()["other"]["behind"] is True
    two.step(k, "mac")
    assert k.status["error"] is None


def test_the_hub_may_open_more_than_256_files():
    """BUG-215: in a program of its own, so the limit of the test run stays as it is."""
    import subprocess
    import sys
    pytest.importorskip("resource")
    code = ("import resource as r; h = r.getrlimit(r.RLIMIT_NOFILE)[1]; r.setrlimit(r.RLIMIT_NOFILE, (256, h));"
            "from trading_hub.twin import serve; n = serve.more_files(); assert n == r.getrlimit(r.RLIMIT_NOFILE)[0]; assert n > 256 or n == h; assert serve.more_files() == n")
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60)


def test_his_word_runs_out(two):
    """BUG-221: "the other one is off" had no end. What was true one evening still sent orders weeks later."""
    k = two.keeper("mac")
    two.step(k, "mac")
    for key in ("here", "forced"):
        ages(4000, here=0, forced=0)
        assert not role.may_send()
        role.save(**{key: time.time() - role.WORD_S + 60})
        assert role.may_send()
        role.save(**{key: time.time() - role.WORD_S - 1})
        assert not role.may_send()
        role.save(**{key: True})                    # as it was written before 31 Dec 2026
        assert not role.may_send()
    role.save(forced=0, here=time.time())
    who, sha = k.store.owner()
    k.store.set_owner({"id": "pc", "name": "PC", "n": who["n"] + 1}, sha)
    k.beat()                                        # GitHub names the other one: his word is over at once
    assert not role.load()["here"] and not role.may_send()


def forced_pc(two):
    """The PC started without GitHub on his word, and went off before GitHub ever answered."""
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    two.hub.down = True
    w.anyway.set()
    assert two.step(w, "pc") and role.word(role.load())
    two.hub.down = False
    old = time.time() - 14 * 86_400
    role.save(forced=old, alive=old)
    return k


def test_a_word_of_weeks_ago_does_not_take_the_hub_back(two):
    k = forced_pc(two)
    two.step(k, "mac")                              # the Mac has run the hub all along
    w = two.waiter("pc")
    assert not two.step(w, "pc", 20) and not role.holding() and not role.load()["forced"]
    assert two.step(k, "mac") == "keep"


def test_a_word_of_weeks_ago_still_counts_when_nobody_else_ran_the_hub(two, monkeypatch):
    """The other one was off the whole time: what is here is the newest there is."""
    forced_pc(two)
    two.hub.t += 14 * 86_400
    monkeypatch.setattr(two.hub, "t", two.hub.t)
    w = two.waiter("pc")
    assert two.step(w, "pc") and role.holding()
    kp = two.keeper("pc")
    assert two.step(kp, "pc") == "keep" and not role.load()["forced"] and kp.store.owner()[0]["id"] == "pc"


def test_offline_an_old_word_starts_nothing(two):
    forced_pc(two)
    two.hub.down = True
    w = two.waiter("pc")
    w.born -= 3600
    assert not two.step(w, "pc")


def test_a_running_hub_gives_way_when_the_other_one_is_on_after_all(two):
    k = forced_pc(two)
    two.step(k, "mac")
    kp = two.keeper("pc")
    role.save(alive=time.time())
    assert two.step(kp, "pc") == "keep" and not role.may_send()          # the same number: asked once more
    assert two.step(kp, "pc") == "lost" and not role.holding() and not role.load()["forced"]


def test_a_copy_that_went_bad_here_is_found_before_the_hub_is_taken(two):
    """BUG-225: GitHub named this computer first, and only then was the copy looked at."""
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    (w.dir / "standby.extras").write_bytes(b"rot")
    for _ in range(3):
        two.step(w, "pc", 200)
    assert w.store.owner()[0]["id"] == "mac" or role.holding()
    seen = []
    real = w.store.set_owner
    w.store.set_owner = lambda *a: (seen.append((w.dir / "standby.extras").read_bytes() != b"rot"), real(*a))[1]
    for _ in range(3):
        if not role.holding():
            two.step(w, "pc", 200)
    assert role.holding() and all(seen)


@pytest.mark.parametrize("off", [5, 100, 300])
def test_a_quick_restart_with_an_old_word_starts_nothing_beside_a_running_hub(two, off):
    """BUG-228: right after a restart "has the other one run since I was last on?" asked about no time at all, and the answer was always no."""
    k = forced_pc(two)
    two.step(k, "mac")                              # the Mac runs the hub now
    two.at("pc")
    role.save(alive=time.time() - off)
    w = two.waiter("pc")
    assert not two.step(w, "pc", 10) and not role.holding() and two.step(k, "mac") == "keep"


def test_send_from_here_does_not_bring_an_old_start_here_back(two):
    """BUG-228: a fresh press on "send from here" made an old "start it here anyway" count again, which took the hub from the running one."""
    k = forced_pc(two)
    kp = two.keeper("pc")
    role.save(alive=time.time(), here=time.time())
    assert role.may_send() and not role.may_claim(role.load())
    two.step(k, "mac")
    two.at("pc")
    kp.beat()                                       # GitHub answers, and names the Mac: nothing more goes out on that press
    assert not role.may_send() and not role.load()["here"]
    role.save(here=time.time())
    two.step(kp, "pc")
    assert two.step(kp, "pc") == "lost" and kp.store.owner()[0]["id"] == "mac"
    role.save(holding=True, checked=False, forced=1, here=time.time(), alive=time.time())
    assert not two.step(two.waiter("pc"), "pc", 10) and not role.holding()


def test_a_copy_that_can_not_be_put_in_place_is_refused_when_it_comes_in(two):
    """BUG-230: only whether the bytes could be read was asked, and the settings were first opened after the hub was taken."""
    import io
    import tarfile
    import zlib as Z

    def packed(name, raw):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo(name)
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
        return Z.compress(buf.getvalue())
    copies.check_extras(packed("settings.local.yaml", b"app: {port: 1}"))
    copies.check_extras(packed("data/one.txt", b"x"))
    for name, raw in (("settings.local.yaml", b"a: [1"), ("settings.local.yaml", b"- a"), ("secrets.json", b"{"), ("../out.txt", b"x"), ("data/twin.json", b"{}")):
        with pytest.raises(ValueError):
            copies.check_extras(packed(name, raw))


@pytest.mark.parametrize("down", [False, True])
def test_a_database_that_is_not_the_one_that_came_in_is_not_started(two, down):
    """BUG-230: a changed file can still be a whole database. Also when he starts it here without GitHub."""
    k, w = two.keeper("mac"), two.waiter("pc")
    two.step(k, "mac")
    two.step(w, "pc")
    with closing(sqlite3.connect(w.dir / "standby.db")) as con:
        con.execute("CREATE TABLE odd (a)")
        con.commit()
    two.hub.down = down
    w.anyway.set()
    assert not two.step(w, "pc") and not role.holding() and w.have is None and "fetched again" in w.status["error"]
    two.hub.down = False
    assert w.store.owner()[0]["id"] == "mac"
    two.step(w, "pc")
    assert w.have
