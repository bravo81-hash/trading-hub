"""The strict bounce on raw and on dividend-adjusted bars, at the close and at the next open. Run dips_cash.py first.
IWM is priced from VIX x 1.25, because Yahoo has no RVX, so read raw against adjusted here, not against BOUNCE.md."""
import os
import sys
from pathlib import Path

R = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(R / "backend"), str(R / "research/bounce_bt")]
import bounce_bt as X  # noqa: E402

B, BARS = X.B, os.environ.get("DATA", "/tmp/outside")
for q in ("raw", "adj"):
    X.DATA = os.path.join(BARS, q)
    px, vol = {s: X.load(s) for s in B.TICKERS}, {s: X.load(B.VOL_INDEX[s])["Close"] for s in B.TICKERS}
    for delay in (0, 1):
        tr = [t for s in B.TICKERS for t in X.spread_trades(s, px[s], vol[s], delay=delay)]
        for y in (2000, 2014, 2022):
            t = [x for x in tr if x["entry"].year >= y]
            print(q, "next open " if delay else "same close", f"{y}+", "spread", X.stats([x["ret"] for x in t]), "| ETF", X.stats([x["und"] for x in t]))
