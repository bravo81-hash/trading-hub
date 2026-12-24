"""TWS on two computers with one IBKR login (24 Dec 2026): which one the hub reads, and that staging follows it."""
import asyncio
from types import SimpleNamespace

import pytest

from trading_hub import tickets
from trading_hub.core import clock, db, security, tws
from trading_hub.staging import runner

TWO = {"tws": {"read_client_id": 50, "staging_client_id": 77, "connect_timeout_s": 1,
               "places": [{"name": "Trading PC", "host": "pc", "port": 17496, "mode": "live"}, {"name": "Mac", "host": "127.0.0.1", "port": 7496}]}}


class Event:
    def __init__(self):
        self.fns = []

    def __iadd__(self, f):
        self.fns.append(f)
        return self

    def emit(self, *a):
        for f in list(self.fns):
            f(*a)


class World:
    """Two TWS programs: which are open, and which one holds the login."""

    def __init__(self, open_=(), login=None):
        self.open, self.login, self.made = set(open_), login, []

    def ib(self):
        x = FakeIB(self)
        self.made.append(x)
        return x


class FakeIB:
    def __init__(self, world):
        self.w, self.host, self.ids = world, None, []
        self.errorEvent, self.disconnectedEvent = Event(), Event()

    async def connectAsync(self, host, port, clientId, timeout=0, readonly=False):
        assert not self.host, "already connected"
        if host not in self.w.open:
            raise ConnectionRefusedError
        assert readonly
        self.host = host
        self.ids.append(clientId)

    def isConnected(self):
        return self.host is not None

    def disconnect(self):
        if self.host:
            self.host = None
            self.disconnectedEvent.emit()

    def managedAccounts(self):
        return ["U1"]

    def reqMarketDataType(self, n):
        pass

    async def reqHistoricalDataAsync(self, *a, **k):
        if self.w.login != self.host:
            self.errorEvent.emit(3, 162, "Historical Market Data Service error message:Trading TWS session is connected from a different IP address")
            return []
        return ["bar"]


@pytest.fixture
def make(monkeypatch):
    monkeypatch.setattr(tws, "SETTLE_S", 0)

    async def reach(p, timeout=0):
        return p.host in make.world.open
    monkeypatch.setattr(tws, "reach", reach)
    pytest.importorskip("ib_async")

    def build(world, **kw):
        make.world = world
        return tws.TwsService(TWO, ib_factory=world.ib, **kw)
    make = SimpleNamespace(build=build, world=None)
    return make


def test_places_from_settings():
    assert [p.name for p in tws.places(TWO)] == ["Trading PC", "Mac"] and tws.places(TWO)[1].mode == "live"
    assert tws.places({"tws": {"port": 7497}}) == [tws.Place("TWS", "127.0.0.1", 7497, "paper")]
    for bad in ([{"name": "A", "port": 7497, "mode": "live"}], [{"name": "A", "port": 1}, {"name": "A", "port": 2}], [{"port": 1, "mode": "real"}]):
        with pytest.raises(ValueError):
            tws.places({"tws": {"places": bad}})


def test_the_first_place_that_holds_the_login_wins(make):
    async def go():
        for open_, login, on in (({"pc", "127.0.0.1"}, "pc", "Trading PC"), ({"pc", "127.0.0.1"}, "127.0.0.1", "Mac"), ({"127.0.0.1"}, "127.0.0.1", "Mac")):
            s = make.build(World(open_, login))
            assert await s._find() and s.status.connected and s.status.place == on and s.status.mode == "live"
            real = [x for x in make.world.made if x.isConnected()]
            assert len(real) == 1 and real[0].ids == [50]        # every look was closed again
            assert all(x.ids in ([51], [50], []) for x in make.world.made)
        s = make.build(World())
        assert not await s._find() and "Trading PC or Mac" in s.status.last_error
        s = make.build(World({"127.0.0.1"}, None))       # open, but nobody is logged in: say so, never "live"
        assert await s._find() and not s.status.connected and "isn't logged in" in s.status.last_error
    asyncio.run(go())


