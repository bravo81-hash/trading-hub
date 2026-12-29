"""BUG-158: two readers of one contract share a stream, and the first to finish must not end it for the other."""
import asyncio
from types import SimpleNamespace as NS

import pytest

from trading_hub.core.lines import Lines


@pytest.fixture
def ib(monkeypatch):
    """The real ib_async, with nothing sent to TWS."""
    ibs = pytest.importorskip("ib_async")
    ib = ibs.IB()
    ib.sent = []
    monkeypatch.setattr(ib.client, "getReqId", iter(range(1, 99)).__next__)
    monkeypatch.setattr(ib.client, "reqMktData", lambda rid, c, *a: ib.sent.append(("ask", c.conId)))
    monkeypatch.setattr(ib.client, "cancelMktData", lambda rid: ib.sent.append("stop"))
    return ib


def spx(con_id=416904):
    from ib_async import Contract
    return Contract(secType="IND", conId=con_id, symbol="SPX", exchange="CBOE", currency="USD")


def live(ib, c):
    return ib.wrapper.subscriptions.find_market_data_for_contract(c, "mktData") is not None


def test_the_first_to_finish_leaves_the_stream_to_the_second(ib):
    async def read(hold, then):
        with Lines(ib) as lines:
            t = lines.stream(spx())            # a contract object of its own, as the chain reader and the risk step have
            await hold.wait()
            then.append(live(ib, spx()))
            return t

    async def both():
        a, b, seen = asyncio.Event(), asyncio.Event(), []
        one, two = asyncio.create_task(read(a, seen)), asyncio.create_task(read(b, seen))
        await asyncio.sleep(0)
        a.set()
        first = await one
        assert live(ib, spx()) and ib.sent == [("ask", 416904)]
        b.set()
        assert await two is first and seen == [True, True]
    asyncio.run(both())
    assert not live(ib, spx()) and ib.sent == [("ask", 416904), "stop"] and ib._hub_readers == {}


def test_a_snapshot_keeps_the_stream_it_was_handed_and_never_cancels_its_own(ib):
    with Lines(ib) as a:
        t = a.stream(spx())
        b = Lines(ib)
        assert b.snapshot(spx()) is t
    assert live(ib, spx())                     # the stream's owner has left, the snapshot still reads it
    with b:
        pass
    assert not live(ib, spx()) and ib.sent.count("stop") == 1
    with Lines(ib) as lines:
        assert lines.snapshot(spx()) is not t
    assert ib.sent.count("stop") == 1


def test_a_failed_read_leaves_nothing_open(ib):
    with pytest.raises(ValueError), Lines(ib) as lines:
        lines.stream(spx(1))
        lines.stream(spx(2))
        raise ValueError
    assert ib.sent.count("stop") == 2 and ib._hub_readers == {}


def test_a_stop_that_fails_loses_no_price_and_stops_the_rest():
    """The connection drops as a read ends: the prices are in already, and an error of the read itself is the one to show."""
    tried = []

    def gone(c):
        tried.append(c.conId)
        raise ConnectionError("gone")
    fake = NS(reqMktData=lambda *a, **k: NS(last=5.0), cancelMktData=gone)

    def read(then):
        with Lines(fake) as lines:
            got = [lines.stream(NS(conId=i)).last for i in (1, 2)]
            return then(got)
    assert read(sum) == 10.0 and tried == [1, 2] and fake._hub_readers == {}
    with pytest.raises(KeyError):
        read(lambda got: {}["body"])
    assert tried == [1, 2, 1, 2] and fake._hub_readers == {}


def test_every_price_request_goes_through_lines():
    from pathlib import Path

    import trading_hub
    root = Path(trading_hub.__file__).parent
    direct = [p.relative_to(root).as_posix() for p in root.rglob("*.py") if ".reqMktData(" in (s := p.read_text(encoding="utf-8")) or ".cancelMktData(" in s]
    assert direct == ["core/lines.py"]
