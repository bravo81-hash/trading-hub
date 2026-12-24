"""Phone alerts (N16): the sealed message, who may be written to, and when an alert is sent, held back or dropped."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient

from trading_hub.api import manage, plan
from trading_hub.app import app
from trading_hub.core import clock, security
from trading_hub.phone import alerts, crypt, push, service

ET, MEL = clock.ET, clock.MELBOURNE
client, H = TestClient(app, base_url="http://localhost:8800"), {"X-Hub-Token": security.TOKEN}
END = "https://fcm.googleapis.com/fcm/send/abc"
PHONE = ec.generate_private_key(ec.SECP256R1())
AUTH = b"0123456789abcdef"
SUB = {"endpoint": END, "keys": {"p256dh": push.b64(push._raw(PHONE.public_key())), "auth": push.b64(AUTH)}}


@pytest.fixture(autouse=True)
def clean_slate(monkeypatch):
    box = {}
    monkeypatch.setattr(crypt, "secret_get", lambda n: box.get(n))
    monkeypatch.setattr(crypt, "secret_set", lambda n, v: box.__setitem__(n, v) or "file")
    st = service._db()
    for t in ("phone_push", "phone_alert_cfg", "phone_alerts"):
        st.con.execute(f"DELETE FROM {t}")
    st.con.commit()
    alerts._SEEN["stamp"] = None


# ------------------------------------------------------------------ the message
def test_the_sealed_message_is_the_one_in_the_standard():
    """RFC 8291, appendix A: the same keys and salt must give the same bytes."""
    once = push._private(push.unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"))
    got = push.seal(b"When I grow up, I want to be a watermelon", "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                    "BTBZMqHH6r4Tts7J_aSIgg", once=once, salt=push.unb64("DGv6ra1nlYgDCS1FRnbzlw"))
    assert push.b64(got) == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_"
                             "yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def opened(body: bytes) -> dict:
    """What the phone's browser does with it."""
    salt, mine = body[:16], body[21:86]
    shared = PHONE.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), mine))
    ikm = push._hkdf(AUTH, shared, b"WebPush: info\0" + push._raw(PHONE.public_key()) + mine, 32)
    text = AESGCM(push._hkdf(salt, ikm, b"Content-Encoding: aes128gcm\0", 16)).decrypt(push._hkdf(salt, ikm, b"Content-Encoding: nonce\0", 12), body[86:], None)
    return json.loads(text.rstrip(b"\x02"))


class Reply:
    def __init__(self, code): self.status_code = code