def test_it_moves_when_he_logs_in_on_the_pc_and_back(make):
    async def go():
        told = []
        w = World({"127.0.0.1"}, "127.0.0.1")
        s = make.build(w, on_place=lambda p: told.append(p and p.name))
        await s._find()
        s._tell()
        ib = s.ib
        w.open.add("pc")          # TWS open on the PC, login still on the Mac
        await s._better()
        assert s.status.place == "Mac"
        w.login = "pc"
        await s._better()
        assert s.status.place == "Mac"      # it looked a moment ago: left alone for a while
        s._leave.clear()
        await s._better()
        s._tell()
        assert s.status.place == "Trading PC" and s.ib is ib and s.status.connected
        w.login = "127.0.0.1"               # he logs in on the Mac again while the PC's TWS stays open
        ib.errorEvent.emit(-1, 1100, "lost")
        s._leave.clear()
        await s._better()
        assert s.status.place == "Trading PC" and not s.status.connected     # not for a hiccup
        s._away_since -= tws.AWAY_S
        await s._better()
        s._tell()
        assert s.status.place == "Mac" and s.status.connected and [t for t in told if t] == ["Mac", "Trading PC", "Mac"]
    asyncio.run(go())


def test_the_first_try_after_a_move_works_on_a_real_socket():
    """BUG-87, seen on his Mac 24 Dec: the end of the old connection was taken for a refusal by the next TWS."""
    ib_async = pytest.importorskip("ib_async")

    async def tws_program(r, w):
        def say(body):
            w.write(len(body).to_bytes(4, "big") + body)
        try:
            await r.readexactly(4)
            await r.readexactly(int.from_bytes(await r.readexactly(4), "big"))
            say(b"226\x0020261224 22:18:16 AEDT\0")
            await r.readexactly(int.from_bytes(await r.readexactly(4), "big"))
            say((209).to_bytes(4, "big") + b"\x08\x01")          # next order id 1, as protobuf
            say((215).to_bytes(4, "big") + b"\x0a\x03DU1")       # the accounts
            await r.read()
        except asyncio.IncompleteReadError:
            pass
        finally:
            w.close()

    async def go():
        servers = [await asyncio.start_server(tws_program, "127.0.0.1", 0) for _ in range(2)]
        a, b = (s.sockets[0].getsockname()[1] for s in servers)
        ib = ib_async.IB()
        await ib.client.connectAsync("127.0.0.1", a, 150, 5)
        ib.disconnect()
        with pytest.raises(Exception, match="handshake"):        # why let_go is there; when ib_async mends it, this line goes
            await ib.client.connectAsync("127.0.0.1", b, 150, 5)
        await tws.let_go(ib)
        for port in (a, b, a):
            await ib.client.connectAsync("127.0.0.1", port, 150, 5)
            assert ib.client.isReady()
            await tws.let_go(ib)
        for s in servers:
            s.close()
    asyncio.run(go())


def test_a_taken_login_is_noticed_without_a_lost_connection(make):
    async def go():
        w = World({"pc", "127.0.0.1"}, "pc")
        s = make.build(w)
        await s._find()
        s.ib.errorEvent.emit(5, 10197, "No market data during competing live session")
        s._away_since -= tws.AWAY_S
        await s._better()            # the proof still works: it was nothing
        assert s.status.connected and s.status.place == "Trading PC" and s._away_since is None
        w.login = "127.0.0.1"
        s.ib.errorEvent.emit(5, 10197, "No market data during competing live session")
        s._away_since -= tws.AWAY_S
        await s._better()
        assert s.status.place == "Mac"
    asyncio.run(go())


def test_staging_hears_at_once_that_the_login_is_gone(make):
    """BUG-108: the hub's last word stood for up to two minutes after a lost login, a dropped connection or a failed search."""
    async def go():
        told = []
        w = World({"pc", "127.0.0.1"}, "pc")
        s = make.build(w, on_place=lambda p: told.append(p and p.name))
        for lose in (lambda: s.ib.errorEvent.emit(-1, 1100, "lost"), lambda: s.ib.disconnect(),
                     lambda: s.ib.errorEvent.emit(5, 10197, "No market data during competing live session")):
            s._away_since = None
            assert await s._find()
            s._tell()
            assert told[-1] == "Trading PC"
            lose()
            assert told[-1] is None
            s._leave.clear()
            if s.ib.isConnected():
                s.ib.disconnect()
        s._tell()
        w.open.clear()
        assert not await s._find() and told[-1] is None
    asyncio.run(go())


def test_only_a_login_with_his_accounts_counts(make):
    async def go():
        w = World({"pc"}, "pc")
        for accounts, ok in (({"MGN": "U1"}, True), ({"MGN": "U2"}, False), ({"MGN": "U0000000"}, True)):
            s = make.build(w)
            s._accounts = tws.TwsService({**TWO, "accounts": accounts}, ib_factory=w.ib)._accounts
            assert await s._find() and s.status.connected is ok
            s.ib.errorEvent.emit(-1, 2104, "Market data farm connection is OK")      # must not turn a stranger's login into his
            await asyncio.sleep(0.01)
            assert s.status.connected is ok
            s._away_since = (s._away_since or 0) - tws.AWAY_S
            await s._better()
            assert s.status.connected is ok
    asyncio.run(go())


