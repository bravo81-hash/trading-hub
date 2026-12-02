"""F3 130-day structure (index/longdated.py) on a recorded surface."""
import math
from datetime import datetime

import numpy as np

from trading_hub.core import clock, db
from trading_hub.index import longdated as ld
from trading_hub.market.store import Store
from trading_hub.market.surface import save_snapshot

NOW = datetime(2026, 12, 2, 15, 40, tzinfo=clock.ET)
FRONT, BACK = "20270416", "20270521"  # third Fridays, 135 and 170 days out


def rows(expiry, dte, F=6000.0):
    out = []
    for k in np.arange(4800.0, 7001.0, 25.0):
        m = math.log(k / F)
        iv = 0.17 - 0.25 * m + 0.6 * m * m + (0.004 if expiry == BACK else 0)
        for r in ("P", "C"):
            out.append({"expiry": expiry, "dte": dte, "strike": float(k), "right": r, "bid": 1.0, "ask": 1.2, "mid": 1.1,
                        "iv": iv, "delta": None, "fwd": F})
    return out


def store():
    s = Store(db.open_db(":memory:"))
    save_snapshot(s, "SPX", 6000.0, rows(FRONT, 135) + rows(BACK, 170), now=NOW)
    return s


def test_structure_on_the_recorded_surface():
    out = ld.state(store())
    assert "error" not in out, out
    B = out["build"]
    assert out["front"] == FRONT and out["back"] == BACK and not B["back_est"]
    puts = [lg for lg in B["legs"] if lg["right"] == "P"]
    assert [lg["q"] for lg in puts] == [1, -2, 1] and puts[0]["strike"] > puts[1]["strike"] > puts[2]["strike"]
    assert abs(B["delta"]) < 5  # the back call brings the position near zero delta
    assert B["gap"] == round(100 * (ld.iv_at(ld.smile(rows(BACK, 170)), B["legs"][4]["strike"])
                                    - ld.iv_at(ld.smile(rows(FRONT, 135)), B["legs"][3]["strike"])), 2)
    assert len(out["history"]) == 1 and out["standins"] == {}  # no CBOE history in the store: stand-ins left out


def test_no_surface_is_an_error():
    assert "error" in ld.state(Store(db.open_db(":memory:")))