def test_it_is_signed_with_the_hubs_own_key_and_only_the_phone_reads_it():
    seen = {}
    push.send(push.clean(SUB), {"title": "PANW: roll"}, "https://example.com/app", post=lambda url, **k: seen.update(url=url, **k) or Reply(201))
    assert seen["url"] == END and seen["allow_redirects"] is False and b"PANW" not in seen["data"] and opened(seen["data"]) == {"title": "PANW: roll"}
    t, k = seen["headers"]["Authorization"].removeprefix("vapid t=").split(", k=")
    assert k == push.public_key()                                   # the key the phone was given
    head, claims, sig = t.split(".")
    c, raw = json.loads(push.unb64(claims)), push.unb64(sig)
    assert c["aud"] == "https://fcm.googleapis.com" and c["sub"] == "https://example.com/app"
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.unb64(k)).verify(
        encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    with pytest.raises(push.Gone):
        push.send(push.clean(SUB), {}, "https://x", post=lambda *a, **k: Reply(410))
    with pytest.raises(RuntimeError):
        push.send(push.clean(SUB), {}, "https://x", post=lambda *a, **k: Reply(500))


@pytest.mark.parametrize("end", ["http://fcm.googleapis.com/x", "https://evil.example/x", "https://fcm.googleapis.com.evil.example/x", "https://127.0.0.1/x", "https://fcm.googleapis.com:8800/x", "https://a@fcm.googleapis.com/x", ""])
def test_the_hub_posts_only_to_a_browsers_own_mailbox(end):
    with pytest.raises(ValueError):
        push.clean({**SUB, "endpoint": end})


# ------------------------------------------------------------------ his choices
def note(cfg=None, sub=SUB, at="2026-12-24T05:00:00Z"):
    return {"id": "n", "kind": "alerts", "text": json.dumps({"cfg": cfg, "sub": sub}), "created": at}


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(push, "send", lambda sub, msg, contact, post=None: out.append(msg))
    return out


def test_the_phone_turns_them_on_and_an_older_message_never_undoes_a_newer_choice(sent):
    assert alerts.cfg()["on"] is False                               # nothing is sent before he asks
    assert service.store_note(note({"on": True, "from": "07:00", "to": "21:30", "stop": False}))
    c = alerts.cfg()
    assert c["on"] and (c["from"], c["to"]) == ("07:00", "21:30") and c["target"] and not c["stop"]
    assert len(alerts.phones()) == 1 and "07:00" in sent[0]["body"] and service.inbox() == []      # no note to read on Today
    service.store_note(note({"on": False}, at="2026-12-23T05:00:00Z"))
    assert alerts.cfg()["on"] and len(sent) == 1
    service.store_note(note({"on": False}, at="2026-12-24T06:00:00Z"))
    assert not alerts.cfg()["on"]
    for bad in ({"on": True, "from": "25:00"},):
        assert not service.store_note(note(bad, at="2026-12-24T07:00:00Z"))
    assert not service.store_note({"id": "n", "kind": "alerts", "text": "no json", "created": "2026-12-24T07:00:00Z"})
    service.rotate_key()                                             # a lost phone goes quiet
    assert alerts.phones() == []


def test_hours_are_melbourne_time_and_may_run_over_midnight():
    at = lambda h, m=0: datetime(2026, 12, 2, h, m, tzinfo=MEL).astimezone(ET)  # noqa: E731
    day, night, always = {"from": "06:00", "to": "22:00"}, {"from": "22:00", "to": "08:00"}, {"from": "00:00", "to": "00:00"}
    assert alerts.in_hours(day, at(6)) and not alerts.in_hours(day, at(5, 59)) and not alerts.in_hours(day, at(22))
    assert alerts.in_hours(night, at(2)) and not alerts.in_hours(night, at(12)) and alerts.in_hours(always, at(3))


# ------------------------------------------------------------------ when one goes out
def trade(i="MGN#1", pnl=104.0, **states):
    kinds = {"target": "target", "stop": "stop", "time": "time", "macro": "macro"}
    return {"id": i, "name": f"trade {i[-1]}", "pnl": pnl, "plan": {"rules": [{"id": k, "kind": kinds[k], "state": s, "now": f"{k} text", "title": k} for k, s in states.items()]}}


@pytest.fixture
def book(monkeypatch, sent):
    box = {"trades": [], "as_of": None, "demo": False}
    monkeypatch.setattr(manage, "_data", lambda st: {"as_of": box["as_of"], "demo": box["demo"], "trades": box["trades"]})
    monkeypatch.setattr(plan, "get_all", lambda: {"trades": box["trades"]})
    service.store_note(note({"on": True, "from": "06:00", "to": "22:00"}))
    sent.clear()

    def round_(now, *trades, age=1):
        box.update(trades=list(trades), as_of=(now - timedelta(minutes=age)).isoformat())
        n = len(sent)
        alerts.check(now)
        return sent[n:]
    round_.box = box
    return round_


LIVE = datetime(2026, 12, 1, 15, 5, tzinfo=ET)          # 7:05 AM on the 2nd in Melbourne
NIGHT = datetime(2026, 12, 1, 11, 0, tzinfo=ET)         # 3 AM there


def test_told_once_and_again_only_on_a_later_day_after_it_stopped_being_true(book):
    assert book(LIVE, trade(target="soon")) == []
    m = book(LIVE + timedelta(minutes=5), trade(target="fired"))
    assert m == [{"title": "trade 1: take profit", "body": "+$104 now. target text", "tag": "hub-MGN#1-target", "trade": "MGN#1"}]
    assert book(LIVE + timedelta(minutes=10), trade(target="fired")) == []
    assert book(LIVE + timedelta(minutes=15), trade(target="soon")) == [] and book(LIVE + timedelta(minutes=20), trade(target="fired")) == []     # to and fro on one day
    nxt = LIVE + timedelta(days=1)
    assert book(nxt, trade(target="ok")) == [] and len(book(nxt + timedelta(minutes=5), trade(target="fired"))) == 1


def test_at_night_it_waits_and_goes_out_in_the_morning_only_if_still_true(book):
    assert book(NIGHT, trade("MGN#1", target="fired"), trade("MGN#2", -300.0, stop="fired", time="fired")) == []
    assert len(alerts.waiting()) == 3 and "waiting for 06:00" in alerts.status["why"]
    got = book(LIVE, trade("MGN#1", target="ok"), trade("MGN#2", -350.0, stop="fired", time="fired"))
    assert len(got) == 1 and got[0]["trade"] == "MGN#2" and "stop reached" in got[0]["body"] and "−$350" in got[0]["body"]      # the figures of the morning
    assert alerts.waiting() == [] and [a["sent"] is not None for a in alerts.recent() if a["trade"] == "MGN#1"] == [False]


def test_many_at_once_are_one_message_with_the_stops_first(book):
    got = book(LIVE, *[trade(f"MGN#{i}", target="fired") for i in range(1, 6)], trade("MGN#9", stop="fired"))
    assert len(got) == 1 and got[0]["title"] == "6 trades need you" and got[0]["body"].startswith("trade 9: stop reached") and got[0]["body"].endswith("and 2 more")


def test_nothing_is_judged_on_old_prices_missing_prices_or_the_demo_book(book):
    assert book(LIVE, trade(stop="fired"), age=40) == [] and "too old" in alerts.status["why"]
    book.box["demo"] = True
    assert book(LIVE, trade(stop="fired")) == [] and "demo" in alerts.status["why"]
    book.box["demo"] = False
    assert len(book(LIVE, trade(stop="fired"))) == 1
    assert book(LIVE + timedelta(minutes=5), trade(pnl=None, stop="missing")) == [] and alerts.recent()[0]["cleared"] is None      # a gap in the prices ends nothing
    assert book(LIVE + timedelta(minutes=9), trade(macro="fired")) == []                                                       # not something to act on


def test_only_what_he_asked_for_and_one_that_failed_is_tried_again(book, monkeypatch):
    alerts.save({"target": False})
    assert book(LIVE, trade(target="fired")) == []
    alerts.save({"target": True})
    ok = push.send
    monkeypatch.setattr(push, "send", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("the push service answered 503")))
    assert book(LIVE, trade(target="fired")) == [] and "503" in alerts.phones()[0]["last_error"]
    monkeypatch.setattr(push, "send", ok)
    assert len(book(LIVE, trade(target="fired"))) == 1
    monkeypatch.setattr(push, "send", lambda *a, **k: (_ for _ in ()).throw(push.Gone()))
    book(LIVE + timedelta(minutes=5), trade(target="fired", stop="fired"))
    assert alerts.phones() == []


def test_the_pc_page_and_the_copy_never_show_the_phones_address(book):
    assert client.post("/api/phone/alerts", json={"from": "9am"}, headers=H).status_code == 422
    assert client.post("/api/phone/alerts", json={"on": False}).status_code in (401, 403)
    v = client.post("/api/phone/alerts", json={"to": "23:00"}, headers=H).json()
    assert v["cfg"]["to"] == "23:00" and END not in json.dumps(v)
    p = service._alerts()
    assert p["key"] == push.public_key() and p["known"] == [alerts._id(END)] and END not in json.dumps(p)
    assert client.post("/api/phone/alerts/test", headers=H).json()["why"] == "Sent to 1 phone"
