"""BUG-74: every thread of the hub shares one connection. A commit by a thread that holds no lock must not break another's transaction."""
import sqlite3
import threading

import pytest

from trading_hub.core import db


def hammer(con, lock) -> list[str]:
    errors: list[str] = []
    stop = threading.Event()

    def careless():
        while not stop.is_set():
            try:
                con.commit()
            except sqlite3.Error as e:
                errors.append(str(e))

    def careful(n):
        for i in range(400):
            try:
                with lock, con:
                    con.execute("INSERT INTO t(who, i) VALUES (?, ?)", (n, i))
            except sqlite3.Error as e:
                errors.append(str(e))
    others = [threading.Thread(target=careless, daemon=True) for _ in range(3)]
    mine = [threading.Thread(target=careful, args=(n,), daemon=True) for n in range(3)]
    for x in [*others, *mine]:
        x.start()
    for x in mine:
        x.join(30)
    stop.set()
    for x in others:
        x.join(5)
    assert not any(x.is_alive() for x in [*others, *mine]), "the threads wait for each other"
    return errors


def test_a_commit_without_the_lock_waits_for_the_transaction_in_hand(tmp_path):
    con = db.open_db(tmp_path / "x.db")
    con.execute("CREATE TABLE t (who INT, i INT)")
    assert hammer(con, threading.RLock()) == []
    assert con.execute("SELECT count(*) FROM t").fetchone()[0] == 1200


def test_migrating_while_others_hold_the_lock_does_not_deadlock(tmp_path):
    """24 Dec: found on the demo hub. One thread migrated without the lock while another held it and wanted to migrate too."""
    con, lock = db.open_db(tmp_path / "y.db"), threading.RLock()

    def under_lock():
        for _ in range(200):
            with lock:
                db.migrate(con)
                with con:
                    con.execute("PRAGMA user_version = 1")

    def bare():
        for _ in range(200):
            db.migrate(con)
            con.commit()
    ts = [threading.Thread(target=f, daemon=True) for f in (under_lock, bare, under_lock, bare)]
    for x in ts:
        x.start()
    for x in ts:
        x.join(30)
    assert not any(x.is_alive() for x in ts)


def test_a_failed_transaction_rolls_back_and_frees_the_lock(tmp_path):
    con = db.open_db(tmp_path / "z.db")
    con.execute("CREATE TABLE t (a INT)")
    with pytest.raises(ValueError), con:
        con.execute("INSERT INTO t VALUES (1)")
        raise ValueError
    got = []
    x = threading.Thread(target=lambda: got.append((con.commit(), con.execute("SELECT count(*) FROM t").fetchone()[0])))
    x.start()
    x.join(5)
    assert got == [(None, 0)]