def test_a_farm_that_says_ok_is_not_a_login(make):
    async def go():
        w = World({"pc"}, "pc")
        s = make.build(w)
        await s._find()
        s.ib.errorEvent.emit(-1, 1100, "lost")
        w.login = "127.0.0.1"
        s.ib.errorEvent.emit(-1, 2104, "Market data farm connection is OK")
        await asyncio.sleep(0.01)
        assert not s.status.connected
        w.login = "pc"
        s.ib.errorEvent.emit(-1, 1102, "restored")
        s.ib.errorEvent.emit(-1, 2106, "HMDS data farm connection is OK")
        await asyncio.sleep(0.01)
        assert s.status.connected and s._away_since is None
    asyncio.run(go())


def test_staging_is_told_before_the_hub_leaves(make):
    async def go():
        told = []
        w = World({"pc", "127.0.0.1"}, "127.0.0.1")
        s = make.build(w, on_place=lambda p: told.append(p and p.name))
        await s._find()
        s._tell()
        w.login = "pc"
        s._leave.clear()
        real, seen = s.connect_once, []

        async def connect_once():
            seen.append(told[-1])
            return await real()
        s.connect_once = connect_once
        await s._better()
        assert seen == [None] and s.status.place == "Trading PC"
    asyncio.run(go())


def test_the_login_leaving_during_a_move_is_noticed(make):
    async def go():
        w = World({"pc"}, "pc")
        s = make.build(w)
        real = s._move

        async def move(p):
            ok = await real(p)
            w.login = "127.0.0.1"
            return ok
        s._move = move
        assert await s._find() and not s.status.connected and s._away_since is not None
    asyncio.run(go())


def test_a_deaf_connection_is_hung_up_and_made_again(make):
    w = World(open_={"127.0.0.1"}, login="127.0.0.1")
    s = make.build(w)
    s.places = s.places[1:]
    s._use(s.places[0])

    async def go():
        assert await s.connect_once()
        await s.renew()
        assert not s.status.connected and s.status.last_error
        assert await s.connect_once() and s.status.connected and s.status.last_error is None

    asyncio.run(go())


def test_where_is_only_as_good_as_it_is_fresh():
    con = db.open_db(":memory:")
    assert tws.where(con, TWO) is None
    tws.note_where(con, tws.places(TWO)[1])
    assert tws.where(con, TWO).name == "Mac"
    tws.note_where(con, tws.places(TWO)[1], clock.now_et() - __import__("datetime").timedelta(seconds=50))
    assert tws.where(con, TWO) is None
    tws.note_where(con, None)
    assert tws.where(con, TWO) is None


def test_staging_follows_the_hub(monkeypatch):
    con, on = db.open_db(":memory:"), {**TWO, "staging": {"enabled": True}}
    pc, mac = tws.places(TWO)
    log = []

    class IB:
        up = False

        def isConnected(self):
            return self.up

        async def connectAsync(self, host, port, clientId, timeout):
            self.up = True
            log.append((host, port, clientId))

        def disconnect(self):
            self.up = False
            log.append("off")

    says = [None, mac, None, pc, pc]     # silent, on the Mac, restarting, moved to the PC

    async def tick(ib, con_, s, port, reload, mode, sure):
        if sure():
            log.append(("tick", port, mode))

    async def no_wait(_):
        log.append(tickets.status(con, on)["place"])
        if says:
            tws.note_where(con, says.pop(0))
    monkeypatch.setattr(runner, "tick", tick)
    monkeypatch.setattr(runner, "follow", lambda *a: None)
    monkeypatch.setattr(runner.asyncio, "sleep", no_wait)
    asyncio.run(runner.run(on, con, IB, max_loops=5))
    # the third pass: the hub has no TWS with the login, so staging stays connected and places nothing
    assert log == [None, None, ("127.0.0.1", 7496, 77), ("tick", 7496, "live"), "Mac", "Mac",
                   "off", ("pc", 17496, 77), ("tick", 17496, "live"), "Trading PC"]
    st = tickets.status(con, on)
    assert st["mode"] == "live" and st["place"] == "Trading PC" and not st["port_mismatch"]
    tws.note_where(con, mac)
    assert tickets.status(con, on)["port_mismatch"]


def test_the_second_ticket_waits_when_the_login_leaves_after_the_first(monkeypatch):
    con, on = db.open_db(":memory:"), {**TWO, "staging": {"enabled": True}}
    for _ in range(2):
        con.execute("INSERT INTO stage_tickets (created, source, status, account, symbol, name, quantity, combos) VALUES (?,?,?,?,?,?,?,?)",
                    (clock.now_et().isoformat(), "stocks", "confirmed", "MGN", "SPY", "t", 1, "[]"))
    con.commit()
    here, sent = [True], []

    async def stage(ib, t, *a):
        sent.append(t["id"])
        here[0] = False
        return {"status": "staged", "messages": []}
    monkeypatch.setattr(runner, "stage_ticket", stage)
    monkeypatch.setattr(tickets, "expire", lambda *a: None)
    asyncio.run(runner.tick(None, con, on, sure=lambda: here[0]))
    assert len(sent) == 1
    assert [r["status"] for r in con.execute("SELECT status FROM stage_tickets ORDER BY id")] == ["staged", "confirmed"]


def test_a_paper_account_behind_a_live_place_is_refused():
    assert runner.wrong_login("DU1", 17496, "live") and runner.wrong_login("U1", 17496, "live") is None


# --- the private link ---------------------------------------------------------
@pytest.fixture
def link():
    security.allow_private({"app": {"private_names": ["Mac.tail1.ts.net"], "private_users": ["Me@example.com"]}})
    yield
    security.allow_private({})


def ask(headers, method="POST"):
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from trading_hub import app as hub
    a = FastAPI()
    a.middleware("http")(hub.localhost_only)
    a.get("/r")(lambda: 1)
    a.post("/w", dependencies=[Depends(security.require_token)])(lambda: 1)
    c = TestClient(a, base_url="http://localhost")
    return (c.get("/r", headers=headers) if method == "GET" else c.post("/w", headers={"x-hub-token": security.TOKEN, **headers})).status_code


NAME, ME = {"host": "mac.tail1.ts.net"}, {"tailscale-user-login": "me@example.com"}


def test_the_private_link_needs_his_login(link):
    assert ask({**NAME, **ME}, "GET") == 200 and ask({**NAME, **ME, "origin": "https://mac.tail1.ts.net"}) == 200
    assert ask(NAME, "GET") == 403 and ask({**NAME, "tailscale-user-login": "other@example.com"}, "GET") == 403
    for spoof in ({"x-forwarded-for": "100.1.2.3"}, {"x-forwarded-host": "127.0.0.1"}, {"tailscale-user-login": "other@example.com"}, {"tailscale-funnel-request": "?1"}):
        assert ask({"host": "127.0.0.1:8800", **spoof}, "GET") == 403 and ask({"host": "localhost", **spoof}) == 403      # serve passes the Host on as written
    assert ask({"host": "evil.example", **ME}, "GET") == 403 and ask({"host": "x.mac.tail1.ts.net", **ME}, "GET") == 403
    assert ask({**NAME, **ME, "origin": "https://evil.example"}) == 403 and ask({**NAME, **ME, "origin": "http://mac.tail1.ts.net"}) == 403
    assert ask({**NAME, **ME, "origin": "http://localhost"}) == 403 and ask({"origin": "https://mac.tail1.ts.net"}) == 403
    assert ask({"host": "localhost:8800", "origin": "http://localhost:8800"}) == 200
    assert ask({**ME, "host": "mac.tail1.ts.net:443", "origin": "https://mac.tail1.ts.net"}) == 200
    assert ask({**ME, "host": "mac.tail1.ts.net:8443", "origin": "https://mac.tail1.ts.net"}) == 403


def test_the_page_itself_is_behind_the_host_check_too(link, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from trading_hub import app as hub
    (tmp_path / "index.html").write_text("<div id=root>")
    monkeypatch.setattr(hub, "DIST", tmp_path)
    c = TestClient(hub.app, base_url="http://localhost")       # no `with`: the hub's own start is not run
    assert c.get("/").status_code == 200 and c.get("/", headers={**NAME, **ME}).status_code == 200
    assert c.get("/", headers={"host": "evil.example"}).status_code == 403 and c.get("/", headers=NAME).status_code == 403


def test_without_settings_only_localhost_is_answered():
    assert ask({**NAME, **ME}, "GET") == 403 and ask({"host": "127.0.0.1:8800"}, "GET") == 200
    with pytest.raises(ValueError):
        security.allow_private({"app": {"private_names": ["hub.example.com"], "private_users": ["me"]}})
    with pytest.raises(ValueError):
        security.allow_private({"app": {"private_names": ["mac.tail1.ts.net"]}})
    security.allow_private({})
